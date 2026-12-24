"""对话图片附件路由：上传、鉴权读取。

多模态（图片输入）MVP 仅保存图片本身；发送消息时通过 `/api/chat/stream` 的
`attachment_ids` 绑定到用户消息。文件存放于 `data/attachments/`，随 data 迁移。
"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Dict, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..config import ATTACHMENTS_DIR, MAX_IMAGE_MB
from ..database import get_db
from ..deps import get_current_user
from ..models import ChatAttachment, User
from ..serializers import serialize_attachment
from ..utils import safe_filename, utcnow

router = APIRouter(prefix="/api/attachments", tags=["附件（多模态）"])

# 允许的图片类型：扩展名 -> 标准 MIME
IMAGE_TYPES: Dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
ALLOWED_MIME_LABEL = "PNG / JPEG / WebP / GIF"


def _sniff_image_ext(data: bytes) -> Optional[str]:
    """根据文件头识别图片格式，避免仅相信扩展名/Content-Type。"""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


@router.post("", summary="上传对话图片附件（多模态输入）")
async def upload_attachment(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    filename = safe_filename(file.filename or "image.png", "image.png")
    suffix = Path(filename).suffix.lower()
    if suffix not in IMAGE_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"仅支持上传图片附件（{ALLOWED_MIME_LABEL}）；其它类型请使用 CSV 上传接口",
        )
    max_bytes = MAX_IMAGE_MB * 1024 * 1024
    content = await file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(status_code=400, detail=f"单张图片不能超过 {MAX_IMAGE_MB}MB")
    if not content:
        raise HTTPException(status_code=400, detail="图片文件为空")
    detected = _sniff_image_ext(content)
    if detected is None:
        raise HTTPException(status_code=400, detail=f"文件内容不是有效的图片（{ALLOWED_MIME_LABEL}）")
    if detected != suffix and not (detected == ".jpg" and suffix == ".jpeg"):
        # 扩展名与图片实际格式不一致时以文件头为准，避免错误 MIME 被发给模型
        suffix = detected
    content_type = IMAGE_TYPES[suffix]
    disk_name = f"{uuid.uuid4().hex}{suffix}"
    target = ATTACHMENTS_DIR / disk_name
    target.write_bytes(content)
    attachment = ChatAttachment(
        owner_id=user.id,
        message_id=None,
        filename=filename,
        content_type=content_type,
        path=target.relative_to(ATTACHMENTS_DIR.parent).as_posix(),  # attachments/xxx.png
        size=len(content),
        created_at=utcnow(),
    )
    db.add(attachment)
    db.commit()
    db.refresh(attachment)
    return serialize_attachment(attachment)


@router.get("/{attachment_id}/content", summary="读取图片附件（需登录；仅上传者或管理员）")
def get_attachment_content(
    attachment_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    attachment = db.get(ChatAttachment, attachment_id)
    if attachment is None:
        raise HTTPException(status_code=404, detail="附件不存在")
    if attachment.owner_id != user.id and user.role != "platform_admin":
        raise HTTPException(status_code=404, detail="附件不存在")
    from ..services.skill_runtime import resolve_data_path

    path = resolve_data_path(attachment.path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="附件文件已丢失")
    # 前端用 fetch + Authorization 取 Blob 展示，不依赖浏览器对 img 的认证请求
    return FileResponse(str(path), media_type=attachment.content_type)
