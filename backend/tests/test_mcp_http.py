"""MCP Streamable HTTP 客户端测试（本地假 MCP 服务，覆盖 initialize、分页 tools/list 与 tools/call）。"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app.services.mcp_client import call_http_mcp_tool, discover_http_mcp


class _FakeMcpHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    requests = []

    def log_message(self, format, *args):  # noqa: A002
        pass

    def _json(self, payload, status=200, extra_headers=None):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(raw)

    def _sse(self, messages, extra_headers=None):
        body = "".join(f"event: message\ndata: {json.dumps(item, ensure_ascii=False)}\n\n" for item in messages)
        raw = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(raw)))
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        payload["_headers"] = {
            "Mcp-Session-Id": self.headers.get("Mcp-Session-Id"),
            "X-Api-Key": self.headers.get("X-Api-Key"),
        }
        type(self).requests.append(payload)
        method = payload.get("method")
        request_id = payload.get("id")
        if method == "initialize":
            self._json(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "fake-mcp", "version": "2.3.4"},
                    },
                },
                extra_headers={"Mcp-Session-Id": "session-123"},
            )
            return
        if method == "notifications/initialized":
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if method == "tools/list":
            cursor = (payload.get("params") or {}).get("cursor")
            if not cursor:
                self._sse(
                    [
                        {"jsonrpc": "2.0", "method": "notifications/progress", "params": {"progress": 0.5}},
                        {
                            "jsonrpc": "2.0",
                            "id": request_id,
                            "result": {
                                "tools": [
                                    {
                                        "name": "echo_add",
                                        "description": "两数相加",
                                        "inputSchema": {
                                            "type": "object",
                                            "properties": {
                                                "a": {"type": "number"},
                                                "b": {"type": "number"},
                                            },
                                        },
                                    }
                                ],
                                "nextCursor": "page-2",
                            },
                        },
                    ]
                )
            else:
                self._json(
                    {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "result": {
                            "tools": [
                                {"name": "echo_text", "description": "原样返回文本", "inputSchema": {"type": "object"}}
                            ]
                        },
                    }
                )
            return
        if method == "tools/call":
            params = payload.get("params") or {}
            arguments = params.get("arguments") or {}
            total = arguments.get("a", 0) + arguments.get("b", 0)
            self._json(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "content": [{"type": "text", "text": f"结果：{total}"}],
                        "isError": False,
                    },
                }
            )
            return
        self._json(
            {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": "method not found"}},
            status=200,
        )


def _start_fake_mcp():
    _FakeMcpHandler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeMcpHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/mcp"


def test_discover_and_call_streamable_http_mcp():
    server, url = _start_fake_mcp()
    try:
        tools, version = discover_http_mcp(url, {"X-Api-Key": "demo-secret"})
        assert version == "2.3.4"
        assert [tool["name"] for tool in tools] == ["echo_add", "echo_text"]
        assert tools[0]["input_schema"]["type"] == "object"

        # 分页 tools/list 与认证头、会话头都要正确发送
        list_requests = [item for item in _FakeMcpHandler.requests if item.get("method") == "tools/list"]
        assert len(list_requests) == 2
        assert all(item["_headers"]["X-Api-Key"] == "demo-secret" for item in list_requests)
        assert all(item["_headers"]["Mcp-Session-Id"] == "session-123" for item in list_requests)
        assert list_requests[0]["params"] == {}
        assert list_requests[1]["params"] == {"cursor": "page-2"}

        result = call_http_mcp_tool(url, {"X-Api-Key": "demo-secret"}, "echo_add", {"a": 2, "b": 3})
        assert result["isError"] is False
        assert result["content"][0]["text"] == "结果：5"
    finally:
        server.shutdown()
        server.server_close()


def test_mcp_server_registration_via_api(client, admin_headers):
    server, url = _start_fake_mcp()
    server_id = None
    try:
        created = client.post(
            "/api/mcp/servers",
            headers=admin_headers,
            json={
                "name": "测试远程 MCP 服务",
                "description": "pytest 假服务",
                "transport": "http",
                "url": url,
                "headers": {"X-Api-Key": "api-secret-001"},
            },
        )
        assert created.status_code == 200, created.text
        data = created.json()
        server_id = data["id"]
        assert data["status"] == "connected"
        assert data["version"] == "2.3.4"
        assert [tool["name"] for tool in data["tools"]] == ["echo_add", "echo_text"]
        # 敏感 headers 不得出现在任何响应中
        assert "headers" not in data
        assert "api-secret-001" not in created.text

        listed = client.get("/api/mcp/servers", headers=admin_headers)
        assert listed.status_code == 200
        assert "api-secret-001" not in listed.text

        refreshed = client.post(f"/api/mcp/servers/{server_id}/refresh", headers=admin_headers)
        assert refreshed.status_code == 200 and refreshed.json()["status"] == "connected"

        # 停用后不可被绑定（即使工具仍在清单中）
        disabled = client.patch(
            f"/api/mcp/servers/{server_id}", headers=admin_headers, json={"enabled": False}
        )
        assert disabled.status_code == 200 and disabled.json()["enabled"] is False
        attempted = client.post(
            "/api/agents",
            headers=admin_headers,
            json={
                "name": "绑定失败测试",
                "prompt": "x",
                "mcp_tools": [{"server_id": server_id, "tool_name": "echo_add"}],
            },
        )
        assert attempted.status_code == 400

        deleted = client.delete(f"/api/mcp/servers/{server_id}", headers=admin_headers)
        assert deleted.status_code == 200 and deleted.json()["ok"] is True
        server_id = None
    finally:
        if server_id is not None:
            client.delete(f"/api/mcp/servers/{server_id}", headers=admin_headers)
        server.shutdown()
        server.server_close()
