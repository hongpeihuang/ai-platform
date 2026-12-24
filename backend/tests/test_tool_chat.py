"""工具调用链路测试：用本地假 OpenAI 兼容服务验证技能调用、二次生成与用量汇总。"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


class _FakeLLMHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    requests = []

    def log_message(self, format, *args):  # noqa: A002 - 基类签名
        pass

    def _send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_sse(self, chunks):
        body = "".join(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n" for chunk in chunks)
        body += "data: [DONE]\n\n"
        raw = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        if self.path.endswith("/models"):
            self._send_json({"object": "list", "data": [{"id": "fake-tool-model"}]})
        else:
            self._send_json({"error": "not found"}, status=404)

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        payload["_auth"] = self.headers.get("Authorization")
        type(self).requests.append(payload)
        messages = payload.get("messages") or []
        has_tool_result = any(item.get("role") == "tool" for item in messages)
        if not has_tool_result:
            tool_name = payload["tools"][0]["function"]["name"]
            arguments = json.dumps(
                {"title": "工具调用测试文档", "paragraphs": ["## 摘要\n由工具调用生成。"]},
                ensure_ascii=False,
            )
            self._send_sse(
                [
                    {
                        "choices": [
                            {
                                "index": 0,
                                "delta": {
                                    "role": "assistant",
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "id": "call_fake_1",
                                            "type": "function",
                                            "function": {"name": tool_name, "arguments": arguments},
                                        }
                                    ],
                                },
                            }
                        ]
                    },
                    {
                        "choices": [],
                        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                    },
                ]
            )
        else:
            self._send_sse(
                [
                    {"choices": [{"index": 0, "delta": {"role": "assistant", "content": "已为你"}}]},
                    {"choices": [{"index": 0, "delta": {"content": "生成"}}]},
                    {"choices": [{"index": 0, "delta": {"content": "文档。"}}]},
                    {
                        "choices": [],
                        "usage": {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 28},
                    },
                ]
            )


@pytest.fixture()
def fake_llm():
    _FakeLLMHandler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeLLMHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    finally:
        server.shutdown()
        server.server_close()


def parse_sse(text):
    events = []
    name = None
    data_lines = []

    def flush():
        nonlocal name, data_lines
        if name:
            events.append((name, json.loads("\n".join(data_lines))))
        name = None
        data_lines = []

    for raw in text.splitlines():
        if raw == "":
            flush()
        elif raw.startswith("event:"):
            name = raw.split(":", 1)[1].strip()
        elif raw.startswith("data:"):
            data_lines.append(raw.split(":", 1)[1].strip())
    flush()
    return events


def test_chat_tool_call_generates_artifact_and_usage(client, admin_headers, user_headers, fake_llm, monkeypatch):
    monkeypatch.setenv("FAKE_LLM_KEY", "test-key-123")
    model = client.post(
        "/api/models",
        headers=admin_headers,
        json={
            "display_name": "测试工具模型",
            "provider": "openai_compatible",
            "model_name": "fake-tool-model",
            "base_url": fake_llm,
            "api_key_env": "FAKE_LLM_KEY",
            "supports_tools": True,
            "is_active": True,
            "is_default": False,
        },
    )
    assert model.status_code == 200, model.text
    model_id = model.json()["id"]
    assert model.json()["configured"] is True
    tested = client.post(f"/api/models/{model_id}/test", headers=admin_headers)
    assert tested.status_code == 200 and tested.json()["ok"] is True

    skills = client.get("/api/skills", headers=user_headers).json()
    document_skill = next(item for item in skills if item["kind"] == "builtin_document")
    # 同时绑定一个文本技能，用于验证“已发布文本技能规范会注入系统提示词”
    text_skill = client.post(
        "/api/skills",
        headers=user_headers,
        json={
            "name": "提示词注入测试技能",
            "description": "规范文本",
            "definition": "# 参考规范\n测试文本规范标记：所有标题必须简洁。",
        },
    )
    assert text_skill.status_code == 200, text_skill.text
    text_skill_id = text_skill.json()["id"]
    published = client.post(f"/api/skills/{text_skill_id}/publish", headers=user_headers, json={})
    assert published.status_code == 200 and published.json()["status"] == "published"

    agent = client.post(
        "/api/agents",
        headers=user_headers,
        json={
            "name": "工具调用测试助手",
            "description": "绑定文档生成技能",
            "prompt": "你是文档助手。需要生成文件时调用文档生成技能。",
            "skill_ids": [document_skill["id"], text_skill_id],
        },
    )
    assert agent.status_code == 200, agent.text
    agent_id = agent.json()["id"]

    conversation = client.post(
        "/api/conversations",
        headers=user_headers,
        json={"agent_id": agent_id, "model_id": model_id},
    )
    assert conversation.status_code == 200
    conversation_id = conversation.json()["id"]

    response = client.post(
        "/api/chat/stream",
        headers=user_headers,
        json={"conversation_id": conversation_id, "message": "请生成一份测试文档", "model_id": model_id},
    )
    assert response.status_code == 200, response.text
    events = parse_sse(response.text)
    names = [item[0] for item in events]
    assert names.count("meta") == 1
    assert names.count("tool") >= 2
    tool_events = [data for name, data in events if name == "tool"]
    assert [item["status"] for item in tool_events] == ["running", "succeeded"]
    assert tool_events[-1]["artifacts"][0]["filename"].endswith(".docx")
    token_text = "".join(data["text"] for name, data in events if name == "token")
    assert token_text == "已为你生成文档。"
    done = [data for name, data in events if name == "done"][-1]
    assert done["status"] == "done"
    assert done["usage"]["status"] == "ok"
    assert done["usage"]["source"] == "provider"
    # 两步调用的用量累加：input 10+20，output 5+8，total 15+28
    assert done["usage"] == {
        "input_tokens": 30,
        "output_tokens": 13,
        "total_tokens": 43,
        "status": "ok",
        "source": "provider",
    }
    usage_events = [data for name, data in events if name == "usage"]
    assert usage_events[-1]["total_tokens"] == 43

    # 假模型服务应收到两次请求：第一次 auto 工具调用，第二次 tool_choice=none 收尾
    requests = _FakeLLMHandler.requests
    assert len(requests) == 2
    assert requests[0]["tool_choice"] == "auto"
    assert requests[0]["tools"][0]["function"]["name"].startswith("skill_")
    assert len(requests[0]["tools"]) == 1  # 文本技能不作为可执行工具暴露
    assert "测试文本规范标记" in requests[0]["messages"][0]["content"]
    assert requests[1]["tool_choice"] == "none"
    assert requests[1]["tools"]
    assert any(message.get("role") == "tool" for message in requests[1]["messages"])
    assert all(item.get("_auth") == "Bearer test-key-123" for item in requests)

    detail = client.get(f"/api/conversations/{conversation_id}", headers=user_headers).json()
    messages = detail["messages"]
    assert [message["role"] for message in messages] == ["user", "assistant"]
    assert messages[1]["content"] == "已为你生成文档。"
    assert messages[1]["usage"]["total_tokens"] == 43
    artifact = tool_events[-1]["artifacts"][0]
    download = client.get(artifact["url"], headers=user_headers)
    assert download.status_code == 200 and download.content[:2] == b"PK"

    # 用量汇总包含本次工具调用两步的 token，并显示 provider 来源
    usage = client.get("/api/usage/summary", headers=user_headers, params={"days": 30}).json()
    assert usage["totals"]["total_tokens"] >= 43
    assert any(item["source"] == "provider" for item in usage["recent"] if item["model_name"] == "测试工具模型")

    # 清理测试模型（非默认，可删除）；会话的 model_id 会被置空
    deleted = client.delete(f"/api/models/{model_id}", headers=admin_headers)
    assert deleted.status_code == 200
