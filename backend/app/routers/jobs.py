"""任务、上传文件与产物下载路由。"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import update
from sqlalchemy.orm import Session

from ..config import MAX_UPLOAD_MB, UPLOADS_DIR
from ..database import get_db
from ..deps import get_current_user
from ..models import Artifact, Job, Skill, SkillVersion, Upload, User
from ..serializers import serialize_job, serialize_upload
from ..services.job_queue import submit_job
from ..services.skill_runtime import resolve_data_path
from ..services.demo_data import BUSINESS_QUERIES
from ..utils import safe_filename, utcnow

router = APIRouter(prefix="/api", tags=["任务与文件"])


class JobCreateRequest(BaseModel):
    skill_id: int
    input: Dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# 任务
# ---------------------------------------------------------------------------
def _job_access(user: User, job: Job) -> bool:
    return job.owner_id == user.id or user.role == "platform_admin"


def _job_title(db: Session, skill: Skill, input_data: Dict[str, Any]) -> str:
    """根据输入生成易读的任务标题（用于任务列表展示）。"""
    if skill.kind == "builtin_document":
        title = str(input_data.get("title") or "未命名文档").strip()
        return f"文档生成：{title}"[:200]
    if skill.kind == "builtin_analysis":
        goal = str(input_data.get("goal") or "").strip()
        filename = ""
        try:
            upload = db.get(Upload, int(input_data.get("file_id")))
            if upload is not None:
                filename = upload.filename
        except (TypeError, ValueError):
            pass
        title = filename or goal or "CSV 文件"
        return f"数据分析：{title}"[:200]
    if skill.kind == "builtin_query":
        query = str(input_data.get("query") or "").strip()
        label = BUSINESS_QUERIES.get(query, {}).get("label", query or "业务查询")
        return f"业务查询：{label}"[:200]
    if skill.kind == "plugin":
        title = str(input_data.get("title") or input_data.get("name") or "").strip()
        return (f"技能插件：{skill.name}" + (f" · {title}" if title else ""))[:200]
    return skill.name[:200]


@router.post("/jobs", summary="提交技能任务（后台执行）")
def create_job(
    payload: JobCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    skill = db.get(Skill, payload.skill_id)
    if skill is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    if not (skill.is_public or skill.owner_id == user.id or user.role == "platform_admin"):
        raise HTTPException(status_code=403, detail="无权使用该技能")
    if skill.kind == "markdown":
        raise HTTPException(
            status_code=400,
            detail="该技能为文本指导类技能，不能直接运行；请发布后绑定到智能体使用",
        )
    if not skill.is_active:
        raise HTTPException(status_code=400, detail="技能已停用")
    if not skill.current_version_id or db.get(SkillVersion, skill.current_version_id) is None:
        raise HTTPException(status_code=400, detail="技能尚未发布，不能运行")
    if not isinstance(payload.input, dict):
        raise HTTPException(status_code=400, detail="input 必须是 JSON 对象")

    job = Job(
        owner_id=user.id,
        skill_id=skill.id,
        skill_version_id=skill.current_version_id,
        kind=skill.kind,
        title=_job_title(db, skill, payload.input),
        status="pending",
        progress=0,
        input_json=payload.input,
        created_at=utcnow(),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    submit_job(job.id)
    db.refresh(job)
    return serialize_job(db, job)


@router.get("/jobs", summary="任务列表（我的；管理员可 scope=all）")
def list_jobs(
    limit: int = Query(20, ge=1, le=100),
    scope: str = Query("mine", pattern="^(mine|all)$"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Job)
    if scope == "all":
        if user.role != "platform_admin":
            raise HTTPException(status_code=403, detail="只有平台管理员可以查看全部任务")
    else:
        query = query.filter(Job.owner_id == user.id)
    jobs = query.order_by(Job.id.desc()).limit(limit).all()
    return [serialize_job(db, job) for job in jobs]


@router.get("/jobs/{job_id}", summary="任务详情")
def get_job(
    job_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if not _job_access(user, job):
        raise HTTPException(status_code=403, detail="无权查看该任务")
    return serialize_job(db, job)


@router.post("/jobs/{job_id}/cancel", summary="取消任务（已在运行的任务会在完成前被丢弃）")
def cancel_job(
    job_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if not _job_access(user, job):
        raise HTTPException(status_code=403, detail="无权取消该任务")
    now = utcnow()
    db.execute(
        update(Job)
        .where(Job.id == job_id, Job.status.in_(("pending", "running")))
        .values(status="cancelled", finished_at=now, progress=100)
    )
    db.commit()
    db.refresh(job)
    return serialize_job(db, job)


# ---------------------------------------------------------------------------
# 上传文件
# ---------------------------------------------------------------------------
@router.post("/files", summary="上传 CSV 文件（数据分析用）")
async def upload_file(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    filename = file.filename or "upload.csv"
    if Path(filename).suffix.lower() != ".csv":
        raise HTTPException(status_code=400, detail="仅支持上传 .csv 文件")
    max_bytes = MAX_UPLOAD_MB * 1024 * 1024
    content = await file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(status_code=400, detail=f"文件不能超过 {MAX_UPLOAD_MB}MB")
    if not content:
        raise HTTPException(status_code=400, detail="文件为空")
    decoded = False
    for encoding in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            content.decode(encoding)
            decoded = True
            break
        except UnicodeDecodeError:
            continue
    if not decoded:
        raise HTTPException(status_code=400, detail="无法识别文件编码，请使用 UTF-8 或 GBK 编码的 CSV")

    clean_name = safe_filename(filename, "upload.csv")
    disk_name = f"{uuid.uuid4().hex}_{clean_name}"
    target = UPLOADS_DIR / disk_name
    target.write_bytes(content)
    upload = Upload(
        owner_id=user.id,
        filename=clean_name,
        content_type="text/csv",
        path=target.relative_to(UPLOADS_DIR.parent).as_posix(),
        size=len(content),
        created_at=utcnow(),
    )
    db.add(upload)
    db.commit()
    db.refresh(upload)
    return serialize_upload(upload)


@router.get("/files", summary="我最近上传的文件")
def list_uploads(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    uploads = (
        db.query(Upload)
        .filter(Upload.owner_id == user.id)
        .order_by(Upload.id.desc())
        .limit(50)
        .all()
    )
    return [serialize_upload(item) for item in uploads]


# ---------------------------------------------------------------------------
# 产物下载
# ---------------------------------------------------------------------------
@router.get("/artifacts/{artifact_id}/download", summary="下载任务产物（需 Bearer Token）")
def download_artifact(
    artifact_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    artifact = db.get(Artifact, artifact_id)
    if artifact is None:
        raise HTTPException(status_code=404, detail="产物不存在")
    job = db.get(Job, artifact.job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="产物所属任务不存在")
    if not _job_access(user, job):
        raise HTTPException(status_code=403, detail="无权下载该产物")
    try:
        path = resolve_data_path(artifact.path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="产物文件已丢失，请重新生成")
    return FileResponse(path=str(path), filename=artifact.filename, media_type=artifact.content_type)
