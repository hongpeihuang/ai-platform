"""技能插件包的安装、升级与卸载。

安全边界（与管理界面文档保持一致）：
- 仅平台管理员可安装/卸载；插件代码属于可信的运维输入，最终在本机服务账号下运行；
- ZIP 会做路径穿越、符号链接、大小/数量/加密条目检查；
- 安装后代码保存到 `data/plugins/<id>/<version>/`，清单存于数据库，便于迁移与版本追踪。
"""
from __future__ import annotations

import io
import json
import logging
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from ..config import DATA_DIR, PLUGINS_DIR
from ..models import AgentSkill, Plugin, PluginVersion, Skill, SkillVersion, User
from ..utils import utcnow
from .plugin_manifest import (
    MANIFEST_FILE_NAME,
    MAX_PLUGIN_FILES,
    MAX_PLUGIN_UNCOMPRESSED_BYTES,
    MAX_PLUGIN_ZIP_BYTES,
    MAX_SINGLE_PLUGIN_FILE_BYTES,
    PluginValidationError,
    build_definition,
    parse_entry,
    validate_manifest,
    version_tuple,
)

logger = logging.getLogger(__name__)

SKIP_ZIP_PARTS = {"__MACOSX", "__pycache__", ".git", ".pytest_cache", ".mypy_cache"}
SKIP_ZIP_NAMES = {".DS_Store", "Thumbs.db"}


class PluginInstallError(ValueError):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _safe_zip_name(info: zipfile.ZipInfo) -> str:
    raw = (info.filename or "").replace("\\", "/")
    while raw.startswith("./"):
        raw = raw[2:]
    if not raw:
        return ""
    path = PurePosixPath(raw)
    if path.is_absolute() or any(part in ("..", "") for part in path.parts):
        raise PluginInstallError("ZIP 中包含非法路径（不允许绝对路径或 ..）")
    if any(":" in part or "\x00" in part for part in path.parts):
        raise PluginInstallError("ZIP 中包含非法文件名")
    return path.as_posix()


def read_plugin_zip(data: bytes) -> Tuple[Dict[str, bytes], str]:
    """读取并安全检查插件 ZIP，返回 (文件字典, 原始文件名)。支持一层顶层目录自动剥离。"""
    if len(data) > MAX_PLUGIN_ZIP_BYTES:
        raise PluginInstallError("插件 ZIP 不能超过 10MB")
    if not data:
        raise PluginInstallError("插件 ZIP 为空")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise PluginInstallError("文件不是有效的 ZIP 压缩包") from exc

    with archive:
        entries: List[Tuple[str, zipfile.ZipInfo]] = []
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = _safe_zip_name(info)
            if not name:
                continue
            parts = PurePosixPath(name).parts
            if any(part in SKIP_ZIP_PARTS for part in parts) or parts[-1] in SKIP_ZIP_NAMES:
                continue
            if name.lower().endswith((".pyc", ".pyo")):
                continue
            if info.flag_bits & 0x1:
                raise PluginInstallError("不支持加密的 ZIP 插件包")
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise PluginInstallError("插件包中不允许包含符号链接")
            entries.append((name, info))

        if not entries:
            raise PluginInstallError("插件包中没有文件")
        if len(entries) > MAX_PLUGIN_FILES:
            raise PluginInstallError(f"插件包文件过多（最多 {MAX_PLUGIN_FILES} 个）")

        names = {name for name, _ in entries}
        strip_prefix = ""
        if MANIFEST_FILE_NAME not in names:
            # 兼容“压缩包外多包了一层文件夹”的常见情况：所有文件都在同一个顶层目录下。
            top_levels = {PurePosixPath(name).parts[0] for name, _ in entries}
            manifest_candidates = [
                name
                for name in names
                if PurePosixPath(name).name == MANIFEST_FILE_NAME and len(PurePosixPath(name).parts) == 2
            ]
            if len(top_levels) == 1 and len(manifest_candidates) == 1:
                strip_prefix = next(iter(top_levels)) + "/"
            else:
                raise PluginInstallError(
                    "插件 ZIP 根目录缺少 plugin.json（请把 plugin.json 放在压缩包根目录，或整个插件文件夹一起压缩）"
                )

        files: Dict[str, bytes] = {}
        total = 0
        for name, info in entries:
            relative = name[len(strip_prefix):] if strip_prefix and name.startswith(strip_prefix) else name
            if not relative or relative in files:
                raise PluginInstallError(f"插件包中存在重复路径：{relative}")
            if info.file_size > MAX_SINGLE_PLUGIN_FILE_BYTES:
                raise PluginInstallError(f"单个插件文件过大（最多 5MB）：{relative}")
            total += info.file_size
            if total > MAX_PLUGIN_UNCOMPRESSED_BYTES:
                raise PluginInstallError("插件解压后总大小过大（最多 20MB）")
            content = archive.read(info)
            if len(content) > MAX_SINGLE_PLUGIN_FILE_BYTES:
                raise PluginInstallError(f"单个插件文件过大（最多 5MB）：{relative}")
            total_actual = sum(len(item) for item in files.values()) + len(content)
            if total_actual > MAX_PLUGIN_UNCOMPRESSED_BYTES:
                raise PluginInstallError("插件解压后总大小过大（最多 20MB）")
            files[relative] = content

    if MANIFEST_FILE_NAME not in files:
        raise PluginInstallError("插件 ZIP 根目录缺少 plugin.json")
    return files, MANIFEST_FILE_NAME


