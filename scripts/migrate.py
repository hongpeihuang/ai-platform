#!/usr/bin/env python3
"""企业 AI 工作台 · 绿色迁移包导出工具。

用法（在项目根目录）：
    python scripts/migrate.py export [--output 路径] [--exclude-secrets]
    python scripts/migrate.py inspect 迁移包.zip

产物是一个自包含 ZIP：包含源码、已构建前端、依赖清单、脚本、文档、.env（默认）与 data 数据快照。
目标机器解压后直接运行 start.cmd / start.ps1 / start.sh 即可，无需重新下载前端、无需重新配置。
注意：ZIP 默认包含 .env（可能含有模型 API Key）与数据库，请通过安全渠道传输与保管。
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))
from deploy import ENV_FILE, ENV_TEMPLATE, read_env_file  # noqa: E402

ARCHIVE_ROOT = "ai-platform"
APP_VERSION = "0.1.0"

# 遍历项目时跳过的目录（data 目录单独快照、.env 单独处理）
SKIP_DIR_NAMES = {
    ".git",
    ".venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".tmp",
    "migration",
    ".vite",
    "dist-out",
}
SKIP_FILE_NAMES = {".env", ".DS_Store"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".log"}
# pip 的临时解包/下载目录（失败或中断的重试可能遗留），不属于项目文件
# pip 临时目录、pytest 临时目录（测试隔离时可能在 cwd 生成的 ai-platform-test-* / pytest-of-*）
SKIP_DIR_PREFIXES = (
    "pip-unpack-",
    "pip-download-",
    "pip-req-tracker-",
    "ai-platform-test-",
    "pytest-of-",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_bool(value: str) -> bool:
    return value.strip().lower() in ("1", "true", "yes", "on")


def _env_text_with_data_override(original: str) -> str:
    """导出包内统一使用 ./data，并清空自定义 DATABASE_URL（SQLite 快照写入 data/platform.db）。"""
    lines = original.splitlines()
    result: List[str] = []
    found_data = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("PLATFORM_DATA_DIR="):
            result.append("PLATFORM_DATA_DIR=./data")
            found_data = True
        elif stripped.startswith("DATABASE_URL="):
            # 注释掉原数据库连接串，避免迁移后仍连接旧机器/旧路径
            result.append("# 迁移包已禁用原 DATABASE_URL，使用 data/platform.db（SQLite）")
        else:
            result.append(line)
    if not found_data:
        result.insert(0, "PLATFORM_DATA_DIR=./data")
    return "\n".join(result) + "\n"


def _build_env_for_export() -> str:
    """读取当前 .env；若不存在则从模板生成（写入临时文本，不修改当前 .env）。"""
    if ENV_FILE.is_file():
        return _env_text_with_data_override(ENV_FILE.read_text(encoding="utf-8"))
    template = ENV_TEMPLATE.read_text(encoding="utf-8")
    template = template.replace(
        "PLATFORM_SECRET=please-change-me-to-a-long-random-string",
        "PLATFORM_SECRET=" + secrets.token_hex(32),
    )
    return _env_text_with_data_override(template)


def _resolve_sqlite_path(env_map: Dict[str, str]) -> Tuple[Optional[Path], Optional[str]]:
    """返回（SQLite 数据库路径, 错误信息）。PostgreSQL 等外部数据库不能自动打包。"""
    database_url = (os.environ.get("DATABASE_URL") or env_map.get("DATABASE_URL") or "").strip()
    data_setting = os.environ.get("PLATFORM_DATA_DIR") or env_map.get("PLATFORM_DATA_DIR") or "./data"
    data_dir = Path(data_setting)
    if not data_dir.is_absolute():
        data_dir = (PROJECT_ROOT / data_dir).resolve()
    if database_url and not database_url.startswith("sqlite"):
        return None, (
            "检测到 DATABASE_URL 不是 SQLite。自动迁移包目前只打包 SQLite 数据；"
            "使用 PostgreSQL 时请用 pg_dump 备份数据库，迁移时只需携带本包代码/.env，并在新环境恢复数据库。"
        )
    db_path: Optional[Path] = None
    if database_url.startswith("sqlite:///"):
        raw = database_url[len("sqlite:///"):]
        if raw and raw != ":memory:":
            candidate = Path(raw)
            db_path = candidate if candidate.is_absolute() else (PROJECT_ROOT / candidate).resolve()
    if db_path is None:
        db_path = data_dir / "platform.db"
    return db_path, None


def _snapshot_sqlite(source: Path, target: Path) -> int:
    """用 SQLite backup API 生成一致性快照，返回数据文件字节数。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    source_connection = sqlite3.connect(str(source), timeout=15)
    target_connection = sqlite3.connect(str(target))
    try:
        source_connection.backup(target_connection)
    finally:
        target_connection.close()
        source_connection.close()
    return target.stat().st_size


