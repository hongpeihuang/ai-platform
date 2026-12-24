"""流式对话路由：SSE 输出、停止生成、重新生成、工具调用与用量记录。"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
from collections import defaultdict
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import CONTEXT_MESSAGE_LIMIT, MAX_IMAGES_PER_MESSAGE
from ..database import SessionLocal, get_db
from ..deps import get_current_user
from ..models import (
    Agent,
    AgentSkill,
    AgentVersion,
    ChatAttachment,
    Conversation,
    Message,
    ModelConfig,
    Skill,
    SkillVersion,
    Upload,
    UsageEvent,
    User,
)
from ..services.chat_tools import build_tools_for_agent, execute_tool
from ..services.llm import LLMError, model_configured, stream_chat
from ..services.skill_runtime import resolve_data_path
from ..utils import (
    estimate_messages_tokens,
    estimate_tokens,
    make_conversation_title,
    utcnow,
)
from .conversations import default_active_model, get_owned_conversation

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/chat", tags=["对话"])

PLATFORM_GUIDE = (
    "你是企业 AI 工作台中的智能体。请使用简体中文，回答准确、可执行、结构清晰。\n"
    "信息不足时先说明并提问；不要编造数据、政策或未执行的工具结果。\n"
    "当提供了工具时，仅在用户需求确实需要时调用，并严格按参数 schema 传参。"
)
GENERAL_ASSISTANT_PROMPT = "你是一名严谨、友好的企业 AI 助手，擅长日常问答、写作与信息整理。"
SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


class ChatStreamRequest(BaseModel):
    conversation_id: int
    message: Optional[str] = None
    regenerate_message_id: Optional[int] = None
    model_id: Optional[int] = None
    # 先通过 POST /api/attachments 上传图片得到附件 id；发送时绑定到本条用户消息
    attachment_ids: List[int] = Field(default_factory=list)


def _sse(event: str, data: Dict[str, Any]) -> str:
    """构造标准 SSE 事件。data 使用 JSON，确保中文与换行安全传输。"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _resolve_model(
    db: Session, conversation: Conversation, requested_model_id: Optional[int]
) -> ModelConfig:
    """选择本次生成使用的模型：显式指定 > 会话当前模型 > 默认启用模型。"""
    model: Optional[ModelConfig] = None
    if requested_model_id is not None:
        model = db.get(ModelConfig, requested_model_id)
        if model is None:
            raise HTTPException(status_code=404, detail="模型配置不存在")
        if not model.is_active:
            raise HTTPException(status_code=400, detail="该模型已停用")
    else:
        if conversation.model_id:
            candidate = db.get(ModelConfig, conversation.model_id)
            if candidate is not None and candidate.is_active:
                model = candidate
        if model is None:
            model = default_active_model(db)
    if model is None:
        raise HTTPException(status_code=400, detail="暂无可用模型，请先在模型管理中启用模型")
    if not model_configured(model):
        env_name = model.api_key_env or "对应的 API Key 环境变量"
        raise HTTPException(
            status_code=400,
            detail=f"模型「{model.display_name}」尚未配置密钥，请在服务端 .env 设置 {env_name} 后重启服务。",
        )
    return model


def _current_agent_version(db: Session, agent: Optional[Agent]) -> Optional[AgentVersion]:
    if agent is None:
        return None
    version = None
    if agent.current_version_id:
        version = db.get(AgentVersion, agent.current_version_id)
    if version is None:
        version = (
            db.query(AgentVersion)
            .filter(AgentVersion.agent_id == agent.id)
            .order_by(AgentVersion.id.desc())
            .first()
        )
    return version


def _attachments_by_message(
    db: Session, messages: List[Message]
) -> Dict[int, List[ChatAttachment]]:
    """一次性取出一批用户消息绑定的图片附件，避免历史拼装时逐条查询。"""
    message_ids = [message.id for message in messages if message.role == "user"]
    if not message_ids:
        return {}
    rows = (
        db.query(ChatAttachment)
        .filter(ChatAttachment.message_id.in_(message_ids))
        .order_by(ChatAttachment.id.asc())
        .all()
    )
    grouped: Dict[int, List[ChatAttachment]] = defaultdict(list)
    for row in rows:
        if row.message_id is not None:
            grouped[row.message_id].append(row)
    return grouped