def _stage_plugin_zip(data: bytes) -> Tuple[Path, Dict[str, Any]]:
    """校验 ZIP 并写入临时目录；返回 (暂存目录, 规范化 manifest)。调用方负责清理暂存目录。"""
    files, _ = read_plugin_zip(data)
    try:
        manifest_raw = json.loads(files[MANIFEST_FILE_NAME].decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PluginInstallError("plugin.json 不是合法 UTF-8 JSON") from exc
    manifest = validate_manifest(manifest_raw)
    entry_file, _func = parse_entry(manifest["entry"])
    if entry_file not in files:
        raise PluginInstallError(f"entry 指向的入口文件不存在：{entry_file}")

    staging = Path(tempfile.mkdtemp(prefix="ai-platform-plugin-stage-"))
    try:
        for relative, content in files.items():
            target = staging.joinpath(*PurePosixPath(relative).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return staging, manifest


def _remove_dir(path: Path) -> None:
    try:
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)
    except OSError:
        logger.warning("清理插件目录失败：%s", path)


def install_plugin_package(db: Session, data: bytes, admin: User) -> Tuple[Plugin, str]:
    """安装或升级插件（按 plugin id upsert）；返回 (Plugin, 'installed'|'upgraded')。

    版本规则：同版本或更低版本拒绝（409）；更高 semver 自动升级并保留旧版本目录/记录。
    """
    staging: Optional[Path] = None
    final_dir: Optional[Path] = None
    moved = False
    try:
        staging, manifest = _stage_plugin_zip(data)
        slug = manifest["id"]
        version = manifest["version"]
        existing = db.query(Plugin).filter(Plugin.slug == slug).first()
        if existing is not None:
            try:
                current_tuple = version_tuple(existing.version)
                new_tuple = version_tuple(version)
            except PluginValidationError as exc:
                raise PluginInstallError(str(exc)) from exc
            if new_tuple == current_tuple:
                raise PluginInstallError(
                    f"插件 {slug} 的版本 {version} 已安装；如需重装请先卸载，或提升 version 后重新打包上传。",
                    status_code=409,
                )
            if new_tuple < current_tuple:
                raise PluginInstallError(
                    f"新版本 {version} 低于已安装版本 {existing.version}，不支持降级；请提升 version 后上传。",
                    status_code=409,
                )
        # 同版本历史记录（理论上已被上面的版本比较挡住）也直接拒绝
        if existing is not None:
            old_same = (
                db.query(PluginVersion)
                .filter(PluginVersion.plugin_id == existing.id, PluginVersion.version == version)
                .first()
            )
            if old_same is not None:
                raise PluginInstallError(
                    f"插件 {slug} 的版本 {version} 已存在，请提升 version 后重新打包上传。",
                    status_code=409,
                )

        final_dir = PLUGINS_DIR / slug / version
        if final_dir.exists():
            raise PluginInstallError(
                f"插件目录 data/plugins/{slug}/{version} 已存在；请先卸载旧插件或清理该目录后重试。",
                status_code=409,
            )
        final_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staging), str(final_dir))
        moved = True
        staging = None
        relative_dir = final_dir.relative_to(DATA_DIR).as_posix()
        now = utcnow()
        definition = build_definition(manifest)

        if existing is not None:
            plugin = existing
            skill = db.get(Skill, plugin.skill_id)
            if skill is None:
                raise PluginInstallError("插件关联的技能记录丢失，请先卸载该插件后重新安装")
            skill.name = manifest["name"]
            skill.description = manifest["description"]
            skill.is_public = True
            skill.is_active = True
            skill.updated_at = now
            new_skill_version = SkillVersion(
                skill_id=skill.id,
                version=version,
                description=manifest["description"],
                definition=definition,
                input_schema=manifest["input_schema"],
                status="published",
                change_note=f"升级技能插件 {plugin.version} → {version}",
                created_by=admin.id,
                created_at=now,
            )
            db.add(new_skill_version)
            db.flush()
            skill.current_version_id = new_skill_version.id
            plugin.name = manifest["name"]
            plugin.version = version
            plugin.description = manifest["description"]
            plugin.author = manifest["author"]
            plugin.homepage = manifest["homepage"]
            plugin.updated_at = now
            db.add(
                PluginVersion(
                    plugin_id=plugin.id,
                    skill_version_id=new_skill_version.id,
                    version=version,
                    path=relative_dir,
                    entry=manifest["entry"],
                    manifest_json=manifest,
                    created_at=now,
                )
            )
            action = "upgraded"
        else:
            skill = Skill(
                owner_id=admin.id,
                name=manifest["name"],
                description=manifest["description"],
                kind="plugin",
                is_public=True,
                is_active=True,
                created_at=now,
                updated_at=now,
            )
            db.add(skill)
            db.flush()
            new_skill_version = SkillVersion(
                skill_id=skill.id,
                version=version,
                description=manifest["description"],
                definition=definition,
                input_schema=manifest["input_schema"],
                status="published",
                change_note="安装技能插件",
                created_by=admin.id,
                created_at=now,
            )
            db.add(new_skill_version)
            db.flush()
            skill.current_version_id = new_skill_version.id
            plugin = Plugin(
                slug=slug,
                skill_id=skill.id,
                name=manifest["name"],
                version=version,
                description=manifest["description"],
                author=manifest["author"],
                homepage=manifest["homepage"],
                installed_by=admin.id,
                installed_at=now,
                updated_at=now,
            )
            db.add(plugin)
            db.flush()
            db.add(
                PluginVersion(
                    plugin_id=plugin.id,
                    skill_version_id=new_skill_version.id,
                    version=version,
                    path=relative_dir,
                    entry=manifest["entry"],
                    manifest_json=manifest,
                    created_at=now,
                )
            )
            action = "installed"

        db.commit()
        db.refresh(plugin)
        return plugin, action
    except Exception:
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        if moved and final_dir is not None:
            _remove_dir(final_dir)
            try:
                parent = final_dir.parent
                if parent.is_dir() and not any(parent.iterdir()):
                    parent.rmdir()
            except OSError:
                pass
        raise
    finally:
        if staging is not None:
            _remove_dir(staging)


