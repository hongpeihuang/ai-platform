"""平台管理员路由：用户列表与 CSV 批量导入（预览、去重、确认导入）。"""
from __future__ import annotations

import csv
import io
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import ROLE_LABELS
from ..database import get_db
from ..deps import require_platform_admin
from ..models import User
from ..security import hash_password
from ..serializers import serialize_user
from ..utils import utcnow

router = APIRouter(prefix="/api/admin", tags=["管理中心"])

# 中英文表头别名（统一转小写、去空格后比较）
HEADER_ALIASES = {
    "员工编号": "employee_no",
    "工号": "employee_no",
    "employee_no": "employee_no",
    "employee no": "employee_no",
    "姓名": "name",
    "name": "name",
    "部门": "department",
    "department": "department",
    "角色": "role",
    "role": "role",
}
ROLE_ALIASES = {
    "user": "user",
    "用户": "user",
    "普通用户": "user",
    "content_admin": "content_admin",
    "内容管理员": "content_admin",
    "platform_admin": "platform_admin",
    "平台管理员": "platform_admin",
    "管理员": "platform_admin",
}
REQUIRED_COLUMNS = ("employee_no", "name", "department", "role")
MAX_IMPORT_ROWS = 5000
MAX_CSV_BYTES = 2 * 1024 * 1024


class UserPatchRequest(BaseModel):
    is_active: Optional[bool] = None
    role: Optional[str] = None


def _decode_csv_bytes(content: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise HTTPException(status_code=400, detail="无法识别 CSV 文件编码，请使用 UTF-8 或 GBK 编码")


def _parse_user_csv(content: bytes, db: Session) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """解析并校验 CSV，不写数据库。返回（带状态的明细行, 汇总）。"""
    if not content:
        raise HTTPException(status_code=400, detail="CSV 文件为空")
    if len(content) > MAX_CSV_BYTES:
        raise HTTPException(status_code=400, detail="CSV 文件不能超过 2MB")
    text = _decode_csv_bytes(content)
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="CSV 缺少表头")
    canonical_by_header: Dict[str, str] = {}
    recognized: Dict[str, str] = {}
    for header in reader.fieldnames:
        normalized = (header or "").strip().replace("_", "_").lower()
        key = HEADER_ALIASES.get(normalized) or HEADER_ALIASES.get(normalized.replace(" ", ""))
        if key is None:
            # 支持中文表头直接匹配（含空格）
            key = HEADER_ALIASES.get((header or "").strip())
        canonical_by_header[header] = key or ""
        if key:
            if key in recognized:
                raise HTTPException(status_code=400, detail=f"CSV 表头重复：{key}")
            recognized[key] = header
    missing = [column for column in REQUIRED_COLUMNS if column not in recognized]
    if missing:
        labels = {"employee_no": "员工编号", "name": "姓名", "department": "部门", "role": "角色"}
        raise HTTPException(
            status_code=400,
            detail="CSV 表头缺少必需列：" + "、".join(f"{labels.get(item, item)}({item})" for item in missing),
        )

    existing = {
        (item or "").strip().lower()
        for (item,) in db.query(User.employee_no).all()
    }
    seen_in_file = set()
    rows: List[Dict[str, Any]] = []
    count = 0

    for index, raw_row in enumerate(reader, start=2):
        if count >= MAX_IMPORT_ROWS:
            raise HTTPException(status_code=400, detail=f"单次最多导入 {MAX_IMPORT_ROWS} 行，请拆分文件")
        # 跳过整行空白
        values = []
        for header in reader.fieldnames:
            value = raw_row.get(header)
            values.append("" if value is None else str(value))
        if not any(value.strip() for value in values):
            continue
        if raw_row.get(None):
            rows.append(
                {
                    "line": index,
                    "employee_no": "",
                    "name": "",
                    "department": "",
                    "role": "",
                    "role_label": "",
                    "status": "error",
                    "message": "该行列数多于表头，请检查逗号或引号",
                }
            )
            count += 1
            continue
        employee_no = str(raw_row.get(recognized["employee_no"]) or "").strip()
        name = str(raw_row.get(recognized["name"]) or "").strip()
        department = str(raw_row.get(recognized["department"]) or "").strip()
        role_text = str(raw_row.get(recognized["role"]) or "").strip()
        role = ROLE_ALIASES.get(role_text.lower()) or ROLE_ALIASES.get(role_text)
        error_message = ""
        if not employee_no:
            error_message = "员工编号不能为空"
        elif len(employee_no) > 64:
            error_message = "员工编号最多 64 个字符"
        elif not name:
            error_message = "姓名不能为空"
        elif len(name) > 100:
            error_message = "姓名最多 100 个字符"
        elif not department:
            error_message = "部门不能为空"
        elif len(department) > 100:
            error_message = "部门最多 100 个字符"
        elif not role_text:
            error_message = "角色不能为空"
        elif role is None:
            error_message = "角色无法识别，可用：用户 / 内容管理员 / 平台管理员"

        status = "ok"
        message = ""
        if error_message:
            status = "error"
            message = error_message
        else:
            key = employee_no.lower()
            if key in existing:
                status = "duplicate"
                message = "系统中已存在该员工编号，将跳过"
            elif key in seen_in_file:
                status = "duplicate"
                message = "文件内员工编号重复，将跳过"
            else:
                seen_in_file.add(key)
                message = "可导入"
        rows.append(
            {
                "line": index,
                "employee_no": employee_no,
                "name": name,
                "department": department,
                "role": role or "",
                "role_label": ROLE_LABELS.get(role, role_text) if role else role_text,
                "status": status,
                "message": message,
            }
        )
        count += 1

    if not rows:
        raise HTTPException(status_code=400, detail="CSV 中没有可处理的数据行")
    summary = {
        "total": len(rows),
        "ok": sum(1 for row in rows if row["status"] == "ok"),
        "duplicate": sum(1 for row in rows if row["status"] == "duplicate"),
        "error": sum(1 for row in rows if row["status"] == "error"),
    }
    return rows, summary


