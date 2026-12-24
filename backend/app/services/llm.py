"""模型适配层：统一 OpenAI 兼容协议，支持 DeepSeek、Ollama、通用兼容服务与演示模型。

对外暴露：
- model_configured(model)：服务端是否具备调用条件（只检查环境变量是否存在，不读取明文到响应）
- stream_chat(model, messages, tools=None, temperature=0.7)：异步生成事件流
- check_model(model)：连接测试
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from typing import Any, AsyncGenerator, Dict, List, Optional

import httpx

from ..models import ModelConfig
from ..utils import content_text_and_images, estimate_messages_tokens, estimate_tokens

logger = logging.getLogger(__name__)

# 生成内容可能较长（尤其本地 7B 模型），读取超时需大于模型思考时间。
HTTP_TIMEOUT = httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0)


class LLMError(Exception):
    """模型调用错误。attempted=True 表示请求已发往模型供应商，用量应记为未知。"""

    def __init__(self, message: str, attempted: bool = False):
        super().__init__(message)
        self.attempted = attempted


def _api_key(model: ModelConfig) -> str:
    """从环境变量读取密钥；密钥永远不落库、不返回给前端。"""
    if not model.api_key_env:
        return ""
    return os.getenv(model.api_key_env, "").strip()


def model_configured(model: ModelConfig) -> bool:
    """判断模型是否可用。Ollama 是否在线由连接测试与调用时报错提示。"""
    if model.provider in ("mock", "ollama"):
        return True
    if model.provider in ("deepseek", "openai_compatible"):
        return bool(_api_key(model))
    return False


def _chat_url(base_url: str) -> str:
    """拼接 chat/completions 地址，兼容用户填写到 /v1 或完整端点两种写法。"""
    base = (base_url or "").rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return f"{base}/chat/completions"


def _models_url(base_url: str) -> str:
    base = (base_url or "").rstrip("/")
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    return f"{base}/models"


def _normalize_usage(raw: Any) -> Optional[Dict[str, int]]:
    """把不同供应商的 usage 字段归一为 input/output/total。缺失关键字段时返回 None。"""
    if not isinstance(raw, dict):
        return None
    input_tokens = raw.get("prompt_tokens", raw.get("input_tokens"))
    output_tokens = raw.get("completion_tokens", raw.get("output_tokens"))
    total_tokens = raw.get("total_tokens")
    if input_tokens is None and output_tokens is None:
        return None
    try:
        input_value = int(input_tokens or 0)
        output_value = int(output_tokens or 0)
        total_value = int(total_tokens) if total_tokens is not None else input_value + output_value
    except (TypeError, ValueError):
        return None
    return {"input_tokens": input_value, "output_tokens": output_value, "total_tokens": total_value}


def _error_message_from_body(response: httpx.Response, raw_body: bytes) -> str:
    """从供应商错误响应中提取可读信息，附加常见 HTTP 状态的中文提示。"""
    detail = ""
    try:
        payload = json.loads(raw_body.decode("utf-8", errors="replace"))
        error = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(error, dict):
            detail = str(error.get("message") or error.get("code") or "")
        elif error:
            detail = str(error)
        elif isinstance(payload, dict) and payload.get("message"):
            detail = str(payload["message"])
    except Exception:  # noqa: BLE001
        detail = raw_body.decode("utf-8", errors="replace")[:300]
    status = response.status_code
    prefix = {
        400: "模型请求参数错误（400）",
        401: "模型鉴权失败（401），请检查 API Key 配置",
        402: "模型账户余额不足（402），请检查供应商账户",
        403: "模型无访问权限（403）",
        404: "模型或接口地址不存在（404），请检查模型名与 base_url",
        429: "模型调用过于频繁或额度不足（429），请稍后重试",
    }.get(status, f"模型服务返回错误（{status}）")
    return f"{prefix}：{detail[:400]}" if detail else prefix


# ===========================================================================
# 演示模型
# ===========================================================================
def _mock_reply(messages: List[Dict[str, Any]]) -> str:
    """生成演示回复。它不会访问任何外部网络，仅用于验证平台完整链路。"""
    system_content = next((m.get("content") for m in messages if m.get("role") == "system"), "")
    system, _ = content_text_and_images(system_content)
    user = ""
    image_count = 0
    for item in reversed(messages):
        if item.get("role") == "user":
            user, image_count = content_text_and_images(item.get("content"))
            user = user.strip()
            break
    combined = f"{system}\n{user}"
    excerpt = user.replace("\n", " ")[:120]

    if image_count:
        content = (
            f"## 已收到 {image_count} 张图片\n\n"
            f"我收到了你的消息：**{excerpt or '（仅图片，无文字）'}**，并成功接收了 **{image_count} 张图片**。\n\n"
            "当前是**演示模型（Mock）**：它只能验证“图片上传 → 绑定消息 → 多模态内容块 → 模型输入”的完整链路，"
            "**不会真正识别图片内容**。\n\n"
            "要获得真实的图片理解，请：\n"
            "- 配置 `DEEPSEEK_API_KEY`，在「模型管理」选择 **DeepSeek V4.1 Flash**（官方支持图像理解）；或\n"
            "- 管理员在「模型管理」中添加并勾选“支持图片理解（多模态）”的 OpenAI 兼容视觉模型 / Ollama 视觉模型。\n\n"
            "> 图片已保存在本平台 data/attachments 目录，并随本次用户消息一起保存。"
        )
    elif any(keyword in combined for keyword in ("月度报告", "月报")):
        content = (
            "## 月度业务报告（演示框架）\n\n"
            f"我收到了你的请求：**{excerpt or '整理月度报告'}**。\n\n"
            "演示模型不会读取或计算真实业务数据，下面给出一份可直接复用的报告结构：\n\n"
            "### 一、本月摘要\n- 说明本月整体经营情况、目标达成率与关键变化。\n- 建议补充：本月销售额、回款额、新增客户数。\n\n"
            "### 二、关键指标\n| 指标 | 本月数值 | 上月数值 | 环比 | 说明 |\n"
            "|---|---|---|---|---|\n| 销售额 | 待补充 | 待补充 | 待补充 | 含税/不含税口径需确认 |\n"
            "| 订单数 | 待补充 | 待补充 | 待补充 | 区分新客/老客 |\n| 毛利率 | 待补充 | 待补充 | 待补充 | 由财务口径确认 |\n\n"
            "### 三、问题与风险\n- 列出未达预期的指标及原因分析。\n\n"
            "### 四、下月计划与待确认事项\n- 列出责任人与截止时间；数据缺口请业务负责人确认。\n\n"
        )
    elif any(keyword in combined for keyword in ("数据分析", "分析表格", "统计")):
        content = (
            "## 数据分析（演示指引）\n\n"
            f"关于「{excerpt or '表格分析'}」，演示模型不会直接计算结果。你可以：\n\n"
            "1. 在「技能组件」页找到 **数据分析**，上传 CSV 文件；\n"
            "2. 填写要分析的数值列、分组列（可选）与分析目标后提交任务；\n"
            "3. 等待任务完成后查看统计摘要、分组表与 SVG 图表并下载产物。\n\n"
            "> 数据文件只保存在本平台 data 目录，不会发送给演示模型。"
        )
    elif any(keyword in combined for keyword in ("业务查询", "业务数据", "查询")):
        content = (
            "## 业务查询（演示指引）\n\n"
            f"我收到了你的查询请求：**{excerpt or '业务查询'}**。\n\n"
            "当前平台的「业务查询」技能与“内置业务数据（MCP）”提供三类演示数据：\n"
            "- 月度销售（monthly_sales）\n- 员工信息（employee_lookup）\n- 库存（inventory）\n\n"
            "请在「技能组件」页运行 **业务查询** 技能，或在智能体中绑定对应的技能 / MCP 工具。\n"
            "真实业务数据需要由数据负责人确认查询范围与字段含义后再接入。"
        )
    elif any(keyword in combined for keyword in ("文档", "纪要", "大纲", "报告")):
        content = (
            "## 文档结构建议（演示）\n\n"
            f"针对「{excerpt or '文档生成'}」，建议按以下结构组织内容：\n\n"
            "1. **背景与目标**：说明文档要解决的问题与读者对象；\n"
            "2. **核心内容**：分 2-4 个章节，每章先给结论再给依据；\n"
            "3. **行动项**：列出负责人、截止时间与验收标准；\n"
            "4. **附件与待确认事项**：注明数据来源与仍需确认的问题。\n\n"
            "需要生成可下载的 DOCX 文件时，请在「技能组件」页运行 **文档生成** 技能。"
        )
    else:
        content = (
            "你好！我是企业 AI 工作台的**演示模型**。\n\n"
            f"我收到了你的消息：**{excerpt or '（空消息）'}**。\n\n"
            "这条回复证明以下链路已经走通：登录鉴权 → 会话持久化 → SSE 流式输出 → Token 用量记录。\n\n"
            "接下来你可以：\n"
            "- 在「模型管理」中配置 DeepSeek API Key，或启动本地 Ollama 后切换到真实模型；\n"
            "- 在「我的智能体」中导入 Markdown 提示词，创建并绑定技能；\n"
            "- 在「技能组件」中试运行文档生成、数据分析与业务查询。\n\n"
        )
    footer = (
        "\n\n---\n> 当前为平台演示模型（Mock），不会访问外部服务，也不代表真实模型回答。"
        "请到「模型管理」配置真实模型后重新提问。"
    )
    return content + footer


async def _stream_mock(messages: List[Dict[str, Any]]) -> AsyncGenerator[Dict[str, Any], None]:
    """演示模型流式输出：模拟首字延迟并分片返回，Token 用量标记为 estimated。"""
    await asyncio.sleep(0.25)
    reply = _mock_reply(messages)
    # 按固定长度切片，避免一次性推送导致前端看不到流式效果
    for index in range(0, len(reply), 4):
        yield {"type": "token", "text": reply[index : index + 4]}
        await asyncio.sleep(0.012)
    input_tokens = estimate_messages_tokens(messages)
    output_tokens = estimate_tokens(reply)
    yield {
        "type": "usage",
        "usage": {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "source": "estimated",
        },
    }


# ===========================================================================
# OpenAI 兼容流式调用（DeepSeek / Ollama / openai_compatible）
# ===========================================================================
async def stream_chat(
    model: ModelConfig,
    messages: List[Dict[str, Any]],
    tools: Optional[List[Dict[str, Any]]] = None,
    temperature: float = 0.7,
    tool_choice: Optional[str] = None,
) -> AsyncGenerator[Dict[str, Any], None]:
    """调用模型并以事件流形式产出结果。

    事件类型：
    - {"type":"token","text":"..."}                增量文本
    - {"type":"tool_calls","calls":[...]}          模型请求调用工具（仅在传入 tools 时可能出现）
    - {"type":"usage","usage":{...}}               供应商返回的 token 用量（可能不出现）
    """
    if model.provider == "mock":
        async for event in _stream_mock(messages):
            yield event
        return

    if model.provider not in ("deepseek", "ollama", "openai_compatible"):
        raise LLMError(f"不支持的模型供应商：{model.provider}", attempted=False)
    if not model.base_url:
        raise LLMError(f"模型「{model.display_name}」未配置 base_url", attempted=False)
    if model.provider in ("deepseek", "openai_compatible") and not _api_key(model):
        env_name = model.api_key_env or "（未指定环境变量）"
        raise LLMError(
            f"模型「{model.display_name}」未配置密钥：请在服务端 .env 设置 {env_name} 后重启服务。",
            attempted=False,
        )

    headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
    key = _api_key(model)
    if key:
        headers["Authorization"] = f"Bearer {key}"
    payload: Dict[str, Any] = {
        "model": model.model_name,
        "messages": messages,
        "stream": True,
        "temperature": temperature,
    }
    if model.provider == "deepseek":
        # DeepSeek 在最后一个 chunk 返回 usage；其它兼容服务不一定支持该参数，故仅对 DeepSeek 开启。
        payload["stream_options"] = {"include_usage": True}
    if tools:
        payload["tools"] = tools
        # 首轮自动决定是否调用工具；工具执行后的收尾生成传 "none"，保留工具定义以兼容严格校验历史消息的服务
        payload["tool_choice"] = tool_choice or "auto"

    url = _chat_url(model.base_url)
    completed = False
    usage_raw: Any = None
    tool_calls_acc: Dict[int, Dict[str, Any]] = {}
    url_host = model.base_url.split("//")[-1].split("/")[0] if "//" in model.base_url else model.base_url

    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            async with client.stream("POST", url, headers=headers, json=payload) as response:
                if response.status_code >= 400:
                    raw_body = await response.aread()
                    raise LLMError(_error_message_from_body(response, raw_body), attempted=True)
                async for raw_line in response.aiter_lines():
                    line = raw_line.strip()
                    if not line or line.startswith(":"):
                        continue
                    if not line.startswith("data:"):
                        # 忽略 event: / id: 等 SSE 控制行
                        continue
                    data_text = line[5:].strip()
                    if data_text == "[DONE]":
                        completed = True
                        break
                    try:
                        chunk = json.loads(data_text)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    if chunk.get("error"):
                        error = chunk["error"]
                        detail = error.get("message") if isinstance(error, dict) else str(error)
                        raise LLMError(f"模型返回错误：{str(detail)[:300]}", attempted=True)
                    if chunk.get("usage"):
                        usage_raw = chunk["usage"]
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    content_piece = delta.get("content")
                    if content_piece:
                        yield {"type": "token", "text": str(content_piece)}
                    # 流式工具调用增量（按 index 聚合 id/name/arguments）
                    for piece in delta.get("tool_calls") or []:
                        if not isinstance(piece, dict):
                            continue
                        index = int(piece.get("index", 0) or 0)
                        slot = tool_calls_acc.setdefault(
                            index,
                            {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                        )
                        if piece.get("id"):
                            slot["id"] = str(piece["id"])
                        function_piece = piece.get("function") or {}
                        if function_piece.get("name"):
                            # 个别兼容服务每个 chunk 都会重复发送完整函数名，只在为空时赋值避免重复
                            if not slot["function"]["name"]:
                                slot["function"]["name"] = str(function_piece["name"])
                        if function_piece.get("arguments"):
                            slot["function"]["arguments"] += str(function_piece["arguments"])
    except LLMError:
        raise
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise LLMError(
            f"无法连接模型服务 {url_host}。请检查网络、模型配置或 Ollama/模型服务是否已启动。",
            attempted=True,
        ) from exc
    except (httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout) as exc:
        raise LLMError("模型服务响应超时，请稍后重试或检查模型负载。", attempted=True) from exc
    except httpx.HTTPError as exc:
        raise LLMError(f"模型服务请求失败：{exc}", attempted=True) from exc

    normalized_usage = _normalize_usage(usage_raw)
    if tool_calls_acc and not completed:
        # 部分兼容服务不发送 [DONE]，已收到完整 tool_calls 时仍视为成功
        completed = True
    if tool_calls_acc:
        calls = []
        for index in sorted(tool_calls_acc.keys()):
            slot = tool_calls_acc[index]
            if not slot["id"]:
                slot["id"] = f"call_{uuid.uuid4().hex[:12]}"
            calls.append(slot)
        yield {"type": "tool_calls", "calls": calls}
    if normalized_usage:
        yield {"type": "usage", "usage": normalized_usage}
    if not completed:
        # 并非所有 OpenAI 兼容服务都会发送 [DONE]；HTTP 流正常结束即视为完成，
        # 未返回 usage 时由调用方按规则标记为 unknown（待核对）。
        logger.debug("模型流结束但未收到 [DONE] 标记，按流正常结束处理")


async def check_model(model: ModelConfig) -> Dict[str, Any]:
    """连接测试：演示模型直接通过；其它模型请求 /models 验证地址与鉴权。"""
    started = time.perf_counter()
    if model.provider == "mock":
        return {"ok": True, "latency_ms": 0, "detail": "演示模型始终可用，不访问外部网络。"}
    if model.provider in ("deepseek", "openai_compatible") and not _api_key(model):
        return {
            "ok": False,
            "latency_ms": 0,
            "detail": f"未配置密钥：请在服务端 .env 设置 {model.api_key_env or 'API Key 环境变量'} 并重启服务。",
        }
    if not model.base_url:
        return {"ok": False, "latency_ms": 0, "detail": "未配置 base_url。"}
    headers: Dict[str, str] = {}
    key = _api_key(model)
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0)) as client:
            response = await client.get(_models_url(model.base_url), headers=headers)
        latency_ms = int((time.perf_counter() - started) * 1000)
        if response.status_code >= 400:
            detail = _error_message_from_body(response, response.content)
            return {"ok": False, "latency_ms": latency_ms, "detail": detail}
        # 返回模型列表时顺便确认配置的模型名存在；/models 不返回模型列表时不强求
        detail = "连接成功，服务可访问。"
        try:
            data = response.json()
            names = [str(item.get("id", "")) for item in (data.get("data") or []) if isinstance(item, dict)]
            if names and model.model_name not in names:
                detail = f"服务可访问，但模型列表中未找到「{model.model_name}」，请确认模型名称。"
                return {"ok": False, "latency_ms": latency_ms, "detail": detail}
        except Exception:  # noqa: BLE001 - 解析失败不影响连接成功结论
            pass
        return {"ok": True, "latency_ms": latency_ms, "detail": detail}
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        return {
            "ok": False,
            "latency_ms": latency_ms,
            "detail": "无法连接模型服务，请检查 base_url、网络或本地 Ollama 是否已启动。",
        }
    except httpx.HTTPError as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        return {"ok": False, "latency_ms": latency_ms, "detail": f"连接测试失败：{exc}"}
    except Exception as exc:  # noqa: BLE001
        latency_ms = int((time.perf_counter() - started) * 1000)
        return {"ok": False, "latency_ms": latency_ms, "detail": f"连接测试异常：{exc}"}