def _attachment_content_block(attachment: ChatAttachment) -> Optional[Dict[str, Any]]:
    """把本地图片附件编码成 OpenAI 兼容的 image_url data URL 内容块。"""
    try:
        path = resolve_data_path(attachment.path)
        raw = path.read_bytes()
    except Exception as exc:  # noqa: BLE001 - 附件丢失不应让整个会话无法继续
        logger.warning("读取图片附件失败 attachment_id=%s: %s", attachment.id, exc)
        return None
    if not raw:
        return None
    encoded = base64.b64encode(raw).decode("ascii")
    return {
        "type": "image_url",
        "image_url": {"url": f"data:{attachment.content_type};base64,{encoded}"},
    }


def _content_as_blocks(content: Any) -> List[Dict[str, Any]]:
    if isinstance(content, list):
        return list(content)
    text = str(content or "")
    return [{"type": "text", "text": text}] if text else []


def _merge_history(
    messages: List[Message],
    attachments_by_message: Optional[Dict[int, List[ChatAttachment]]] = None,
    include_images: bool = True,
) -> List[Dict[str, Any]]:
    """把历史消息转成模型输入：跳过空/错误回复，合并连续同角色并保证首条为 user。

    带图片的用户消息会转换成 OpenAI 兼容的多模态 content blocks：
    `[{"type":"text",...}, {"type":"image_url","image_url":{"url":"data:image/...;base64,..."}}]`。
    当当前模型不支持视觉时（include_images=False），历史图片会省略并留下文字说明。
    """
    attachments_by_message = attachments_by_message or {}
    result: List[Dict[str, Any]] = []
    for message in messages:
        text = (message.content or "").strip()
        attachments = attachments_by_message.get(message.id, []) if message.role == "user" else []
        blocks: List[Dict[str, Any]] = []
        if include_images and attachments:
            if text:
                blocks.append({"type": "text", "text": text})
            for attachment in attachments:
                block = _attachment_content_block(attachment)
                if block is not None:
                    blocks.append(block)
        if not text and not blocks:
            if not attachments:
                continue
            # 历史有图片但当前模型不支持视觉：保留占位说明，避免上下文完全空白
            blocks = [{"type": "text", "text": "（历史消息包含图片，当前模型不支持图片理解，图片已省略。）"}]
        role = "user" if message.role == "user" else "assistant"
        if role == "assistant" and message.status == "error":
            continue
        if blocks:
            content: Any = blocks
        else:
            content = text
            if attachments and not include_images:
                note = "（历史消息包含图片，当前模型不支持图片理解，图片已省略。）"
                content = f"{text}\n\n{note}" if text else note
        if result and result[-1]["role"] == role:
            previous = result[-1]["content"]
            if isinstance(previous, str) and isinstance(content, str):
                result[-1]["content"] = previous + "\n\n" + content
            else:
                merged = _content_as_blocks(previous) + _content_as_blocks(content)
                result[-1]["content"] = merged
        else:
            result.append({"role": role, "content": content})
    while result and result[0]["role"] != "user":
        result.pop(0)
    return result


def _build_system_prompt(
    db: Session,
    agent: Optional[Agent],
    version: Optional[AgentVersion],
    user_id: int,
    has_tools: bool,
) -> str:
    """拼接智能体提示词、平台约束与工具使用所需的上下文。"""
    base = version.prompt.strip() if version and version.prompt else GENERAL_ASSISTANT_PROMPT
    parts = [base, PLATFORM_GUIDE, f"当前日期：{utcnow().strftime('%Y-%m-%d')}（UTC）。"]
    # 已绑定的文本技能：只读取当前已发布版本，将其规范作为提示词上下文提供给模型（不执行代码）
    if agent is not None:
        text_skills = (
            db.query(Skill)
            .join(AgentSkill, AgentSkill.skill_id == Skill.id)
            .filter(
                AgentSkill.agent_id == agent.id,
                Skill.kind == "markdown",
                Skill.is_active.is_(True),
                Skill.current_version_id.isnot(None),
            )
            .order_by(Skill.id.asc())
            .all()
        )
        for skill in text_skills:
            published_version = db.get(SkillVersion, skill.current_version_id)
            if published_version is None or not (published_version.definition or "").strip():
                continue
            parts.append(
                f"## 参考技能规范：{skill.name}\n{published_version.definition.strip()[:8000]}"
            )
    if has_tools:
        uploads = (
            db.query(Upload)
            .filter(Upload.owner_id == user_id)
            .order_by(Upload.id.desc())
            .limit(5)
            .all()
        )
        if uploads:
            lines = ["当前用户最近上传的 CSV 文件（数据分析工具需要 file_id）："]
            for upload in uploads:
                lines.append(f"- file_id={upload.id}，文件名：{upload.filename}")
            parts.append("\n".join(lines))
        parts.append("你可以使用已绑定的工具；调用工具后，请基于工具返回结果作答。")
    return "\n\n".join(parts)


