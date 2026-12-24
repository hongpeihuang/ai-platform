"""周报生成器插件的本地测试（可选，随示例插件附带）。

在 platform 项目根目录执行：
    .\.venv\Scripts\python.exe -m pytest samples\plugins\weekly_report_plugin -q
"""
from __future__ import annotations

import json

import handler


def test_run_generates_markdown_artifact(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = handler.run(
        {
            "title": "第 52 周工作周报",
            "period": "2026-12-15 ~ 2026-12-21",
            "highlights": ["完成多模态图片输入", "上线技能插件一键安装"],
            "todos": ["补充真实模型验收记录"],
        },
        {"job_id": 42, "plugin_id": "weekly_report_plugin"},
    )
    assert result["summary"].startswith("已生成《第 52 周工作周报》")
    assert result["data"]["highlight_count"] == 2
    assert result["data"]["job_id"] == 42
    assert result["artifacts"][0]["path"] == "weekly_report.md"
    content = (tmp_path / "weekly_report.md").read_text(encoding="utf-8")
    assert "# 第 52 周工作周报" in content
    assert "- 完成多模态图片输入" in content
    assert "- [ ] 补充真实模型验收记录" in content
    # 返回值必须可 JSON 序列化
    json.dumps(result, ensure_ascii=False)


def test_run_rejects_missing_title_or_highlights(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    try:
        handler.run({"title": "", "highlights": ["x"]})
    except ValueError as exc:
        assert "标题" in str(exc)
    else:
        raise AssertionError("缺少标题时应抛出 ValueError")

    try:
        handler.run({"title": "测试周报", "highlights": []})
    except ValueError as exc:
        assert "本周亮点" in str(exc)
    else:
        raise AssertionError("缺少亮点时应抛出 ValueError")
