"""多模态（图片输入）端到端测试。

覆盖：
- 附件上传/鉴权读取/格式校验；
- 模型 supports_vision 能力标记（DeepSeek Flash=true、Pro=false、Mock=true）；
- Mock 演示模型接收图片、SSE、历史消息附件与用量估算；
- 非视觉模型的图片请求拦截；
- 假 OpenAI 兼容视觉服务：验证真正发给模型的 OpenAI 多模态 content blocks 与历史携带。
"""
from __future__ import annotations

import base64
import json
import struct
import threading
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


def _make_png(width: int = 2, height: int = 2) -> bytes:
    """用标准库生成一个合法的小 PNG，避免依赖外部图片。"""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + b"\xff\x00\x00" * width for _ in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _parse_sse(text: str):
    events = []
    name = None
    data_lines = []

    def flush():
        nonlocal name, data_lines
        if name:
            events.append((name, json.loads("\n".join(data_lines))))
        name = None
        data_lines = []

    for raw in text.splitlines():
        if raw == "":
            flush()
        elif raw.startswith("event:"):
            name = raw.split(":", 1)[1].strip()
        elif raw.startswith("data:"):
            data_lines.append(raw.split(":", 1)[1].strip())
    flush()
    return events


class _FakeVisionHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    requests = []
    model_name = "fake-vision-model"

    def log_message(self, format, *args):  # noqa: A002
        pass

    def _send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        if self.path.endswith("/models"):
            self._send_json({"object": "list", "data": [{"id": self.model_name}]})
        else:
            self._send_json({"error": "not found"}, status=404)

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).requests.append(payload)
        chunks = [
            {"choices": [{"index": 0, "delta": {"role": "assistant", "content": "我看到了图片。"}}]},
            {"choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25}},
        ]
        raw = "".join(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
        body = raw.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def fake_vision():
    _FakeVisionHandler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeVisionHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    finally:
        server.shutdown()
        server.server_close()


def _upload_image(client, headers, name="pixel.png"):
    return client.post(
        "/api/attachments",
        headers=headers,
        files={"file": (name, _make_png(), "image/png")},
    )


def _upload_ok(client, headers, name="pixel.png"):
    response = _upload_image(client, headers, name)
    assert response.status_code == 200, response.text
    return response.json()


def test_model_vision_capabilities(client, user_headers):
    models = client.get("/api/models", headers=user_headers).json()
    flash = next(item for item in models if item["model_name"] == "deepseek-flash")
    pro = next(item for item in models if item["model_name"] == "deepseek-v4-pro")
    mock = next(item for item in models if item["provider"] == "mock")
    assert flash["supports_vision"] is True
    assert flash["supports_tools"] is True
    assert pro["supports_vision"] is False
    assert pro["supports_tools"] is True
    assert mock["supports_vision"] is True


def test_attachment_upload_access_and_validation(client, admin_headers, user_headers, content_headers):
    image = _make_png()
    uploaded = client.post(
        "/api/attachments",
        headers=user_headers,
        files={"file": ("pixel.png", image, "image/png")},
    )
    assert uploaded.status_code == 200, uploaded.text
    data = uploaded.json()
    assert data["content_type"] == "image/png"
    assert data["size"] == len(image)
    assert data["url"] == f"/api/attachments/{data['id']}/content"
    assert data["filename"] == "pixel.png"

    owner_read = client.get(data["url"], headers=user_headers)
    assert owner_read.status_code == 200 and owner_read.content == image
    assert client.get(data["url"], headers=admin_headers).status_code == 200
    # 内容管理员不是上传者、也不是平台管理员（不能读他人附件）
    assert client.get(data["url"], headers=content_headers).status_code == 404

    # 类型/内容校验
    wrong_ext = client.post(
        "/api/attachments",
        headers=user_headers,
        files={"file": ("note.txt", b"hello", "text/plain")},
    )
    assert wrong_ext.status_code == 400
    fake_png = client.post(
        "/api/attachments",
        headers=user_headers,
        files={"file": ("fake.png", b"not an image", "image/png")},
    )
    assert fake_png.status_code == 400 and "不是有效的图片" in fake_png.json()["detail"]

    # 清理未发送的附件记录/文件（直接走数据库，避免把测试图片留在 data 里）
    from app.database import SessionLocal
    from app.models import ChatAttachment
    from app.services.skill_runtime import resolve_data_path

    db = SessionLocal()
    try:
        row = db.get(ChatAttachment, data["id"])
        if row is not None:
            path = resolve_data_path(row.path)
            db.delete(row)
            db.commit()
            path.unlink(missing_ok=True)
    finally:
        db.close()


def test_mock_multimodal_chat_attachments_and_usage(client, user_headers):
    models = client.get("/api/models", headers=user_headers).json()
    mock = next(item for item in models if item["provider"] == "mock" and item["model_name"] == "demo-mock")
    first = _upload_ok(client, user_headers, "first.png")
    second = _upload_ok(client, user_headers, "second.png")

    conversation = client.post(
        "/api/conversations", headers=user_headers, json={"model_id": mock["id"]}
    )
    assert conversation.status_code == 200, conversation.text
    conversation_id = conversation.json()["id"]
    try:
        response = client.post(
            "/api/chat/stream",
            headers=user_headers,
            json={
                "conversation_id": conversation_id,
                "message": "请描述这两张图片",
                "model_id": mock["id"],
                "attachment_ids": [first["id"], second["id"]],
            },
        )
        assert response.status_code == 200, response.text
        events = _parse_sse(response.text)
        names = [name for name, _ in events]
        assert names.count("meta") == 1
        assert names.count("done") == 1
        token_text = "".join(data["text"] for name, data in events if name == "token")
        assert "2 张图片" in token_text
        assert "不会真正识别图片内容" in token_text
        done = [data for name, data in events if name == "done"][-1]
        assert done["status"] == "done"
        usage = done["usage"]
        assert usage["status"] == "ok" and usage["source"] == "estimated"
        # 两张图片每张按 384 tokens 估算，输入用量应明显大于纯文本
        assert usage["input_tokens"] >= 2 * 384

        detail = client.get(f"/api/conversations/{conversation_id}", headers=user_headers).json()
        user_message = next(item for item in detail["messages"] if item["role"] == "user")
        assert user_message["content"] == "请描述这两张图片"
        assert [item["id"] for item in user_message["attachments"]] == [first["id"], second["id"]]
        assert all(item["url"].startswith("/api/attachments/") for item in user_message["attachments"])
        assistant_message = next(item for item in detail["messages"] if item["role"] == "assistant")
        assert assistant_message["attachments"] == []
        assert "2 张图片" in assistant_message["content"]

        # 复用已发送的图片应被拒绝
        reuse = client.post(
            "/api/chat/stream",
            headers=user_headers,
            json={
                "conversation_id": conversation_id,
                "message": "再次发送",
                "model_id": mock["id"],
                "attachment_ids": [first["id"]],
            },
        )
        assert reuse.status_code == 400 and "已随其它消息发送" in reuse.json()["detail"]

        # 消息文本为空、只发图片也可发送
        third = _upload_ok(client, user_headers, "only-image.png")
        only_image = client.post(
            "/api/chat/stream",
            headers=user_headers,
            json={
                "conversation_id": conversation_id,
                "model_id": mock["id"],
                "attachment_ids": [third["id"]],
            },
        )
        assert only_image.status_code == 200, only_image.text
        assert "1 张图片" in "".join(data["text"] for name, data in _parse_sse(only_image.text) if name == "token")
    finally:
        client.delete(f"/api/conversations/{conversation_id}", headers=user_headers)
        # 清理测试用的附件行/文件（会话删除后消息被级联删除，附件行应已随 CASCADE 消失）
        from app.database import SessionLocal
        from app.models import ChatAttachment
        from app.services.skill_runtime import resolve_data_path

        db = SessionLocal()
        try:
            for attachment_id in (first["id"], second["id"]):
                row = db.get(ChatAttachment, attachment_id)
                if row is not None:
                    path = resolve_data_path(row.path)
                    db.delete(row)
                    db.commit()
                    path.unlink(missing_ok=True)
        finally:
            db.close()


def test_non_vision_model_rejects_image(client, admin_headers, user_headers):
    model = client.post(
        "/api/models",
        headers=admin_headers,
        json={
            "display_name": "测试纯文本模型",
            "provider": "mock",
            "model_name": "test-text-only-vision-off",
            "supports_tools": False,
            "supports_vision": False,
            "is_active": True,
            "is_default": False,
        },
    )
    assert model.status_code == 200, model.text
    model_id = model.json()["id"]
    assert model.json()["supports_vision"] is False
    mock = next(
        item
        for item in client.get("/api/models", headers=user_headers).json()
        if item["provider"] == "mock" and item["model_name"] == "demo-mock"
    )
    image = _upload_ok(client, user_headers)
    conversation = client.post(
        "/api/conversations", headers=user_headers, json={"model_id": mock["id"]}
    ).json()
    try:
        rejected = client.post(
            "/api/chat/stream",
            headers=user_headers,
            json={
                "conversation_id": conversation["id"],
                "message": "看图片",
                "model_id": model_id,
                "attachment_ids": [image["id"]],
            },
        )
        assert rejected.status_code == 400
        assert "不支持图片理解" in rejected.json()["detail"]
    finally:
        client.delete(f"/api/conversations/{conversation['id']}", headers=user_headers)
        assert client.delete(f"/api/models/{model_id}", headers=admin_headers).status_code == 200
        from app.database import SessionLocal
        from app.models import ChatAttachment
        from app.services.skill_runtime import resolve_data_path

        db = SessionLocal()
        try:
            row = db.get(ChatAttachment, image["id"])
            if row is not None:
                path = resolve_data_path(row.path)
                db.delete(row)
                db.commit()
                path.unlink(missing_ok=True)
        finally:
            db.close()


def test_fake_vision_provider_receives_openai_image_blocks(client, admin_headers, user_headers, fake_vision, monkeypatch):
    monkeypatch.setenv("TEST_VISION_KEY", "test-vision-key")
    model = client.post(
        "/api/models",
        headers=admin_headers,
        json={
            "display_name": "测试视觉模型",
            "provider": "openai_compatible",
            "model_name": "fake-vision-model",
            "base_url": fake_vision,
            "api_key_env": "TEST_VISION_KEY",
            "supports_tools": False,
            "supports_vision": True,
            "is_active": True,
            "is_default": False,
        },
    )
    assert model.status_code == 200, model.text
    model_id = model.json()["id"]
    assert model.json()["supports_vision"] is True
    assert model.json()["configured"] is True
    image = _upload_ok(client, user_headers, "chart.png")
    conversation = client.post(
        "/api/conversations", headers=user_headers, json={"model_id": model_id}
    ).json()
    try:
        response = client.post(
            "/api/chat/stream",
            headers=user_headers,
            json={
                "conversation_id": conversation["id"],
                "message": "请描述这张图表",
                "model_id": model_id,
                "attachment_ids": [image["id"]],
            },
        )
        assert response.status_code == 200, response.text
        events = _parse_sse(response.text)
        assert "".join(data["text"] for name, data in events if name == "token") == "我看到了图片。"
        assert [data for name, data in events if name == "done"][-1]["usage"]["total_tokens"] == 25

        assert len(_FakeVisionHandler.requests) == 1
        first_request = _FakeVisionHandler.requests[0]
        user_message = next(item for item in first_request["messages"] if item["role"] == "user")
        assert isinstance(user_message["content"], list)
        text_blocks = [item for item in user_message["content"] if item.get("type") == "text"]
        image_blocks = [item for item in user_message["content"] if item.get("type") == "image_url"]
        assert text_blocks and text_blocks[0]["text"] == "请描述这张图表"
        assert len(image_blocks) == 1
        image_url = image_blocks[0]["image_url"]["url"]
        assert image_url.startswith("data:image/png;base64,")
        assert image_url == "data:image/png;base64," + base64.b64encode(_make_png()).decode("ascii")

        # 下一轮不带图片的消息，历史中仍然携带上一轮图片（多模态上下文）
        second = client.post(
            "/api/chat/stream",
            headers=user_headers,
            json={
                "conversation_id": conversation["id"],
                "message": "再总结一下",
                "model_id": model_id,
            },
        )
        assert second.status_code == 200, second.text
        assert len(_FakeVisionHandler.requests) == 2
        second_messages = _FakeVisionHandler.requests[1]["messages"]
        history_user_messages = [item for item in second_messages if item["role"] == "user"]
        assert len(history_user_messages) == 2
        assert any(
            isinstance(item["content"], list)
            and any(block.get("type") == "image_url" for block in item["content"])
            for item in history_user_messages
        )
    finally:
        client.delete(f"/api/conversations/{conversation['id']}", headers=user_headers)
        assert client.delete(f"/api/models/{model_id}", headers=admin_headers).status_code == 200
