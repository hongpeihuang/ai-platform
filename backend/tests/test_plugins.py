"""技能插件（自研可执行技能）端到端测试。

覆盖：
- 示例插件 ZIP 校验/管理员一键安装、同版本重复安装 409、低版本拒绝、升级；
- 一键试运行（POST /api/jobs）→ 插件子进程 → Markdown 产物下载；
- 绑定智能体 → 假 OpenAI 工具调用 → 插件执行 → 产物事件 → 最终回答；
- 模板下载、非法 ZIP/路径穿越拦截、非管理员权限、卸载清理。
"""
from __future__ import annotations

import io
import json
import shutil
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_DIR = PROJECT_ROOT / "samples" / "plugins" / "weekly_report_plugin"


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


def _zip_for_sample(tmp_path: Path, version: str | None = None) -> bytes:
    """生成示例插件 ZIP；如果给了 version，则复制样例并改写 plugin.json 版本号。"""
    from app.services.plugin_manager import zip_plugin_directory

    if version is None:
        return zip_plugin_directory(SAMPLE_DIR)
    target = tmp_path / f"weekly-{version}"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(
        SAMPLE_DIR,
        target,
        ignore=shutil.ignore_patterns("test_handler.py", "__pycache__", "*.pyc"),
    )
    manifest_path = target / "plugin.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["version"] = version
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return zip_plugin_directory(target)


def _install_sample(client, admin_headers, tmp_path, version: str | None = None):
    payload = _zip_for_sample(tmp_path, version)
    return client.post(
        "/api/plugins/install",
        headers=admin_headers,
        files={"file": (f"weekly_report_plugin-{version or '1.0.0'}.zip", payload, "application/zip")},
    )


def _cleanup_plugin(client, admin_headers):
    plugins = client.get("/api/plugins", headers=admin_headers).json()
    for plugin in plugins:
        if plugin["slug"] == "weekly_report_plugin":
            client.delete(f"/api/plugins/{plugin['id']}", headers=admin_headers)


def _wait_job(client, headers, job_id: int, timeout: float = 15.0):
    deadline = time.time() + timeout
    job = None
    while time.time() < deadline:
        response = client.get(f"/api/jobs/{job_id}", headers=headers)
        assert response.status_code == 200, response.text
        job = response.json()
        if job["status"] in ("succeeded", "failed", "cancelled"):
            return job
        time.sleep(0.1)
    raise AssertionError(f"任务在 {timeout}s 内未结束：{job}")


