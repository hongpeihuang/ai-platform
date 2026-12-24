"""数据库对象到前端 JSON 的统一序列化。

把权限相关字段（can_edit / can_run）、派生字段（version、configured、purge_at）集中在这里，
避免各路由重复拼装，保证前后端契约一致。
"""
from __future__ import annotations

import os
from datetime import timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from .config import EXECUTABLE_SKILL_KINDS, ROLE_LABELS, SKILL_KIND_LABELS
from .models import (
    Agent,
    AgentMcpTool,
    AgentSkill,
    AgentVersion,
    Artifact,
    ChatAttachment,
    Conversation,
    Job,
    McpServer,
    Message,
    ModelConfig,
    Plugin,
    PluginVersion,
    Skill,
    SkillVersion,
    Upload,
    User,
)
from .utils import to_iso


# ---------------------------------------------------------------------------
# 用户
# ---------------------------------------------------------------------------
def serialize_user(user: User) -> Dict[str, Any]:
    data = {
        "id": user.id,
        "employee_no": user.employee_no,
        "name": user.name,
        "department": user.department,
        "role": user.role,
        "role_label": ROLE_LABELS.get(user.role, user.role),
        "retention_days": user.retention_days,
        "is_active": user.is_active,
        "created_at": to_iso(user.created_at),
    }
    return data


# ---------------------------------------------------------------------------
# 智能体
# ---------------------------------------------------------------------------
def _agent_current_version(db: Session, agent: Agent) -> Optional[AgentVersion]:
    version = None
    if agent.current_version_id:
        version = db.get(AgentVersion, agent.current_version_id)
    if version is None:
        version = (
            db.query(AgentVersion)
            .filter(AgentVersion.agent_id == agent.id)
            .order_by(AgentVersion.id.desc())
            .first()
        )
    return version


def serialize_agent(db: Session, agent: Agent) -> Dict[str, Any]:
    version = _agent_current_version(db, agent)
    owner = db.get(User, agent.owner_id)
    skills = (
        db.query(Skill)
        .join(AgentSkill, AgentSkill.skill_id == Skill.id)
        .filter(AgentSkill.agent_id == agent.id)
        .order_by(Skill.id.asc())
        .all()
    )
    mcp_rows = (
        db.query(AgentMcpTool, McpServer)
        .join(McpServer, McpServer.id == AgentMcpTool.server_id)
        .filter(AgentMcpTool.agent_id == agent.id)
        .order_by(AgentMcpTool.id.asc())
        .all()
    )
    return {
        "id": agent.id,
        "name": agent.name,
        "description": agent.description,
        "category": agent.category,
        "icon": agent.icon,
        "is_public": agent.is_public,
        "is_active": agent.is_active,
        "owner_id": agent.owner_id,
        "owner_name": owner.name if owner else "未知用户",
        "current_version_id": agent.current_version_id,
        "version": version.version if version else "",
        "prompt": version.prompt if version else "",
        "skills": [
            {"id": skill.id, "name": skill.name, "kind": skill.kind} for skill in skills
        ],
        "mcp_tools": [
            {
                "server_id": server.id,
                "server_name": server.name,
                "tool_name": binding.tool_name,
            }
            for binding, server in mcp_rows
        ],
        "created_at": to_iso(agent.created_at),
        "updated_at": to_iso(agent.updated_at),
    }


def serialize_agent_version(db: Session, version: AgentVersion) -> Dict[str, Any]:
    creator = db.get(User, version.created_by) if version.created_by else None
    return {
        "id": version.id,
        "version": version.version,
        "name": version.name,
        "description": version.description,
        "prompt": version.prompt,
        "created_by_name": creator.name if creator else "系统",
        "created_at": to_iso(version.created_at),
    }


