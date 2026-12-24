"""技能组件管理：草稿、版本、发布、回滚与文件导入预览。

安全边界：通过本路由导入 JSON / Markdown 只生成“文本技能（markdown）”草稿，
不会安装或执行任何外部 Python 代码。可执行技能有两种来源：随包内置的三类，以及
管理员通过 /api/plugins/install 上传 ZIP 安装的“技能插件”（plugin）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user
from ..models import Skill, SkillVersion, User
from ..serializers import serialize_skill, serialize_skill_version
from ..services.markdown_parser import parse_skill_markdown
from ..utils import utcnow

router = APIRouter(prefix="/api/skills", tags=["技能组件"])


class SkillCreateRequest(BaseModel):
    name: str
    description: str = ""
    kind: str = "markdown"
    definition: str = ""
    input_schema: Optional[Dict[str, Any]] = None


class SkillUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    definition: Optional[str] = None
    input_schema: Optional[Dict[str, Any]] = None


class SkillPublishRequest(BaseModel):
    change_note: str = ""


class RollbackRequest(BaseModel):
    version_id: int


# ---------------------------------------------------------------------------
# 权限与工具
# ---------------------------------------------------------------------------
def _get_skill(db: Session, skill_id: int) -> Skill:
    skill = db.get(Skill, skill_id)
    if skill is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    return skill


def _can_view(user: User, skill: Skill) -> bool:
    return (
        skill.is_public
        or skill.owner_id == user.id
        or user.role == "platform_admin"
    )


def _ensure_can_view(user: User, skill: Skill) -> None:
    if not _can_view(user, skill):
        raise HTTPException(status_code=403, detail="无权查看该技能")


def _ensure_can_edit(user: User, skill: Skill) -> None:
    if skill.kind != "markdown":
        if skill.kind == "plugin":
            raise HTTPException(
                status_code=400,
                detail="技能插件由安装包定义，不支持在线修改；请提升版本后重新上传，或卸载后重装",
            )
        raise HTTPException(status_code=400, detail="平台内置技能由代码实现，不支持在线修改定义")
    if not (user.role == "platform_admin" or skill.owner_id == user.id):
        raise HTTPException(status_code=403, detail="无权编辑该技能")


def _clean_text(value: Optional[str], label: str, max_length: int, required: bool = False) -> str:
    if value is None:
        if required:
            raise HTTPException(status_code=400, detail=f"{label}不能为空")
        return ""
    cleaned = str(value).strip()
    if required and not cleaned:
        raise HTTPException(status_code=400, detail=f"{label}不能为空")
    if len(cleaned) > max_length:
        raise HTTPException(status_code=400, detail=f"{label}最多 {max_length} 个字符")
    return cleaned


def _bump_patch(version: str) -> str:
    """把语义化版本最后一位 +1（1.0.0 → 1.0.1）；不规范版本回退为 1.0.1。"""
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)$", (version or "").strip())
    if not match:
        return "1.0.1"
    major, minor, patch = (int(part) for part in match.groups())
    return f"{major}.{minor}.{patch + 1}"


def _latest_version(db: Session, skill: Skill) -> Optional[SkillVersion]:
    return (
        db.query(SkillVersion)
        .filter(SkillVersion.skill_id == skill.id)
        .order_by(SkillVersion.id.desc())
        .first()
    )


def _create_version(
    db: Session,
    skill: Skill,
    version: str,
    description: str,
    definition: str,
    input_schema: Optional[Dict[str, Any]],
    status: str,
    user_id: int,
    change_note: str,
) -> SkillVersion:
    item = SkillVersion(
        skill_id=skill.id,
        version=version,
        description=description,
        definition=definition,
        input_schema=input_schema or {},
        status=status,
        change_note=change_note[:500],
        created_by=user_id,
        created_at=utcnow(),
    )
    db.add(item)
    db.flush()
    return item


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------
@router.get("", summary="技能列表（内置公开技能 + 我的技能；管理员可见全部）")
def list_skills(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Skill)
    if user.role != "platform_admin":
        query = query.filter((Skill.is_public.is_(True)) | (Skill.owner_id == user.id))
    skills = query.order_by(Skill.is_public.desc(), Skill.id.asc()).all()
    return [serialize_skill(db, skill, user) for skill in skills]


@router.post("/import/preview", summary="导入技能定义并预览（不保存、不执行代码）")
async def import_skill_preview(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    filename = file.filename or "skill.md"
    suffix = Path(filename).suffix.lower()
    if suffix not in (".md", ".markdown", ".json"):
        raise HTTPException(status_code=400, detail="仅支持 .md / .markdown / .json 文件")
    content = await file.read(1024 * 1024 + 1)
    if len(content) > 1024 * 1024:
        raise HTTPException(status_code=400, detail="文件不能超过 1MB")
    text = None
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise HTTPException(status_code=400, detail="无法识别文件编码，请使用 UTF-8 编码")
    fallback = Path(filename).stem
    warning = "导入只生成“文本技能”草稿，不会安装或执行其中引用的任何代码；发布后才会进入智能体可绑定列表。"

    if suffix == ".json":
        try:
            manifest = json.loads(text)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail=f"JSON 解析失败：{exc.msg}（第 {exc.lineno} 行）") from exc
        if not isinstance(manifest, dict):
            raise HTTPException(status_code=400, detail="JSON 组件清单必须是对象")
        name = str(manifest.get("name") or fallback).strip()[:80] or fallback
        description = str(manifest.get("description") or "由 JSON 清单导入的文本技能").strip()[:500]
        entry = manifest.get("entry") or manifest.get("handler")
        definition = str(manifest.get("definition") or "").strip()
        if not definition:
            schema_text = json.dumps(
                {
                    "name": manifest.get("name"),
                    "version": manifest.get("version"),
                    "entry": entry,
                    "input_schema": manifest.get("input_schema"),
                },
                ensure_ascii=False,
                indent=2,
            )
            definition = (
                f"# {name}\n\n"
                f"{description}\n\n"
                "## 组件清单（供说明与评审；平台不会执行以下入口代码）\n\n"
                f"```json\n{schema_text}\n```"
            )
        if entry:
            warning = (
                "已读取组件清单，但平台不会自动加载 entry/handler 指向的 Python 代码；"
                "当前仅保存为文本技能草稿。如需可执行组件，请按 docs/07-技能插件开发指南.md "
                "打包为 ZIP 技能插件，由平台管理员在技能组件页“导入插件”。"
            )
        return {
            "name": name,
            "description": description,
            "kind": "markdown",
            "definition": definition,
            "manifest": manifest,
            "warning": warning,
        }

    try:
        parsed = parse_skill_markdown(text, fallback_name=fallback)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "name": parsed["name"],
        "description": parsed["description"],
        "kind": "markdown",
        "definition": parsed["definition"],
        "warning": warning,
    }


@router.post("", summary="新建文本技能草稿")
def create_skill(
    payload: SkillCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.kind and payload.kind != "markdown":
        raise HTTPException(
            status_code=400,
            detail="可执行技能请通过技能插件 ZIP（/api/plugins/install）安装；这里只能创建文本技能草稿",
        )
    name = _clean_text(payload.name, "技能名称", 80, required=True)
    description = _clean_text(payload.description, "用途说明", 500)
    definition = _clean_text(payload.definition, "技能定义", 30000, required=True)
    schema = payload.input_schema if isinstance(payload.input_schema, dict) else {}
    now = utcnow()
    skill = Skill(
        owner_id=user.id,
        name=name,
        description=description,
        kind="markdown",
        is_public=False,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    db.add(skill)
    db.flush()
    _create_version(
        db,
        skill,
        "1.0.0",
        description,
        definition,
        schema,
        "draft",
        user.id,
        "新建技能草稿",
    )
    db.commit()
    db.refresh(skill)
    return serialize_skill(db, skill, user)


@router.get("/{skill_id}", summary="技能详情")
def get_skill(
    skill_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    skill = _get_skill(db, skill_id)
    _ensure_can_view(user, skill)
    return serialize_skill(db, skill, user)


@router.put("/{skill_id}", summary="保存技能草稿（生成新的待发布版本）")
def update_skill(
    skill_id: int,
    payload: SkillUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    skill = _get_skill(db, skill_id)
    _ensure_can_edit(user, skill)
    latest = _latest_version(db, skill)
    if latest is None:
        raise HTTPException(status_code=400, detail="技能没有可用版本，请重新创建")

    # 先计算最终值，不直接修改已发布版本，确保发布前历史版本保持不变
    new_name = _clean_text(payload.name, "技能名称", 80, required=True) if payload.name is not None else skill.name
    new_description = (
        _clean_text(payload.description, "用途说明", 500)
        if payload.description is not None
        else latest.description
    )
    new_definition = (
        _clean_text(payload.definition, "技能定义", 30000, required=True)
        if payload.definition is not None
        else latest.definition
    )
    new_schema = (
        payload.input_schema
        if payload.input_schema is not None
        else (latest.input_schema or {})
    )
    changed = (
        new_name != skill.name
        or new_description != latest.description
        or new_definition != latest.definition
        or new_schema != (latest.input_schema or {})
        or new_description != skill.description
    )
    if not changed:
        return serialize_skill(db, skill, user)

    # 保留已发布版本不变，新建一个草稿版本记录本次修改；发布前智能体仍使用旧版本。
    skill.name = new_name
    skill.description = new_description
    _create_version(
        db,
        skill,
        _bump_patch(latest.version),
        new_description,
        new_definition,
        new_schema,
        "draft",
        user.id,
        "编辑技能草稿",
    )
    skill.updated_at = utcnow()
    db.commit()
    db.refresh(skill)
    return serialize_skill(db, skill, user)


@router.post("/{skill_id}/publish", summary="发布最新版本")
def publish_skill(
    skill_id: int,
    payload: SkillPublishRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    skill = _get_skill(db, skill_id)
    _ensure_can_edit(user, skill)
    latest = _latest_version(db, skill)
    if latest is None:
        raise HTTPException(status_code=400, detail="技能没有可发布的版本")
    if skill.current_version_id == latest.id:
        return serialize_skill(db, skill, user)
    if not latest.definition.strip() and skill.kind == "markdown":
        raise HTTPException(status_code=400, detail="技能定义为空，不能发布")
    latest.status = "published"
    if payload.change_note:
        latest.change_note = payload.change_note[:500]
    skill.current_version_id = latest.id
    skill.updated_at = utcnow()
    db.commit()
    db.refresh(skill)
    return serialize_skill(db, skill, user)


@router.get("/{skill_id}/versions", summary="技能版本历史")
def list_skill_versions(
    skill_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    skill = _get_skill(db, skill_id)
    _ensure_can_view(user, skill)
    versions = (
        db.query(SkillVersion)
        .filter(SkillVersion.skill_id == skill.id)
        .order_by(SkillVersion.id.desc())
        .all()
    )
    return [serialize_skill_version(skill, version) for version in versions]


@router.post("/{skill_id}/rollback", summary="回滚到历史版本（生成新的已发布版本）")
def rollback_skill(
    skill_id: int,
    payload: RollbackRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    skill = _get_skill(db, skill_id)
    _ensure_can_edit(user, skill)
    target = db.get(SkillVersion, payload.version_id)
    if target is None or target.skill_id != skill.id:
        raise HTTPException(status_code=404, detail="该技能版本不存在")
    latest = _latest_version(db, skill)
    version_number = _bump_patch(latest.version if latest else "1.0.0")
    rolled = _create_version(
        db,
        skill,
        version_number,
        target.description,
        target.definition,
        target.input_schema or {},
        "published",
        user.id,
        f"回滚到版本 {target.version}",
    )
    skill.current_version_id = rolled.id
    skill.description = target.description
    skill.updated_at = utcnow()
    db.commit()
    db.refresh(skill)
    return serialize_skill(db, skill, user)
