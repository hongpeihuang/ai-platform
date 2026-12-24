"""应用配置。

设计目标：所有可变配置来自环境变量或项目根目录 .env，
所有路径默认相对项目根目录，方便整目录打包迁移。
"""
from __future__ import annotations

import os
from pathlib import Path

# backend/app/config.py -> backend/app -> backend -> 项目根目录
PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"


def _load_env_file(path: Path) -> None:
    """极简 .env 加载器，避免额外依赖。

    规则：KEY=VALUE，一行一条；忽略空行和 # 开头的注释；已存在的系统环境变量优先。
    仅用于本地与常规部署，不影响容器环境变量注入。
    """
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


# .env 从项目根目录读取；测试时使用 PLATFORM_ENV_FILE 指向临时文件即可隔离。
_ENV_FILE = Path(os.getenv("PLATFORM_ENV_FILE", str(PROJECT_ROOT / ".env")))
_load_env_file(_ENV_FILE)


def _resolve_path(value: str, default: str) -> Path:
    """把配置中的相对路径解析到项目根目录，保证迁移后不依赖绝对路径。"""
    raw = value or default
    path = Path(raw)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path.resolve()


APP_NAME = "企业 AI 工作台"
APP_VERSION = "0.1.0"

# 数据目录：SQLite 数据库、上传文件、生成产物都放在这里。
DATA_DIR = _resolve_path(os.getenv("PLATFORM_DATA_DIR", "./data"), "./data")
ARTIFACTS_DIR = DATA_DIR / "artifacts"
UPLOADS_DIR = DATA_DIR / "uploads"
ATTACHMENTS_DIR = DATA_DIR / "attachments"
PLUGINS_DIR = DATA_DIR / "plugins"
DATA_DIR.mkdir(parents=True, exist_ok=True)
ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
ATTACHMENTS_DIR.mkdir(parents=True, exist_ok=True)
PLUGINS_DIR.mkdir(parents=True, exist_ok=True)

# 数据库：默认 SQLite，便于零运维迁移；上线扩容可改 DATABASE_URL 使用 PostgreSQL。
DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{(DATA_DIR / 'platform.db').as_posix()}"
IS_SQLITE = DATABASE_URL.startswith("sqlite")

# 登录令牌
PLATFORM_SECRET = os.getenv("PLATFORM_SECRET", "dev-secret-change-me")
ACCESS_TOKEN_EXPIRE_DAYS = int(os.getenv("ACCESS_TOKEN_EXPIRE_DAYS", "7"))

# 服务监听（供启动脚本与 Docker 读取；应用本身不直接绑定端口）
PLATFORM_HOST = os.getenv("PLATFORM_HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8000"))

# 前端构建产物目录，由 FastAPI 同源托管，迁移后无需 Node 环境即可访问。
FRONTEND_DIST = _resolve_path(os.getenv("FRONTEND_DIST", "./frontend/dist"), "./frontend/dist")

# 运行参数
CONTEXT_MESSAGE_LIMIT = max(4, int(os.getenv("CONTEXT_MESSAGE_LIMIT", "40")))
JOB_WORKERS = max(1, int(os.getenv("JOB_WORKERS", "4")))
MAX_UPLOAD_MB = max(1, int(os.getenv("MAX_UPLOAD_MB", "10")))
MAX_IMAGE_MB = max(1, int(os.getenv("MAX_IMAGE_MB", "10")))
MAX_IMAGES_PER_MESSAGE = max(1, min(8, int(os.getenv("MAX_IMAGES_PER_MESSAGE", "4"))))
CORS_ORIGINS = [
    item.strip()
    for item in os.getenv("CORS_ORIGINS", "http://127.0.0.1:5173,http://localhost:5173").split(",")
    if item.strip()
]

# 业务常量
DEFAULT_RETENTION_DAYS = 180
ALLOWED_RETENTION_DAYS = (30, 90, 180)
ROLE_LABELS = {
    "user": "用户",
    "content_admin": "内容管理员",
    "platform_admin": "平台管理员",
}
BUILTIN_SKILL_KINDS = ("builtin_document", "builtin_analysis", "builtin_query")
EXECUTABLE_SKILL_KINDS = BUILTIN_SKILL_KINDS + ("plugin",)
SKILL_KIND_LABELS = {
    "builtin_document": "文档生成",
    "builtin_analysis": "数据分析",
    "builtin_query": "业务查询",
    "markdown": "文本技能",
    "plugin": "技能插件",
}
