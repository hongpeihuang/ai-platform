"""周报生成器插件（技能插件开发示例）。

约定：
- 入口函数 `run(input, context=None)` 接收一个 dict 输入，返回 JSON 可序列化的 dict；
- 在子进程当前工作目录（PLUGIN_WORKSPACE）写入产物文件，并在返回值 `artifacts`
  中用相对路径声明；平台会复制到 data/artifacts 并生成下载卡片；
- 可选第二个参数 `context` 含 job_id / user_id / plugin_id / plugin_version / workspace。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List


def _clean_list(value: Any, label: str, required: bool = False) -> List[str]:
    if value is None:
        items: List[str] = []
    elif isinstance(value, list):
        items = [str(item).strip() for item in value if str(item).strip()]
    else:
        raise ValueError(f"{label}必须是字符串数组")
    if required and not items:
        raise ValueError(f"{label}至少填写一项")
    return items[:12]


def run(input: Dict[str, Any], context: Dict[str, Any] | None = None) -> Dict[str, Any]:
    if not isinstance(input, dict):
        raise ValueError("input 必须是 JSON 对象")
    title = str(input.get("title") or "").strip()
    if not title:
        raise ValueError("缺少标题（title）")
    if len(title) > 80:
        raise ValueError("标题最多 80 个字符")
    period = str(input.get("period") or "").strip()[:60]
    highlights = _clean_list(input.get("highlights"), "本周亮点", required=True)
    todos = _clean_list(input.get("todos"), "下周待办")

    lines = [f"# {title}", ""]
    if period:
        lines.extend([f"> 时间范围：{period}", ""])
    lines.append("## 本周亮点")
    lines.extend(f"- {item}" for item in highlights)
    lines.append("")
    lines.append("## 下周待办")
    if todos:
        lines.extend(f"- [ ] {item}" for item in todos)
    else:
        lines.append("- [ ] （待补充）")
    lines.extend(["", "---", "由「周报生成器」技能插件生成（示例插件，stdlib only）。"])
    markdown = "\n".join(lines) + "\n"

    # 平台把本次插件调用的工作目录作为 cwd；这里写到相对路径，返回值声明 artifacts。
    Path("weekly_report.md").write_text(markdown, encoding="utf-8")

    result: Dict[str, Any] = {
        "summary": f"已生成《{title}》：{len(highlights)} 项亮点、{len(todos)} 项待办。",
        "data": {
            "title": title,
            "period": period,
            "highlight_count": len(highlights),
            "todo_count": len(todos),
            "job_id": (context or {}).get("job_id"),
            "plugin_id": (context or {}).get("plugin_id"),
        },
        "artifacts": [
            {
                "filename": f"{title}-周报.md",
                "path": "weekly_report.md",
                "content_type": "text/markdown; charset=utf-8",
            }
        ],
    }
    return result
