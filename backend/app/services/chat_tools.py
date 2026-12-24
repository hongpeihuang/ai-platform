"""智能体可用工具的构建与执行（技能组件 + MCP 工具）。

- 智能体绑定的技能必须已发布（current_version_id 存在）；草稿不会进入运行流程。
- 只有当前已发布版本对应的输入 schema 会转换为模型工具定义。
- 模型提出工具调用后，由本模块执行并返回结果，再交由模型生成最终回答。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from ..config import EXECUTABLE_SKILL_KINDS
from ..models import (
    Agent,
    AgentMcpTool,
    AgentSkill,
    Artifact,
    Job,
    McpServer,
    Skill,
    SkillVersion,
    User,
)
from ..utils import clean_json_schema, truncate, utcnow
from .demo_data import BUSINESS_QUERIES
from .mcp_client import McpError, call_builtin_tool, call_http_mcp_tool
from .skill_runtime import run_job_sync

MAX_TOOLS = 24
MAX_MODEL_TOOL_RESULT = 8000


def _tool_function_name(prefix: str, raw: str) -> str:
    """把工具名规范为模型可接受的 [A-Za-z0-9_-]{1,64}；超长时追加哈希保证稳定。"""
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", f"{prefix}_{raw}")
    if len(cleaned) > 64:
        digest = hashlib.sha1(cleaned.encode("utf-8")).hexdigest()[:8]
        cleaned = f"{cleaned[:55]}_{digest}"
    return cleaned


def _object_schema(schema: Any) -> Dict[str, Any]:
    """保证提供给模型的参数 schema 是 object 类型，并移除 x-* 扩展字段。"""
    cleaned = clean_json_schema(schema if isinstance(schema, dict) else {})
    if not isinstance(cleaned, dict) or cleaned.get("type") != "object":
        return {"type": "object", "properties": {}}
    if not isinstance(cleaned.get("properties"), dict):
        cleaned["properties"] = {}
    return cleaned


def build_tools_for_agent(
    db: Session, agent: Optional[Agent]
) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """根据智能体绑定生成 OpenAI 风格工具定义与内部映射。"""
    if agent is None:
        return [], {}
    tools: List[Dict[str, Any]] = []
    mapping: Dict[str, Dict[str, Any]] = {}
    used_names = set()

    skill_rows = (
        db.query(Skill)
        .join(AgentSkill, AgentSkill.skill_id == Skill.id)
        .filter(AgentSkill.agent_id == agent.id)
        .order_by(Skill.id.asc())
        .all()
    )
    for skill in skill_rows:
        if len(tools) >= MAX_TOOLS:
            break
        if not skill.is_active or skill.kind not in EXECUTABLE_SKILL_KINDS or not skill.current_version_id:
            continue
        version = db.get(SkillVersion, skill.current_version_id)
        if version is None:
            continue
        name = _tool_function_name("skill", str(skill.id))
        while name in used_names:
            name = name[:55] + "_" + hashlib.sha1((name + "x").encode("utf-8")).hexdigest()[:8]
        used_names.add(name)
        description = f"平台技能「{skill.name}」：{skill.description or version.description}".strip()
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": truncate(description, 900),
                    "parameters": _object_schema(version.input_schema),
                },
            }
        )
        mapping[name] = {
            "name": name,
            "kind": "skill",
            "skill_id": skill.id,
            "display_name": skill.name,
        }

    mcp_rows = (
        db.query(AgentMcpTool, McpServer)
        .join(McpServer, McpServer.id == AgentMcpTool.server_id)
        .filter(AgentMcpTool.agent_id == agent.id)
        .order_by(AgentMcpTool.id.asc())
        .all()
    )
    for binding, server in mcp_rows:
        if len(tools) >= MAX_TOOLS:
            break
        if not server.enabled or server.status != "connected":
            continue
        tool_def = next(
            (
                item
                for item in (server.tools_json or [])
                if isinstance(item, dict) and str(item.get("name")) == binding.tool_name
            ),
            None,
        )
        if tool_def is None:
            continue
        name = _tool_function_name("mcp", f"{server.id}_{binding.tool_name}")
        while name in used_names:
            name = name[:55] + "_" + hashlib.sha1((name + "y").encode("utf-8")).hexdigest()[:8]
        used_names.add(name)
        description = str(tool_def.get("description") or f"MCP 工具 {binding.tool_name}")
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": truncate(f"{server.name}：{description}", 900),
                    "parameters": _object_schema(tool_def.get("input_schema")),
                },
            }
        )
        mapping[name] = {
            "name": name,
            "kind": "mcp",
            "server_id": server.id,
            "tool_name": binding.tool_name,
            "display_name": f"{server.name} · {binding.tool_name}",
        }
    return tools, mapping


def _parse_arguments(arguments: Any) -> Dict[str, Any]:
    """解析模型返回的工具参数（JSON 字符串或对象），非法时抛出 ValueError。"""
    if arguments is None:
        return {}
    if isinstance(arguments, dict):
        return arguments
    text = str(arguments).strip() or "{}"
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"工具参数不是合法 JSON：{exc.msg}") from exc
    if not isinstance(data, dict):
        raise ValueError("工具参数必须是 JSON 对象")
    return data


def _artifact_payload(artifacts: List[Artifact]) -> List[Dict[str, Any]]:
    return [
        {
            "id": item.id,
            "filename": item.filename,
            "url": f"/api/artifacts/{item.id}/download",
        }
        for item in artifacts
    ]


def _compact_model_content(payload: Dict[str, Any]) -> str:
    """工具结果回传给模型前限制长度，避免超长上下文。"""
    text = json.dumps(payload, ensure_ascii=False, default=str)
    if len(text) > MAX_MODEL_TOOL_RESULT:
        text = text[:MAX_MODEL_TOOL_RESULT] + "…（结果过长已截断）"
    return text


def _skill_job_title(skill: Skill, arguments: Dict[str, Any]) -> str:
    if skill.kind == "builtin_document":
        raw = str(arguments.get("title") or "未命名文档")
    elif skill.kind == "builtin_analysis":
        raw = str(arguments.get("goal") or "CSV 文件")
    elif skill.kind == "builtin_query":
        query = str(arguments.get("query") or "")
        raw = str(BUSINESS_QUERIES.get(query, {}).get("label") or query or "业务查询")
    elif skill.kind == "plugin":
        raw = str(arguments.get("title") or arguments.get("name") or "插件调用")
    else:
        raw = "聊天内调用"
    return truncate(f"{skill.name}：{raw}", 180)


async def execute_tool(
    db: Session,
    entry: Dict[str, Any],
    arguments_json: Any,
    user: User,
    conversation_id: Optional[int] = None,
) -> Dict[str, Any]:
    """执行一次工具调用。

    返回：{ok, display_name, summary, job_id, artifacts, model_content}
    model_content 会作为 tool 消息内容回传给模型。
    """
    display_name = entry.get("display_name") or entry.get("name") or "工具"
    try:
        arguments = _parse_arguments(arguments_json)
    except ValueError as exc:
        message = str(exc)
        return {
            "ok": False,
            "display_name": display_name,
            "summary": message,
            "job_id": None,
            "artifacts": [],
            "model_content": _compact_model_content({"ok": False, "error": message}),
        }

    if entry.get("kind") == "skill":
        return await _execute_skill(db, entry, arguments, user, conversation_id)
    if entry.get("kind") == "mcp":
        return await _execute_mcp(db, entry, arguments)
    message = "工具未登记或已失效"
    return {
        "ok": False,
        "display_name": display_name,
        "summary": message,
        "job_id": None,
        "artifacts": [],
        "model_content": _compact_model_content({"ok": False, "error": message}),
    }


async def _execute_skill(
    db: Session,
    entry: Dict[str, Any],
    arguments: Dict[str, Any],
    user: User,
    conversation_id: Optional[int],
) -> Dict[str, Any]:
    display_name = entry.get("display_name") or "技能"
    skill = db.get(Skill, entry.get("skill_id"))
    if (
        skill is None
        or not skill.is_active
        or skill.kind not in EXECUTABLE_SKILL_KINDS
        or not skill.current_version_id
    ):
        message = "技能不存在、已停用或尚未发布"
        return {
            "ok": False,
            "display_name": display_name,
            "summary": message,
            "job_id": None,
            "artifacts": [],
            "model_content": _compact_model_content({"ok": False, "error": message}),
        }
    job = Job(
        owner_id=user.id,
        skill_id=skill.id,
        skill_version_id=skill.current_version_id,
        conversation_id=conversation_id,
        kind=skill.kind,
        title=_skill_job_title(skill, arguments),
        status="pending",
        progress=0,
        input_json=arguments,
        created_at=utcnow(),
    )
    db.add(job)
    db.commit()
    job_id = job.id
    # 任务执行放在线程中，避免文档/分析计算阻塞事件循环
    await asyncio.to_thread(run_job_sync, job_id)
    db.expire_all()
    job = db.get(Job, job_id)
    artifacts = (
        db.query(Artifact).filter(Artifact.job_id == job_id).order_by(Artifact.id.asc()).all()
        if job is not None
        else []
    )
    artifacts_data = _artifact_payload(artifacts)
    if job is None:
        message = "任务执行后未找到记录"
        return {
            "ok": False,
            "display_name": display_name,
            "summary": message,
            "job_id": job_id,
            "artifacts": [],
            "model_content": _compact_model_content({"ok": False, "error": message}),
        }
    if job.status == "succeeded":
        result = job.result_json or {}
        summary = str(result.get("summary") or "任务执行成功")
        payload = {
            "ok": True,
            "job_id": job.id,
            "summary": summary,
            "artifacts": artifacts_data,
            "result": result,
        }
        return {
            "ok": True,
            "display_name": display_name,
            "summary": summary,
            "job_id": job.id,
            "artifacts": artifacts_data,
            "model_content": _compact_model_content(payload),
        }
    message = job.error or ("任务已取消" if job.status == "cancelled" else "任务执行失败")
    return {
        "ok": False,
        "display_name": display_name,
        "summary": message,
        "job_id": job.id,
        "artifacts": artifacts_data,
        "model_content": _compact_model_content(
            {"ok": False, "job_id": job.id, "status": job.status, "error": message}
        ),
    }


async def _execute_mcp(db: Session, entry: Dict[str, Any], arguments: Dict[str, Any]) -> Dict[str, Any]:
    display_name = entry.get("display_name") or "MCP 工具"
    server = db.get(McpServer, entry.get("server_id"))
    tool_name = str(entry.get("tool_name") or "")
    if server is None or not server.enabled or server.status != "connected":
        message = "MCP 服务不存在、已停用或未连接"
        return {
            "ok": False,
            "display_name": display_name,
            "summary": message,
            "job_id": None,
            "artifacts": [],
            "model_content": _compact_model_content({"ok": False, "error": message}),
        }
    available = {
        str(item.get("name"))
        for item in (server.tools_json or [])
        if isinstance(item, dict)
    }
    if tool_name not in available:
        message = f"MCP 服务中不存在工具 {tool_name}"
        return {
            "ok": False,
            "display_name": display_name,
            "summary": message,
            "job_id": None,
            "artifacts": [],
            "model_content": _compact_model_content({"ok": False, "error": message}),
        }
    try:
        if server.transport == "builtin":
            result = await asyncio.to_thread(call_builtin_tool, tool_name, arguments)
        elif server.transport == "http":
            result = await asyncio.to_thread(
                call_http_mcp_tool, server.url, server.headers_json or {}, tool_name, arguments
            )
        else:
            raise McpError("当前版本不支持该 MCP 传输方式")
    except McpError as exc:
        message = str(exc)
        return {
            "ok": False,
            "display_name": display_name,
            "summary": message,
            "job_id": None,
            "artifacts": [],
            "model_content": _compact_model_content({"ok": False, "error": message}),
        }
    except Exception as exc:  # noqa: BLE001 - 远程服务异常需转换为工具错误回传模型
        message = f"MCP 工具调用异常：{exc}"
        return {
            "ok": False,
            "display_name": display_name,
            "summary": message,
            "job_id": None,
            "artifacts": [],
            "model_content": _compact_model_content({"ok": False, "error": message}),
        }

    is_error = bool(result.get("isError")) if isinstance(result, dict) else False
    texts: List[str] = []
    if isinstance(result, dict):
        for item in result.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text":
                texts.append(str(item.get("text") or ""))
            elif isinstance(item, dict) and "text" in item:
                texts.append(str(item.get("text") or ""))
            else:
                texts.append(json.dumps(item, ensure_ascii=False))
        if not texts and result.get("structuredContent") is not None:
            texts.append(json.dumps(result.get("structuredContent"), ensure_ascii=False))
    content_text = "\n".join(text for text in texts if text).strip() or "工具调用完成"
    summary = truncate(content_text.replace("\n", " "), 180)
    payload = {
        "ok": not is_error,
        "tool": tool_name,
        "content": content_text,
        "is_error": is_error,
    }
    return {
        "ok": not is_error,
        "display_name": display_name,
        "summary": summary,
        "job_id": None,
        "artifacts": [],
        "model_content": _compact_model_content(payload),
    }
