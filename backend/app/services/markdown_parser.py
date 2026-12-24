"""轻量 Markdown 解析：读取可选 YAML 风格头部信息，提取名称、说明与正文。

为减少部署依赖，不引入 PyYAML；仅支持 `key: value` 单行头部字段，
足够满足蓝图示例（name / description）与技能说明导入。
"""
from __future__ import annotations

import re
from typing import Any, Dict, Tuple


def _split_frontmatter(text: str) -> Tuple[Dict[str, str], str]:
    """拆出 --- 包围的头部信息与正文。解析失败时按“无头部”处理。"""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, text
    meta: Dict[str, str] = {}
    end_index = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end_index = index
            break
    if end_index is None:
        return {}, text
    for line in lines[1:end_index]:
        if ":" in line:
            key, value = line.split(":", 1)
            key = key.strip()
            if key:
                meta[key] = value.strip().strip('"').strip("'")
    body = "\n".join(lines[end_index + 1 :]).strip()
    return meta, body


def _first_heading(body: str) -> str:
    """提取第一个一级标题。"""
    match = re.search(r"^#\s+(.+?)\s*$", body, flags=re.MULTILINE)
    return match.group(1).strip() if match else ""


def _first_plain_paragraph(body: str) -> str:
    """提取第一段非标题、非空的普通文本作为说明。"""
    for raw in body.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("```"):
            continue
        return re.sub(r"\s+", " ", line)[:180]
    return ""


def parse_agent_markdown(text: str, fallback_name: str = "未命名智能体") -> Dict[str, Any]:
    """解析智能体 Markdown：返回 {name, description, prompt, raw}。"""
    raw = (text or "").strip()
    if not raw:
        raise ValueError("Markdown 文件内容为空")
    meta, body = _split_frontmatter(raw)
    prompt = body.strip() or raw
    name = (meta.get("name") or _first_heading(body) or fallback_name).strip()[:80]
    description = (meta.get("description") or _first_plain_paragraph(body) or "由 Markdown 导入的智能体").strip()[:300]
    return {"name": name, "description": description, "prompt": prompt, "raw": raw}


def parse_skill_markdown(text: str, fallback_name: str = "未命名技能") -> Dict[str, Any]:
    """解析文本技能 Markdown：返回 {name, description, definition}。"""
    raw = (text or "").strip()
    if not raw:
        raise ValueError("Markdown 文件内容为空")
    meta, body = _split_frontmatter(raw)
    definition = body.strip() or raw
    name = (meta.get("name") or _first_heading(body) or fallback_name).strip()[:80]
    description = (meta.get("description") or _first_plain_paragraph(body) or "由 Markdown 导入的技能").strip()[:300]
    return {"name": name, "description": description, "definition": definition}
