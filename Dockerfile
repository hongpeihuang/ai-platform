# 企业 AI 工作台 Docker 镜像（多阶段构建）
# 阶段一：使用 Node 26 LTS 构建 Vue 前端静态文件
FROM node:26-alpine AS frontend-build
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# 阶段二：Python 3.15 运行环境，仅包含后端与已构建前端
FROM python:3.15-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLATFORM_DATA_DIR=/app/data \
    PLATFORM_HOST=0.0.0.0 \
    PORT=8000 \
    FRONTEND_DIST=/app/frontend/dist
WORKDIR /app

# 依赖单独安装以利用镜像层缓存
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

# 源码与前端产物
COPY backend /app/backend
COPY --from=frontend-build /src/frontend/dist /app/frontend/dist
COPY docs /app/docs
COPY samples /app/samples
COPY README.md /app/README.md

# 数据卷：SQLite 数据库、上传文件、生成产物
RUN mkdir -p /app/data
VOLUME ["/app/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--app-dir", "/app/backend", "--host", "0.0.0.0", "--port", "8000"]
