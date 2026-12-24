"""模型配置管理路由。密钥只通过环境变量提供，接口从不接收或返回明文密钥。"""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user, require_platform_admin
from ..models import Conversation, ModelConfig, User
from ..serializers import serialize_model
from ..services.llm import check_model
from ..utils import utcnow

router = APIRouter(prefix="/api/models", tags=["模型"])

ALLOWED_PROVIDERS = {"deepseek", "ollama", "mock", "openai_compatible"}
ENV_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ModelCreateRequest(BaseModel):
    display_name: str
    provider: str
    model_name: str
    base_url: str = ""
    api_key_env: str = ""
    supports_tools: bool = False
    supports_vision: bool = False
    is_default: bool = False
    is_active: bool = True
    scope: str = "chat"


class ModelUpdateRequest(BaseModel):
    display_name: Optional[str] = None
    provider: Optional[str] = None
    model_name: Optional[str] = None
    base_url: Optional[str] = None
    api_key_env: Optional[str] = None
    supports_tools: Optional[bool] = None
    supports_vision: Optional[bool] = None
    is_default: Optional[bool] = None
    is_active: Optional[bool] = None
    scope: Optional[str] = None


class ModelPatchRequest(BaseModel):
    is_default: Optional[bool] = None
    is_active: Optional[bool] = None


def _trim(value: Optional[str], label: str, max_length: int, required: bool = False) -> str:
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


def _normalize_base_url(value: str, provider: str) -> str:
    """规范化服务地址：mock 留空；其余必须 http(s)，DeepSeek/Ollama 提供默认地址。"""
    base = (value or "").strip().rstrip("/")
    if provider == "mock":
        return ""
    if not base:
        if provider == "deepseek":
            # 2026-12 官方 OpenAI 兼容 base_url 为 https://api.deepseek.com（无需 /v1）
            return "https://api.deepseek.com"
        if provider == "ollama":
            return "http://127.0.0.1:11434/v1"
    if not (base.startswith("http://") or base.startswith("https://")):
        raise HTTPException(status_code=400, detail="base_url 必须以 http:// 或 https:// 开头")
    if len(base) > 500:
        raise HTTPException(status_code=400, detail="base_url 过长")
    return base


def _normalize_env_name(value: str, provider: str) -> str:
    """密钥环境变量名校验。mock/ollama 不需要密钥，统一清空。"""
    env_name = (value or "").strip()
    if provider in ("mock", "ollama"):
        return ""
    if provider == "deepseek" and not env_name:
        return "DEEPSEEK_API_KEY"
    if env_name and not ENV_NAME_PATTERN.match(env_name):
        raise HTTPException(status_code=400, detail="api_key_env 只能是环境变量名（字母、数字、下划线，且不以数字开头）")
    return env_name


def _check_provider(provider: str) -> str:
    value = (provider or "").strip().lower()
    if value not in ALLOWED_PROVIDERS:
        raise HTTPException(
            status_code=400,
            detail=f"provider 必须是 {', '.join(sorted(ALLOWED_PROVIDERS))} 之一",
        )
    return value


def _ensure_one_default(db: Session, model: ModelConfig) -> None:
    """把其它模型的默认标记清空。"""
    db.query(ModelConfig).filter(ModelConfig.id != model.id, ModelConfig.is_default.is_(True)).update(
        {"is_default": False}, synchronize_session=False
    )


