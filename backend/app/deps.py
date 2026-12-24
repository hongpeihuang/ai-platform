"""FastAPI 依赖注入：当前用户、角色校验。"""
from __future__ import annotations

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .database import get_db
from .models import User
from .security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False, description="登录后获取的 Bearer Token")


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """从 Authorization: Bearer <token> 解析当前用户。"""
    if credentials is None or not credentials.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录")
    user_id = decode_access_token(credentials.credentials)
    if user_id is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录已过期或凭证无效，请重新登录")
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号不存在或已停用")
    return user


def require_platform_admin(user: User = Depends(get_current_user)) -> User:
    """仅平台管理员可访问。"""
    if user.role != "platform_admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要平台管理员权限")
    return user


def require_content_manager(user: User = Depends(get_current_user)) -> User:
    """内容管理员或平台管理员可访问。"""
    if user.role not in ("platform_admin", "content_admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要内容管理员或平台管理员权限")
    return user


def ensure_owner_or_admin(user: User, owner_id: int | None, message: str = "无权操作该资源") -> None:
    """所有者或平台管理员校验；若不满足抛出 403。"""
    if user.role == "platform_admin" or owner_id == user.id:
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=message)
