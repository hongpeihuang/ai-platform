"""pytest 全局配置：在导入应用之前隔离测试数据目录与数据库。"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

# 必须在导入 app.* 之前设置环境变量，否则配置模块会读取开发环境的数据目录。
_TEST_ROOT = Path(tempfile.mkdtemp(prefix="ai-platform-test-"))
os.environ["PLATFORM_DATA_DIR"] = str(_TEST_ROOT / "data")
os.environ["DATABASE_URL"] = f"sqlite:///{(_TEST_ROOT / 'data' / 'test.db').as_posix()}"
os.environ["PLATFORM_ENV_FILE"] = str(_TEST_ROOT / "missing.env")
os.environ["PLATFORM_SECRET"] = "pytest-secret-key-not-for-production"
os.environ["DEEPSEEK_API_KEY"] = ""  # 强制演示模型为默认，避免依赖外网/密钥
os.environ["OLLAMA_MODEL"] = ""  # 测试不种子化 Ollama 模型，避免本地环境差异
os.environ["CORS_ORIGINS"] = "http://127.0.0.1:5173"


@pytest.fixture(scope="session")
def client():
    """整个测试会话共用一个应用实例与 SQLite 测试库。"""
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


def _login(client, employee_no: str, password: str):
    response = client.post(
        "/api/auth/login", json={"employee_no": employee_no, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture(scope="session")
def admin_headers(client):
    return _login(client, "E0001", "Admin@123")


@pytest.fixture(scope="session")
def content_headers(client):
    return _login(client, "E0002", "Admin@123")


@pytest.fixture(scope="session")
def user_headers(client):
    return _login(client, "E1001", "User@123")