# ---------------------------------------------------------------------------
# 技能与版本
# ---------------------------------------------------------------------------
def serialize_skill(db: Session, skill: Skill, user: Optional[User] = None) -> Dict[str, Any]:
    """序列化技能，并计算当前是草稿还是已发布状态。

    规则：取最新版本作为展示内容；只有最新版本就是 current_version_id 时才视为 published，
    否则表示存在尚未发布的草稿。
    """
    latest = (
        db.query(SkillVersion)
        .filter(SkillVersion.skill_id == skill.id)
        .order_by(SkillVersion.id.desc())
        .first()
    )
    current = db.get(SkillVersion, skill.current_version_id) if skill.current_version_id else None
    published = current is not None and latest is not None and current.id == latest.id
    shown = latest or current
    input_schema = (shown.input_schema if shown and isinstance(shown.input_schema, dict) else {}) or {}
    can_edit = False
    # 平台内置技能由代码实现，界面只读；文本技能仅所有者与平台管理员可编辑。
    if user is not None and skill.kind == "markdown":
        if user.role == "platform_admin" or skill.owner_id == user.id:
            can_edit = True
    can_run = skill.kind in EXECUTABLE_SKILL_KINDS and bool(skill.current_version_id)
    plugin_row = (
        db.query(Plugin).filter(Plugin.skill_id == skill.id).first()
        if skill.kind == "plugin"
        else None
    )
    plugin = (
        {
            "id": plugin_row.id,
            "slug": plugin_row.slug,
            "version": plugin_row.version,
            "author": plugin_row.author,
            "description": plugin_row.description,
            "installed_at": to_iso(plugin_row.installed_at),
            "updated_at": to_iso(plugin_row.updated_at),
        }
        if plugin_row is not None
        else None
    )
    return {
        "id": skill.id,
        "name": skill.name,
        "description": skill.description,
        "kind": skill.kind,
        "kind_label": SKILL_KIND_LABELS.get(skill.kind, skill.kind),
        "status": "published" if published else "draft",
        "version": shown.version if shown else "",
        "current_version_id": skill.current_version_id,
        "input_schema": input_schema,
        "definition": shown.definition if shown else "",
        "example": input_schema.get("x-example"),
        "is_active": skill.is_active,
        "is_public": skill.is_public,
        "owner_id": skill.owner_id,
        "can_edit": can_edit,
        "can_run": can_run,
        "plugin": plugin,
        "created_at": to_iso(skill.created_at),
        "updated_at": to_iso(skill.updated_at),
    }


def serialize_skill_version(skill: Skill, version: SkillVersion) -> Dict[str, Any]:
    return {
        "id": version.id,
        "version": version.version,
        "description": version.description,
        "definition": version.definition,
        "input_schema": version.input_schema or {},
        "change_note": version.change_note,
        "status": version.status,
        "created_at": to_iso(version.created_at),
        "is_current": skill.current_version_id == version.id,
    }


# ---------------------------------------------------------------------------
# 模型
# ---------------------------------------------------------------------------
def model_is_configured(model: ModelConfig) -> bool:
    """判断模型服务端是否具备调用条件；不泄露密钥内容。"""
    if model.provider in ("mock", "ollama"):
        return True
    if model.provider in ("deepseek", "openai_compatible"):
        return bool(model.api_key_env and os.getenv(model.api_key_env))
    return False


def serialize_model(model: ModelConfig) -> Dict[str, Any]:
    return {
        "id": model.id,
        "display_name": model.display_name,
        "provider": model.provider,
        "model_name": model.model_name,
        "base_url": model.base_url,
        "api_key_env": model.api_key_env,
        "supports_tools": model.supports_tools,
        "supports_vision": model.supports_vision,
        "is_default": model.is_default,
        "is_active": model.is_active,
        "configured": model_is_configured(model),
        "scope": model.scope,
        "created_at": to_iso(model.created_at),
    }


# ---------------------------------------------------------------------------
# 会话与消息
# ---------------------------------------------------------------------------
def _conversation_purge_at(conversation: Conversation):
    return conversation.updated_at + timedelta(days=conversation.retention_days or 180)


def serialize_conversation(
    db: Session,
    conversation: Conversation,
    include_stats: bool = True,
    message_count: Optional[int] = None,
    last_message: Optional[Message] = None,
) -> Dict[str, Any]:
    agent = db.get(Agent, conversation.agent_id) if conversation.agent_id else None
    model = db.get(ModelConfig, conversation.model_id) if conversation.model_id else None
    if include_stats:
        if message_count is None:
            message_count = (
                db.query(func.count(Message.id))
                .filter(Message.conversation_id == conversation.id)
                .scalar()
                or 0
            )
        if last_message is None:
            last_message = (
                db.query(Message)
                .filter(Message.conversation_id == conversation.id)
                .order_by(Message.id.desc())
                .first()
            )
    return {
        "id": conversation.id,
        "title": conversation.title,
        "agent_id": conversation.agent_id,
        "agent_name": agent.name if agent else "通用助手",
        "agent_icon": agent.icon if agent else "✦",
        "model_id": conversation.model_id,
        "model_name": model.display_name if model else "未选择模型",
        "retention_days": conversation.retention_days,
        "created_at": to_iso(conversation.created_at),
        "updated_at": to_iso(conversation.updated_at),
        "purge_at": to_iso(_conversation_purge_at(conversation)),
        "message_count": int(message_count or 0),
        "last_message": (last_message.content[:80] if last_message else ""),
    }


