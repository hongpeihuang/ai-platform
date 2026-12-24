"""技能插件执行运行时：隔离参数、启动子进程、回收结果与产物。

与内置技能共用 `Job` 表：job.kind == 'plugin'，由 `skill_runtime.run_job_sync` 调度到
`run_plugin_job()`。插件入口由独立子进程 `plugin_runner.py` 调用（隔离模式），输入/输出
都是 JSON；产物可写入工作目录后返回相对路径，也可直接返回文本/Base64 内容。
"""
from __future__ import annotations

import base64
import json
import logging
import mimetypes
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from ..config import ARTIFACTS_DIR, DATA_DIR, PLUGINS_DIR
from ..models import Artifact, Job, Plugin, PluginVersion
from ..utils import safe_filename, utcnow

logger = logging.getLogger(__name__)

MAX_PLUGIN_ARTIFACTS = 5
MAX_PLUGIN_ARTIFACT_BYTES = 10 * 1024 * 1024
MAX_PLUGIN_RESULT_BYTES = 2 * 1024 * 1024
RUNNER_PATH = Path(__file__).with_name("plugin_runner.py")

# 传给插件子进程的系统级环境变量白名单（不包含任何平台的 API Key / PLATFORM_SECRET）。
_BASE_ENV_ALLOWLIST = (
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "PATH",
    "SYSTEMDRIVE",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "OS",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "LOCALAPPDATA",
    "APPDATA",
    "HOME",
    "LANG",
    "LC_ALL",
    "TZ",
    "LD_LIBRARY_PATH",
    "DYLD_LIBRARY_PATH",
)


def _resolve_data_path(relative_path: str) -> Path:
    """把数据库里的相对路径解析到 DATA_DIR 下，拒绝路径穿越。"""
    candidate = (DATA_DIR / relative_path).resolve()
    root = DATA_DIR.resolve()
    if candidate != root and root not in candidate.parents:
        raise ValueError("非法的插件路径")
    return candidate


def _plugin_env(manifest: Dict[str, Any], *, job: Job, plugin: Plugin, version: str, workspace: Path) -> Dict[str, str]:
    env: Dict[str, str] = {}
    for name in _BASE_ENV_ALLOWLIST:
        if name in os.environ:
            env[name] = os.environ[name]
    # 临时目录与 HOME 指向本次任务的工作目录，避免插件把临时文件写得到处都是
    for name in ("TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE"):
        env[name] = str(workspace)
    # 只有 manifest 明确声明的环境变量才暴露给插件
    for name in manifest.get("env") or []:
        value = os.environ.get(str(name))
        if value is not None:
            env[str(name)] = value
    env.update(
        {
            "PLUGIN_JOB_ID": str(job.id),
            "PLUGIN_WORKSPACE": str(workspace),
            "PLUGIN_ID": plugin.slug,
            "PLUGIN_VERSION": version,
        }
    )
    return env


def _artifact_content(item: Dict[str, Any], workspace: Path) -> bytes:
    """按约定的三种方式之一从插件结果中取产物内容。"""
    if "content_base64" in item:
        raw = item.get("content_base64")
        if not isinstance(raw, str):
            raise ValueError("artifact.content_base64 必须是 Base64 字符串")
        try:
            return base64.b64decode(raw, validate=True)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"artifact.content_base64 不是合法 Base64：{exc}") from exc
    if "content" in item:
        content = item.get("content")
        if not isinstance(content, str):
            raise ValueError("artifact.content 必须是 UTF-8 字符串（二进制请用 content_base64 或 path）")
        return content.encode("utf-8")
    if "path" in item:
        raw_path = str(item.get("path") or "")
        if not raw_path:
            raise ValueError("artifact.path 不能为空")
        target = (workspace / raw_path).resolve()
        if workspace.resolve() not in target.parents:
            raise ValueError("artifact.path 必须位于插件工作目录内（不能使用 .. 或绝对路径）")
        if not target.is_file():
            raise ValueError(f"artifact.path 指向的文件不存在：{raw_path}")
        return target.read_bytes()
    raise ValueError("artifact 需要提供 path（工作目录内相对路径）或 content / content_base64")


def _save_artifact(
    db: Session,
    job: Job,
    *,
    filename: str,
    content_type: str,
    data: bytes,
    created_paths: List[Path],
) -> Artifact:
    clean_name = safe_filename(filename, "artifact")[:220] or "artifact"
    disk_name = f"{uuid.uuid4().hex}_{clean_name}"
    target = ARTIFACTS_DIR / disk_name
    target.write_bytes(data)
    created_paths.append(target)
    artifact = Artifact(
        job_id=job.id,
        owner_id=job.owner_id,
        filename=clean_name,
        content_type=(content_type or mimetypes.guess_type(clean_name)[0] or "application/octet-stream")[:150],
        path=target.relative_to(DATA_DIR).as_posix(),
        size=len(data),
        created_at=utcnow(),
    )
    db.add(artifact)
    db.flush()
    return artifact


