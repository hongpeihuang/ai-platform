"""通用工具函数：时间、文本、文件名、Token 估算与 JSON 清洗。"""
from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

# 演示模型估算：DeepSeek 官方图片按每张最多约 384 tokens 计费，这里作为粗略估算上界。
IMAGE_TOKEN_ESTIMATE = 384


def utcnow() -> datetime:
    """统一使用 UTC 无时区的 naive datetime 入库，接口输出时补 Z。

    Python 3.15 已弃用 datetime.utcnow()；这里显式取带时区的 UTC 时间再移除 tzinfo，
    既兼容既有 SQLite 存储格式，也避免触发弃用告警。
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_iso(value: Optional[datetime]) -> Optional[str]:
    """把数据库时间转为带 Z 的 ISO 8601，前端可直接 new Date() 解析。"""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def estimate_tokens(text: str) -> int:
    """粗略估算 Token 数：中文按 1 字≈1 Token，其他字符按 4 字符≈1 Token。

    仅用于演示模型或无法获取供应商用量时的提示性估算；真实模型优先使用供应商返回的 usage。
    """
    if not text:
        return 0
    cjk = len(re.findall(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]", text))
    rest = max(0, len(text) - cjk)
    return max(1, cjk + math.ceil(rest / 4))


def content_text_and_images(content: Any) -> Tuple[str, int]:
    """从字符串或 OpenAI 多模态 content blocks 中提取文本与图片数量。

    支持 `{"type":"text","text":...}` 与 `{"type":"image_url","image_url":...}`；
    其它块按 JSON 文本粗略计入，便于 Mock 估算与旧数据兼容。
    """
    if content is None:
        return "", 0
    if isinstance(content, str):
        return content, 0
    if isinstance(content, list):
        texts: List[str] = []
        images = 0
        for block in content:
            if isinstance(block, dict):
                block_type = block.get("type")
                if block_type in ("text", "input_text"):
                    texts.append(str(block.get("text") or ""))
                elif block_type in ("image_url", "input_image"):
                    images += 1
                else:
                    texts.append(json.dumps(block, ensure_ascii=False))
            elif block is not None:
                texts.append(str(block))
        return "\n".join(text for text in texts if text), images
    return str(content), 0


def estimate_messages_tokens(messages: list) -> int:
    """估算一组聊天消息的输入 Token（包含消息格式开销的近似值）。"""
    total = 0
    for item in messages:
        text, images = content_text_and_images(item.get("content"))
        total += estimate_tokens(text) + images * IMAGE_TOKEN_ESTIMATE + 4
    return max(1, total)


def safe_filename(name: str, fallback: str = "download") -> str:
    """清理文件名中的路径分隔符与 Windows/Linux 非法字符。"""
    name = (name or "").strip().replace("\\", "_").replace("/", "_")
    name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", name)
    name = name.strip(" .") or fallback
    return name[:120]


def parse_json_object(text: str) -> Dict[str, Any]:
    """解析 JSON 对象；失败时抛出带中文提示的 ValueError。"""
    try:
        data = json.loads(text)
    except Exception as exc:  # noqa: BLE001 - 统一转为用户可读错误
        raise ValueError("参数不是合法的 JSON") from exc
    if not isinstance(data, dict):
        raise ValueError("参数必须是 JSON 对象")
    return data


def clean_json_schema(node: Any) -> Any:
    """移除 UI 扩展字段（x-*），得到供应商可接受的标准 JSON Schema。

    保留 title/description 等标准字段；对嵌套对象递归处理。
    """
    if isinstance(node, dict):
        return {
            key: clean_json_schema(value)
            for key, value in node.items()
            if not str(key).startswith("x-")
        }
    if isinstance(node, list):
        return [clean_json_schema(item) for item in node]
    return node


def truncate(text: Optional[str], limit: int) -> str:
    """截断长文本用于摘要或事件消息，避免超大 payload。"""
    text = text or ""
    return text if len(text) <= limit else text[: max(0, limit - 1)] + "…"


def make_conversation_title(text: str, limit: int = 28) -> str:
    """用首条用户消息生成会话标题（压缩空白并截断）。"""
    normalized = re.sub(r"\s+", " ", (text or "")).strip()
    if not normalized:
        return "新对话"
    return normalized[:limit] + ("…" if len(normalized) > limit else "")
