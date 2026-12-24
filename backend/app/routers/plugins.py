"""技能插件（Python）管理路由：安装/升级、列表、卸载、示例模板下载。

插件包是管理员上传的 ZIP（根目录 plugin.json + 入口 .py + 可选资源）。安装后自动
登记为一个可执行 Skill（kind='plugin'），可绑定到智能体并通过工具调用或任务试运行。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from sqlalchemy.orm import Session

from ..config import PROJECT_ROOT
from ..database import get_db
from ..deps import get_current_user, require_platform_admin
from ..models import Plugin, Skill, User
from ..serializers import serialize_plugin, serialize_skill
from ..services.plugin_manager import (
    PluginInstallError,
    install_plugin_package,
    uninstall_plugin,
    zip_plugin_directory,
)
from ..services.plugin_manifest import (
    MAX_PLUGIN_ZIP_BYTES,
    PluginValidationError,
)

router = APIRouter(prefix="/api/plugins", tags=["技能插件"])

TEMPLATE_DIR = PROJECT_ROOT / "samples" / "plugins" / "weekly_report_plugin"
TEMPLATE_FILENAME = "weekly_report_plugin.zip"


@router.get("", summary="已安装的技能插件列表（登录可用）")
def list_plugins(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    plugins = db.query(Plugin).order_by(Plugin.id.asc()).all()
    return [serialize_plugin(db, plugin) for plugin in plugins]


@router.post("/install", summary="上传 ZIP 安装或升级技能插件（仅平台管理员）")
async def install_plugin(
    file: UploadFile = File(...),
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    filename = (file.filename or "plugin.zip").strip()
    if not filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="插件包必须是 .zip 文件（根目录包含 plugin.json）")
    content = await file.read(MAX_PLUGIN_ZIP_BYTES + 1)
    if len(content) > MAX_PLUGIN_ZIP_BYTES:
        raise HTTPException(status_code=400, detail="插件 ZIP 不能超过 10MB")
    try:
        plugin, action = install_plugin_package(db, content, user)
    except PluginInstallError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except PluginValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.expire_all()
    plugin = db.get(Plugin, plugin.id)
    skill = db.get(Skill, plugin.skill_id) if plugin is not None else None
    if plugin is None or skill is None:
        raise HTTPException(status_code=500, detail="插件安装成功但读取结果失败，请刷新页面")
    return {
        "ok": True,
        "action": action,
        "plugin": serialize_plugin(db, plugin),
        "skill": serialize_skill(db, skill, user),
    }


@router.get("/template", summary="下载示例技能插件 ZIP（仅平台管理员）")
def download_plugin_template(user: User = Depends(require_platform_admin)):
    try:
        content = zip_plugin_directory(TEMPLATE_DIR)
    except PluginInstallError as exc:
        raise HTTPException(status_code=404, detail=f"示例插件模板不可用：{exc}") from exc
    return Response(
        content=content,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{TEMPLATE_FILENAME}"'},
    )


@router.delete("/{plugin_id}", summary="卸载技能插件（仅平台管理员）")
def delete_plugin(
    plugin_id: int,
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    plugin = db.get(Plugin, plugin_id)
    if plugin is None:
        raise HTTPException(status_code=404, detail="插件不存在")
    slug = uninstall_plugin(db, plugin)
    return {"ok": True, "slug": slug}