def test_plugin_install_run_upgrade_uninstall(client, admin_headers, user_headers, tmp_path):
    _cleanup_plugin(client, admin_headers)
    try:
        # 普通用户不能安装
        denied = _install_sample(client, user_headers, tmp_path)
        assert denied.status_code == 403

        first = _install_sample(client, admin_headers, tmp_path)
        assert first.status_code == 200, first.text
        body = first.json()
        assert body["ok"] is True and body["action"] == "installed"
        plugin = body["plugin"]
        skill = body["skill"]
        assert plugin["slug"] == "weekly_report_plugin"
        assert plugin["version"] == "1.0.0"
        assert plugin["skill_id"] == skill["id"]
        assert skill["kind"] == "plugin"
        assert skill["kind_label"] == "技能插件"
        assert skill["can_run"] is True and skill["can_edit"] is False
        assert skill["is_public"] is True and skill["status"] == "published"
        assert skill["plugin"]["slug"] == "weekly_report_plugin"
        assert skill["plugin"]["version"] == "1.0.0"
        assert skill["example"]["title"] == "第 52 周工作周报"
        assert "title" in skill["input_schema"]["properties"]

        # 列表可见
        assert any(item["slug"] == "weekly_report_plugin" for item in client.get("/api/plugins", headers=user_headers).json())
        skills = client.get("/api/skills", headers=user_headers).json()
        assert any(item["id"] == skill["id"] and item["kind"] == "plugin" for item in skills)

        # 同版本重复安装 → 409
        duplicate = _install_sample(client, admin_headers, tmp_path)
        assert duplicate.status_code == 409 and "已安装" in duplicate.json()["detail"]

        # 一键试运行（示例输入）
        job_resp = client.post(
            "/api/jobs",
            headers=user_headers,
            json={"skill_id": skill["id"], "input": skill["example"]},
        )
        assert job_resp.status_code == 200, job_resp.text
        job = _wait_job(client, user_headers, job_resp.json()["id"])
        assert job["status"] == "succeeded", job
        assert job["kind"] == "plugin"
        assert job["result"]["summary"].startswith("已生成《第 52 周工作周报》")
        assert job["result"]["data"]["highlight_count"] == 2
        assert job["result"]["plugin"]["id"] == "weekly_report_plugin"
        assert job["artifacts"] and job["artifacts"][0]["filename"].endswith(".md")
        artifact = job["artifacts"][0]
        downloaded = client.get(artifact["url"], headers=user_headers)
        assert downloaded.status_code == 200
        text = downloaded.content.decode("utf-8")
        assert "# 第 52 周工作周报" in text
        assert "- 完成多模态图片输入" in text
        assert "- [ ] 补充真实模型验收记录" in text

        # 升级到 1.0.1：同一 skill id、版本提升、旧版本保留、可再次运行
        upgraded = _install_sample(client, admin_headers, tmp_path, "1.0.1")
        assert upgraded.status_code == 200, upgraded.text
        upgraded_body = upgraded.json()
        assert upgraded_body["action"] == "upgraded"
        assert upgraded_body["plugin"]["id"] == plugin["id"]
        assert upgraded_body["plugin"]["version"] == "1.0.1"
        assert upgraded_body["skill"]["id"] == skill["id"]
        assert upgraded_body["skill"]["version"] == "1.0.1"
        assert len(upgraded_body["skill"]["plugin"]) >= 1

        from app.config import PLUGINS_DIR

        assert (PLUGINS_DIR / "weekly_report_plugin" / "1.0.0").is_dir()
        assert (PLUGINS_DIR / "weekly_report_plugin" / "1.0.1").is_dir()

        lowered = _install_sample(client, admin_headers, tmp_path, "1.0.0")
        assert lowered.status_code == 409 and "低于已安装版本" in lowered.json()["detail"]

        job2_resp = client.post(
            "/api/jobs",
            headers=user_headers,
            json={"skill_id": skill["id"], "input": skill["example"]},
        )
        assert job2_resp.status_code == 200
        job2 = _wait_job(client, user_headers, job2_resp.json()["id"])
        assert job2["status"] == "succeeded", job2
        assert job2["result"]["summary"].startswith("已生成《第 52 周工作周报》")

        # 卸载：技能与插件列表消失、目录清理
        removed = client.delete(f"/api/plugins/{plugin['id']}", headers=admin_headers)
        assert removed.status_code == 200 and removed.json()["ok"] is True
        assert client.get(f"/api/skills/{skill['id']}", headers=user_headers).status_code == 404
        assert not any(item["slug"] == "weekly_report_plugin" for item in client.get("/api/plugins", headers=admin_headers).json())
        assert not (PLUGINS_DIR / "weekly_report_plugin").exists()
    finally:
        _cleanup_plugin(client, admin_headers)