def _iter_project_files() -> List[Path]:
    """遍历需要打进迁移包的项目文件，排除运行产物/依赖/缓存。"""
    files: List[Path] = []
    root_resolved = PROJECT_ROOT.resolve()
    for current_dir, dir_names, file_names in os.walk(root_resolved):
        current = Path(current_dir)
        relative = current.relative_to(root_resolved)
        # 顶层 data 目录单独快照；其他目录照常打包；始终跳过 pip 临时目录
        dir_names[:] = [
            name for name in dir_names
            if name not in SKIP_DIR_NAMES
            and not name.startswith(SKIP_DIR_PREFIXES)
            and not name.startswith(".venv")  # .venv / .venv315 / .venv39-backup 等虚拟环境均不打包
        ]
        if relative == Path("."):
            dir_names[:] = [name for name in dir_names if name != "data"]
        for file_name in file_names:
            if file_name in SKIP_FILE_NAMES or Path(file_name).suffix.lower() in SKIP_SUFFIXES:
                continue
            # 排除导出到项目内的历史迁移包/临时文件
            if file_name.startswith("ai-platform-migration-") and file_name.endswith(".zip"):
                continue
            files.append(current / file_name)
    return sorted(files)


def _download_wheelhouse(destination: Path) -> Tuple[bool, str, int]:
    """下载当前平台/Python 版本的依赖轮子，供目标机器离线安装。

    返回（是否成功, 说明, 轮子数量）。跨操作系统或 Python 版本不一致时离线轮子可能不可用，
    启动脚本会自动回退到联网安装，因此失败不影响迁移包本身。
    """
    requirements = PROJECT_ROOT / "backend" / "requirements.txt"
    offline_python = PROJECT_ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python_path = str(offline_python) if offline_python.is_file() else sys.executable
    command = [
        python_path,
        "-m",
        "pip",
        "download",
        "--only-binary=:all:",
        "--disable-pip-version-check",
        "--timeout",
        "20",
        "--retries",
        "0",
        "--dest",
        str(destination),
        "-r",
        str(requirements),
    ]
    env = os.environ.copy()
    env.setdefault("PIP_DISABLE_PIP_VERSION_CHECK", "1")
    # 默认先走清华镜像（国内通常更快且不易卡住），失败后再回退官方源；
    # 若运维已设置 PIP_INDEX_URL，则只使用其指定的索引，避免绕过企业源策略。
    if os.environ.get("PIP_INDEX_URL"):
        attempts = [("用户指定的 PIP_INDEX_URL", command)]
    else:
        mirror_command = command[:5] + ["-i", "https://pypi.tuna.tsinghua.edu.cn/simple"] + command[5:]
        attempts = [("清华镜像", mirror_command), ("官方 PyPI", command)]
    last_error = ""
    for label, attempt in attempts:
        try:
            # 在临时目录内执行，避免 pip 失败时在项目根目录留下 pip-unpack-* 等临时目录
            completed = subprocess.run(
                attempt, cwd=str(destination), env=env, capture_output=True, text=True, timeout=120
            )
        except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
            last_error = f"{label}：{exc}"
            continue
        if completed.returncode == 0:
            wheels = list(destination.glob("*.whl"))
            if wheels:
                return True, "已下载当前平台离线依赖轮子；跨系统迁移时会自动回退在线安装。", len(wheels)
            last_error = f"{label}：未得到任何轮子文件"
            continue
        output = (completed.stderr or completed.stdout or "").strip().splitlines()
        last_error = f"{label}：{(output[-1] if output else '下载失败')[:200]}"
        # 清理本次失败尝试可能留下的半成品
        for leftover in destination.glob("*"):
            try:
                leftover.unlink()
            except OSError:
                pass
    return False, f"离线轮子下载失败（{last_error}）", 0


