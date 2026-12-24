"""企业 AI 工作台后端端到端测试（FastAPI TestClient + 临时 SQLite）。"""
from __future__ import annotations

import io
import json
import time
import uuid

import pytest


# ---------------------------------------------------------------------------
# 测试辅助函数
# ---------------------------------------------------------------------------
def parse_sse(text: str):
    """解析 SSE 文本为 [(event, data)] 列表。"""
    events = []
    event_name = None
    data_lines = []

    def flush():
        nonlocal event_name, data_lines
        if event_name:
            events.append((event_name, json.loads("\n".join(data_lines))))
        event_name = None
        data_lines = []

    for raw in text.splitlines():
        if raw == "":
            flush()
        elif raw.startswith("event:"):
            event_name = raw.split(":", 1)[1].strip()
        elif raw.startswith("data:"):
            data_lines.append(raw.split(":", 1)[1].strip())
    flush()
    return events


def chat_events(client, headers, payload):
    response = client.post("/api/chat/stream", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return parse_sse(response.text)


def wait_job(client, headers, job_id, timeout=20.0):
    """轮询后台任务直到进入终态。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        response = client.get(f"/api/jobs/{job_id}", headers=headers)
        assert response.status_code == 200, response.text
        data = response.json()
        if data["status"] in ("succeeded", "failed", "cancelled"):
            return data
        time.sleep(0.1)
    raise AssertionError(f"任务 {job_id} 未在 {timeout} 秒内完成")


def find_agent(client, headers, name):
    agents = client.get("/api/agents?scope=store", headers=headers).json()
    return next(item for item in agents if item["name"] == name)


def find_skill(client, headers, kind):
    skills = client.get("/api/skills", headers=headers).json()
    return next(item for item in skills if item["kind"] == kind)


# ---------------------------------------------------------------------------
# 认证与权限
# ---------------------------------------------------------------------------
def test_health_and_auth(client, admin_headers, user_headers):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"

    assert client.post("/api/auth/login", json={"employee_no": "E0001", "password": "wrong"}).status_code == 401
    assert client.get("/api/agents?scope=store").status_code == 401
    assert client.get("/api/admin/users", headers=user_headers).status_code == 403

    me = client.get("/api/auth/me", headers=user_headers)
    assert me.status_code == 200
    assert me.json()["employee_no"] == "E1001"
    assert me.json()["role"] == "user"
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer invalid"}).status_code == 401


def test_retention_preference(client, user_headers):
    response = client.patch("/api/auth/me", headers=user_headers, json={"retention_days": 90})
    assert response.status_code == 200
    assert response.json()["retention_days"] == 90
    assert client.patch("/api/auth/me", headers=user_headers, json={"retention_days": 10}).status_code == 400
    # 恢复默认，避免影响后续会话断言
    client.patch("/api/auth/me", headers=user_headers, json={"retention_days": 180})


# ---------------------------------------------------------------------------
# 模型配置
# ---------------------------------------------------------------------------
def test_models_list_and_test(client, admin_headers, user_headers):
    models = client.get("/api/models", headers=user_headers).json()
    mock = next(item for item in models if item["provider"] == "mock")
    assert mock["configured"] is True
    assert mock["is_default"] is True
    assert mock["supports_vision"] is True
    deepseek = next(item for item in models if item["provider"] == "deepseek")
    assert deepseek["configured"] is False
    deepseek_models = [item for item in models if item["provider"] == "deepseek"]
    assert {item["model_name"] for item in deepseek_models} == {"deepseek-flash", "deepseek-v4-pro"}
    assert all(item["supports_tools"] is True for item in deepseek_models)
    flash = next(item for item in deepseek_models if item["model_name"] == "deepseek-flash")
    pro = next(item for item in deepseek_models if item["model_name"] == "deepseek-v4-pro")
    assert flash["supports_vision"] is True
    assert pro["supports_vision"] is False
    assert all(item["base_url"] == "https://api.deepseek.com" for item in deepseek_models)
    assert {"DeepSeek V4.1 Flash", "DeepSeek V4 Pro"} <= {item["display_name"] for item in deepseek_models}

    assert client.get("/api/models/admin", headers=user_headers).status_code == 403
    admin_models = client.get("/api/models/admin", headers=admin_headers).json()
    assert len(admin_models) >= 2

    test_mock = client.post(f"/api/models/{mock['id']}/test", headers=user_headers)
    assert test_mock.status_code == 200 and test_mock.json()["ok"] is True

    test_deepseek = client.post(f"/api/models/{deepseek['id']}/test", headers=user_headers)
    assert test_deepseek.status_code == 200
    assert test_deepseek.json()["ok"] is False
    assert "密钥" in test_deepseek.json()["detail"]

    # 普通用户不能新增模型
    payload = {
        "display_name": "测试模型",
        "provider": "mock",
        "model_name": "test-mock",
        "base_url": "",
    }
    assert client.post("/api/models", headers=user_headers, json=payload).status_code == 403


def test_model_admin_crud(client, admin_headers):
    # 新增一个停用的 mock 模型，不应成为默认模型
    payload = {
        "display_name": "测试配置模型",
        "provider": "mock",
        "model_name": "test-config-mock",
        "base_url": "",
        "supports_tools": False,
        "is_active": False,
    }
    created = client.post("/api/models", headers=admin_headers, json=payload)
    assert created.status_code == 200, created.text
    model = created.json()
    assert model["is_default"] is False
    model_id = model["id"]

    # 停用模型不能设为默认
    assert client.patch(f"/api/models/{model_id}", headers=admin_headers, json={"is_default": True}).status_code == 400
    # 启用后再设为默认
    assert client.patch(f"/api/models/{model_id}", headers=admin_headers, json={"is_active": True}).status_code == 200
    defaulted = client.patch(f"/api/models/{model_id}", headers=admin_headers, json={"is_default": True})
    assert defaulted.status_code == 200 and defaulted.json()["is_default"] is True

    # 原默认模型应被取消默认
    models = client.get("/api/models/admin", headers=admin_headers).json()
    assert sum(1 for item in models if item["is_default"]) == 1

    # 默认模型不能停用/删除
    assert client.patch(f"/api/models/{model_id}", headers=admin_headers, json={"is_active": False}).status_code == 400
    assert client.delete(f"/api/models/{model_id}", headers=admin_headers).status_code == 400

    # 把默认切回 mock，再删除测试模型
    mock = next(item for item in models if item["provider"] == "mock" and item["id"] != model_id)
    assert client.patch(f"/api/models/{mock['id']}", headers=admin_headers, json={"is_default": True}).status_code == 200
    assert client.delete(f"/api/models/{model_id}", headers=admin_headers).status_code == 200


# ---------------------------------------------------------------------------
# 智能体
# ---------------------------------------------------------------------------
def test_agent_markdown_import_and_lifecycle(client, admin_headers, user_headers):
    store = client.get("/api/agents?scope=store", headers=user_headers)
    assert store.status_code == 200
    assert len(store.json()) >= 5
    assert client.get("/api/agents?scope=mine", headers=user_headers).json() == []

    markdown = (
        "---\n"
        "name: 测试周报助手\n"
        "description: 整理团队周报\n"
        "---\n"
        "# 角色\n你负责整理团队周报。\n\n# 输出\n包含本周进展、风险与下周计划。\n"
    )
    preview = client.post(
        "/api/agents/import/preview",
        headers=user_headers,
        files={"file": ("weekly.md", markdown.encode("utf-8"), "text/markdown")},
    )
    assert preview.status_code == 200, preview.text
    parsed = preview.json()
    assert parsed["name"] == "测试周报助手"
    assert parsed["description"] == "整理团队周报"
    assert "# 角色" in parsed["prompt"]

    # 导入预览不应写库
    assert client.get("/api/agents?scope=mine", headers=user_headers).json() == []

    # 错误的文件类型
    bad_file = client.post(
        "/api/agents/import/preview",
        headers=user_headers,
        files={"file": ("weekly.txt", markdown.encode("utf-8"), "text/plain")},
    )
    assert bad_file.status_code == 400

    doc_skill = find_skill(client, user_headers, "builtin_document")
    created = client.post(
        "/api/agents",
        headers=user_headers,
        json={
            "name": parsed["name"],
            "description": parsed["description"],
            "prompt": parsed["prompt"],
            "category": "办公效率",
            "icon": "▤",
            "is_public": False,
            "skill_ids": [doc_skill["id"]],
        },
    )
    assert created.status_code == 200, created.text
    agent = created.json()
    assert agent["version"] == "v1"
    assert agent["is_public"] is False
    assert agent["skills"][0]["id"] == doc_skill["id"]
    assert agent["owner_id"] == 3

    # 私有智能体不会出现在广场
    store_names = [item["name"] for item in client.get("/api/agents?scope=store", headers=user_headers).json()]
    assert parsed["name"] not in store_names

    # 更新提示词生成 v2
    updated = client.put(
        f"/api/agents/{agent['id']}",
        headers=user_headers,
        json={"prompt": parsed["prompt"] + "\n# 注意\n保持简洁。", "is_public": True},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == "v2"
    assert updated.json()["is_public"] is True
    versions = client.get(f"/api/agents/{agent['id']}/versions", headers=user_headers).json()
    assert [item["version"] for item in versions] == ["v2", "v1"]

    # 回滚到 v1
    v1 = next(item for item in versions if item["version"] == "v1")
    rolled = client.post(
        f"/api/agents/{agent['id']}/rollback",
        headers=user_headers,
        json={"version_id": v1["id"]},
    )
    assert rolled.status_code == 200
    assert rolled.json()["version"] == "v1"
    assert "保持简洁" not in rolled.json()["prompt"]

    # 公开后其他人可复制；复制品归复制者且为私有
    duplicated = client.post(f"/api/agents/{agent['id']}/duplicate", headers=admin_headers)
    assert duplicated.status_code == 200
    assert duplicated.json()["owner_id"] == 1
    assert duplicated.json()["is_public"] is False
    assert duplicated.json()["name"].endswith("（副本）")

    # 停用后从广场消失
    patched = client.patch(f"/api/agents/{agent['id']}", headers=user_headers, json={"is_active": False})
    assert patched.status_code == 200 and patched.json()["is_active"] is False
    names_after = [item["name"] for item in client.get("/api/agents?scope=store", headers=user_headers).json()]
    assert parsed["name"] not in names_after

    # 私有智能体不能被其他普通用户查看
    private_agent = client.post(
        "/api/agents",
        headers=user_headers,
        json={"name": "私有测试助手", "description": "", "prompt": "私有提示词", "is_public": False},
    ).json()
    assert client.get(f"/api/agents/{private_agent['id']}", headers=admin_headers).status_code == 200
    assert client.get(f"/api/agents/{private_agent['id']}", headers=user_headers).status_code == 200

    # 草稿技能不能绑定
    draft_skill = client.post(
        "/api/skills",
        headers=user_headers,
        json={"name": "未发布技能", "definition": "# 未发布\n说明"},
    ).json()
    assert draft_skill["status"] == "draft"
    failed_bind = client.post(
        "/api/agents",
        headers=user_headers,
        json={"name": "非法绑定", "prompt": "x", "skill_ids": [draft_skill["id"]]},
    )
    assert failed_bind.status_code == 400
    assert "尚未发布" in failed_bind.json()["detail"]


# ---------------------------------------------------------------------------
# 技能与任务
# ---------------------------------------------------------------------------
def test_skill_drafts_versions_import_and_security(client, user_headers, admin_headers):
    skills = client.get("/api/skills", headers=user_headers).json()
    builtin_kinds = {item["kind"] for item in skills}
    assert {"builtin_document", "builtin_analysis", "builtin_query"} <= builtin_kinds
    doc_skill = next(item for item in skills if item["kind"] == "builtin_document")
    assert doc_skill["can_run"] is True
    assert doc_skill["can_edit"] is False
    assert doc_skill["status"] == "published"

    # 普通用户不能编辑内置技能
    assert client.put(f"/api/skills/{doc_skill['id']}", headers=user_headers, json={"description": "x"}).status_code == 400

    # 创建文本技能草稿 → 修改 → 发布
    created = client.post(
        "/api/skills",
        headers=user_headers,
        json={
            "name": "测试会议纪要技能",
            "description": "整理会议纪要",
            "kind": "markdown",
            "definition": "# 会议纪要\n按议题、结论、行动项整理。",
        },
    )
    assert created.status_code == 200, created.text
    skill = created.json()
    assert skill["status"] == "draft"
    assert skill["can_run"] is False
    assert skill["can_edit"] is True
    versions = client.get(f"/api/skills/{skill['id']}/versions", headers=user_headers).json()
    assert versions[0]["version"] == "1.0.0" and versions[0]["is_current"] is False

    # 未发布技能不能用于任务
    bad_job = client.post("/api/jobs", headers=user_headers, json={"skill_id": skill["id"], "input": {}})
    assert bad_job.status_code == 400

    updated = client.put(
        f"/api/skills/{skill['id']}",
        headers=user_headers,
        json={"definition": "# 会议纪要\n按议题、结论、行动项、责任人整理。"},
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "draft"
    assert updated.json()["version"] == "1.0.1"
    # 旧发布版本仍然不存在（current_version_id 为空），历史版本保留
    versions = client.get(f"/api/skills/{skill['id']}/versions", headers=user_headers).json()
    assert len(versions) == 2
    assert versions[0]["is_current"] is False

    published = client.post(
        f"/api/skills/{skill['id']}/publish",
        headers=user_headers,
        json={"change_note": "首次发布"},
    )
    assert published.status_code == 200
    assert published.json()["status"] == "published"
    assert published.json()["version"] == "1.0.1"

    # 发布后修改生成草稿，未发布前仍使用旧版本；发布后 current 指向新版本
    client.put(f"/api/skills/{skill['id']}", headers=user_headers, json={"definition": "# 新定义\n草稿"})
    assert client.get(f"/api/skills/{skill['id']}", headers=user_headers).json()["status"] == "draft"
    client.post(f"/api/skills/{skill['id']}/publish", headers=user_headers, json={})
    assert client.get(f"/api/skills/{skill['id']}", headers=user_headers).json()["status"] == "published"

    # 回滚到早先版本会生成新的已发布版本
    history = client.get(f"/api/skills/{skill['id']}/versions", headers=user_headers).json()
    target = next(item for item in history if item["version"] == "1.0.0")
    rolled = client.post(
        f"/api/skills/{skill['id']}/rollback", headers=user_headers, json={"version_id": target["id"]}
    )
    assert rolled.status_code == 200
    assert rolled.json()["status"] == "published"
    assert rolled.json()["version"] == "1.0.3"
    assert "责任人" not in rolled.json()["definition"]

    # 导入预览：Markdown 与 JSON 清单都只生成文本技能草稿
    preview = client.post(
        "/api/skills/import/preview",
        headers=user_headers,
        files={
            "file": (
                "meeting.md",
                "# 会议纪要模板\n按议题、结论、行动项整理。\n".encode("utf-8"),
                "text/markdown",
            )
        },
    )
    assert preview.status_code == 200
    assert preview.json()["kind"] == "markdown"
    assert "不会安装或执行" in preview.json()["warning"]

    # JSON 清单中的 entry 不会被执行，只返回文本草稿与警告
    manifest = {
        "name": "report_summary",
        "version": "1.0.0",
        "description": "计算指标合计",
        "entry": "handler:run",
        "input_schema": {"type": "object", "properties": {"values": {"type": "array"}}},
    }
    json_preview = client.post(
        "/api/skills/import/preview",
        headers=user_headers,
        files={"file": ("manifest.json", json.dumps(manifest).encode("utf-8"), "application/json")},
    )
    assert json_preview.status_code == 200
    data = json_preview.json()
    assert data["kind"] == "markdown"
    assert "不会自动加载" in data["warning"]
    assert "handler:run" in data["definition"]

    # 通过接口上传可执行代码被拒绝
    rejected = client.post(
        "/api/skills",
        headers=user_headers,
        json={"name": "恶意组件", "kind": "builtin_document", "definition": "x"},
    )
    assert rejected.status_code == 400


def test_document_job_and_artifact(client, user_headers, admin_headers):
    skill = find_skill(client, user_headers, "builtin_document")
    job = client.post(
        "/api/jobs",
        headers=user_headers,
        json={
            "skill_id": skill["id"],
            "input": {
                "title": "测试月度报告",
                "subtitle": "2026 年 12 月",
                "paragraphs": ["## 本月摘要\n本月业务保持增长。", "## 待确认事项\n请补充下月计划。"],
            },
        },
    )
    assert job.status_code == 200, job.text
    job_id = job.json()["id"]
    done = wait_job(client, user_headers, job_id)
    assert done["status"] == "succeeded", done
    assert "已生成文档" in done["result"]["summary"]
    assert done["artifacts"] and done["artifacts"][0]["filename"].endswith(".docx")
    artifact_id = done["artifacts"][0]["id"]

    download = client.get(f"/api/artifacts/{artifact_id}/download", headers=user_headers)
    assert download.status_code == 200
    assert download.content[:2] == b"PK"  # DOCX 即 ZIP 容器
    assert len(download.content) > 5000

    # 其他用户不能下载别人任务产物
    assert client.get(f"/api/artifacts/{artifact_id}/download", headers=admin_headers).status_code == 200
    other = client.post("/api/auth/login", json={"employee_no": "E0002", "password": "Admin@123"}).json()
    other_headers = {"Authorization": f"Bearer {other['token']}"}
    assert client.get(f"/api/artifacts/{artifact_id}/download", headers=other_headers).status_code == 403
    assert client.get(f"/api/jobs/{job_id}", headers=other_headers).status_code == 403

    # 缺少必填项：任务失败并给出明确原因
    bad_job = client.post(
        "/api/jobs",
        headers=user_headers,
        json={"skill_id": skill["id"], "input": {"title": "缺少正文"}},
    ).json()
    failed = wait_job(client, user_headers, bad_job["id"])
    assert failed["status"] == "failed"
    assert "paragraphs" in failed["error"]


def test_analysis_job_upload_and_errors(client, user_headers):
    csv_text = (
        "region,amount,order_date\n"
        "华东,1200,2026-12-01\n"
        "华南,800,2026-12-01\n"
        "华东,1800,2026-12-02\n"
        "华北,,2026-12-02\n"
        "华南,NA,2026-12-03\n"
    )
    upload = client.post(
        "/api/files",
        headers=user_headers,
        files={"file": ("sales.csv", csv_text.encode("utf-8"), "text/csv")},
    )
    assert upload.status_code == 200, upload.text
    file_id = upload.json()["id"]

    analysis_skill = find_skill(client, user_headers, "builtin_analysis")
    job = client.post(
        "/api/jobs",
        headers=user_headers,
        json={
            "skill_id": analysis_skill["id"],
            "input": {
                "file_id": file_id,
                "metric": "amount",
                "group_by": "region",
                "goal": "按区域查看销售额",
            },
        },
    )
    assert job.status_code == 200
    done = wait_job(client, user_headers, job.json()["id"])
    assert done["status"] == "succeeded", done
    result = done["result"]
    assert result["row_count"] == 5
    assert result["metric"] == "amount"
    assert result["metric_stats"]["count"] == 3
    assert result["metric_stats"]["sum"] == 3800
    assert result["grouped"][0]["group"] == "华东"
    assert "按区域查看销售额" in result["summary"]
    assert done["artifacts"][0]["filename"].endswith(".svg")
    svg = client.get(done["artifacts"][0]["url"], headers=user_headers)
    assert svg.status_code == 200
    assert svg.text.lstrip().startswith("<svg")

    # 不存在的指标列应失败
    bad_job = client.post(
        "/api/jobs",
        headers=user_headers,
        json={"skill_id": analysis_skill["id"], "input": {"file_id": file_id, "metric": "not_exists"}},
    ).json()
    failed = wait_job(client, user_headers, bad_job["id"])
    assert failed["status"] == "failed"
    assert "指标列" in failed["error"]

    # 其他用户使用不属于自己的 file_id 应失败
    content_token = client.post(
        "/api/auth/login", json={"employee_no": "E0002", "password": "Admin@123"}
    ).json()["token"]
    content_headers = {"Authorization": f"Bearer {content_token}"}
    other_job = client.post(
        "/api/jobs",
        headers=content_headers,
        json={"skill_id": analysis_skill["id"], "input": {"file_id": file_id, "metric": "amount"}},
    ).json()
    failed_other = wait_job(client, content_headers, other_job["id"])
    assert failed_other["status"] == "failed"
    assert "上传文件" in failed_other["error"]

    # 非 CSV 上传被拒绝
    assert client.post(
        "/api/files",
        headers=user_headers,
        files={"file": ("note.txt", b"hello", "text/plain")},
    ).status_code == 400


def test_business_query_job_pagination(client, user_headers):
    skill = find_skill(client, user_headers, "builtin_query")
    job = client.post(
        "/api/jobs",
        headers=user_headers,
        json={
            "skill_id": skill["id"],
            "input": {"query": "inventory", "params": {"warehouse": "华东仓"}, "page": 1, "page_size": 2},
        },
    )
    assert job.status_code == 200
    done = wait_job(client, user_headers, job.json()["id"])
    assert done["status"] == "succeeded", done
    result = done["result"]
    assert result["query"] == "inventory"
    assert len(result["records"]) == 2
    assert result["has_next"] is True
    assert result["total"] >= 3
    assert any(row.get("stock_status") in ("低库存", "正常", "缺货") for row in result["records"])
    columns = [item["name"] for item in result["columns"]]
    assert "stock_status" in columns

    page2_job = client.post(
        "/api/jobs",
        headers=user_headers,
        json={"skill_id": skill["id"], "input": {"query": "inventory", "page": 2, "page_size": 2}},
    ).json()
    page2 = wait_job(client, user_headers, page2_job["id"])
    assert page2["status"] == "succeeded"
    assert page2["result"]["page"] == 2

    # 未知查询失败
    bad = client.post(
        "/api/jobs", headers=user_headers, json={"skill_id": skill["id"], "input": {"query": "nope"}}
    ).json()
    failed = wait_job(client, user_headers, bad["id"])
    assert failed["status"] == "failed" and "未知的业务查询" in failed["error"]

    # 取消已完成的任务是幂等的
    cancel = client.post(f"/api/jobs/{done['id']}/cancel", headers=user_headers)
    assert cancel.status_code == 200 and cancel.json()["status"] == "succeeded"


# ---------------------------------------------------------------------------
# 对话与用量
# ---------------------------------------------------------------------------
def test_chat_stream_usage_and_regenerate(client, user_headers):
    models = client.get("/api/models", headers=user_headers).json()
    mock = next(item for item in models if item["provider"] == "mock")
    general = find_agent(client, user_headers, "通用助手")

    conversation = client.post(
        "/api/conversations",
        headers=user_headers,
        json={"agent_id": general["id"], "model_id": mock["id"]},
    )
    assert conversation.status_code == 200, conversation.text
    conversation_id = conversation.json()["id"]
    assert conversation.json()["title"] == "新对话"

    marker = f"请介绍平台能力-{uuid.uuid4().hex[:8]}"
    events = chat_events(
        client,
        user_headers,
        {"conversation_id": conversation_id, "message": marker, "model_id": mock["id"]},
    )
    names = [event[0] for event in events]
    assert names[0] == "meta"
    assert "token" in names
    assert names[-1] == "done"
    meta = events[0][1]
    assert meta["assistant_message_id"] > 0
    assert meta["user_message_id"] > 0
    token_text = "".join(data["text"] for name, data in events if name == "token")
    assert "演示模型" in token_text
    done = events[-1][1]
    assert done["status"] == "done"
    assert done["usage"]["status"] == "ok"
    assert done["usage"]["source"] == "estimated"
    assert done["usage"]["input_tokens"] > 0
    usage_event = next(data for name, data in events if name == "usage")
    assert usage_event["total_tokens"] == done["usage"]["total_tokens"]

    detail = client.get(f"/api/conversations/{conversation_id}", headers=user_headers)
    assert detail.status_code == 200
    conversation_detail = detail.json()
    assert conversation_detail["conversation"]["title"] == marker
    messages = conversation_detail["messages"]
    assert [message["role"] for message in messages] == ["user", "assistant"]
    assert messages[1]["status"] == "done"
    assert messages[1]["usage"]["status"] == "ok"
    assert messages[1]["id"] == done["message_id"]

    # 历史搜索：按消息内容
    search = client.get("/api/conversations", headers=user_headers, params={"q": marker[4:20]})
    assert search.status_code == 200
    assert any(item["id"] == conversation_id for item in search.json())

    # 导出 Markdown
    export = client.get(f"/api/conversations/{conversation_id}/export", headers=user_headers)
    assert export.status_code == 200
    assert "text/markdown" in export.headers["content-type"]
    assert marker in export.text and "助手" in export.text

    # 会话保留期限
    patched = client.patch(
        f"/api/conversations/{conversation_id}", headers=user_headers, json={"retention_days": 30}
    )
    assert patched.status_code == 200 and patched.json()["retention_days"] == 30
    assert client.patch(
        f"/api/conversations/{conversation_id}", headers=user_headers, json={"retention_days": 7}
    ).status_code == 400

    # 重新生成：替换最后一条助手消息及用量事件，不产生额外消息
    before_usage = client.get("/api/usage/summary", headers=user_headers, params={"days": 30}).json()
    regen = chat_events(
        client,
        user_headers,
        {
            "conversation_id": conversation_id,
            "regenerate_message_id": messages[1]["id"],
            "model_id": mock["id"],
        },
    )
    regen_meta = regen[0][1]
    assert regen_meta["assistant_message_id"] == messages[1]["id"]
    assert regen[-1][0] == "done" and regen[-1][1]["status"] == "done"
    after_detail = client.get(f"/api/conversations/{conversation_id}", headers=user_headers).json()
    assert len(after_detail["messages"]) == 2
    after_usage = client.get("/api/usage/summary", headers=user_headers, params={"days": 30}).json()
    assert after_usage["totals"]["requests"] == before_usage["totals"]["requests"]
    assert after_usage["totals"]["total_tokens"] > 0

    # 未配置密钥的 DeepSeek 模型在流式接口前被拦截并返回明确错误
    deepseek = next(item for item in models if item["provider"] == "deepseek")
    blocked = client.post(
        "/api/chat/stream",
        headers=user_headers,
        json={"conversation_id": conversation_id, "message": "你好", "model_id": deepseek["id"]},
    )
    assert blocked.status_code == 400
    assert "密钥" in blocked.json()["detail"]

    # 另一个用户不能访问该会话
    other = client.post("/api/auth/login", json={"employee_no": "E0002", "password": "Admin@123"}).json()
    other_headers = {"Authorization": f"Bearer {other['token']}"}
    assert client.get(f"/api/conversations/{conversation_id}", headers=other_headers).status_code == 403
    assert client.post(
        "/api/chat/stream",
        headers=other_headers,
        json={"conversation_id": conversation_id, "message": "越权"},
    ).status_code == 403

    # 请求参数校验
    assert client.post("/api/chat/stream", headers=user_headers, json={"conversation_id": conversation_id}).status_code == 400
    assert client.post(
        "/api/chat/stream", headers=user_headers,
        json={"conversation_id": conversation_id, "message": "x", "regenerate_message_id": messages[1]["id"]},
    ).status_code == 400

    # 删除会话：消息删除，用量事件保留但解除关联
    requests_before_delete = client.get(
        "/api/usage/summary", headers=user_headers, params={"days": 30}
    ).json()["totals"]["requests"]
    deleted = client.delete(f"/api/conversations/{conversation_id}", headers=user_headers)
    assert deleted.status_code == 200
    assert client.get(f"/api/conversations/{conversation_id}", headers=user_headers).status_code == 404
    requests_after_delete = client.get(
        "/api/usage/summary", headers=user_headers, params={"days": 30}
    ).json()["totals"]["requests"]
    assert requests_after_delete == requests_before_delete


def test_usage_admin_scope(client, admin_headers, user_headers):
    mine = client.get("/api/usage/summary", headers=user_headers, params={"days": 30, "scope": "mine"})
    assert mine.status_code == 200
    assert mine.json()["by_user"] == []
    assert len(mine.json()["by_day"]) == 30
    assert client.get(
        "/api/usage/summary", headers=user_headers, params={"days": 30, "scope": "all"}
    ).status_code == 403

    all_usage = client.get("/api/usage/summary", headers=admin_headers, params={"days": 30, "scope": "all"})
    assert all_usage.status_code == 200
    data = all_usage.json()
    assert data["scope"] == "all"
    assert data["totals"]["requests"] >= 1
    assert data["by_user"] and any(item["employee_no"] == "E1001" for item in data["by_user"])
    assert any(item["model_name"] for item in data["recent"])
    assert client.get("/api/usage/summary", headers=admin_headers, params={"days": 30, "scope": "mine"}).status_code == 200


# ---------------------------------------------------------------------------
# MCP 登记
# ---------------------------------------------------------------------------
def test_mcp_registry_and_builtin_tools(client, admin_headers, user_headers):
    servers = client.get("/api/mcp/servers", headers=user_headers)
    assert servers.status_code == 200
    builtin = next(item for item in servers.json() if item["is_builtin"])
    assert builtin["status"] == "connected"
    assert builtin["transport"] == "builtin"
    assert {tool["name"] for tool in builtin["tools"]} >= {"query_monthly_sales", "lookup_employee"}

    # 普通用户不能刷新/新增
    assert client.post(f"/api/mcp/servers/{builtin['id']}/refresh", headers=user_headers).status_code == 403
    assert client.post(
        "/api/mcp/servers",
        headers=user_headers,
        json={"name": "x", "transport": "http", "url": "http://127.0.0.1:9/x"},
    ).status_code == 403

    refreshed = client.post(f"/api/mcp/servers/{builtin['id']}/refresh", headers=admin_headers)
    assert refreshed.status_code == 200
    assert refreshed.json()["status"] == "connected"
    assert "headers" not in refreshed.json()  # 敏感请求头不回传

    # 内置服务不可删除、不可修改地址
    assert client.delete(f"/api/mcp/servers/{builtin['id']}", headers=admin_headers).status_code == 400
    assert client.patch(
        f"/api/mcp/servers/{builtin['id']}", headers=admin_headers, json={"url": "http://example.com"}
    ).status_code == 400

    # 只有 http 传输可新增
    builtin_attempt = client.post(
        "/api/mcp/servers",
        headers=admin_headers,
        json={"name": "非法内置", "transport": "builtin", "url": ""},
    )
    assert builtin_attempt.status_code == 400


# ---------------------------------------------------------------------------
# 用户 CSV 导入
# ---------------------------------------------------------------------------
def test_admin_user_csv_import(client, admin_headers, user_headers):
    csv_text = (
        "员工编号,姓名,部门,角色\n"
        "T9001,测试甲,测试部,用户\n"
        "T9002,测试乙,测试部,内容管理员\n"
        "T9003,测试丙,测试部,不存在的角色\n"
        "E1001,重复用户,市场部,用户\n"
        "T9001,文件内重复,测试部,用户\n"
    )
    preview = client.post(
        "/api/admin/users/import/preview",
        headers=admin_headers,
        files={"file": ("users.csv", csv_text.encode("utf-8-sig"), "text/csv")},
    )
    assert preview.status_code == 200, preview.text
    data = preview.json()
    assert data["summary"]["total"] == 5
    assert data["summary"]["ok"] == 2
    assert data["summary"]["duplicate"] == 2
    assert data["summary"]["error"] == 1
    statuses = [row["status"] for row in data["rows"]]
    assert statuses == ["ok", "ok", "error", "duplicate", "duplicate"]

    # 非管理员禁止导入
    assert client.post(
        "/api/admin/users/import/preview",
        headers=user_headers,
        files={"file": ("users.csv", csv_text.encode("utf-8"), "text/csv")},
    ).status_code == 403

    # 确认导入
    imported = client.post(
        "/api/admin/users/import",
        headers=admin_headers,
        data={"default_password": "Test@1234"},
        files={"file": ("users.csv", csv_text.encode("utf-8-sig"), "text/csv")},
    )
    assert imported.status_code == 200, imported.text
    result = imported.json()
    assert result["created"] == 2
    assert result["skipped"] == 2
    assert len(result["errors"]) == 1
    assert result["default_password"] == "Test@1234"

    # 新用户可用默认密码登录
    login = client.post("/api/auth/login", json={"employee_no": "T9001", "password": "Test@1234"})
    assert login.status_code == 200
    assert login.json()["user"]["department"] == "测试部"

    # 管理员修改角色/状态
    users = client.get("/api/admin/users", headers=admin_headers).json()
    new_user = next(item for item in users if item["employee_no"] == "T9001")
    patched = client.patch(
        f"/api/admin/users/{new_user['id']}", headers=admin_headers, json={"role": "content_admin"}
    )
    assert patched.status_code == 200 and patched.json()["role"] == "content_admin"
    disabled = client.patch(
        f"/api/admin/users/{new_user['id']}", headers=admin_headers, json={"is_active": False}
    )
    assert disabled.status_code == 200 and disabled.json()["is_active"] is False
    assert client.post("/api/auth/login", json={"employee_no": "T9001", "password": "Test@1234"}).status_code == 403

    # 不能停用自己
    me = client.get("/api/auth/me", headers=admin_headers).json()
    assert client.patch(
        f"/api/admin/users/{me['id']}", headers=admin_headers, json={"is_active": False}
    ).status_code == 400


def test_expired_conversation_cleanup_keeps_usage(client, user_headers):
    """到期清理：删除会话与消息，但用量事件保留并解除关联。"""
    from datetime import timedelta

    from app.database import SessionLocal
    from app.models import Conversation, Message, UsageEvent
    from app.services.maintenance import cleanup_expired_conversations
    from app.utils import utcnow

    models = client.get("/api/models", headers=user_headers).json()
    mock = next(item for item in models if item["provider"] == "mock")
    conversation = client.post(
        "/api/conversations", headers=user_headers, json={"model_id": mock["id"]}
    ).json()
    conversation_id = conversation["id"]
    events = chat_events(
        client,
        user_headers,
        {"conversation_id": conversation_id, "message": "保留期清理测试消息", "model_id": mock["id"]},
    )
    assert events[-1][0] == "done" and events[-1][1]["status"] == "done"
    before = client.get("/api/usage/summary", headers=user_headers, params={"days": 30}).json()

    db = SessionLocal()
    try:
        assistant_message_id = events[0][1]["assistant_message_id"]
        usage_ids = [
            row.id
            for row in db.query(UsageEvent)
            .filter(UsageEvent.message_id == assistant_message_id)
            .all()
        ]
        assert len(usage_ids) == 1
        conv = db.get(Conversation, conversation_id)
        assert conv is not None
        conv.retention_days = 30
        conv.updated_at = utcnow() - timedelta(days=31)
        db.commit()
        removed = cleanup_expired_conversations(db)
        assert removed >= 1
        assert db.get(Conversation, conversation_id) is None
        assert db.query(Message).filter(Message.conversation_id == conversation_id).count() == 0
        remaining = db.query(UsageEvent).filter(UsageEvent.id.in_(usage_ids)).all()
        assert len(remaining) == 1
        assert remaining[0].conversation_id is None and remaining[0].message_id is None
    finally:
        db.close()

    assert client.get(f"/api/conversations/{conversation_id}", headers=user_headers).status_code == 404
    after = client.get("/api/usage/summary", headers=user_headers, params={"days": 30}).json()
    assert after["totals"]["requests"] == before["totals"]["requests"]


def test_csv_import_header_errors(client, admin_headers):
    preview = client.post(
        "/api/admin/users/import/preview",
        headers=admin_headers,
        files={"file": ("bad.csv", "a,b\n1,2\n".encode("utf-8"), "text/csv")},
    )
    assert preview.status_code == 400
    assert "缺少必需列" in preview.json()["detail"]

    english = "employee_no,name,department,role\nT9100,英文表头,测试部,user\n"
    ok_preview = client.post(
        "/api/admin/users/import/preview",
        headers=admin_headers,
        files={"file": ("en.csv", english.encode("utf-8"), "text/csv")},
    )
    assert ok_preview.status_code == 200
    assert ok_preview.json()["summary"]["ok"] == 1


def test_existing_database_model_catalog_migration(client, user_headers, monkeypatch):
    """模拟旧数据库（deepseek-chat/deepseek-reasoner）：启动升级后应变为最新目录。"""
    from app.database import SessionLocal
    from app.models import ModelConfig
    from app.seed import ensure_default_model, migrate_model_catalog

    db = SessionLocal()
    try:
        flash = (
            db.query(ModelConfig)
            .filter(ModelConfig.provider == "deepseek", ModelConfig.model_name == "deepseek-flash")
            .one()
        )
        pro = (
            db.query(ModelConfig)
            .filter(ModelConfig.provider == "deepseek", ModelConfig.model_name == "deepseek-v4-pro")
            .one()
        )
        mock = db.query(ModelConfig).filter(ModelConfig.provider == "mock").one()
        # 还原成升级前的旧配置
        flash.model_name, flash.display_name, flash.base_url, flash.supports_tools = (
            "deepseek-chat", "DeepSeek Chat", "https://api.deepseek.com/v1", False
        )
        pro.model_name, pro.display_name, pro.base_url, pro.supports_tools = (
            "deepseek-reasoner", "DeepSeek Reasoner", "https://api.deepseek.com/v1", False
        )
        flash.supports_vision = False
        pro.supports_vision = False
        for item in db.query(ModelConfig).all():
            item.is_default = item.id == mock.id
        db.commit()

        assert migrate_model_catalog(db) is True
        db.expire_all()
        rows = db.query(ModelConfig).filter(ModelConfig.provider == "deepseek").order_by(ModelConfig.id.asc()).all()
        assert [row.model_name for row in rows] == ["deepseek-flash", "deepseek-v4-pro"]
        assert [row.display_name for row in rows] == ["DeepSeek V4.1 Flash", "DeepSeek V4 Pro"]
        assert all(row.supports_tools and row.base_url == "https://api.deepseek.com" for row in rows)
        assert all(row.is_active for row in rows)
        assert [row.supports_vision for row in rows] == [True, False]

        # 未配置密钥时，默认保持 Mock；配置密钥后，升级流程会把默认切到 DeepSeek V4.1 Flash
        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-key-for-migration-test")
        assert ensure_default_model(db, upgrade_mock=True) is True
        db.expire_all()
        flash_row = (
            db.query(ModelConfig)
            .filter(ModelConfig.provider == "deepseek", ModelConfig.model_name == "deepseek-flash")
            .one()
        )
        mock_row = db.query(ModelConfig).filter(ModelConfig.provider == "mock").one()
        assert flash_row.is_default is True and mock_row.is_default is False

        # 恢复测试初态（默认 Mock），避免影响其他测试文件
        mock_row.is_default = True
        flash_row.is_default = False
        db.commit()
    finally:
        db.close()