def test_plugin_template_and_invalid_archives(client, admin_headers, user_headers):
    _cleanup_plugin(client, admin_headers)
    assert client.get("/api/plugins/template", headers=user_headers).status_code == 403
    template = client.get("/api/plugins/template", headers=admin_headers)
    assert template.status_code == 200
    assert "attachment" in template.headers.get("content-disposition", "")
    with zipfile.ZipFile(io.BytesIO(template.content)) as archive:
        names = archive.namelist()
        assert "plugin.json" in names and "handler.py" in names
        manifest = json.loads(archive.read("plugin.json").decode("utf-8"))
        assert manifest["id"] == "weekly_report_plugin"

    # 不是 ZIP
    bad = client.post(
        "/api/plugins/install",
        headers=admin_headers,
        files={"file": ("bad.zip", b"not a zip", "application/zip")},
    )
    assert bad.status_code == 400
    # 缺少 plugin.json
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("README.md", "no manifest")
    missing = client.post(
        "/api/plugins/install",
        headers=admin_headers,
        files={"file": ("missing.zip", buf.getvalue(), "application/zip")},
    )
    assert missing.status_code == 400 and "plugin.json" in missing.json()["detail"]
    # 路径穿越
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("plugin.json", json.dumps({"id": "evil_plugin", "name": "evil", "version": "1.0.0", "entry": "handler.py:run"}))
        archive.writestr("handler.py", "def run(x): return {'summary':'x'}")
        archive.writestr("../escape.txt", "evil")
    traversal = client.post(
        "/api/plugins/install",
        headers=admin_headers,
        files={"file": ("traversal.zip", buf.getvalue(), "application/zip")},
    )
    assert traversal.status_code == 400 and "非法路径" in traversal.json()["detail"]
    assert not (PROJECT_ROOT / "escape.txt").exists()


class _FakePluginLLMHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    requests = []
    model_name = "fake-plugin-tool-model"
    tool_arguments = "{}"

    def log_message(self, format, *args):  # noqa: A002
        pass

    def _send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_sse(self, chunks):
        raw = ("".join(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n" for chunk in chunks) + "data: [DONE]\n\n").encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        if self.path.endswith("/models"):
            self._send_json({"object": "list", "data": [{"id": self.model_name}]})
        else:
            self._send_json({"error": "not found"}, status=404)

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).requests.append(payload)
        messages = payload.get("messages") or []
        has_tool_result = any(item.get("role") == "tool" for item in messages)
        if not has_tool_result:
            tool_name = payload["tools"][0]["function"]["name"]
            self._send_sse(
                [
                    {
                        "choices": [
                            {
                                "index": 0,
                                "delta": {
                                    "role": "assistant",
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "id": "call_plugin_1",
                                            "type": "function",
                                            "function": {"name": tool_name, "arguments": self.tool_arguments},
                                        }
                                    ],
                                },
                            }
                        ]
                    },
                    {"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 6, "total_tokens": 18}},
                ]
            )
        else:
            self._send_sse(
                [
                    {"choices": [{"index": 0, "delta": {"role": "assistant", "content": "周报已生成"}}]},
                    {"choices": [{"index": 0, "delta": {"content": "，请下载查看。"}}]},
                    {"choices": [], "usage": {"prompt_tokens": 30, "completion_tokens": 8, "total_tokens": 38}},
                ]
            )


@pytest.fixture()
def fake_plugin_llm():
    _FakePluginLLMHandler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakePluginLLMHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    finally:
        server.shutdown()
        server.server_close()


