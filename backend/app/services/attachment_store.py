"""对话图片附件的清理工具：删除会话/到期清理时同步移除磁盘文件与数据库行。"""
from __future__ import annotations

from pathlib import Path
from typing import List

from sqlalchemy.orm import Session

from ..config import DATA_DIR
from ..models import ChatAttachment, Message


def _resolve_path(relative_path: str) -> Path:
    candidate = (DATA_DIR / relative_path).resolve()
    root = DATA_DIR.resolve()
    if candidate != root and root not in candidate.parents:
        return Path()
    return candidate


def collect_conversation_attachment_paths(db: Session, conversation_id: int) -> List[Path]:
    """收集会话内所有附件的物理路径（在删消息之前调用）。

    数据库行由 `chat_attachments.message_id` 的 `ON DELETE CASCADE` 随消息删除，
    这里只负责收集文件路径，避免与数据库级联重复删除同一行。
    """
    rows = (
        db.query(ChatAttachment)
        .join(Message, ChatAttachment.message_id == Message.id)
        .filter(Message.conversation_id == conversation_id)
        .all()
    )
    paths: List[Path] = []
    for row in rows:
        path = _resolve_path(row.path)
        if path:
            paths.append(path)
    return paths


def remove_attachment_files(paths: List[Path]) -> None:
    """删除物理附件文件；失败只忽略（业务事务已完成）。"""
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