def _compute_usage(
    model: ModelConfig,
    usage_steps: List[Optional[Dict[str, Any]]],
    provider_messages: List[Dict[str, Any]],
    assistant_content: str,
    status: str,
    attempted: bool,
) -> Optional[Dict[str, Any]]:
    """汇总一次助手回复的用量。

    - 演示模型按文本长度估算，source=estimated；
    - 真实模型仅在完整结束且每一步都返回 usage 时记为 ok/provider；
    - 中途停止、失败、缺少 usage 时记为 unknown（前端显示“待核对”）。
    """
    if not attempted:
        return None
    if model.provider == "mock":
        input_tokens = estimate_messages_tokens(provider_messages)
        output_tokens = estimate_tokens(assistant_content)
        return {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "status": "ok",
            "source": "estimated",
        }
    if status == "done" and usage_steps and all(step is not None for step in usage_steps):
        input_tokens = sum(int(step.get("input_tokens") or 0) for step in usage_steps)  # type: ignore[union-attr]
        output_tokens = sum(int(step.get("output_tokens") or 0) for step in usage_steps)  # type: ignore[union-attr]
        total_tokens = sum(
            int(step.get("total_tokens") or 0) or 0 for step in usage_steps  # type: ignore[union-attr]
        )
        if total_tokens == 0:
            total_tokens = input_tokens + output_tokens
        return {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total_tokens,
            "status": "ok",
            "source": "provider",
        }
    return {
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "status": "unknown",
        "source": "unknown",
    }


