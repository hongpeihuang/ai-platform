"""用量统计路由（按账号、模型、日期汇总；缺失用量标记为 unknown）。"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, time, timedelta
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user
from ..models import UsageEvent, User
from ..utils import to_iso, utcnow

router = APIRouter(prefix="/api/usage", tags=["用量"])


def _token_value(value) -> int:
    """未知用量存为 NULL，汇总时按 0 参与计算并由 unknown_requests 单独提示。"""
    return int(value or 0)


@router.get("/summary", summary="用量汇总（我的；平台管理员可查看全员）")
def usage_summary(
    days: int = Query(30, ge=1, le=365),
    scope: str = Query("mine", pattern="^(mine|all)$"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if scope == "all" and user.role != "platform_admin":
        raise HTTPException(status_code=403, detail="只有平台管理员可以查看全员用量")

    now = utcnow()
    start_date = (now - timedelta(days=days - 1)).date()
    start_dt = datetime.combine(start_date, time.min)
    query = db.query(UsageEvent).filter(UsageEvent.created_at >= start_dt)
    if scope == "mine":
        query = query.filter(UsageEvent.user_id == user.id)
    events = query.order_by(UsageEvent.created_at.desc(), UsageEvent.id.desc()).all()

    # 收集相关用户信息（管理员全员视图与最近请求展示需要）
    user_ids = {event.user_id for event in events}
    users = {}
    if user_ids:
        users = {item.id: item for item in db.query(User).filter(User.id.in_(user_ids)).all()}

    totals = {
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "requests": 0,
        "success_requests": 0,
        "unknown_requests": 0,
    }
    by_day: Dict[str, Dict[str, Any]] = {}
    date_cursor = start_date
    while date_cursor <= now.date():
        by_day[date_cursor.isoformat()] = {
            "date": date_cursor.isoformat(),
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "requests": 0,
        }
        date_cursor += timedelta(days=1)

    model_buckets: Dict[str, Dict[str, Any]] = {}
    user_buckets: Dict[int, Dict[str, Any]] = {}

    for event in events:
        input_tokens = _token_value(event.input_tokens)
        output_tokens = _token_value(event.output_tokens)
        total_tokens = _token_value(event.total_tokens) or (input_tokens + output_tokens)
        totals["input_tokens"] += input_tokens
        totals["output_tokens"] += output_tokens
        totals["total_tokens"] += total_tokens
        totals["requests"] += 1
        if event.status == "ok":
            totals["success_requests"] += 1
        elif event.status == "unknown":
            totals["unknown_requests"] += 1

        day_key = event.created_at.date().isoformat() if event.created_at else now.date().isoformat()
        if day_key in by_day:
            bucket = by_day[day_key]
            bucket["input_tokens"] += input_tokens
            bucket["output_tokens"] += output_tokens
            bucket["total_tokens"] += total_tokens
            bucket["requests"] += 1

        model_key = event.model_name or "未知模型"
        model_bucket = model_buckets.setdefault(
            model_key,
            {
                "model_name": model_key,
                "provider": event.provider or "",
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "requests": 0,
            },
        )
        model_bucket["input_tokens"] += input_tokens
        model_bucket["output_tokens"] += output_tokens
        model_bucket["total_tokens"] += total_tokens
        model_bucket["requests"] += 1

        user_bucket = user_buckets.setdefault(
            event.user_id,
            {
                "user_id": event.user_id,
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "requests": 0,
            },
        )
        user_bucket["input_tokens"] += input_tokens
        user_bucket["output_tokens"] += output_tokens
        user_bucket["total_tokens"] += total_tokens
        user_bucket["requests"] += 1

    by_model = sorted(model_buckets.values(), key=lambda item: item["total_tokens"], reverse=True)
    by_user = []
    if scope == "all":
        for user_id, bucket in user_buckets.items():
            owner = users.get(user_id)
            by_user.append(
                {
                    "user_id": user_id,
                    "name": owner.name if owner else "未知用户",
                    "employee_no": owner.employee_no if owner else "",
                    "department": owner.department if owner else "",
                    **bucket,
                }
            )
        by_user.sort(key=lambda item: item["total_tokens"], reverse=True)

    recent = []
    for event in events[:20]:
        owner = users.get(event.user_id)
        recent.append(
            {
                "id": event.id,
                "created_at": to_iso(event.created_at),
                "model_name": event.model_name,
                "provider": event.provider,
                "user_name": owner.name if owner else "未知用户",
                "employee_no": owner.employee_no if owner else "",
                "input_tokens": _token_value(event.input_tokens),
                "output_tokens": _token_value(event.output_tokens),
                "total_tokens": _token_value(event.total_tokens),
                "status": event.status,
                "source": event.source,
                "conversation_id": event.conversation_id,
            }
        )

    return {
        "scope": scope,
        "days": days,
        "totals": totals,
        "by_day": list(by_day.values()),
        "by_model": by_model,
        "by_user": by_user,
        "recent": recent,
    }