def serialize_message(db: Session, message: Message) -> Dict[str, Any]:
    model = db.get(ModelConfig, message.model_id) if message.model_id else None
    attachments = (
        db.query(ChatAttachment)
        .filter(ChatAttachment.message_id == message.id)
        .order_by(ChatAttachment.id.asc())
        .all()
    )
    return {
        "id": message.id,
        "role": message.role,
        "content": message.content,
        "status": message.status,
        "model_id": message.model_id,
        "model_name": model.display_name if model else "",
        "agent_version_id": message.agent_version_id,
        "usage": message.usage_json,
        "attachments": [serialize_attachment(item) for item in attachments],
        "created_at": to_iso(message.created_at),
    }


def serialize_attachment(attachment) -> Dict[str, Any]:
    return {
        "id": attachment.id,
        "filename": attachment.filename,
        "content_type": attachment.content_type,
        "size": attachment.size,
        "url": f"/api/attachments/{attachment.id}/content",
        "created_at": to_iso(attachment.created_at),
    }


# ---------------------------------------------------------------------------
# 任务、产物、上传
# ---------------------------------------------------------------------------
def serialize_artifact(artifact: Artifact) -> Dict[str, Any]:
    return {
        "id": artifact.id,
        "filename": artifact.filename,
        "content_type": artifact.content_type,
        "size": artifact.size,
        "url": f"/api/artifacts/{artifact.id}/download",
    }


def serialize_job(db: Session, job: Job) -> Dict[str, Any]:
    skill = db.get(Skill, job.skill_id) if job.skill_id else None
    artifacts = (
        db.query(Artifact).filter(Artifact.job_id == job.id).order_by(Artifact.id.asc()).all()
    )
    return {
        "id": job.id,
        "title": job.title,
        "skill_id": job.skill_id,
        "skill_name": skill.name if skill else "未知技能",
        "kind": job.kind,
        "status": job.status,
        "progress": job.progress,
        "input": job.input_json,
        "result": job.result_json,
        "error": job.error,
        "artifacts": [serialize_artifact(item) for item in artifacts],
        "created_at": to_iso(job.created_at),
        "started_at": to_iso(job.started_at),
        "finished_at": to_iso(job.finished_at),
    }


def serialize_upload(upload: Upload) -> Dict[str, Any]:
    return {
        "id": upload.id,
        "filename": upload.filename,
        "size": upload.size,
        "content_type": upload.content_type,
        "created_at": to_iso(upload.created_at),
    }


# ---------------------------------------------------------------------------
# 技能插件
# ---------------------------------------------------------------------------
def serialize_plugin(db: Session, plugin: Plugin) -> Dict[str, Any]:
    skill = db.get(Skill, plugin.skill_id) if plugin.skill_id else None
    version_row = (
        db.query(PluginVersion)
        .filter(PluginVersion.plugin_id == plugin.id, PluginVersion.version == plugin.version)
        .first()
    )
    manifest = (version_row.manifest_json if version_row else None) or {}
    current_manifest = manifest
    return {
        "id": plugin.id,
        "slug": plugin.slug,
        "name": plugin.name,
        "version": plugin.version,
        "description": plugin.description,
        "author": plugin.author,
        "homepage": plugin.homepage,
        "skill_id": plugin.skill_id,
        "skill_name": skill.name if skill else "",
        "entry": version_row.entry if version_row else "",
        "input_schema": current_manifest.get("input_schema") or {},
        "manifest": current_manifest,
        "installed_at": to_iso(plugin.installed_at),
        "updated_at": to_iso(plugin.updated_at),
        "is_active": bool(skill.is_active) if skill else False,
        "is_public": bool(skill.is_public) if skill else False,
    }


# ---------------------------------------------------------------------------
# MCP 服务（永不返回 headers_json）
# ---------------------------------------------------------------------------
def serialize_mcp_server(server: McpServer) -> Dict[str, Any]:
    tools: List[Dict[str, Any]] = []
    for item in server.tools_json or []:
        if not isinstance(item, dict):
            continue
        tools.append(
            {
                "name": item.get("name", ""),
                "description": item.get("description", ""),
                "input_schema": item.get("input_schema") or item.get("inputSchema") or {},
            }
        )
    return {
        "id": server.id,
        "name": server.name,
        "description": server.description,
        "transport": server.transport,
        "url": server.url,
        "version": server.version,
        "status": server.status,
        "last_error": server.last_error,
        "tools": tools,
        "enabled": server.enabled,
        "is_builtin": server.is_builtin,
        "last_checked_at": to_iso(server.last_checked_at),
        "created_at": to_iso(server.created_at),
    }