def _message_usage(usage: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """保证写入消息 usage_json 的数值字段始终为整数，状态由 status 字段表达。"""
    if usage is None:
        return None
    return {
        "input_tokens": int(usage.get("input_tokens") or 0),
        "output_tokens": int(usage.get("output_tokens") or 0),
        "total_tokens": int(usage.get("total_tokens") or 0),
        "status": usage.get("status") or "unknown",
        "source": usage.get("source") or "unknown",
    }


def _persist_assistant_result(
    db: Session,
    *,
    assistant_message_id: int,
    conversation_id: int,
    content: str,
    status: str,
    usage: Optional[Dict[str, Any]],
    attempted: bool,
    model_id: int,
    model_display_name: str,
    model_provider: str,
) -> None:
    """保存助手消息、写入用量事件并刷新会话时间。事务失败时回滚，避免影响后续请求。"""
    message = db.get(Message, assistant_message_id)
    if message is None:
        return
    conversation = db.get(Conversation, conversation_id)
    now = utcnow()
    message.content = content
    message.status = status
    message.model_id = model_id
    message.usage_json = _message_usage(usage)
    # 重新生成会替换旧回复，旧用量事件必须删除，避免重复统计
    db.query(UsageEvent).filter(UsageEvent.message_id == assistant_message_id).delete(
        synchronize_session=False
    )
    if usage is not None and attempted and conversation is not None:
        is_ok = usage.get("status") == "ok"
        db.add(
            UsageEvent(
                user_id=conversation.user_id,
                conversation_id=conversation.id,
                message_id=assistant_message_id,
                model_id=model_id,
                model_name=model_display_name,
                provider=model_provider,
                input_tokens=int(usage.get("input_tokens") or 0) if is_ok else None,
                output_tokens=int(usage.get("output_tokens") or 0) if is_ok else None,
                total_tokens=int(usage.get("total_tokens") or 0) if is_ok else None,
                status="ok" if is_ok else "unknown",
                source=str(usage.get("source") or "unknown"),
                created_at=now,
            )
        )
    if conversation is not None:
        conversation.updated_at = now
        conversation.model_id = model_id
    db.commit()


async def _chat_event_stream(
    request: Request,
    *,
    user_id: int,
    conversation_id: int,
    message: Optional[str],
    regenerate_id: Optional[int],
    model_id: int,
    attachment_ids: Optional[List[int]] = None,
) -> AsyncGenerator[str, None]:
    """SSE 生成器：准备历史 → 调用模型（可按需调用工具）→ 流式输出 → 保存消息与用量。"""
    db = SessionLocal()
    assistant_message_id: Optional[int] = None
    agent_version_id: Optional[int] = None
    meta_sent = False
    attempted = False
    status = "done"
    cancelled = False
    upstream_error: Optional[str] = None
    assistant_content = ""
    usage_steps: List[Optional[Dict[str, Any]]] = []
    provider_messages: List[Dict[str, Any]] = []
    model: Optional[ModelConfig] = None
    final_usage: Optional[Dict[str, Any]] = None

    try:
        conversation = db.get(Conversation, conversation_id)
        user = db.get(User, user_id)
        model = db.get(ModelConfig, model_id)
        if conversation is None or user is None or model is None:
            raise ValueError("会话、用户或模型不存在，请刷新页面后重试")
        agent = db.get(Agent, conversation.agent_id) if conversation.agent_id else None
        agent_version = _current_agent_version(db, agent)
        agent_version_id = agent_version.id if agent_version else None
        now = utcnow()

        # ---------- 保存用户消息 / 准备重新生成的助手消息 ----------
        if regenerate_id is not None:
            target = db.get(Message, regenerate_id)
            if target is None or target.conversation_id != conversation.id or target.role != "assistant":
                raise ValueError("要重新生成的助手消息不存在")
            previous_user = (
                db.query(Message)
                .filter(
                    Message.conversation_id == conversation.id,
                    Message.role == "user",
                    Message.id < target.id,
                )
                .order_by(Message.id.desc())
                .first()
            )
            if previous_user is None:
                raise ValueError("找不到该回复对应的用户消息，无法重新生成")
            user_message_id = previous_user.id
            history_before_id = target.id
            history_inclusive = False
            # 清理旧用量，最终保存时会写入新的用量事件
            db.query(UsageEvent).filter(UsageEvent.message_id == target.id).delete(
                synchronize_session=False
            )
            target.content = ""
            target.status = "streaming"
            target.model_id = model.id
            target.agent_version_id = agent_version_id
            target.usage_json = None
            assistant = target
        else:
            if message is None:
                raise ValueError("缺少用户消息")
            user_message = Message(
                conversation_id=conversation.id,
                role="user",
                content=message,
                status="done",
                model_id=model.id,
                agent_version_id=agent_version_id,
                created_at=now,
            )
            db.add(user_message)
            db.flush()
            if attachment_ids:
                attachment_rows = (
                    db.query(ChatAttachment)
                    .filter(ChatAttachment.id.in_(attachment_ids))
                    .all()
                )
                by_id = {row.id: row for row in attachment_rows}
                for attachment_id in attachment_ids:
                    row = by_id.get(attachment_id)
                    if row is not None and row.owner_id == user_id and row.message_id is None:
                        row.message_id = user_message.id
            user_message_id = user_message.id
            history_before_id = user_message.id
            history_inclusive = True
            assistant = Message(
                conversation_id=conversation.id,
                role="assistant",
                content="",
                status="streaming",
                model_id=model.id,
                agent_version_id=agent_version_id,
                created_at=now,
            )
            db.add(assistant)
            db.flush()
            if (conversation.title or "").strip() in ("", "新对话"):
                conversation.title = make_conversation_title(
                    message or ("图片对话" if attachment_ids else "")
                )
            assistant_message_id = assistant.id
        assistant_message_id = assistant.id
        conversation.model_id = model.id
        conversation.updated_at = now
        db.commit()

        # ---------- 构造模型上下文 ----------
        tools, tool_map = build_tools_for_agent(db, agent) if agent and model.supports_tools else ([], {})
        history_query = (
            db.query(Message)
            .filter(
                Message.conversation_id == conversation.id,
                Message.role.in_(("user", "assistant")),
                Message.status.in_(("done", "stopped")),
            )
            .order_by(Message.id.asc())
        )
        if history_inclusive:
            history_query = history_query.filter(Message.id <= history_before_id)
        else:
            history_query = history_query.filter(Message.id < history_before_id)
        history_rows = history_query.all()
        attachments_map = _attachments_by_message(db, history_rows)
        merged_history = _merge_history(
            history_rows,
            attachments_by_message=attachments_map,
            include_images=bool(model.supports_vision),
        )
        if CONTEXT_MESSAGE_LIMIT > 0:
            merged_history = merged_history[-CONTEXT_MESSAGE_LIMIT:]
            while merged_history and merged_history[0]["role"] != "user":
                merged_history.pop(0)
        system_prompt = _build_system_prompt(db, agent, agent_version, user_id, bool(tools))
        provider_messages = [{"role": "system", "content": system_prompt}] + merged_history

        # ---------- 通知前端开始流式生成 ----------
        yield _sse(
            "meta",
            {
                "conversation_id": conversation.id,
                "assistant_message_id": assistant_message_id,
                "user_message_id": user_message_id,
                "model": {
                    "id": model.id,
                    "display_name": model.display_name,
                    "provider": model.provider,
                },
                "agent": {
                    "id": agent.id if agent else None,
                    "name": agent.name if agent else "通用助手",
                    "icon": agent.icon if agent else "✦",
                },
            },
        )
        meta_sent = True

        # ---------- 生成（含可选的工具调用） ----------
        if tools and model.supports_tools:
            attempted = True
            buffered: List[str] = []
            pending_calls: List[Dict[str, Any]] = []
            first_usage: Optional[Dict[str, Any]] = None
            stream = stream_chat(model, provider_messages, tools=tools)
            try:
                async for event in stream:
                    if await request.is_disconnected():
                        status = "stopped"
                        break
                    event_type = event.get("type")
                    if event_type == "token":
                        buffered.append(str(event.get("text") or ""))
                    elif event_type == "tool_calls":
                        pending_calls.extend(event.get("calls") or [])
                    elif event_type == "usage":
                        first_usage = event.get("usage")
            finally:
                try:
                    await stream.aclose()
                except BaseException:  # noqa: BLE001 - 关闭清理不能覆盖原始异常
                    pass
            usage_steps.append(first_usage)

            if status == "done" and pending_calls:
                # 先以 assistant(tool_calls) 消息回填，再逐个执行并追加 tool 消息
                normalized_calls = []
                for index, call in enumerate(pending_calls[:6]):
                    function = call.get("function") or {}
                    normalized_calls.append(
                        {
                            "id": str(call.get("id") or f"call_{index}_{assistant_message_id}"),
                            "type": "function",
                            "function": {
                                "name": str(function.get("name") or ""),
                                "arguments": str(function.get("arguments") or "{}"),
                            },
                        }
                    )
                provider_messages.append(
                    {"role": "assistant", "content": "", "tool_calls": normalized_calls}
                )
                for call in normalized_calls:
                    if await request.is_disconnected():
                        status = "stopped"
                        break
                    function_name = call["function"]["name"]
                    entry = tool_map.get(function_name)
                    display_name = entry.get("display_name") if entry else function_name
                    if entry is None:
                        tool_result = {
                            "ok": False,
                            "display_name": display_name,
                            "summary": "未登记的工具",
                            "job_id": None,
                            "artifacts": [],
                            "model_content": json.dumps({"ok": False, "error": "未登记的工具"}, ensure_ascii=False),
                        }
                    else:
                        yield _sse(
                            "tool",
                            {
                                "name": function_name,
                                "display_name": display_name,
                                "status": "running",
                                "summary": f"正在执行 {display_name}…",
                            },
                        )
                        try:
                            tool_result = await execute_tool(
                                db,
                                entry,
                                call["function"]["arguments"],
                                user,
                                conversation_id=conversation_id,
                            )
                        except Exception as exc:  # noqa: BLE001 - 工具失败要回传模型而不是中断回复
                            logger.exception("工具执行异常 name=%s", function_name)
                            try:
                                db.rollback()
                            except Exception:  # noqa: BLE001
                                pass
                            tool_result = {
                                "ok": False,
                                "display_name": display_name,
                                "summary": f"工具执行异常：{exc}",
                                "job_id": None,
                                "artifacts": [],
                                "model_content": json.dumps(
                                    {"ok": False, "error": f"工具执行异常：{exc}"}, ensure_ascii=False
                                ),
                            }
                    tool_event: Dict[str, Any] = {
                        "name": function_name,
                        "display_name": display_name,
                        "status": "succeeded" if tool_result.get("ok") else "failed",
                        "summary": tool_result.get("summary") or "",
                    }
                    if tool_result.get("job_id"):
                        tool_event["job_id"] = tool_result["job_id"]
                    if tool_result.get("artifacts"):
                        tool_event["artifacts"] = tool_result["artifacts"]
                    yield _sse("tool", tool_event)
                    provider_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "content": str(tool_result.get("model_content") or ""),
                        }
                    )
                if status == "done":
                    final_stream_usage: Optional[Dict[str, Any]] = None
                    # 保留工具定义但将 tool_choice 设为 none，确保模型直接生成最终回答
                    stream = stream_chat(model, provider_messages, tools=tools, tool_choice="none")
                    try:
                        async for event in stream:
                            if await request.is_disconnected():
                                status = "stopped"
                                break
                            if event.get("type") == "token":
                                text = str(event.get("text") or "")
                                if text:
                                    assistant_content += text
                                    yield _sse("token", {"text": text})
                            elif event.get("type") == "usage":
                                final_stream_usage = event.get("usage")
                    finally:
                        try:
                            await stream.aclose()
                        except BaseException:  # noqa: BLE001
                            pass
                    usage_steps.append(final_stream_usage)
            else:
                # 没有触发工具调用：把缓冲内容按顺序发给前端
                for chunk in buffered:
                    if not chunk:
                        continue
                    if await request.is_disconnected():
                        status = "stopped"
                        break
                    assistant_content += chunk
                    yield _sse("token", {"text": chunk})
        else:
            attempted = True
            final_stream_usage = None
            stream = stream_chat(model, provider_messages, tools=None)
            try:
                async for event in stream:
                    if await request.is_disconnected():
                        status = "stopped"
                        break
                    if event.get("type") == "token":
                        text = str(event.get("text") or "")
                        if text:
                            assistant_content += text
                            yield _sse("token", {"text": text})
                    elif event.get("type") == "usage":
                        final_stream_usage = event.get("usage")
            finally:
                try:
                    await stream.aclose()
                except BaseException:  # noqa: BLE001
                    pass
            usage_steps.append(final_stream_usage)

    except asyncio.CancelledError:
        # 客户端中止请求或服务关闭：保存已生成部分并标记 stopped
        status = "stopped"
        cancelled = True
        raise
    except GeneratorExit:
        status = "stopped"
        cancelled = True
        raise
    except LLMError as exc:
        status = "error"
        attempted = attempted or bool(getattr(exc, "attempted", False))
        upstream_error = str(exc)
        logger.warning("模型调用失败 conversation_id=%s: %s", conversation_id, exc)
        try:
            yield _sse("error", {"message": upstream_error})
        except Exception:  # noqa: BLE001 - 客户端可能已断开
            pass
    except ValueError as exc:
        status = "error"
        upstream_error = str(exc)
        try:
            yield _sse("error", {"message": upstream_error})
        except Exception:  # noqa: BLE001
            pass
    except Exception as exc:  # noqa: BLE001 - 兜底：任何错误都以 SSE 通知并落库
        status = "error"
        upstream_error = f"生成失败：{exc}"
        logger.exception("对话生成异常 conversation_id=%s", conversation_id)
        try:
            yield _sse("error", {"message": upstream_error})
        except Exception:  # noqa: BLE001
            pass
    finally:
        # 无论正常、失败还是被中止，都尽力保存已生成内容、状态与用量
        if assistant_message_id is not None and model is not None:
            try:
                final_usage = _compute_usage(
                    model,
                    usage_steps,
                    provider_messages,
                    assistant_content,
                    status,
                    attempted,
                )
                _persist_assistant_result(
                    db,
                    assistant_message_id=assistant_message_id,
                    conversation_id=conversation_id,
                    content=assistant_content,
                    status=status,
                    usage=final_usage,
                    attempted=attempted,
                    model_id=model.id,
                    model_display_name=model.display_name,
                    model_provider=model.provider,
                )
            except Exception:  # noqa: BLE001 - finally 中的异常不能掩盖主流程结果
                logger.exception("保存助手消息失败 conversation_id=%s", conversation_id)
                try:
                    db.rollback()
                except Exception:  # noqa: BLE001
                    pass
        db.close()

    # 正常结束或被业务异常捕获后（非取消）才继续向前端推送收尾事件
    if not cancelled and meta_sent and assistant_message_id is not None:
        if final_usage is not None:
            yield _sse("usage", final_usage)
        yield _sse(
            "done",
            {
                "message_id": assistant_message_id,
                "status": status,
                "usage": final_usage,
                "error": upstream_error,
            },
        )


