#!/usr/bin/env python3
"""企业 AI 工作台 · 本地一键安装 / 启动 / 自检脚本。

只依赖 Python 标准库（要求 Python 3.15+），由根目录 start.ps1 / start.cmd / start.sh 调用。
职责：
1. 首次运行自动生成 .env 与随机密钥；
2. 检查前端构建产物（缺失时尝试用 npm 构建）；
3. 创建/复用 .venv 并安装固定版本依赖（支持 vendor/wheels 离线安装与镜像回退）；
4. 启动 FastAPI（同源托管前端）并自动打开浏览器；
5. doctor 子命令用于部署后自检，不打印任何密钥。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Dict, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MIN_PYTHON = (3, 15)
BACKEND_DIR = PROJECT_ROOT / "backend"
FRONTEND_DIR = PROJECT_ROOT / "frontend"
VENV_DIR = PROJECT_ROOT / ".venv"
ENV_FILE = PROJECT_ROOT / ".env"
ENV_TEMPLATE = BACKEND_DIR / ".env.example"
REQUIREMENTS_FILE = BACKEND_DIR / "requirements.txt"
MIRROR_INDEX = "https://pypi.tuna.tsinghua.edu.cn/simple"


def log(message: str) -> None:
    print(f"[AI平台] {message}", flush=True)


def read_env_file(path: Path) -> Dict[str, str]:
    """读取 KEY=VALUE 形式的 .env；忽略注释与空行。"""
    values: Dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def ensure_env_file() -> None:
    """首次启动生成 .env，并把示例密钥替换为随机密钥。"""
    if not ENV_FILE.is_file():
        if not ENV_TEMPLATE.is_file():
            raise RuntimeError("缺少 backend/.env.example 模板，请确认项目文件完整（迁移包应包含 backend/.env.example）")
        template = ENV_TEMPLATE.read_text(encoding="utf-8")
        template = re.sub(
            r"^PLATFORM_SECRET=.*$",
            f"PLATFORM_SECRET={secrets.token_hex(32)}",
            template,
            flags=re.MULTILINE,
        )
        ENV_FILE.write_text(template, encoding="utf-8")
        log("已生成 .env（包含随机 PLATFORM_SECRET）。如需接入 DeepSeek，请编辑 .env 填写 DEEPSEEK_API_KEY。")
        return
    text = ENV_FILE.read_text(encoding="utf-8")
    updated = text
    if not re.search(r"^PLATFORM_SECRET=.+$", updated, flags=re.MULTILINE):
        updated += f"\nPLATFORM_SECRET={secrets.token_hex(32)}\n"
    elif re.search(r"^PLATFORM_SECRET=please-change-me-to-a-long-random-string\s*$", updated, flags=re.MULTILINE):
        updated = re.sub(
            r"^PLATFORM_SECRET=.*$",
            f"PLATFORM_SECRET={secrets.token_hex(32)}",
            updated,
            flags=re.MULTILINE,
        )
    if updated != text:
        ENV_FILE.write_text(updated, encoding="utf-8")
        log("已补全 .env 中的 PLATFORM_SECRET 随机密钥。")


def get_setting(env_map: Dict[str, str], key: str, default: str) -> str:
    """环境变量优先于 .env；空字符串视为未配置。"""
    value = os.environ.get(key)
    if value is not None and value.strip() != "":
        return value.strip()
    value = env_map.get(key, "")
    return value.strip() if value.strip() else default


def venv_python() -> Path:
    return VENV_DIR / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _run(command, cwd: Optional[Path] = None, env: Optional[Dict[str, str]] = None) -> bool:
    """运行子进程并实时输出；返回是否成功。"""
    log("执行：" + " ".join(str(part) for part in command))
    try:
        completed = subprocess.run(command, cwd=str(cwd or PROJECT_ROOT), env=env)
        return completed.returncode == 0
    except FileNotFoundError as exc:
        log(f"未找到可执行程序：{exc}")
        return False
    except KeyboardInterrupt:
        log("已取消。")
        raise


def ensure_venv() -> Path:
    """创建虚拟环境（若不存在），返回其 Python 解释器路径。"""
    python_path = venv_python()
    if python_path.is_file():
        return python_path
    log("首次运行：正在创建 Python 虚拟环境 .venv（不会污染系统 Python）……")
    if not _run([sys.executable, "-m", "venv", str(VENV_DIR)]):
        raise RuntimeError(
            "创建虚拟环境失败。Debian/Ubuntu 请先安装 python3-venv（例如 apt install python3-venv），然后重试。"
        )
    if not python_path.is_file():
        raise RuntimeError("虚拟环境创建后未找到 Python 解释器，请检查 Python 安装。")
    return python_path


def _requirements_digest() -> str:
    digest = hashlib.sha256()
    digest.update(REQUIREMENTS_FILE.read_bytes())
    digest.update(sys.version.encode("utf-8"))
    return digest.hexdigest()


def install_requirements(python_path: Path) -> None:
    """安装/更新依赖；requirements 未变化时跳过。提供离线轮子与镜像回退。"""
    marker = VENV_DIR / ".requirements.sha256"
    digest = _requirements_digest()
    if marker.is_file() and marker.read_text(encoding="utf-8").strip() == digest:
        log("Python 依赖已是最新，跳过安装。")
        return
    env = os.environ.copy()
    env.setdefault("PIP_DISABLE_PIP_VERSION_CHECK", "1")
    base_command = [str(python_path), "-m", "pip", "install", "--disable-pip-version-check", "--timeout", "30", "--retries", "1"]
    wheels = PROJECT_ROOT / "vendor" / "wheels"
    success = False
    if wheels.is_dir() and any(wheels.glob("*.whl")):
        log("发现 vendor/wheels 离线轮子，优先离线安装。")
        success = _run(base_command + ["--no-index", "--find-links", str(wheels), "-r", str(REQUIREMENTS_FILE)], env=env)
    if not success:
        log("正在安装后端依赖（首次安装约需 1–3 分钟，请保持网络畅通）……")
        # 如用户配置了 PIP_INDEX_URL，pip 会自动使用；否则先尝试官方源，失败后回退清华镜像。
        success = _run(base_command + ["--no-cache-dir", "-r", str(REQUIREMENTS_FILE)], env=env)
    if not success and not os.environ.get("PIP_INDEX_URL"):
        log("官方源安装失败，尝试清华镜像源重试……")
        success = _run(
            base_command + ["--no-cache-dir", "-i", MIRROR_INDEX, "-r", str(REQUIREMENTS_FILE)],
            env=env,
        )
    if not success:
        raise RuntimeError(
            "依赖安装失败。请检查网络，或设置 PIP_INDEX_URL（例如 https://pypi.tuna.tsinghua.edu.cn/simple）后重试；"
            "离线环境可使用 scripts/migrate.py 导出的带 vendor/wheels 的迁移包（需自行准备轮子）。"
        )
    verify = subprocess.run(
        [
            str(python_path),
            "-c",
            "import fastapi, uvicorn, sqlalchemy, pydantic, httpx, docx; print('依赖校验通过')",
        ],
        cwd=str(PROJECT_ROOT),
    )
    if verify.returncode != 0:
        raise RuntimeError("依赖安装完成但导入校验失败，请重新运行启动脚本。")
    marker.write_text(digest, encoding="utf-8")


def ensure_frontend_build() -> None:
    """确保 frontend/dist/index.html 存在；源码方式运行时尝试自动构建。"""
    index_file = FRONTEND_DIR / "dist" / "index.html"
    if index_file.is_file():
        return
    log("未找到前端构建产物，尝试自动构建（需要本机具备 Node.js/npm）……")
    npm = shutil.which("npm")
    if not npm:
        raise RuntimeError(
            "缺少 frontend/dist 且未找到 npm。请安装 Node.js 18+ 后运行一次 `npm install && npm run build`（在 frontend 目录），"
            "或使用已包含 dist 的迁移包。"
        )
    # 如果 npm 缓存目录不可写，回退到项目内缓存目录
    env = os.environ.copy()
    cache_dir = PROJECT_ROOT / ".tmp" / "npm-cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    env.setdefault("npm_config_cache", str(cache_dir))
    if not (FRONTEND_DIR / "node_modules").is_dir():
        if not _run([npm, "install", "--no-audit", "--no-fund"], cwd=FRONTEND_DIR, env=env):
            raise RuntimeError("前端依赖安装失败，请检查网络或 npm 配置。")
    if not _run([npm, "run", "build"], cwd=FRONTEND_DIR, env=env):
        raise RuntimeError("前端构建失败，请查看 frontend 构建日志。")
    if not index_file.is_file():
        raise RuntimeError("前端构建完成但仍未找到 frontend/dist/index.html。")
    log("前端构建完成。")


def prepare_environment() -> Tuple[Path, Dict[str, str]]:
    """依次完成 .env、前端产物、虚拟环境与依赖安装。"""
    ensure_env_file()
    env_map = read_env_file(ENV_FILE)
    ensure_frontend_build()
    python_path = ensure_venv()
    install_requirements(python_path)
    return python_path, env_map


def _port_is_free(host: str, port: int) -> bool:
    probe_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(1.0)
            return sock.connect_ex((probe_host, port)) != 0
    except OSError:
        return False


def _open_browser_when_ready(proc: subprocess.Popen, url: str, no_browser: bool) -> None:
    """后台线程：等待健康检查通过后打开浏览器（不阻塞服务进程）。"""
    if no_browser:
        return
    for _ in range(120):
        if proc.poll() is not None:
            return
        try:
            with urllib.request.urlopen(url + "/api/health", timeout=1.5) as response:
                if response.status == 200:
                    webbrowser.open(url)
                    return
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(0.5)


def command_start(args) -> int:
    python_path, env_map = prepare_environment()
    host = (args.host or get_setting(env_map, "PLATFORM_HOST", "127.0.0.1")).strip()
    port_text = str(args.port) if args.port else get_setting(env_map, "PORT", "8000")
    try:
        port = int(port_text)
    except ValueError:
        log(f"端口配置无效：{port_text}")
        return 1
    if not _port_is_free(host, port):
        log(f"端口 {port} 已被占用。可通过 start.ps1 -Port 8010 或设置 .env 的 PORT 更换端口后重试。")
        return 1

    display_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{display_host}:{port}"
    command = [
        str(python_path),
        "-m",
        "uvicorn",
        "app.main:app",
        "--app-dir",
        str(BACKEND_DIR),
        "--host",
        host,
        "--port",
        str(port),
    ]
    log(f"正在启动：{url}")
    log("首次启动会初始化数据库与演示账号。按 Ctrl+C 可停止服务。")
    proc = subprocess.Popen(command, cwd=str(PROJECT_ROOT))
    threading.Thread(
        target=_open_browser_when_ready,
        args=(proc, url, bool(args.no_browser)),
        daemon=True,
    ).start()
    try:
        return proc.wait()
    except KeyboardInterrupt:
        log("正在停止服务……")
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        return 0


def command_setup(_args) -> int:
    python_path, env_map = prepare_environment()
    data_dir = get_setting(env_map, "PLATFORM_DATA_DIR", "./data")
    log("初始化/依赖安装完成。")
    log(f"虚拟环境：{python_path}")
    log(f"数据目录：{data_dir}（相对项目根目录）")
    log("现在可以运行 start 脚本启动平台。")
    return 0


def command_doctor(_args) -> int:
    """部署后自检：只输出配置与状态，不打印任何密钥内容。"""
    ok = True
    log(f"Python：{sys.version.split()[0]}（要求 >= 3.15）")
    if sys.version_info < MIN_PYTHON:
        ok = False
        log("  ✗ Python 版本过低：当前项目依赖最新 FastAPI/SQLAlchemy/Pydantic，需要 Python 3.15+")
    if ENV_FILE.is_file():
        env_map = read_env_file(ENV_FILE)
        log(f".env：存在；PLATFORM_SECRET 已配置={bool(env_map.get('PLATFORM_SECRET'))}；DEEPSEEK_API_KEY 已配置={bool(env_map.get('DEEPSEEK_API_KEY'))}")
    else:
        env_map = {}
        ok = False
        log(".env：不存在（首次运行 start 脚本会自动生成）")
    data_setting = get_setting(env_map, "PLATFORM_DATA_DIR", "./data")
    data_dir = (PROJECT_ROOT / data_setting).resolve() if not Path(data_setting).is_absolute() else Path(data_setting)
    log(f"数据目录：{data_dir}；数据库文件存在={(data_dir / 'platform.db').is_file()}")
    dist = FRONTEND_DIR / "dist" / "index.html"
    log(f"前端产物 frontend/dist/index.html：{'存在' if dist.is_file() else '缺失（start 时会尝试构建）'}")
    if not dist.is_file():
        ok = False
    python_path = venv_python()
    if python_path.is_file():
        result = subprocess.run(
            [str(python_path), "-c", "import fastapi, sqlalchemy, pydantic, docx, httpx; print('ok')"],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
        )
        log(f"虚拟环境依赖：{'完整' if result.returncode == 0 else '缺失（请运行 start 自动安装）'}")
        if result.returncode != 0:
            ok = False
    else:
        ok = False
        log("虚拟环境：不存在（运行 start 自动创建）")
    host = get_setting(env_map, "PLATFORM_HOST", "127.0.0.1")
    port = get_setting(env_map, "PORT", "8000")
    try:
        log(f"端口 {port}（{host}）当前{'可用' if _port_is_free(host, int(port)) else '被占用'}")
    except ValueError:
        log("端口配置无效")
        ok = False
    log("自检通过：可以启动。" if ok else "自检发现待处理项，请按以上提示执行 start 脚本或修正配置。")
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="企业 AI 工作台一键部署/启动工具")
    subparsers = parser.add_subparsers(dest="command", required=True)
    start_parser = subparsers.add_parser("start", help="安装并启动平台")
    start_parser.add_argument("--host", default="", help="监听地址（默认读取 .env 的 PLATFORM_HOST）")
    start_parser.add_argument("--port", type=int, default=0, help="监听端口（默认读取 .env 的 PORT=8000）")
    start_parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    start_parser.set_defaults(func=command_start)
    setup_parser = subparsers.add_parser("setup", help="只做初始化与依赖安装，不启动")
    setup_parser.set_defaults(func=command_setup)
    doctor_parser = subparsers.add_parser("doctor", help="部署环境自检（不打印密钥）")
    doctor_parser.set_defaults(func=command_doctor)
    return parser


def main(argv=None) -> int:
    if sys.version_info < MIN_PYTHON:
        print("需要 Python 3.15 或更高版本（当前最新稳定版为 3.15.3）。", file=sys.stderr)
        return 2
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except RuntimeError as exc:
        log(f"启动失败：{exc}")
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