@router.get("", summary="已启用的模型（供对话页选择）")
def list_models(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    models = (
        db.query(ModelConfig)
        .filter(ModelConfig.is_active.is_(True))
        .order_by(ModelConfig.is_default.desc(), ModelConfig.id.asc())
        .all()
    )
    return [serialize_model(model) for model in models]


@router.get("/admin", summary="全部模型配置（仅平台管理员）")
def list_models_admin(
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    models = db.query(ModelConfig).order_by(ModelConfig.id.asc()).all()
    return [serialize_model(model) for model in models]


@router.post("", summary="新增模型配置（管理员）")
def create_model(
    payload: ModelCreateRequest,
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    provider = _check_provider(payload.provider)
    display_name = _trim(payload.display_name, "显示名称", 80, required=True)
    model_name = _trim(payload.model_name, "模型名", 160, required=True)
    base_url = _normalize_base_url(payload.base_url, provider)
    api_key_env = _normalize_env_name(payload.api_key_env, provider)
    scope = _trim(payload.scope or "chat", "适用范围", 100) or "chat"
    if payload.is_default and not payload.is_active:
        raise HTTPException(status_code=400, detail="停用的模型不能设为默认模型")
    has_active_default = (
        db.query(ModelConfig.id)
        .filter(ModelConfig.is_default.is_(True), ModelConfig.is_active.is_(True))
        .first()
        is not None
    )
    model = ModelConfig(
        display_name=display_name,
        provider=provider,
        model_name=model_name,
        base_url=base_url,
        api_key_env=api_key_env,
        supports_tools=bool(payload.supports_tools),
        supports_vision=bool(payload.supports_vision),
        is_active=bool(payload.is_active),
        # 引导期没有任何启用的默认模型时，把第一个启用模型自动设为默认
        is_default=bool(payload.is_default) or (bool(payload.is_active) and not has_active_default),
        scope=scope,
        created_at=utcnow(),
    )
    db.add(model)
    db.flush()
    if model.is_default:
        _ensure_one_default(db, model)
    db.commit()
    db.refresh(model)
    return serialize_model(model)


@router.put("/{model_id}", summary="编辑模型配置（管理员；api_key_env 省略表示保持不变）")
def update_model(
    model_id: int,
    payload: ModelUpdateRequest,
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    model = db.get(ModelConfig, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="模型配置不存在")
    fields = payload.model_dump(exclude_unset=True)
    provider = _check_provider(fields.get("provider", model.provider))
    old_provider = model.provider
    provider_changed = "provider" in fields and provider != old_provider
    new_active = bool(fields.get("is_active", model.is_active))
    new_default = bool(fields.get("is_default", model.is_default))

    # 先完成全部校验，再修改对象属性，避免校验失败时留下半更新状态
    if not new_active and new_default:
        raise HTTPException(
            status_code=400,
            detail="默认模型不能停用，请先将其他模型设为默认（或同时取消默认标记）",
        )
    if new_default and not new_active:
        raise HTTPException(status_code=400, detail="停用的模型不能设为默认模型")

    display_name = (
        _trim(fields["display_name"], "显示名称", 80, required=True)
        if "display_name" in fields
        else model.display_name
    )
    model_name = (
        _trim(fields["model_name"], "模型名", 160, required=True)
        if "model_name" in fields
        else model.model_name
    )
    if "base_url" in fields:
        base_url = _normalize_base_url(str(fields["base_url"] or ""), provider)
    elif provider_changed:
        # 切换供应商但未提供地址时，使用新供应商的默认地址（openai_compatible 必须显式填写）
        base_url = _normalize_base_url("", provider)
    else:
        base_url = _normalize_base_url(model.base_url, provider)
    if "api_key_env" in fields:
        api_key_env = _normalize_env_name(fields["api_key_env"] or "", provider)
    elif provider_changed:
        # 切换供应商后旧的密钥变量名通常不再适用；DeepSeek 使用默认变量名
        api_key_env = _normalize_env_name("DEEPSEEK_API_KEY" if provider == "deepseek" else "", provider)
    else:
        api_key_env = _normalize_env_name(model.api_key_env, provider)

    active_count = (
        db.query(ModelConfig.id)
        .filter(ModelConfig.is_active.is_(True), ModelConfig.id != model.id)
        .count()
    )
    if not new_active and active_count == 0:
        raise HTTPException(status_code=400, detail="至少需要保留一个已启用的模型")

    model.display_name = display_name
    model.model_name = model_name
    model.provider = provider
    model.base_url = base_url
    model.api_key_env = api_key_env
    if "supports_tools" in fields:
        model.supports_tools = bool(fields["supports_tools"])
    if "supports_vision" in fields:
        model.supports_vision = bool(fields["supports_vision"])
    if "scope" in fields:
        model.scope = _trim(fields["scope"] or "chat", "适用范围", 100) or "chat"
    model.is_active = new_active
    model.is_default = new_default
    if model.is_default:
        _ensure_one_default(db, model)
    else:
        # 与 PATCH 保持一致：系统始终保留一名启用状态的默认模型，避免 PUT 意外清空默认标记
        other_default = (
            db.query(ModelConfig.id)
            .filter(
                ModelConfig.is_active.is_(True),
                ModelConfig.is_default.is_(True),
                ModelConfig.id != model.id,
            )
            .first()
            is not None
        )
        if not other_default and model.is_active:
            model.is_default = True
    db.commit()
    db.refresh(model)
    return serialize_model(model)


@router.patch("/{model_id}", summary="启用/停用、设为默认（管理员）")
def patch_model(
    model_id: int,
    payload: ModelPatchRequest,
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    model = db.get(ModelConfig, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="模型配置不存在")
    if payload.is_active is None and payload.is_default is None:
        raise HTTPException(status_code=400, detail="请提供 is_active 或 is_default")
    new_active = bool(payload.is_active) if payload.is_active is not None else model.is_active
    new_default = bool(payload.is_default) if payload.is_default is not None else model.is_default

    if not new_active and new_default:
        raise HTTPException(
            status_code=400,
            detail="默认模型不能停用，请先将其他模型设为默认（或同时取消默认标记）",
        )
    active_count = (
        db.query(ModelConfig.id)
        .filter(ModelConfig.is_active.is_(True), ModelConfig.id != model.id)
        .count()
    )
    if not new_active and active_count == 0:
        raise HTTPException(status_code=400, detail="至少需要保留一个已启用的模型")

    model.is_active = new_active
    model.is_default = new_default
    if model.is_default:
        _ensure_one_default(db, model)
    else:
        # 不允许在存在其它启用模型时把默认标记留空：若没有其它默认模型，则本模型自动保持默认
        other_default = (
            db.query(ModelConfig.id)
            .filter(
                ModelConfig.is_active.is_(True),
                ModelConfig.is_default.is_(True),
                ModelConfig.id != model.id,
            )
            .first()
            is not None
        )
        if not other_default and model.is_active:
            model.is_default = True
    db.commit()
    db.refresh(model)
    return serialize_model(model)


@router.delete("/{model_id}", summary="删除模型配置（管理员；默认模型不可删除）")
def delete_model(
    model_id: int,
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    model = db.get(ModelConfig, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="模型配置不存在")
    if model.is_default:
        raise HTTPException(status_code=400, detail="默认模型不能删除，请先将其他模型设为默认")
    active_count = (
        db.query(ModelConfig.id)
        .filter(ModelConfig.is_active.is_(True), ModelConfig.id != model.id)
        .count()
    )
    if model.is_active and active_count == 0:
        raise HTTPException(status_code=400, detail="至少需要保留一个已启用的模型")
    db.query(Conversation).filter(Conversation.model_id == model.id).update(
        {"model_id": None}, synchronize_session=False
    )
    db.delete(model)
    db.commit()
    return {"ok": True}


@router.post("/{model_id}/test", summary="模型连接测试")
async def test_model(
    model_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    model = db.get(ModelConfig, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="模型配置不存在")
    if not (model.is_active or user.role == "platform_admin"):
        raise HTTPException(status_code=400, detail="模型已停用")
    return await check_model(model)