def uninstall_plugin(db: Session, plugin: Plugin) -> str:
    """删除插件、关联技能/版本/绑定及代码目录；返回 slug。"""
    slug = plugin.slug
    skill = db.get(Skill, plugin.skill_id)
    try:
        db.query(PluginVersion).filter(PluginVersion.plugin_id == plugin.id).delete(
            synchronize_session=False
        )
        if skill is not None:
            db.query(AgentSkill).filter(AgentSkill.skill_id == skill.id).delete(
                synchronize_session=False
            )
            db.query(SkillVersion).filter(SkillVersion.skill_id == skill.id).delete(
                synchronize_session=False
            )
        db.delete(plugin)
        db.flush()
        if skill is not None:
            db.delete(skill)
        db.commit()
    except Exception:
        db.rollback()
        raise
    _remove_dir(PLUGINS_DIR / slug)
    return slug


def zip_plugin_directory(directory: Path) -> bytes:
    """把一个插件源码目录打成可上传的 ZIP（plugin.json 位于根目录）；用于模板/示例下载。"""
    if not directory.is_dir() or not (directory / MANIFEST_FILE_NAME).is_file():
        raise PluginInstallError("插件模板目录不存在或不完整")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(directory.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(directory)
            if any(part in SKIP_ZIP_PARTS for part in relative.parts):
                continue
            if path.name in SKIP_ZIP_NAMES or path.suffix.lower() in (".pyc", ".pyo", ".zip"):
                continue
            if relative.as_posix() == MANIFEST_FILE_NAME:
                # 先用当前磁盘内容做一次校验，避免下载到损坏的模板
                try:
                    validate_manifest(json.loads(path.read_text(encoding="utf-8-sig")))
                except Exception as exc:  # noqa: BLE001
                    raise PluginInstallError(f"插件模板 plugin.json 校验失败：{exc}") from exc
            archive.write(path, relative.as_posix())
    return buffer.getvalue()
