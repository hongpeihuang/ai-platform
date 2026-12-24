"""会话管理路由：新建、搜索、详情、修改保留期限、删除与导出。"""
from __future__ import annotations

from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..config import ALLOWED_RETENTION_DAYS
from ..database import get_db
from ..deps import get_current_user
from ..models import Agent, Conversation, Job, Message, ModelConfig, UsageEvent, User
from ..serializers import serialize_conversation, serialize_message
from ..services.attachment_store import collect_conversation_attachment_paths, remove_attachment_files
from ..utils import safe_filename, utcnow

router = APIRouter(prefix="/api/conversations", tags=["会话"])


class ConversationCreateRequest(BaseModel):
    agent_id: Optional[int] = None
    model_id: Optional[int] = None
    title: Optional[str] = None


class ConversationUpdateRequest(BaseModel):
    title: Optional[str] = None
    retention_days: Optional[int] = None
    model_id: Optional[int] = None


def get_owned_conversation(db: Session, user: User, conversation_id: int) -> Conversation:
    """会话属于个人隐私数据，仅会话所有者可访问（平台管理员也不例外）。"""
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    if conversation.user_id != user.id:
        raise HTTPException(status_code=403, detail="无权访问该会话")
    return conversation


def default_active_model(db: Session) -> Optional[ModelConfig]:
    """取默认启用模型；若没有默认标记，则取第一个启用模型。"""
    model = (
        db.query(ModelConfig)
        .filter(ModelConfig.is_active.is_(True), ModelConfig.is_default.is_(True))
        .order_by(ModelConfig.id.asc())
        .first()
    )
    if model is None:
        model = (
            db.query(ModelConfig)
            .filter(ModelConfig.is_active.is_(True))
            .order_by(ModelConfig.id.asc())
            .first()
        )
    return model


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.post("", summary="新建会话")
def create_conversation(
    payload: ConversationCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    agent: Optional[Agent] = None
    if payload.agent_id is not None:
        agent = db.get(Agent, payload.agent_id)
        if agent is None:
            raise HTTPException(status_code=404, detail="智能体不存在")
        if not (agent.owner_id == user.id or user.role == "platform_admin" or agent.is_public):
            raise HTTPException(status_code=403, detail="无权使用该智能体")
        if not agent.is_active:
            raise HTTPException(status_code=400, detail="该智能体已停用，无法发起新会话")

    model: Optional[ModelConfig] = None
    if payload.model_id is not None:
        model = db.get(ModelConfig, payload.model_id)
        if model is None:
            raise HTTPException(status_code=404, detail="模型配置不存在")
        if not model.is_active:
            raise HTTPException(status_code=400, detail="该模型已停用")
    else:
        model = default_active_model(db)
        if model is None:
            raise HTTPException(status_code=400, detail="暂无可用模型，请先在模型管理中启用模型")

    title = (payload.title or "新对话").strip()[:120] or "新对话"
    retention = user.retention_days if user.retention_days in ALLOWED_RETENTION_DAYS else 180
    now = utcnow()
    conversation = Conversation(
        user_id=user.id,
        agent_id=agent.id if agent else None,
        model_id=model.id if model else None,
        title=title,
        retention_days=retention,
        created_at=now,
        updated_at=now,
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return serialize_conversation(db, conversation)


@router.get("", summary="会话列表（按最近更新排序，支持全文搜索标题与消息）")
def list_conversations(
    q: str = Query("", max_length=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Conversation).filter(Conversation.user_id == user.id)
    keyword = q.strip()
    if keyword:
        pattern = f"%{_escape_like(keyword)}%"
        matching_ids = select(Message.conversation_id).where(
            Message.content.ilike(pattern, escape="\\")
        )
        query = query.filter(
            or_(
                Conversation.title.ilike(pattern, escape="\\"),
                Conversation.id.in_(matching_ids),
            )
        )
    conversations = (
        query.order_by(Conversation.updated_at.desc(), Conversation.id.desc()).limit(100).all()
    )
    result = []
    for conversation in conversations:
        count = (
            db.query(Message.id).filter(Message.conversation_id == conversation.id).count()
        )
        last = (
            db.query(Message)
            .filter(Message.conversation_id == conversation.id)
            .order_by(Message.id.desc())
            .first()
        )
        result.append(serialize_conversation(db, conversation, message_count=count, last_message=last))
    return result


@router.get("/{conversation_id}", summary="会话详情（含全部消息）")
def get_conversation(
    conversation_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = get_owned_conversation(db, user, conversation_id)
    messages = (
        db.query(Message)
        .filter(Message.conversation_id == conversation.id)
        .order_by(Message.id.asc())
        .all()
    )
    data = serialize_conversation(db, conversation)
    data["messages"] = [serialize_message(db, message) for message in messages]
    return {"conversation": data, "messages": data["messages"]}


@router.patch("/{conversation_id}", summary="修改会话标题、模型或保留期限")
def update_conversation(
    conversation_id: int,
    payload: ConversationUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = get_owned_conversation(db, user, conversation_id)
    if payload.title is not None:
        title = payload.title.strip()
        if not title:
            raise HTTPException(status_code=400, detail="会话标题不能为空")
        if len(title) > 120:
            raise HTTPException(status_code=400, detail="会话标题最多 120 个字符")
        conversation.title = title
    if payload.retention_days is not None:
        if payload.retention_days not in ALLOWED_RETENTION_DAYS:
            raise HTTPException(status_code=400, detail="保留天数只能是 30、90 或 180 天")
        conversation.retention_days = payload.retention_days
    if payload.model_id is not None:
        model = db.get(ModelConfig, payload.model_id)
        if model is None:
            raise HTTPException(status_code=404, detail="模型配置不存在")
        if not model.is_active:
            raise HTTPException(status_code=400, detail="该模型已停用")
        conversation.model_id = model.id
    db.commit()
    db.refresh(conversation)
    return serialize_conversation(db, conversation)


@router.delete("/{conversation_id}", summary="删除会话（用量统计保留，会话关联置空）")
def delete_conversation(
    conversation_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = get_owned_conversation(db, user, conversation_id)
    # 保留用量统计事件，仅解除与会话/消息的关联，满足“统计汇总不保留正文”的要求
    db.query(UsageEvent).filter(UsageEvent.conversation_id == conversation.id).update(
        {"conversation_id": None, "message_id": None}, synchronize_session=False
    )
    db.query(Job).filter(Job.conversation_id == conversation.id).update(
        {"conversation_id": None}, synchronize_session=False
    )
    attachment_paths = collect_conversation_attachment_paths(db, conversation.id)
    db.query(Message).filter(Message.conversation_id == conversation.id).delete(
        synchronize_session=False
    )
    db.delete(conversation)
    db.commit()
    remove_attachment_files(attachment_paths)
    return {"ok": True}


@router.get("/{conversation_id}/export", summary="导出会话为 Markdown")
def export_conversation(
    conversation_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = get_owned_conversation(db, user, conversation_id)
    agent = db.get(Agent, conversation.agent_id) if conversation.agent_id else None
    model = db.get(ModelConfig, conversation.model_id) if conversation.model_id else None
    messages = (
        db.query(Message)
        .filter(Message.conversation_id == conversation.id)
        .order_by(Message.id.asc())
        .all()
    )
    lines = [
        f"# {conversation.title}",
        "",
        f"- 智能体：{agent.name if agent else '通用助手'}",
        f"- 模型：{model.display_name if model else '未选择'}",
        f"- 导出时间：{utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC",
        f"- 保留期限：{conversation.retention_days} 天",
        "",
        "---",
        "",
    ]
    for message in messages:
        role_label = "用户" if message.role == "user" else "助手"
        status_note = "" if message.status == "done" else f"（状态：{message.status}）"
        lines.append(f"## {role_label}{status_note}")
        lines.append("")
        lines.append(message.content or "（空）")
        lines.append("")
    content = "\n".join(lines)
    filename = safe_filename(f"{conversation.title}.md", "conversation.md")
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
    }
    return Response(content=content.encode("utf-8"), media_type="text/markdown; charset=utf-8", headers=headers)
