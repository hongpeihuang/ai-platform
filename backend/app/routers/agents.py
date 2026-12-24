"""智能体管理与 Markdown 导入路由。"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user
from ..models import (
    Agent,
    AgentMcpTool,
    AgentSkill,
    AgentVersion,
    McpServer,
    Skill,
    User,
)
from ..serializers import serialize_agent, serialize_agent_version
from ..services.markdown_parser import parse_agent_markdown
from ..utils import utcnow

router = APIRouter(prefix="/api/agents", tags=["智能体"])


# ---------------------------------------------------------------------------
# 请求模型
# ---------------------------------------------------------------------------
class McpToolRef(BaseModel):
    server_id: int
    tool_name: str


class AgentCreateRequest(BaseModel):
    name: str
    description: str = ""
    prompt: str
    category: str = "我的智能体"
    icon: str = "✦"
    is_public: bool = False
    skill_ids: List[int] = Field(default_factory=list)
    mcp_tools: List[McpToolRef] = Field(default_factory=list)


class AgentUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    prompt: Optional[str] = None
    category: Optional[str] = None
    icon: Optional[str] = None
    is_public: Optional[bool] = None
    skill_ids: Optional[List[int]] = None
    mcp_tools: Optional[List[McpToolRef]] = None


class AgentPatchRequest(BaseModel):
    is_active: Optional[bool] = None
    is_public: Optional[bool] = None


# ---------------------------------------------------------------------------
# 权限与校验工具
# ---------------------------------------------------------------------------
def _get_agent(db: Session, agent_id: int) -> Agent:
    agent = db.get(Agent, agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="智能体不存在")
    return agent


def _can_view_agent(user: User, agent: Agent) -> bool:
    return (
        agent.owner_id == user.id
        or user.role == "platform_admin"
        or (agent.is_public and agent.is_active)
        or (user.role == "content_admin" and agent.is_public)
    )


def _can_edit_agent(user: User, agent: Agent) -> bool:
    """所有者、平台管理员，或内容管理员（仅公开智能体）可编辑。"""
    return (
        agent.owner_id == user.id
        or user.role == "platform_admin"
        or (user.role == "content_admin" and agent.is_public)
    )


def _ensure_can_edit(user: User, agent: Agent) -> None:
    if not _can_edit_agent(user, agent):
        raise HTTPException(status_code=403, detail="无权编辑该智能体")


def _clean_text(value: Optional[str], field_label: str, max_length: int, required: bool = False) -> str:
    if value is None:
        if required:
            raise HTTPException(status_code=400, detail=f"{field_label}不能为空")
        return ""
    cleaned = str(value).strip()
    if required and not cleaned:
        raise HTTPException(status_code=400, detail=f"{field_label}不能为空")
    if len(cleaned) > max_length:
        raise HTTPException(status_code=400, detail=f"{field_label}最多 {max_length} 个字符")
    return cleaned


def _validate_bindings(db: Session, user: User, skill_ids: List[int], mcp_tools: List[McpToolRef]):
    """校验技能与 MCP 工具绑定：必须存在、启用且已发布（MCP 必须已连接且工具存在）。"""
    unique_skill_ids = []
    for skill_id in skill_ids or []:
        if skill_id not in unique_skill_ids:
            unique_skill_ids.append(skill_id)
    skills = []
    for skill_id in unique_skill_ids:
        skill = db.get(Skill, skill_id)
        if skill is None or not skill.is_active:
            raise HTTPException(status_code=400, detail=f"技能 #{skill_id} 不存在或已停用")
        if not skill.current_version_id:
            raise HTTPException(status_code=400, detail=f"技能「{skill.name}」尚未发布，不能绑定")
        if not (skill.is_public or skill.owner_id == user.id or user.role == "platform_admin"):
            raise HTTPException(status_code=403, detail=f"无权绑定技能「{skill.name}」")
        skills.append(skill)

    unique_tool_keys = set()
    tools = []
    for ref in mcp_tools or []:
        key = (ref.server_id, ref.tool_name)
        if key in unique_tool_keys:
            continue
        unique_tool_keys.add(key)
        server = db.get(McpServer, ref.server_id)
        if server is None or not server.enabled:
            raise HTTPException(status_code=400, detail="绑定的 MCP 服务不存在或已停用")
        if server.status != "connected":
            raise HTTPException(status_code=400, detail=f"MCP 服务「{server.name}」当前未连接，不能绑定工具")
        available = {str(item.get("name")) for item in (server.tools_json or []) if isinstance(item, dict)}
        if ref.tool_name not in available:
            raise HTTPException(status_code=400, detail=f"MCP 服务「{server.name}」中不存在工具 {ref.tool_name}")
        tools.append(ref)
    return skills, tools


def _replace_bindings(db: Session, agent: Agent, skills, tools) -> None:
    """全量替换绑定关系（先删后插）。"""
    db.query(AgentSkill).filter(AgentSkill.agent_id == agent.id).delete(synchronize_session=False)
    db.query(AgentMcpTool).filter(AgentMcpTool.agent_id == agent.id).delete(synchronize_session=False)
    for skill in skills:
        db.add(AgentSkill(agent_id=agent.id, skill_id=skill.id))
    for ref in tools:
        db.add(AgentMcpTool(agent_id=agent.id, server_id=ref.server_id, tool_name=ref.tool_name))


def _next_version(db: Session, agent_id: int) -> str:
    count = db.query(func.count(AgentVersion.id)).filter(AgentVersion.agent_id == agent_id).scalar() or 0
    return f"v{int(count) + 1}"


def _current_version(db: Session, agent: Agent) -> Optional[AgentVersion]:
    if agent.current_version_id:
        return db.get(AgentVersion, agent.current_version_id)
    return (
        db.query(AgentVersion)
        .filter(AgentVersion.agent_id == agent.id)
        .order_by(AgentVersion.id.desc())
        .first()
    )


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------
@router.post("/import/preview", summary="上传 Markdown 并预览解析结果（不保存）")
async def import_agent_preview(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    filename = file.filename or "agent.md"
    suffix = Path(filename).suffix.lower()
    if suffix not in (".md", ".markdown"):
        raise HTTPException(status_code=400, detail="仅支持 .md / .markdown 文件")
    content = await file.read(1024 * 1024 + 1)
    if len(content) > 1024 * 1024:
        raise HTTPException(status_code=400, detail="Markdown 文件不能超过 1MB")
    text = None
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise HTTPException(status_code=400, detail="无法识别文件编码，请使用 UTF-8 编码")
    try:
        parsed = parse_agent_markdown(text, fallback_name=Path(filename).stem)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return parsed


@router.post("", summary="创建智能体（初始版本 v1）")
def create_agent(
    payload: AgentCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    name = _clean_text(payload.name, "智能体名称", 80, required=True)
    description = _clean_text(payload.description, "说明", 500)
    prompt = _clean_text(payload.prompt, "提示词", 20000, required=True)
    category = _clean_text(payload.category or "我的智能体", "分类", 30) or "我的智能体"
    icon = (_clean_text(payload.icon or "✦", "图标", 8) or "✦")
    skills, tools = _validate_bindings(db, user, payload.skill_ids, payload.mcp_tools)

    now = utcnow()
    agent = Agent(
        owner_id=user.id,
        name=name,
        description=description,
        category=category,
        icon=icon,
        is_public=bool(payload.is_public),
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    db.add(agent)
    db.flush()
    version = AgentVersion(
        agent_id=agent.id,
        version="v1",
        name=name,
        description=description,
        prompt=prompt,
        created_by=user.id,
        created_at=now,
    )
    db.add(version)
    db.flush()
    agent.current_version_id = version.id
    _replace_bindings(db, agent, skills, tools)
    db.commit()
    db.refresh(agent)
    return serialize_agent(db, agent)


@router.get("", summary="智能体列表（scope=mine 我的 / scope=store 智能体广场）")
def list_agents(
    scope: str = Query("mine", pattern="^(mine|store)$"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Agent)
    if scope == "store":
        query = query.filter(Agent.is_public.is_(True), Agent.is_active.is_(True))
    else:
        query = query.filter(Agent.owner_id == user.id)
    agents = query.order_by(Agent.updated_at.desc(), Agent.id.desc()).all()
    return [serialize_agent(db, agent) for agent in agents]


@router.get("/{agent_id}", summary="智能体详情")
def get_agent(
    agent_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    agent = _get_agent(db, agent_id)
    if not _can_view_agent(user, agent):
        raise HTTPException(status_code=403, detail="无权查看该智能体")
    return serialize_agent(db, agent)


@router.put("/{agent_id}", summary="更新智能体（内容变化时生成新版本）")
def update_agent(
    agent_id: int,
    payload: AgentUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    agent = _get_agent(db, agent_id)
    _ensure_can_edit(user, agent)
    current = _current_version(db, agent)

    new_name = _clean_text(payload.name, "智能体名称", 80, required=True) if payload.name is not None else agent.name
    new_description = (
        _clean_text(payload.description, "说明", 500) if payload.description is not None else agent.description
    )
    new_prompt = (
        _clean_text(payload.prompt, "提示词", 20000, required=True) if payload.prompt is not None else None
    )
    if payload.category is not None:
        new_category = _clean_text(payload.category, "分类", 30)
        if new_category:
            agent.category = new_category
    if payload.icon is not None:
        new_icon = _clean_text(payload.icon, "图标", 8)
        if new_icon:
            agent.icon = new_icon
    if payload.is_public is not None:
        agent.is_public = bool(payload.is_public)

    if payload.skill_ids is not None or payload.mcp_tools is not None:
        # 只更新请求中明确提供的绑定；未提供的一侧保持原样
        existing_skill_ids = (
            [row.skill_id for row in db.query(AgentSkill).filter(AgentSkill.agent_id == agent.id).all()]
            if payload.skill_ids is None
            else []
        )
        existing_tools = (
            [
                McpToolRef(server_id=row.server_id, tool_name=row.tool_name)
                for row in db.query(AgentMcpTool).filter(AgentMcpTool.agent_id == agent.id).all()
            ]
            if payload.mcp_tools is None
            else []
        )
        requested_skill_ids = payload.skill_ids if payload.skill_ids is not None else existing_skill_ids
        requested_tools = payload.mcp_tools if payload.mcp_tools is not None else existing_tools
        if payload.mcp_tools is None and payload.skill_ids is not None:
            # 仅更新技能时，保留既有 MCP 绑定，不做额外校验失败干扰
            tools = existing_tools
            skills, _ = _validate_bindings(db, user, requested_skill_ids, [])
        elif payload.skill_ids is None and payload.mcp_tools is not None:
            skills = [
                skill
                for skill in (
                    db.get(Skill, skill_id)
                    for skill_id in existing_skill_ids
                )
                if skill is not None
            ]
            _, tools = _validate_bindings(db, user, [], requested_tools)
        else:
            skills, tools = _validate_bindings(db, user, requested_skill_ids, requested_tools)
        _replace_bindings(db, agent, skills, tools)

    content_changed = (
        new_name != agent.name
        or new_description != agent.description
        or (new_prompt is not None and (current is None or new_prompt != current.prompt))
    )
    agent.name = new_name
    agent.description = new_description
    if content_changed:
        version = AgentVersion(
            agent_id=agent.id,
            version=_next_version(db, agent.id),
            name=new_name,
            description=new_description,
            prompt=new_prompt if new_prompt is not None else (current.prompt if current else ""),
            created_by=user.id,
            created_at=utcnow(),
        )
        db.add(version)
        db.flush()
        agent.current_version_id = version.id
    agent.updated_at = utcnow()
    db.commit()
    db.refresh(agent)
    return serialize_agent(db, agent)


@router.patch("/{agent_id}", summary="启用/停用、公开/私有切换")
def patch_agent(
    agent_id: int,
    payload: AgentPatchRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    agent = _get_agent(db, agent_id)
    _ensure_can_edit(user, agent)
    if payload.is_active is None and payload.is_public is None:
        raise HTTPException(status_code=400, detail="请提供 is_active 或 is_public")
    if payload.is_active is not None:
        agent.is_active = bool(payload.is_active)
    if payload.is_public is not None:
        agent.is_public = bool(payload.is_public)
    agent.updated_at = utcnow()
    db.commit()
    db.refresh(agent)
    return serialize_agent(db, agent)


@router.post("/{agent_id}/duplicate", summary="复制为我的私有智能体")
def duplicate_agent(
    agent_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    source = _get_agent(db, agent_id)
    if not _can_view_agent(user, source):
        raise HTTPException(status_code=403, detail="无权复制该智能体")
    version = _current_version(db, source)
    now = utcnow()
    agent = Agent(
        owner_id=user.id,
        name=f"{source.name}（副本）"[:80],
        description=source.description,
        category=source.category,
        icon=source.icon,
        is_public=False,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    db.add(agent)
    db.flush()
    new_version = AgentVersion(
        agent_id=agent.id,
        version="v1",
        name=agent.name,
        description=agent.description,
        prompt=version.prompt if version else "",
        created_by=user.id,
        created_at=now,
    )
    db.add(new_version)
    db.flush()
    agent.current_version_id = new_version.id

    # 复制仍然可用的绑定；已停用的技能 / 未连接的 MCP 工具不再复制
    for binding in db.query(AgentSkill).filter(AgentSkill.agent_id == source.id).all():
        skill = db.get(Skill, binding.skill_id)
        if skill is not None and skill.is_active and skill.current_version_id:
            db.add(AgentSkill(agent_id=agent.id, skill_id=skill.id))
    for binding in db.query(AgentMcpTool).filter(AgentMcpTool.agent_id == source.id).all():
        server = db.get(McpServer, binding.server_id)
        if server is None or not server.enabled or server.status != "connected":
            continue
        tools = {str(item.get("name")) for item in (server.tools_json or []) if isinstance(item, dict)}
        if binding.tool_name in tools:
            db.add(
                AgentMcpTool(agent_id=agent.id, server_id=server.id, tool_name=binding.tool_name)
            )
    db.commit()
    db.refresh(agent)
    return serialize_agent(db, agent)


@router.get("/{agent_id}/versions", summary="智能体版本历史")
def list_agent_versions(
    agent_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    agent = _get_agent(db, agent_id)
    if not _can_view_agent(user, agent):
        raise HTTPException(status_code=403, detail="无权查看该智能体")
    versions = (
        db.query(AgentVersion)
        .filter(AgentVersion.agent_id == agent.id)
        .order_by(AgentVersion.id.desc())
        .all()
    )
    return [serialize_agent_version(db, item) for item in versions]


@router.post("/{agent_id}/rollback", summary="回滚到历史版本")
def rollback_agent(
    agent_id: int,
    payload: dict,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    agent = _get_agent(db, agent_id)
    _ensure_can_edit(user, agent)
    try:
        version_id = int(payload.get("version_id"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="version_id 必须是整数")
    version = db.get(AgentVersion, version_id)
    if version is None or version.agent_id != agent.id:
        raise HTTPException(status_code=404, detail="该版本不存在")
    agent.current_version_id = version.id
    agent.name = version.name
    agent.description = version.description
    agent.updated_at = utcnow()
    db.commit()
    db.refresh(agent)
    return serialize_agent(db, agent)