@router.get("/users", summary="用户列表（管理员）")
def list_users(
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    users = db.query(User).order_by(User.id.asc()).all()
    return [serialize_user(item) for item in users]


@router.post("/users/import/preview", summary="CSV 导入预览（不写库）")
async def preview_users_import(
    file: UploadFile = File(...),
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    filename = file.filename or "users.csv"
    if not filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="仅支持 .csv 文件")
    content = await file.read(MAX_CSV_BYTES + 1)
    if len(content) > MAX_CSV_BYTES:
        raise HTTPException(status_code=400, detail="CSV 文件不能超过 2MB")
    rows, summary = _parse_user_csv(content, db)
    return {"rows": rows, "summary": summary}


@router.post("/users/import", summary="CSV 导入用户（确认导入）")
async def import_users(
    file: UploadFile = File(...),
    default_password: str = Form("User@123"),
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    filename = file.filename or "users.csv"
    if not filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="仅支持 .csv 文件")
    default_password = (default_password or "User@123").strip()
    if len(default_password) < 6 or len(default_password) > 128:
        raise HTTPException(status_code=400, detail="默认密码长度必须在 6 到 128 个字符之间")
    content = await file.read(MAX_CSV_BYTES + 1)
    if len(content) > MAX_CSV_BYTES:
        raise HTTPException(status_code=400, detail="CSV 文件不能超过 2MB")
    rows, _summary = _parse_user_csv(content, db)
    password_hash = hash_password(default_password)  # 同批次共用一次哈希计算，提高大文件导入速度
    created = 0
    skipped = 0
    errors: List[str] = []
    for row in rows:
        if row["status"] == "ok":
            db.add(
                User(
                    employee_no=row["employee_no"],
                    name=row["name"],
                    department=row["department"],
                    role=row["role"],
                    password_hash=password_hash,
                    retention_days=180,
                    is_active=True,
                    created_at=utcnow(),
                )
            )
            created += 1
        elif row["status"] == "duplicate":
            skipped += 1
        else:
            errors.append(f"第 {row['line']} 行：{row['message']}")
    try:
        db.commit()
    except Exception as exc:  # noqa: BLE001 - 唯一约束冲突等
        db.rollback()
        raise HTTPException(status_code=409, detail="导入失败：员工编号可能已存在，请重新预览确认") from exc
    return {
        "created": created,
        "skipped": skipped,
        "errors": errors,
        "default_password": default_password,
    }


@router.patch("/users/{user_id}", summary="修改用户角色或启用状态（管理员）")
def patch_user(
    user_id: int,
    payload: UserPatchRequest,
    admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    if target.id == admin.id:
        if payload.is_active is False:
            raise HTTPException(status_code=400, detail="不能停用当前登录的管理员账号")
        if payload.role is not None and payload.role != target.role:
            raise HTTPException(status_code=400, detail="不能修改当前登录管理员自己的角色")
    new_role = target.role
    if payload.role is not None:
        if payload.role not in ROLE_LABELS:
            raise HTTPException(status_code=400, detail="角色必须是 user、content_admin 或 platform_admin")
        new_role = payload.role
    new_active = target.is_active if payload.is_active is None else bool(payload.is_active)

    # 至少保留一名启用状态的平台管理员
    losing_admin = target.role == "platform_admin" and (new_role != "platform_admin" or not new_active)
    if losing_admin:
        remaining = (
            db.query(func.count(User.id))
            .filter(
                User.role == "platform_admin",
                User.is_active.is_(True),
                User.id != target.id,
            )
            .scalar()
            or 0
        )
        if remaining < 1:
            raise HTTPException(status_code=400, detail="至少需要保留一名启用状态的平台管理员")
    target.role = new_role
    target.is_active = new_active
    db.commit()
    db.refresh(target)
    return serialize_user(target)
