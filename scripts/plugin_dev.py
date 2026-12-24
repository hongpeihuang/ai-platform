#!/usr/bin/env python3
"""技能插件开发小工具：校验清单、本地运行、打包为可上传 ZIP。

用法（在项目根目录）：
    py -3.15 scripts\\plugin_dev.py validate samples\\plugins\\weekly_report_plugin
    py -3.15 scripts\\plugin_dev.py run samples\\plugins\\weekly_report_plugin
    py -3.15 scripts\\plugin_dev.py pack samples\\plugins\\weekly_report_plugin --output samples\\plugins\\weekly_report_plugin-1.0.0.zip

只依赖 Python 标准库；规则与平台安装接口共用 `backend/app/services/plugin_manifest.py`。
推荐用项目虚拟环境（.venv\\Scripts\\python.exe）运行，这样 `run` 能使用平台已安装的
第三方库（httpx / pydantic / python-docx 等）。完整说明见 docs/07-技能插件开发指南.md。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.services.plugin_manifest import (  # noqa: E402
    MANIFEST_FILE_NAME,
    MAX_PLUGIN_FILES,
    MAX_PLUGIN_UNCOMPRESSED_BYTES,
    MAX_SINGLE_PLUGIN_FILE_BYTES,
    PluginValidationError,
    parse_entry,
    validate_manifest,
)

RUNNER_PATH = BACKEND_DIR / "app" / "services" / "plugin_runner.py"
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".git", ".venv", "node_modules"}
SKIP_NAMES = {".DS_Store", "Thumbs.db"}


def _load_manifest(directory: Path) -> Dict[str, Any]:
    if not directory.is_dir():
        raise PluginValidationError(f"插件目录不存在：{directory}")
    manifest_path = directory / MANIFEST_FILE_NAME
    if not manifest_path.is_file():
        raise PluginValidationError(f"目录中缺少 {MANIFEST_FILE_NAME}：{directory}")
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise PluginValidationError(f"{MANIFEST_FILE_NAME} JSON 解析失败：{exc}") from exc
    manifest = validate_manifest(raw)
    entry_file, _ = parse_entry(manifest["entry"])
    if not (directory / entry_file).is_file():
        raise PluginValidationError(f"entry 指向的入口文件不存在：{entry_file}")
    return manifest


def _iter_plugin_files(directory: Path) -> List[Path]:
    files: List[Path] = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(directory)
        if any(part in SKIP_DIRS for part in relative.parts):
            continue
        if path.name in SKIP_NAMES or path.suffix.lower() in (".pyc", ".pyo", ".zip"):
            continue
        files.append(path)
    return files


def cmd_validate(args) -> int:
    directory = Path(args.directory).resolve()
    manifest = _load_manifest(directory)
    files = _iter_plugin_files(directory)
    total_bytes = sum(path.stat().st_size for path in files)
    print(f"校验通过：{manifest['name']}（{manifest['id']} v{manifest['version']}）")
    print(f"入口：{manifest['entry']}；超时：{manifest['timeout_seconds']}s；文件数：{len(files)}；大小：{total_bytes} bytes")
    print(f"输入字段：{', '.join((manifest['input_schema'].get('properties') or {}).keys()) or '（无，接收空对象）'}")
    return 0


def cmd_pack(args) -> int:
    directory = Path(args.directory).resolve()
    manifest = _load_manifest(directory)
    files = _iter_plugin_files(directory)
    if len(files) > MAX_PLUGIN_FILES:
        raise PluginValidationError(f"文件过多：{len(files)} > {MAX_PLUGIN_FILES}")
    total = sum(path.stat().st_size for path in files)
    if total > MAX_PLUGIN_UNCOMPRESSED_BYTES:
        raise PluginValidationError(f"未压缩总大小过大：{total} bytes > {MAX_PLUGIN_UNCOMPRESSED_BYTES}")
    for path in files:
        if path.stat().st_size > MAX_SINGLE_PLUGIN_FILE_BYTES:
            raise PluginValidationError(f"单文件过大（>5MB）：{path.relative_to(directory)}")
    output = Path(args.output).resolve() if args.output else (Path.cwd() / "dist" / f"{manifest['id']}-{manifest['version']}.zip")
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(directory).as_posix())
    print(f"已打包：{output}")
    print(f"文件数：{len(files)}；ZIP 大小：{output.stat().st_size} bytes")
    print("下一步：平台管理员登录 →「技能组件」→「导入插件」上传该 ZIP。")
    return 0


def cmd_run(args) -> int:
    directory = Path(args.directory).resolve()
    manifest = _load_manifest(directory)
    _file, _func = parse_entry(manifest["entry"])
    if args.input:
        if args.input.startswith("@"):
            input_data = json.loads(Path(args.input[1:]).read_text(encoding="utf-8"))
        else:
            input_data = json.loads(args.input)
    else:
        input_data = dict(manifest["input_schema"].get("x-example") or {})
    if not isinstance(input_data, dict):
        raise PluginValidationError("--input 必须是 JSON 对象（或 @文件路径）")
    if args.artifact_dir:
        artifact_dir = Path(args.artifact_dir).resolve()
        artifact_dir.mkdir(parents=True, exist_ok=True)
    else:
        artifact_dir = None

    workspace = Path(tempfile.mkdtemp(prefix="ai-platform-plugin-dev-"))
    result_path = workspace / ".plugin-result.json"
    env: Dict[str, str] = {}
    for name in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "PATH", "SYSTEMDRIVE", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "HOME", "LANG", "LC_ALL", "TZ"):
        if name in os.environ:
            env[name] = os.environ[name]
    for name in ("TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE"):
        env[name] = str(workspace)
    for name in manifest.get("env") or []:
        if name in os.environ:
            env[name] = os.environ[name]
    env.update({"PLUGIN_JOB_ID": "dev", "PLUGIN_WORKSPACE": str(workspace), "PLUGIN_ID": manifest["id"], "PLUGIN_VERSION": manifest["version"]})
    context = {"job_id": None, "user_id": None, "plugin_id": manifest["id"], "plugin_name": manifest["name"], "plugin_version": manifest["version"], "workspace": str(workspace)}
    try:
        completed = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", str(RUNNER_PATH), str(directory), manifest["entry"], str(result_path)],
            input=json.dumps({"input": input_data, "context": context}, ensure_ascii=False).encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(workspace),
            env=env,
            timeout=int(manifest["timeout_seconds"]),
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if completed.stdout:
            print(completed.stdout.decode("utf-8", errors="replace"), end="")
        if completed.stderr:
            print(completed.stderr.decode("utf-8", errors="replace"), file=sys.stderr, end="")
        if not result_path.is_file():
            print(f"运行失败：插件未返回结果（退出码 {completed.returncode}）", file=sys.stderr)
            return 1
        response = json.loads(result_path.read_text(encoding="utf-8"))
        if not response.get("ok"):
            print(f"运行失败：{response.get('error')}", file=sys.stderr)
            tb = str(response.get("traceback") or "").strip()
            if tb:
                print(tb, file=sys.stderr)
            return 1
        result = response.get("result") or {}
        print("运行成功，返回结果：")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if artifact_dir is not None:
            for item in result.get("artifacts") or []:
                raw_path = str(item.get("path") or "")
                if raw_path:
                    source = (workspace / raw_path).resolve()
                    if workspace.resolve() in source.parents and source.is_file():
                        dest = artifact_dir / Path(item.get("filename") or source.name).name
                        shutil.copyfile(source, dest)
                        print(f"产物已复制：{dest}")
        return 0
    except subprocess.TimeoutExpired:
        print(f"运行失败：超过 {manifest['timeout_seconds']} 秒超时", file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="技能插件开发工具：validate / run / pack")
    sub = parser.add_subparsers(dest="command", required=True)
    validate_parser = sub.add_parser("validate", help="校验 plugin.json 与入口文件")
    validate_parser.add_argument("directory", help="插件源码目录（含 plugin.json）")
    validate_parser.set_defaults(func=cmd_validate)

    run_parser = sub.add_parser("run", help="按 schema 示例输入在本地运行一次（子进程，与平台一致）")
    run_parser.add_argument("directory", help="插件源码目录")
    run_parser.add_argument("--input", default="", help="JSON 输入字符串，或 @input.json 文件；默认使用 x-example")
    run_parser.add_argument("--artifact-dir", default="", help="把插件声明的文件产物复制到该目录（可选）")
    run_parser.set_defaults(func=cmd_run)

    pack_parser = sub.add_parser("pack", help="校验并打包成可上传的 ZIP")
    pack_parser.add_argument("directory", help="插件源码目录")
    pack_parser.add_argument("--output", default="", help="输出 ZIP 路径（默认 dist/<id>-<version>.zip）")
    pack_parser.set_defaults(func=cmd_pack)

    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (PluginValidationError, json.JSONDecodeError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