def _add_bytes(zf: zipfile.ZipFile, arcname: str, data: bytes) -> None:
    info = zipfile.ZipInfo(arcname, date_time=time.localtime()[:6])
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    zf.writestr(info, data)


def _add_file(zf: zipfile.ZipFile, source: Path, arcname: str) -> None:
    zf.write(source, arcname)


def command_export(args) -> int:
    if not (PROJECT_ROOT / "backend" / "app" / "main.py").is_file():
        print("错误：未找到 backend/app/main.py，请在完整的项目目录中执行。", file=sys.stderr)
        return 1
    if not (PROJECT_ROOT / "frontend" / "dist" / "index.html").is_file():
        print(
            "错误：缺少 frontend/dist/index.html。请先运行 start 脚本（会自动构建前端），"
            "或在 frontend 目录执行 npm install && npm run build 后重试。",
            file=sys.stderr,
        )
        return 1

    env_map = read_env_file(ENV_FILE)
    db_path, db_error = _resolve_sqlite_path(env_map)
    if db_error:
        print(f"错误：{db_error}", file=sys.stderr)
        return 1
    data_setting = os.environ.get("PLATFORM_DATA_DIR") or env_map.get("PLATFORM_DATA_DIR") or "./data"
    data_dir = Path(data_setting)
    if not data_dir.is_absolute():
        data_dir = (PROJECT_ROOT / data_dir).resolve()

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    default_output = PROJECT_ROOT / "migration" / f"ai-platform-migration-{timestamp}.zip"
    output_path = Path(args.output).expanduser() if args.output else default_output
    if not output_path.is_absolute():
        output_path = (PROJECT_ROOT / output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        print(f"错误：输出文件已存在：{output_path}", file=sys.stderr)
        return 1

    warnings: List[str] = []
    files = _iter_project_files()
    # 安全检查：绝不把根目录 .env 误加入通用文件列表
    files = [path for path in files if path.resolve() != ENV_FILE.resolve()]

    with tempfile.TemporaryDirectory(prefix="ai-platform-migration-") as temp_dir:
        temp_data = Path(temp_dir) / "data"
        temp_data.mkdir(parents=True, exist_ok=True)
        database_snapshot_ok = False
        database_size = 0
        if db_path is not None and db_path.is_file():
            try:
                database_size = _snapshot_sqlite(db_path, temp_data / "platform.db")
                database_snapshot_ok = True
            except Exception as exc:  # noqa: BLE001
                print(f"错误：SQLite 数据库快照失败：{exc}", file=sys.stderr)
                return 1
        else:
            warnings.append(
                f"未找到 SQLite 数据库文件（{db_path}）。迁移包不包含业务数据，目标机器首次启动会重新初始化演示数据。"
            )

        # 复制 data 下除数据库及其 WAL/SHM 之外的附件与产物
        copied_data_files = 0
        if data_dir.is_dir():
            db_resolved = db_path.resolve() if db_path is not None else None
            for current_dir, dir_names, file_names in os.walk(data_dir):
                # 插件执行产生的 __pycache__ / 临时工作目录不进入迁移包
                dir_names[:] = [
                    name for name in dir_names if name not in ("__pycache__", "plugin_work")
                ]
                for file_name in file_names:
                    source = (Path(current_dir) / file_name).resolve()
                    if file_name.endswith((".db-wal", ".db-shm", ".db-journal")):
                        continue
                    if file_name.endswith((".pyc", ".pyo")):
                        continue
                    if db_resolved is not None and source == db_resolved:
                        continue
                    try:
                        relative = source.relative_to(data_dir.resolve())
                    except ValueError:
                        continue
                    if args.exclude_secrets and "secret" in relative.parts:
                        continue
                    target = temp_data / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
                    copied_data_files += 1
        else:
            warnings.append(f"数据目录不存在：{data_dir}。")

        # 离线依赖轮子：优先复用项目内已有 vendor/wheels，否则尝试下载当前平台轮子
        wheel_files: List[Path] = []
        wheels_source_dir: Optional[Path] = None
        wheel_note = ""
        existing_wheels = PROJECT_ROOT / "vendor" / "wheels"
        if not args.no_wheels:
            if existing_wheels.is_dir() and any(existing_wheels.glob("*.whl")):
                wheel_files = sorted(existing_wheels.glob("*.whl"))
                wheels_source_dir = existing_wheels
                wheel_note = "复用项目内 vendor/wheels（随通用文件一并打包）"
            else:
                wheel_temp = Path(temp_dir) / "wheels"
                wheel_temp.mkdir(parents=True, exist_ok=True)
                log_prefix = "正在准备离线依赖轮子（约 20–60 秒）……"
                print(log_prefix, flush=True)
                success, wheel_note, wheel_count = _download_wheelhouse(wheel_temp)
                if success:
                    wheel_files = sorted(wheel_temp.glob("*.whl"))
                    wheels_source_dir = wheel_temp
                else:
                    warnings.append(wheel_note + "；目标机器将在首次启动时联网安装依赖。")
                    wheel_note = ""
        else:
            wheel_note = "已按 --no-wheels 跳过离线轮子"

        included_env = False
        manifest: Dict[str, object] = {
            "format": 1,
            "app_version": APP_VERSION,
            "exported_at": _utc_now(),
            "application": "企业 AI 工作台",
            "secrets_included": not args.exclude_secrets,
            "database": {
                "type": "sqlite" if database_snapshot_ok else "none",
                "snapshot_included": database_snapshot_ok,
                "snapshot_bytes": database_size,
            },
            "data_files_copied": copied_data_files,
            "offline_wheels": {
                "included": bool(wheel_files),
                "count": len(wheel_files),
                "platform": sys.platform,
                "python": sys.version.split()[0],
                "note": wheel_note,
            },
            "warnings": warnings,
            "usage": "解压后运行 start.cmd（Windows）或 bash start.sh（Linux/macOS），详见 docs/02-部署与迁移手册.md",
        }

        with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for source in files:
                try:
                    relative = source.resolve().relative_to(PROJECT_ROOT.resolve())
                except ValueError:
                    continue
                _add_file(zf, source, f"{ARCHIVE_ROOT}/{relative.as_posix()}")
            # 下载到临时目录的离线轮子（项目内已有轮子时已随通用文件打包，不重复添加）
            if wheel_files and wheels_source_dir is not None and wheels_source_dir != existing_wheels:
                for wheel in wheel_files:
                    _add_file(zf, wheel, f"{ARCHIVE_ROOT}/vendor/wheels/{wheel.name}")
            # 数据快照与文件
            for current_dir, _dir_names, file_names in os.walk(temp_data):
                for file_name in file_names:
                    source = Path(current_dir) / file_name
                    relative = source.relative_to(temp_data).as_posix()
                    arcname = f"{ARCHIVE_ROOT}/data/{relative}"
                    _add_file(zf, source, arcname)
            if not args.exclude_secrets:
                _add_bytes(zf, f"{ARCHIVE_ROOT}/.env", _build_env_for_export().encode("utf-8"))
                included_env = True
            else:
                warnings.append("已按 --exclude-secrets 排除 .env；目标机首次启动会生成新密钥，模型 API Key 需重新配置。")
            manifest["secrets_included"] = included_env
            _add_bytes(
                zf,
                f"{ARCHIVE_ROOT}/MIGRATION_MANIFEST.json",
                json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
            )

    # 基本校验：确保迁移运行时必需文件存在
    try:
        with zipfile.ZipFile(output_path) as zf:
            names = set(zf.namelist())
            required = [
                f"{ARCHIVE_ROOT}/start.cmd",
                f"{ARCHIVE_ROOT}/start.ps1",
                f"{ARCHIVE_ROOT}/start.sh",
                f"{ARCHIVE_ROOT}/backend/app/main.py",
                f"{ARCHIVE_ROOT}/frontend/dist/index.html",
                f"{ARCHIVE_ROOT}/scripts/deploy.py",
                f"{ARCHIVE_ROOT}/docs/02-部署与迁移手册.md",
            ]
            missing = [item for item in required if item not in names]
            if missing:
                raise RuntimeError("迁移包缺少必需文件：" + "、".join(missing))
    except Exception as exc:  # noqa: BLE001
        print(f"校验迁移包失败：{exc}", file=sys.stderr)
        try:
            output_path.unlink(missing_ok=True)
        except OSError:
            pass
        return 1

    size_mb = output_path.stat().st_size / (1024 * 1024)
    print("迁移包导出成功：" + str(output_path))
    print(f"大小：{size_mb:.2f} MB；项目文件 {len(files)} 个；data 附件 {copied_data_files} 个；数据库快照：{'包含' if database_snapshot_ok else '不包含'}")
    print(f"离线依赖轮子：{len(wheel_files)} 个" + ("（已打包）" if wheel_files else "（未打包，目标机需联网安装依赖）"))
    print(f".env 是否包含：{'是（含密钥，请安全传输）' if included_env else '否（目标机需重新配置模型密钥）'}")
    for warning in warnings:
        print("提示：" + warning)
    print("下一步：把 ZIP 复制到目标机器 → 解压 → 运行 start.cmd / start.ps1 / start.sh。")
    return 0


def command_inspect(args) -> int:
    archive = Path(args.archive).expanduser()
    if not archive.is_absolute():
        archive = (Path.cwd() / archive).resolve()
    if not archive.is_file():
        print(f"错误：找不到迁移包 {archive}", file=sys.stderr)
        return 1
    try:
        with zipfile.ZipFile(archive) as zf:
            names = zf.namelist()
            manifest_name = f"{ARCHIVE_ROOT}/MIGRATION_MANIFEST.json"
            manifest = json.loads(zf.read(manifest_name).decode("utf-8")) if manifest_name in names else {}
            required = [
                f"{ARCHIVE_ROOT}/start.cmd",
                f"{ARCHIVE_ROOT}/backend/app/main.py",
                f"{ARCHIVE_ROOT}/frontend/dist/index.html",
                f"{ARCHIVE_ROOT}/scripts/deploy.py",
            ]
            missing = [item for item in required if item not in names]
            has_env = f"{ARCHIVE_ROOT}/.env" in names
            has_db = f"{ARCHIVE_ROOT}/data/platform.db" in names
    except zipfile.BadZipFile:
        print("错误：不是有效的 ZIP 文件。", file=sys.stderr)
        return 1
    print(f"迁移包：{archive}")
    print(f"大小：{archive.stat().st_size / (1024 * 1024):.2f} MB；条目数：{len(names)}")
    print(f"含 .env：{'是' if has_env else '否'}；含数据库快照：{'是' if has_db else '否'}")
    if manifest:
        print("清单：" + json.dumps(manifest, ensure_ascii=False, indent=2))
    if missing:
        print("错误：缺少必需文件：" + "、".join(missing), file=sys.stderr)
        return 1
    print("校验通过：可以在目标机器解压并运行启动脚本。")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="企业 AI 工作台迁移包工具")
    subparsers = parser.add_subparsers(dest="command", required=True)
    export_parser = subparsers.add_parser("export", help="导出绿色迁移包（zip）")
    export_parser.add_argument("--output", default="", help="输出 zip 路径（默认 migration/ai-platform-migration-时间戳.zip）")
    export_parser.add_argument("--exclude-secrets", action="store_true", help="不打包 .env（数据库快照仍会包含）")
    export_parser.add_argument("--no-wheels", action="store_true", help="不打包离线依赖轮子（减小体积，目标机首次启动需联网安装）")
    export_parser.set_defaults(func=command_export)
    inspect_parser = subparsers.add_parser("inspect", help="检查迁移包完整性")
    inspect_parser.add_argument("archive", help="迁移包 zip 路径")
    inspect_parser.set_defaults(func=command_inspect)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
