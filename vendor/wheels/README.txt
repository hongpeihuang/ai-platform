本目录为 Windows x64 + Python 3.15（3.15.3 验证）的运行时依赖离线轮子，对应 backend/requirements.txt，共 21 个，约 10.3MB。

主要版本（2026-12-23）：
- fastapi 0.168.4 / starlette 1.11.2
- sqlalchemy 2.1.10
- pydantic 2.14.4 / pydantic-core 2.50.5
- uvicorn 0.58.0
- httpx 0.29.0
- python-docx 1.2.0 / lxml 6.2.1
- python-multipart 0.0.37

使用说明：
- 启动脚本 scripts/deploy.py 会优先用本目录离线安装（pip --no-index --find-links vendor/wheels）。
- 离线轮子与 OS / CPU 架构 / Python 版本绑定；本项目要求 Python 3.15+，其它平台（如 Linux）需准备对应平台的轮子。
- 需要更新依赖时，在联网且与目标机同系统、同 Python 版本的环境中执行：
    py -3.15 -m pip download --only-binary=:all: -r backend\requirements.txt -d vendor\wheels
  然后重新导出迁移包。
- 测试依赖（pytest、httpx2）不包含在运行时轮子中，仅开发机需要；目标机运行平台无需安装。
