"""MCP 服务登记路由：服务清单、添加远程 Streamable HTTP 服务、刷新工具发现。

安全说明：仅平台管理员可以新增/修改 MCP 服务；headers 中的认证信息仅存于服务端，
任何接口都不会返回。远程 MCP 的 URL 访问范围与网络策略应由公司 IT 审核。
"""
from __future__ import annotations

from typing import Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user, require_platform_admin
from ..models import AgentMcpTool, McpServer, User
from ..serializers import serialize_mcp_server
from ..services.demo_data import BUILTIN_MCP_TOOLS
from ..services.mcp_client import McpError, discover_http_mcp
from ..utils import utcnow

router = APIRouter(prefix="/api/mcp", tags=["MCP 服务"])


class McpCreateRequest(BaseModel):
    name: str
    description: str = ""
    transport: str = "http"
    url: str = ""
    headers: Optional[Dict[str, str]] = None


class McpUpdateRequest(BaseModel):
    enabled: Optional[bool] = None
    description: Optional[str] = None
    url: Optional[str] = None
    headers: Optional[Dict[str, str]] = None


def _clean_text(value: Optional[str], label: str, max_length: int, required: bool = False) -> str:
    if value is None:
        if required:
            raise HTTPException(status_code=400, detail=f"{label}不能为空")
        return ""
    cleaned = str(value).strip()
    if required and not cleaned:
        raise HTTPException(status_code=400, detail=f"{label}不能为空")
    if len(cleaned) > max_length:
        raise HTTPException(status_code=400, detail=f"{label}最多 {max_length} 个字符")
    return cleaned


def _validate_headers(headers: Optional[Dict[str, str]]) -> Dict[str, str]:
    if headers is None:
        return {}
    if not isinstance(headers, dict):
        raise HTTPException(status_code=400, detail="headers 必须是 JSON 对象")
    cleaned: Dict[str, str] = {}
    for key, value in headers.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise HTTPException(status_code=400, detail="headers 的键和值必须是字符串")
        if not key.strip() or len(key) > 100 or len(value) > 4000:
            raise HTTPException(status_code=400, detail="headers 字段超长或为空")
        cleaned[key.strip()] = value
    if len(cleaned) > 20:
        raise HTTPException(status_code=400, detail="headers 数量不能超过 20 个")
    return cleaned


def _validate_url(url: str) -> str:
    cleaned = _clean_text(url, "服务地址", 500, required=True)
    if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
        raise HTTPException(status_code=400, detail="MCP 服务地址必须以 http:// 或 https:// 开头")
    return cleaned


def _refresh_server(db: Session, server: McpServer) -> McpServer:
    """刷新服务连接状态与工具清单；失败时记录错误但保留上次工具以便排查。"""
    now = utcnow()
    server.last_checked_at = now
    if server.transport == "builtin":
        server.tools_json = BUILTIN_MCP_TOOLS
        server.version = "1.0.0"
        server.status = "connected"
        server.last_error = None
        db.commit()
        db.refresh(server)
        return server
    if server.transport != "http":
        server.status = "error"
        server.last_error = "当前版本仅支持 Streamable HTTP 与内置 MCP 服务"
        db.commit()
        db.refresh(server)
        return server
    try:
        tools, version = discover_http_mcp(server.url, server.headers_json or {})
        server.tools_json = tools
        server.version = version or "unknown"
        server.status = "connected"
        server.last_error = None
    except McpError as exc:
        server.status = "error"
        server.last_error = str(exc)[:500]
    except Exception as exc:  # noqa: BLE001 - 防止远程服务异常响应导致进程错误
        server.status = "error"
        server.last_error = f"MCP 工具发现异常：{exc}"[:500]
    db.commit()
    db.refresh(server)
    return server


@router.get("/servers", summary="MCP 服务与工具清单")
def list_mcp_servers(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    servers = (
        db.query(McpServer)
        .order_by(McpServer.is_builtin.desc(), McpServer.id.asc())
        .all()
    )
    return [serialize_mcp_server(server) for server in servers]


@router.post("/servers", summary="登记 Streamable HTTP MCP 服务（管理员）")
def create_mcp_server(
    payload: McpCreateRequest,
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    transport = (payload.transport or "http").strip().lower()
    if transport != "http":
        raise HTTPException(status_code=400, detail="只有平台内置服务可使用 builtin；新增服务请使用 http（Streamable HTTP）")
    name = _clean_text(payload.name, "服务名称", 120, required=True)
    if db.query(McpServer.id).filter(McpServer.name == name).first() is not None:
        raise HTTPException(status_code=409, detail="已存在同名 MCP 服务")
    description = _clean_text(payload.description, "说明", 500)
    url = _validate_url(payload.url)
    headers = _validate_headers(payload.headers)
    server = McpServer(
        owner_id=user.id,
        name=name,
        description=description,
        transport="http",
        url=url,
        headers_json=headers,
        version="",
        status="disconnected",
        tools_json=[],
        enabled=True,
        is_builtin=False,
        created_at=utcnow(),
    )
    db.add(server)
    db.commit()
    db.refresh(server)
    return serialize_mcp_server(_refresh_server(db, server))


@router.patch("/servers/{server_id}", summary="更新 MCP 服务（管理员）")
def update_mcp_server(
    server_id: int,
    payload: McpUpdateRequest,
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    server = db.get(McpServer, server_id)
    if server is None:
        raise HTTPException(status_code=404, detail="MCP 服务不存在")
    fields = payload.model_dump(exclude_unset=True)
    if "description" in fields:
        server.description = _clean_text(fields["description"], "说明", 500)
    if "enabled" in fields:
        server.enabled = bool(fields["enabled"])
    configuration_changed = False
    if "url" in fields and fields["url"] is not None:
        if server.is_builtin:
            raise HTTPException(status_code=400, detail="内置 MCP 服务不允许修改地址")
        new_url = _validate_url(fields["url"])
        if new_url != server.url:
            server.url = new_url
            configuration_changed = True
    if "headers" in fields and fields["headers"] is not None:
        if server.is_builtin:
            raise HTTPException(status_code=400, detail="内置 MCP 服务不允许修改请求头")
        new_headers = _validate_headers(fields["headers"])
        if new_headers != (server.headers_json or {}):
            server.headers_json = new_headers
            configuration_changed = True
    if configuration_changed:
        # 地址或认证配置变化后需要重新发现工具
        server.status = "disconnected"
        server.tools_json = []
        server.last_error = None
        server.version = ""
    db.commit()
    db.refresh(server)
    return serialize_mcp_server(server)


@router.post("/servers/{server_id}/refresh", summary="刷新 MCP 工具发现（管理员）")
def refresh_mcp_server(
    server_id: int,
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    server = db.get(McpServer, server_id)
    if server is None:
        raise HTTPException(status_code=404, detail="MCP 服务不存在")
    return serialize_mcp_server(_refresh_server(db, server))


@router.delete("/servers/{server_id}", summary="删除 MCP 服务（管理员；内置服务不可删）")
def delete_mcp_server(
    server_id: int,
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    server = db.get(McpServer, server_id)
    if server is None:
        raise HTTPException(status_code=404, detail="MCP 服务不存在")
    if server.is_builtin:
        raise HTTPException(status_code=400, detail="内置 MCP 服务不可删除")
    db.query(AgentMcpTool).filter(AgentMcpTool.server_id == server.id).delete(synchronize_session=False)
    db.delete(server)
    db.commit()
    return {"ok": True}