@router.post("/stream", summary="流式生成（SSE）")
async def stream_chat_endpoint(
    payload: ChatStreamRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = get_owned_conversation(db, user, payload.conversation_id)

    message: Optional[str] = None
    regenerate_id: Optional[int] = None
    attachment_ids: List[int] = list(dict.fromkeys(payload.attachment_ids or []))
    if len(attachment_ids) > MAX_IMAGES_PER_MESSAGE:
        raise HTTPException(
            status_code=400,
            detail=f"一条消息最多附带 {MAX_IMAGES_PER_MESSAGE} 张图片",
        )
    has_message = payload.message is not None and payload.message.strip() != ""
    if (has_message or attachment_ids) and payload.regenerate_message_id is not None:
        raise HTTPException(status_code=400, detail="message 与 regenerate_message_id 不能同时提供")
    if payload.regenerate_message_id is not None and attachment_ids:
        raise HTTPException(status_code=400, detail="重新生成不能新增图片附件；请直接重新生成")
    if not has_message and not attachment_ids and payload.regenerate_message_id is None:
        raise HTTPException(status_code=400, detail="请提供 message、attachment_ids 或 regenerate_message_id")
    if has_message:
        message = str(payload.message).strip()
        if len(message) > 20000:
            raise HTTPException(status_code=400, detail="消息过长，最多 20000 个字符")
    elif attachment_ids:
        message = ""
    if attachment_ids:
        attachment_rows = (
            db.query(ChatAttachment).filter(ChatAttachment.id.in_(attachment_ids)).all()
        )
        by_id = {row.id: row for row in attachment_rows}
        if len(by_id) != len(attachment_ids):
            raise HTTPException(status_code=400, detail="部分图片附件不存在或已失效，请重新上传图片")
        for attachment_id in attachment_ids:
            row = by_id[attachment_id]
            if row.owner_id != user.id:
                raise HTTPException(status_code=400, detail="图片附件不属于当前用户，无法发送")
            if row.message_id is not None:
                raise HTTPException(status_code=400, detail="图片附件已随其它消息发送，请重新上传")
    if payload.regenerate_message_id is not None:
        regenerate_id = payload.regenerate_message_id
        target = db.get(Message, regenerate_id)
        if target is None or target.conversation_id != conversation.id or target.role != "assistant":
            raise HTTPException(status_code=400, detail="要重新生成的助手消息不存在")
        previous_user = (
            db.query(Message.id)
            .filter(
                Message.conversation_id == conversation.id,
                Message.role == "user",
                Message.id < target.id,
            )
            .first()
        )
        if previous_user is None:
            raise HTTPException(status_code=400, detail="找不到该回复对应的用户消息，无法重新生成")

    model = _resolve_model(db, conversation, payload.model_id)
    if attachment_ids and not model.supports_vision:
        raise HTTPException(
            status_code=400,
            detail=(
                f"当前模型「{model.display_name}」不支持图片理解（多模态）。"
                "请切换到支持视觉的模型（如 DeepSeek V4.1 Flash 或演示模型 Mock）后再发送图片。"
            ),
        )
    generator = _chat_event_stream(
        request,
        user_id=user.id,
        conversation_id=conversation.id,
        message=message,
        regenerate_id=regenerate_id,
        model_id=model.id,
        attachment_ids=attachment_ids,
    )
    return StreamingResponse(generator, media_type="text/event-stream", headers=SSE_HEADERS)
