"""启动恢复与定期清理：标记中断任务/消息、按保留期限清理到期会话。"""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from sqlalchemy import update
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import Conversation, Job, Message, UsageEvent
from .attachment_store import collect_conversation_attachment_paths, remove_attachment_files
from ..utils import utcnow

logger = logging.getLogger(__name__)


def recover_interrupted_state(db: Session) -> None:
    """服务重启后修复被中断的中间状态。

    - 处于 pending/running 的任务无法自动续跑，统一标记为失败并提示重新提交。
    - 流式生成中的助手消息被中断时标记为 error，并补一条 unknown 用量事件（若此前没有）。
    """
    now = utcnow()

    db.execute(
        update(Job)
        .where(Job.status.in_(("pending", "running")))
        .values(
            status="failed",
            error="服务重启导致任务中断，请重新提交任务。",
            progress=100,
            finished_at=now,
        )
    )

    streaming_messages = (
        db.query(Message)
        .filter(Message.role == "assistant", Message.status == "streaming")
        .all()
    )
    for message in streaming_messages:
        had_usage = (
            db.query(UsageEvent.id).filter(UsageEvent.message_id == message.id).first() is not None
        )
        message.status = "error"
        if not (message.content or "").strip():
            message.content = "生成被服务重启中断，请重新生成或继续提问。"
        message.usage_json = {
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "status": "unknown",
            "source": "unknown",
        }
        owner_id = (
            db.query(Conversation.user_id)
            .filter(Conversation.id == message.conversation_id)
            .scalar()
        )
        # 会话已被并发删除时没有归属用户，跳过用量补记，避免启动过程因外键/非空约束失败
        if not had_usage and owner_id is not None:
            db.add(
                UsageEvent(
                    user_id=owner_id,
                    conversation_id=message.conversation_id,
                    message_id=message.id,
                    model_id=message.model_id,
                    model_name="被中断的生成",
                    provider="",
                    input_tokens=None,
                    output_tokens=None,
                    total_tokens=None,
                    status="unknown",
                    source="unknown",
                    created_at=now,
                )
            )
    db.commit()


def cleanup_expired_conversations(db: Session) -> int:
    """删除超过保留期限的会话与消息；用量记录保留但解除会话关联。

    保留期限以会话最近更新时间（updated_at）为起点，按用户选择的 30/90/180 天计算。
    统计汇总不保留对话正文，满足蓝图“保留必要统计汇总时避免保留对话正文”的要求。
    """
    now = utcnow()
    removed = 0
    attachment_paths = []
    conversations = db.query(Conversation).all()
    for conversation in conversations:
        retention = conversation.retention_days or 180
        expires_at = (conversation.updated_at or conversation.created_at) + timedelta(days=retention)
        if expires_at > now:
            continue
        db.query(UsageEvent).filter(UsageEvent.conversation_id == conversation.id).update(
            {"conversation_id": None, "message_id": None}, synchronize_session=False
        )
        db.query(Message).filter(Message.conversation_id == conversation.id).delete(
            synchronize_session=False
        )
        db.query(Job).filter(Job.conversation_id == conversation.id).update(
            {"conversation_id": None}, synchronize_session=False
        )
        attachment_paths.extend(collect_conversation_attachment_paths(db, conversation.id))
        db.delete(conversation)
        removed += 1
    if removed:
        db.commit()
        remove_attachment_files(attachment_paths)
        logger.info("已清理到期会话 %s 个", removed)
    return removed


async def retention_loop(interval_seconds: int = 6 * 3600) -> None:
    """后台定期清理循环；由 FastAPI 启动时创建，关闭时取消。"""
    while True:
        await asyncio.sleep(interval_seconds)
        db = SessionLocal()
        try:
            cleanup_expired_conversations(db)
        except Exception:  # noqa: BLE001 - 清理失败不应终止服务
            logger.exception("定期清理会话失败")
        finally:
            db.close()
