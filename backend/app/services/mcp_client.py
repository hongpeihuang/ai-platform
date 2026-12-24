"""MCP 客户端（MVP）。

支持：
- builtin：平台内置的演示 MCP 服务（同一进程内实现 tools/list 与 tools/call 语义）。
- http：远程 MCP 服务的 Streamable HTTP 传输。实现 initialize → notifications/initialized →
  tools/list / tools/call 的最小客户端，兼容 application/json 与 text/event-stream 响应。

stdio 传输需要本地进程与额外运行时，本版本未启用；安全实施与网络策略由公司 IT 审核。
"""
from __future__ import annotations

import itertools
import json
from typing import Any, Dict, List, Optional, Tuple

import httpx

from .demo_data import BUILTIN_MCP_TOOLS, call_builtin_mcp_tool

MCP_PROTOCOL_VERSION = "2025-03-26"
MCP_CLIENT_INFO = {"name": "enterprise-ai-platform", "version": "0.1.0"}
_ID_COUNTER = itertools.count(1)


class McpError(Exception):
    """MCP 服务不可用或返回错误。"""


def builtin_mcp_tools() -> List[Dict[str, Any]]:
    """返回内置 MCP 工具定义（复制一份，避免调用方修改常量）。"""
    return json.loads(json.dumps(BUILTIN_MCP_TOOLS, ensure_ascii=False))


def call_builtin_tool(tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """调用内置 MCP 工具。"""
    try:
        return call_builtin_mcp_tool(tool_name, arguments or {})
    except ValueError as exc:
        raise McpError(str(exc)) from exc


# ===========================================================================
# Streamable HTTP 客户端
# ===========================================================================
def _merge_headers(custom_headers: Optional[Dict[str, str]]) -> Dict[str, str]:
    """合并请求头。用户自定义头（如 Authorization）可加入，但不能覆盖协议必需头。"""
    headers: Dict[str, str] = {}
    for key, value in (custom_headers or {}).items():
        if isinstance(key, str) and isinstance(value, str):
            headers[key] = value
    headers["Content-Type"] = "application/json"
    headers["Accept"] = "application/json, text/event-stream"
    return headers


def _is_event_stream(response: httpx.Response) -> bool:
    return "text/event-stream" in (response.headers.get("content-type") or "").lower()


def _extract_rpc_result(response: httpx.Response, request_id: int) -> Any:
    """解析 JSON-RPC 响应，支持普通 JSON 与 SSE 事件流（可能夹杂通知消息）。"""
    if response.status_code == 202 or not response.content:
        return None
    if _is_event_stream(response):
        candidates: List[Dict[str, Any]] = []
        for raw_line in response.text.splitlines():
            line = raw_line.strip()
            if not line.startswith("data:"):
                continue
            data_text = line[5:].strip()
            if not data_text or data_text == "[DONE]":
                continue
            try:
                data = json.loads(data_text)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict):
                candidates.append(data)
        for message in candidates:
            if message.get("id") == request_id and ("result" in message or "error" in message):
                if message.get("error"):
                    raise McpError(_rpc_error_text(message["error"]))
                return message.get("result")
        raise McpError("MCP 服务返回的 SSE 消息中没有找到对应请求的结果")
    try:
        message = response.json()
    except Exception as exc:  # noqa: BLE001
        raise McpError("MCP 服务返回了无法解析的响应") from exc
    if isinstance(message, dict):
        if message.get("error"):
            raise McpError(_rpc_error_text(message["error"]))
        if "result" in message:
            return message.get("result")
    # 某些服务可能返回 JSON 数组（批量响应）
    if isinstance(message, list):
        for item in message:
            if isinstance(item, dict) and item.get("id") == request_id:
                if item.get("error"):
                    raise McpError(_rpc_error_text(item["error"]))
                return item.get("result")
    raise McpError("MCP 服务响应格式不符合 JSON-RPC 规范")


def _rpc_error_text(error: Any) -> str:
    if isinstance(error, dict):
        message = error.get("message") or error.get("code") or "未知错误"
        return f"MCP 服务返回错误：{message}"
    return f"MCP 服务返回错误：{error}"