def test_plugin_bound_to_agent_called_through_chat_tools(
    client, admin_headers, user_headers, tmp_path, fake_plugin_llm, monkeypatch
):
    _cleanup_plugin(client, admin_headers)
    model_id = None
    conversation_id = None
    try:
        install = _install_sample(client, admin_headers, tmp_path)
        assert install.status_code == 200, install.text
        plugin = install.json()["plugin"]
        skill = install.json()["skill"]
        _FakePluginLLMHandler.tool_arguments = json.dumps(skill["example"], ensure_ascii=False)

        monkeypatch.setenv("PLUGIN_FAKE_LLM_KEY", "plugin-test-key")
        model = client.post(
            "/api/models",
            headers=admin_headers,
            json={
                "display_name": "测试插件工具模型",
                "provider": "openai_compatible",
                "model_name": "fake-plugin-tool-model",
                "base_url": fake_plugin_llm,
                "api_key_env": "PLUGIN_FAKE_LLM_KEY",
                "supports_tools": True,
                "supports_vision": False,
                "is_active": True,
                "is_default": False,
            },
        )
        assert model.status_code == 200, model.text
        model_id = model.json()["id"]

        agent = client.post(
            "/api/agents",
            headers=user_headers,
            json={
                "name": "周报插件测试助手",
                "description": "绑定周报生成器插件",
                "prompt": "你是周报助手，需要生成周报时调用绑定的技能插件。",
                "skill_ids": [skill["id"]],
            },
        )
        assert agent.status_code == 200, agent.text
        assert any(item["id"] == skill["id"] and item["kind"] == "plugin" for item in agent.json()["skills"])
        agent_id = agent.json()["id"]

        conversation = client.post(
            "/api/conversations",
            headers=user_headers,
            json={"agent_id": agent_id, "model_id": model_id},
        )
        assert conversation.status_code == 200, conversation.text
        conversation_id = conversation.json()["id"]

        response = client.post(
            "/api/chat/stream",
            headers=user_headers,
            json={
                "conversation_id": conversation_id,
                "message": "请用周报生成器帮我生成本周周报",
                "model_id": model_id,
            },
        )
        assert response.status_code == 200, response.text
        events = _parse_sse(response.text)
        tool_events = [data for name, data in events if name == "tool"]
        assert [item["status"] for item in tool_events] == ["running", "succeeded"], tool_events
        assert tool_events[-1]["display_name"] == "周报生成器"
        assert tool_events[-1]["job_id"]
        assert tool_events[-1]["artifacts"] and tool_events[-1]["artifacts"][0]["filename"].endswith(".md")
        token_text = "".join(data["text"] for name, data in events if name == "token")
        assert token_text == "周报已生成，请下载查看。"
        done = [data for name, data in events if name == "done"][-1]
        assert done["status"] == "done"
        assert done["usage"] == {
            "input_tokens": 42,
            "output_tokens": 14,
            "total_tokens": 56,
            "status": "ok",
            "source": "provider",
        }

        # 假模型收到了两次请求：工具定义里包含插件技能；第二次含工具结果
        assert len(_FakePluginLLMHandler.requests) == 2
        first_request, second_request = _FakePluginLLMHandler.requests
        assert first_request["tool_choice"] == "auto"
        tool_def = first_request["tools"][0]["function"]
        assert tool_def["name"].startswith("skill_")
        assert "周报生成器" in tool_def["description"]
        assert "title" in tool_def["parameters"]["properties"]
        assert second_request["tool_choice"] == "none"
        tool_messages = [item for item in second_request["messages"] if item.get("role") == "tool"]
        assert len(tool_messages) == 1
        assert "weekly_report_plugin" in tool_messages[0]["content"]
        assert "已生成《第 52 周工作周报》" in tool_messages[0]["content"]

        artifact = tool_events[-1]["artifacts"][0]
        download = client.get(artifact["url"], headers=user_headers)
        assert download.status_code == 200
        markdown = download.content.decode("utf-8")
        assert "# 第 52 周工作周报" in markdown
        assert "- 完成多模态图片输入" in markdown

        # 插件被卸载后，智能体绑定关系应被清理，技能列表不可见
        assert client.delete(f"/api/plugins/{plugin['id']}", headers=admin_headers).status_code == 200
        agent_detail = client.get(f"/api/agents/{agent_id}", headers=user_headers)
        assert agent_detail.status_code == 200
        assert not any(item["id"] == skill["id"] for item in agent_detail.json().get("skills", []))
    finally:
        if conversation_id is not None:
            client.delete(f"/api/conversations/{conversation_id}", headers=user_headers)
        if model_id is not None:
            client.delete(f"/api/models/{model_id}", headers=admin_headers)
        _cleanup_plugin(client, admin_headers)