def _process_artifacts(
    db: Session,
    job: Job,
    result: Dict[str, Any],
    workspace: Path,
    created_paths: List[Path],
) -> None:
    raw_artifacts = result.get("artifacts")
    if raw_artifacts is None:
        return
    if not isinstance(raw_artifacts, list):
        raise ValueError("插件返回值中的 artifacts 必须是数组")
    if len(raw_artifacts) > MAX_PLUGIN_ARTIFACTS:
        raise ValueError(f"插件最多返回 {MAX_PLUGIN_ARTIFACTS} 个产物")
    for index, item in enumerate(raw_artifacts):
        if not isinstance(item, dict):
            raise ValueError(f"第 {index + 1} 个产物格式错误：必须是对象")
        raw_path = str(item.get("path") or "")
        raw_filename = str(item.get("filename") or "")
        filename = raw_filename or Path(raw_path.replace("\\", "/")).name or f"artifact-{index + 1}"
        content = _artifact_content(item, workspace)
        if len(content) > MAX_PLUGIN_ARTIFACT_BYTES:
            raise ValueError(f"产物「{filename}」超过 10MB 上限")
        content_type = item.get("content_type")
        if not isinstance(content_type, str) or not content_type.strip():
            content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        _save_artifact(
            db,
            job,
            filename=filename,
            content_type=content_type.strip(),
            data=content,
            created_paths=created_paths,
        )


def run_plugin_job(
    db: Session, job: Job, data: Dict[str, Any], created_paths: List[Path]
) -> Dict[str, Any]:
    """执行插件任务；抛出的异常由 run_job_sync 记录为任务失败。返回可 JSON 序列化的结果 dict。"""
    if not isinstance(data, dict):
        raise ValueError("插件输入必须是 JSON 对象")
    plugin_version = (
        db.query(PluginVersion).filter(PluginVersion.skill_version_id == job.skill_version_id).first()
    )
    if plugin_version is None:
        raise ValueError("找不到该技能版本对应的插件安装记录，请重新安装插件")
    plugin = db.get(Plugin, plugin_version.plugin_id)
    if plugin is None:
        raise ValueError("插件记录不存在或已卸载")

    plugin_dir = _resolve_data_path(plugin_version.path)
    plugins_root = PLUGINS_DIR.resolve()
    if plugins_root not in plugin_dir.parents:
        raise ValueError("插件目录不在 data/plugins 下，拒绝执行")
    manifest: Dict[str, Any] = plugin_version.manifest_json or {}
    try:
        timeout_seconds = max(1, min(300, int(manifest.get("timeout_seconds") or 30)))
    except (TypeError, ValueError):
        timeout_seconds = 30

    workspace = Path(tempfile.mkdtemp(prefix=f"ai-platform-plugin-job-{job.id}-"))
    result_path = workspace / ".plugin-result.json"
    payload = {
        "input": data,
        "context": {
            "job_id": job.id,
            "user_id": job.owner_id,
            "plugin_id": plugin.slug,
            "plugin_name": plugin.name,
            "plugin_version": plugin_version.version,
            "workspace": str(workspace),
        },
    }
    env = _plugin_env(
        manifest,
        job=job,
        plugin=plugin,
        version=plugin_version.version,
        workspace=workspace,
    )
    command = [
        sys.executable,
        "-I",
        "-B",
        "-X",
        "utf8",
        str(RUNNER_PATH),
        str(plugin_dir),
        plugin_version.entry,
        str(result_path),
    ]
    logger.info(
        "运行技能插件 job_id=%s plugin=%s version=%s timeout=%ss",
        job.id,
        plugin.slug,
        plugin_version.version,
        timeout_seconds,
    )
    try:
        try:
            completed = subprocess.run(
                command,
                input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(workspace),
                env=env,
                timeout=timeout_seconds,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError(f"插件执行超时（超过 {timeout_seconds} 秒），已终止子进程") from exc
        except OSError as exc:
            raise ValueError(f"无法启动插件子进程：{exc}") from exc

        stderr_text = completed.stderr.decode("utf-8", errors="replace") if completed.stderr else ""
        stdout_text = completed.stdout.decode("utf-8", errors="replace") if completed.stdout else ""
        response: Optional[Dict[str, Any]] = None
        if result_path.is_file():
            try:
                if result_path.stat().st_size > MAX_PLUGIN_RESULT_BYTES:
                    raise ValueError("插件返回结果过大（最多 2MB）")
                loaded = json.loads(result_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    response = loaded
            except json.JSONDecodeError as exc:
                raise ValueError(f"插件返回结果不是合法 JSON：{exc.msg}") from exc

        if response is None or not response.get("ok"):
            error_text = ""
            if response is not None:
                error_text = str(response.get("error") or "")
                traceback_text = str(response.get("traceback") or "")
                lines = [line.strip() for line in traceback_text.splitlines() if line.strip()]
                if lines and lines[-1] not in error_text:
                    error_text = f"{error_text}（{lines[-1][:240]}）" if error_text else lines[-1][:400]
            if not error_text:
                detail = (stderr_text or stdout_text).strip().splitlines()
                error_text = detail[-1][:400] if detail else f"插件进程异常退出（退出码 {completed.returncode}）"
            raise ValueError(f"插件执行失败：{error_text[:800]}")

        result = response.get("result")
        if not isinstance(result, dict):
            raise ValueError("插件返回格式错误：缺少 result 对象")
        # 先落产物，再补全结果字段；失败时 Artifact 与文件会随事务回滚/清理
        _process_artifacts(db, job, result, workspace, created_paths)
        summary = result.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            result["summary"] = f"插件「{plugin.name}」执行成功"
        else:
            result["summary"] = summary.strip()[:500]
        result.setdefault(
            "plugin",
            {"id": plugin.slug, "name": plugin.name, "version": plugin_version.version},
        )
        if completed.returncode != 0:
            logger.warning(
                "插件子进程退出码非 0 但已返回成功结果 job_id=%s code=%s",
                job.id,
                completed.returncode,
            )
        return result
    finally:
        shutil.rmtree(workspace, ignore_errors=True)