class _HttpSession:
    """单次操作使用的 MCP HTTP 会话（初始化 + 会话头管理）。"""

    def __init__(self, url: str, headers: Optional[Dict[str, str]] = None):
        self.url = url
        self.headers = _merge_headers(headers)
        self.client = httpx.Client(
            timeout=httpx.Timeout(connect=5.0, read=25.0, write=10.0, pool=5.0),
            follow_redirects=False,
        )
        self.session_id: Optional[str] = None
        self.protocol_version = MCP_PROTOCOL_VERSION
        self.server_name = ""
        self.server_version = ""

    def close(self) -> None:
        self.client.close()

    def _request_headers(self) -> Dict[str, str]:
        headers = dict(self.headers)
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        headers["MCP-Protocol-Version"] = self.protocol_version
        return headers

    def _post(self, payload: Dict[str, Any]) -> httpx.Response:
        try:
            response = self.client.post(self.url, headers=self._request_headers(), json=payload)
        except httpx.ConnectError as exc:
            raise McpError("无法连接 MCP 服务，请检查地址与网络") from exc
        except httpx.TimeoutException as exc:
            raise McpError("MCP 服务响应超时") from exc
        except httpx.HTTPError as exc:
            raise McpError(f"调用 MCP 服务失败：{exc}") from exc
        session_id = response.headers.get("mcp-session-id")
        if session_id:
            self.session_id = session_id
        if response.status_code >= 400:
            detail = response.text[:300].strip()
            raise McpError(f"MCP 服务返回 HTTP {response.status_code}" + (f"：{detail}" if detail else ""))
        return response

    def rpc(self, method: str, params: Optional[Dict[str, Any]] = None) -> Any:
        request_id = next(_ID_COUNTER)
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}}
        response = self._post(payload)
        return _extract_rpc_result(response, request_id)

    def notify(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        """发送 JSON-RPC 通知（无 id）；部分服务返回 202/空响应。"""
        payload = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        self._post(payload)

    def initialize(self) -> None:
        result = self.rpc(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": MCP_CLIENT_INFO,
            },
        )
        if isinstance(result, dict):
            self.protocol_version = str(result.get("protocolVersion") or MCP_PROTOCOL_VERSION)
            server_info = result.get("serverInfo") or {}
            if isinstance(server_info, dict):
                self.server_name = str(server_info.get("name") or "")
                self.server_version = str(server_info.get("version") or "")
        # 按规范初始化后必须发送 initialized 通知；某些服务对通知返回 202 空响应
        try:
            self.notify("notifications/initialized")
        except McpError:
            # 初始化已经成功时，通知失败不阻断工具发现
            pass

    def list_tools(self) -> List[Dict[str, Any]]:
        tools: List[Dict[str, Any]] = []
        cursor: Optional[str] = None
        for _ in range(10):  # 最多翻 10 页，防止异常服务导致死循环
            params = {"cursor": cursor} if cursor else {}
            result = self.rpc("tools/list", params)
            if not isinstance(result, dict):
                raise McpError("MCP tools/list 返回格式不正确")
            for item in result.get("tools") or []:
                if not isinstance(item, dict):
                    continue
                tools.append(
                    {
                        "name": str(item.get("name") or ""),
                        "description": str(item.get("description") or ""),
                        "input_schema": item.get("inputSchema") or item.get("input_schema") or {},
                    }
                )
            cursor = result.get("nextCursor")
            if not cursor:
                break
        return [tool for tool in tools if tool["name"]]

    def call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        result = self.rpc("tools/call", {"name": tool_name, "arguments": arguments or {}})
        if not isinstance(result, dict):
            raise McpError("MCP tools/call 返回格式不正确")
        return result


def discover_http_mcp(url: str, headers: Optional[Dict[str, str]] = None) -> Tuple[List[Dict[str, Any]], str]:
    """发现远程 Streamable HTTP MCP 服务的工具清单，返回（工具列表, 版本号）。"""
    if not url or not (url.startswith("http://") or url.startswith("https://")):
        raise McpError("MCP 服务地址必须为 http:// 或 https:// 开头")
    session = _HttpSession(url, headers)
    try:
        session.initialize()
        tools = session.list_tools()
        return tools, session.server_version or "unknown"
    finally:
        session.close()


def call_http_mcp_tool(
    url: str, headers: Optional[Dict[str, str]], tool_name: str, arguments: Dict[str, Any]
) -> Dict[str, Any]:
    """调用远程 MCP 工具。每次调用重新初始化会话，避免长期占用连接。"""
    session = _HttpSession(url, headers)
    try:
        session.initialize()
        return session.call_tool(tool_name, arguments or {})
    finally:
        session.close()
