"""FastAPI 应用入口。

启动流程：建表 → 修复上次中断的任务/消息 → 写入种子数据 → 清理到期会话 → 启动保留期清理循环。
生产部署时由 FastAPI 同源托管 frontend/dist，因此只需要运行这一个 Python 服务即可访问平台。
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import (
    APP_NAME,
    APP_VERSION,
    CORS_ORIGINS,
    DATABASE_URL,
    FRONTEND_DIST,
    IS_SQLITE,
)
from .database import Base, SessionLocal, engine, migrate_schema
from .routers import (
    admin,
    agents,
    attachments,
    auth,
    chat,
    conversations,
    jobs,
    mcp,
    models,
    plugins,
    skills,
    usage,
)
from .seed import seed_all
from .services.job_queue import shutdown_jobs
from .services.maintenance import cleanup_expired_conversations, recover_interrupted_state, retention_loop
from .utils import to_iso, utcnow

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("ai_platform")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """应用生命周期：初始化数据库与后台清理任务，关闭时释放线程池。"""
    Base.metadata.create_all(bind=engine)
    migrate_schema()
    db = SessionLocal()
    try:
        recover_interrupted_state(db)
        seed_all(db)
        cleanup_expired_conversations(db)
    finally:
        db.close()
    retention_task = asyncio.create_task(retention_loop())
    logger.info("企业 AI 工作台已启动，数据库：%s", "SQLite" if IS_SQLITE else "PostgreSQL")
    try:
        yield
    finally:
        retention_task.cancel()
        try:
            await retention_task
        except asyncio.CancelledError:
            pass
        shutdown_jobs()


app = FastAPI(
    title=APP_NAME,
    version=APP_VERSION,
    description="企业 AI 工作台 MVP：账号、智能体、技能任务、流式对话、用量与 MCP 服务登记。",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
)

# 允许开发环境 Vite（5173）跨域访问；生产同源部署时 CORS 实际不生效于同源请求。
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS or ["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_request: Request, exc: RequestValidationError):
    """把 Pydantic 校验错误统一转换为中文可读的 detail 字符串，便于前端直接展示。"""
    parts = []
    for error in exc.errors()[:5]:
        location = ".".join(str(item) for item in error.get("loc", []) if item not in ("body", "query"))
        parts.append(f"{location or '请求'}：{error.get('msg', '格式不正确')}")
    return JSONResponse(status_code=422, content={"detail": "请求参数校验失败：" + "；".join(parts)})


@app.exception_handler(HTTPException)
async def http_exception_handler(_request: Request, exc: HTTPException):
    """保持 FastAPI 默认结构，同时确保 detail 永远是字符串。"""
    detail = exc.detail if isinstance(exc.detail, str) else "请求处理失败"
    return JSONResponse(status_code=exc.status_code, content={"detail": detail}, headers=exc.headers)


@app.get("/api/health", tags=["系统"], summary="健康检查（无需登录）")
def health():
    """供启动脚本、负载均衡和迁移后验收使用。"""
    return {
        "status": "ok",
        "version": APP_VERSION,
        "database": "sqlite" if IS_SQLITE else "postgresql",
        "database_url_scheme": DATABASE_URL.split(":", 1)[0],
        "time": to_iso(utcnow()),
    }


for module in (
    auth,
    agents,
    skills,
    jobs,
    models,
    mcp,
    usage,
    admin,
    conversations,
    chat,
    attachments,
    plugins,
):
    app.include_router(module.router)


# ---------------------------------------------------------------------------
# 前端静态文件（同源托管，免去单独部署 Nginx；迁移时无需 Node 运行时）
# ---------------------------------------------------------------------------
_dist = Path(FRONTEND_DIST)
_index_file = _dist / "index.html"
if (_dist / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(_dist / "assets")), name="frontend-assets")


@app.get("/{full_path:path}", include_in_schema=False)
async def serve_frontend(full_path: str):
    """SPA 回退：静态文件优先，其余非 /api 路径返回 index.html 交给 Vue Router。"""
    if full_path.startswith("api/") or full_path == "api":
        raise HTTPException(status_code=404, detail="接口不存在")
    if not _index_file.is_file():
        return JSONResponse(
            status_code=200,
            content={
                "name": APP_NAME,
                "version": APP_VERSION,
                "message": "后端已启动，但前端尚未构建。请先执行 frontend 下的 npm run build，或查看 README 使用一键启动脚本。",
                "api_docs": "/api/docs",
            },
        )
    if full_path:
        candidate = (_dist / full_path).resolve()
        try:
            candidate.relative_to(_dist.resolve())
        except ValueError:
            raise HTTPException(status_code=404, detail="文件不存在")
        if candidate.is_file():
            return FileResponse(str(candidate))
    return FileResponse(str(_index_file))


if __name__ == "__main__":  # 便于直接 python -m app.main 调试（推荐使用一键启动脚本）
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=False)
