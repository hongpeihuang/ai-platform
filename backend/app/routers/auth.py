"""认证与个人信息路由。"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import ALLOWED_RETENTION_DAYS
from ..database import get_db
from ..deps import get_current_user
from ..models import User
from ..security import create_access_token, verify_password
from ..serializers import serialize_user

router = APIRouter(prefix="/api/auth", tags=["认证"])


class LoginRequest(BaseModel):
    employee_no: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class MeUpdateRequest(BaseModel):
    retention_days: Optional[int] = None


@router.post("/login", summary="员工编号 + 密码登录")
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    employee_no = payload.employee_no.strip()
    user = db.query(User).filter(func.lower(User.employee_no) == employee_no.lower()).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="员工编号或密码错误")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="账号已停用，请联系平台管理员")
    return {"token": create_access_token(user.id), "user": serialize_user(user)}


@router.get("/me", summary="当前登录用户")
def me(user: User = Depends(get_current_user)):
    return serialize_user(user)


@router.patch("/me", summary="修改个人偏好（默认会话保留天数）")
def update_me(
    payload: MeUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.retention_days is not None:
        if payload.retention_days not in ALLOWED_RETENTION_DAYS:
            raise HTTPException(status_code=400, detail="保留天数只能是 30、90 或 180 天")
        user.retention_days = payload.retention_days
        db.commit()
        db.refresh(user)
    return serialize_user(user)
