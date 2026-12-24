"""SQLAlchemy 数据模型。

命名与蓝图保持一致：users / agents / agent_versions / skills / skill_versions /
conversations / messages / model_configs / usage_events / jobs / artifacts。
另外增加上传文件表 uploads 与 MCP 服务登记表 mcp_servers。
"""
from __future__ import annotations

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)

from .database import Base
from .utils import utcnow


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    employee_no = Column(String(64), nullable=False, unique=True, index=True)
    name = Column(String(100), nullable=False)
    department = Column(String(100), nullable=False, default="")
    role = Column(String(32), nullable=False, default="user")  # user / content_admin / platform_admin
    password_hash = Column(String(255), nullable=False)
    retention_days = Column(Integer, nullable=False, default=180)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Agent(Base):
    __tablename__ = "agents"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    description = Column(String(500), nullable=False, default="")
    category = Column(String(50), nullable=False, default="办公效率")
    icon = Column(String(16), nullable=False, default="✦")
    is_public = Column(Boolean, nullable=False, default=False)
    is_active = Column(Boolean, nullable=False, default=True)
    # 指向 agent_versions.id；不设外键，避免与版本表形成循环依赖，回滚/发布由业务层维护。
    current_version_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class AgentVersion(Base):
    __tablename__ = "agent_versions"

    id = Column(Integer, primary_key=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(String(32), nullable=False)
    name = Column(String(100), nullable=False)
    description = Column(String(500), nullable=False, default="")
    prompt = Column(Text, nullable=False, default="")
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class AgentSkill(Base):
    """智能体绑定技能。绑定到技能 id，调用时使用该技能当前已发布版本。"""

    __tablename__ = "agent_skills"
    __table_args__ = (UniqueConstraint("agent_id", "skill_id", name="uq_agent_skill"),)

    id = Column(Integer, primary_key=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    skill_id = Column(Integer, ForeignKey("skills.id", ondelete="CASCADE"), nullable=False, index=True)


class AgentMcpTool(Base):
    """智能体绑定 MCP 服务中的某个工具。"""

    __tablename__ = "agent_mcp_tools"
    __table_args__ = (
        UniqueConstraint("agent_id", "server_id", "tool_name", name="uq_agent_mcp_tool"),
    )

    id = Column(Integer, primary_key=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    server_id = Column(Integer, ForeignKey("mcp_servers.id", ondelete="CASCADE"), nullable=False, index=True)
    tool_name = Column(String(200), nullable=False)


class Skill(Base):
    __tablename__ = "skills"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    name = Column(String(100), nullable=False)
    description = Column(String(500), nullable=False, default="")
    kind = Column(String(32), nullable=False, default="markdown")
    is_public = Column(Boolean, nullable=False, default=False)
    is_active = Column(Boolean, nullable=False, default=True)
    # 指向 skill_versions.id；只有"已发布"的技能才有值。草稿版本不在此列。
    current_version_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class SkillVersion(Base):
    __tablename__ = "skill_versions"

    id = Column(Integer, primary_key=True)
    skill_id = Column(Integer, ForeignKey("skills.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(String(32), nullable=False)
    description = Column(String(500), nullable=False, default="")
    definition = Column(Text, nullable=False, default="")
    input_schema = Column(JSON, nullable=True)
    status = Column(String(16), nullable=False, default="draft")  # draft / published
    change_note = Column(String(500), nullable=False, default="")
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class ModelConfig(Base):
    __tablename__ = "model_configs"

    id = Column(Integer, primary_key=True)
    display_name = Column(String(100), nullable=False)
    provider = Column(String(32), nullable=False)  # deepseek / ollama / mock / openai_compatible
    model_name = Column(String(160), nullable=False)
    base_url = Column(String(500), nullable=False, default="")
    api_key_env = Column(String(100), nullable=False, default="")
    supports_tools = Column(Boolean, nullable=False, default=False)
    supports_vision = Column(Boolean, nullable=False, default=False)
    is_default = Column(Boolean, nullable=False, default=False)
    is_active = Column(Boolean, nullable=False, default=True)
    scope = Column(String(100), nullable=False, default="chat")
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Conversation(Base):
    __tablename__ = "conversations"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    model_id = Column(Integer, ForeignKey("model_configs.id", ondelete="SET NULL"), nullable=True)
    title = Column(String(120), nullable=False, default="新对话")
    retention_days = Column(Integer, nullable=False, default=180)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow)


class Message(Base):
    __tablename__ = "messages"

    id = Column(Integer, primary_key=True)
    conversation_id = Column(
        Integer, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role = Column(String(16), nullable=False)  # user / assistant
    content = Column(Text, nullable=False, default="")
    status = Column(String(16), nullable=False, default="done")  # done / streaming / stopped / error
    model_id = Column(Integer, nullable=True)
    agent_version_id = Column(Integer, nullable=True)
    usage_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow, index=True)


class ChatAttachment(Base):
    """对话图片附件：先上传得到 id（message_id 为空），发送消息时绑定到用户消息。"""

    __tablename__ = "chat_attachments"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    message_id = Column(
        Integer, ForeignKey("messages.id", ondelete="CASCADE"), nullable=True, index=True
    )
    filename = Column(String(255), nullable=False)
    content_type = Column(String(100), nullable=False)
    # 相对 DATA_DIR 的路径；迁移时随 data 目录整体移动。
    path = Column(String(500), nullable=False)
    size = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, nullable=False, default=utcnow, index=True)


class UsageEvent(Base):
    """一次模型生成（一个助手回复可能包含多步工具调用）的用量记录。

    不设到 conversation/message 的外键：删除会话后保留统计汇总，但将关联 id 置空。
    token 为空表示供应商未返回用量，状态 unknown（前端显示"待核对"）。
    """

    __tablename__ = "usage_events"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    conversation_id = Column(Integer, nullable=True, index=True)
    message_id = Column(Integer, nullable=True, index=True)
    model_id = Column(Integer, nullable=True)
    model_name = Column(String(100), nullable=False, default="")
    provider = Column(String(32), nullable=False, default="")
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    total_tokens = Column(Integer, nullable=True)
    status = Column(String(16), nullable=False, default="ok")  # ok / unknown
    source = Column(String(16), nullable=False, default="provider")  # provider / estimated / unknown
    created_at = Column(DateTime, nullable=False, default=utcnow, index=True)


class Job(Base):
    __tablename__ = "jobs"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    skill_id = Column(Integer, nullable=True)
    skill_version_id = Column(Integer, nullable=True)
    conversation_id = Column(Integer, nullable=True, index=True)
    kind = Column(String(32), nullable=False)
    title = Column(String(200), nullable=False, default="")
    status = Column(String(16), nullable=False, default="pending")  # pending/running/succeeded/failed/cancelled
    progress = Column(Integer, nullable=False, default=0)
    input_json = Column(JSON, nullable=True)
    result_json = Column(JSON, nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow, index=True)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)


class Artifact(Base):
    __tablename__ = "artifacts"

    id = Column(Integer, primary_key=True)
    job_id = Column(Integer, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    filename = Column(String(255), nullable=False)
    content_type = Column(String(150), nullable=False, default="application/octet-stream")
    # 相对 DATA_DIR 的路径，迁移时随 data 目录整体移动。
    path = Column(String(500), nullable=False)
    size = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Upload(Base):
    __tablename__ = "uploads"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    filename = Column(String(255), nullable=False)
    content_type = Column(String(150), nullable=False, default="text/csv")
    path = Column(String(500), nullable=False)
    size = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class McpServer(Base):
    __tablename__ = "mcp_servers"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    name = Column(String(120), nullable=False)
    description = Column(String(500), nullable=False, default="")
    transport = Column(String(16), nullable=False, default="http")  # http（Streamable HTTP）/ builtin
    url = Column(String(500), nullable=False, default="")
    # 认证头等敏感配置只存服务端，序列化时永不返回。
    headers_json = Column(JSON, nullable=True)
    version = Column(String(64), nullable=False, default="")
    status = Column(String(16), nullable=False, default="disconnected")  # connected / disconnected / error
    tools_json = Column(JSON, nullable=True)
    last_error = Column(Text, nullable=True)
    enabled = Column(Boolean, nullable=False, default=True)
    is_builtin = Column(Boolean, nullable=False, default=False)
    last_checked_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Plugin(Base):
    """已安装的技能插件（一个插件对应一个可执行 Skill；代码在 data/plugins 下）。"""

    __tablename__ = "plugins"

    id = Column(Integer, primary_key=True)
    slug = Column(String(64), nullable=False, unique=True, index=True)
    skill_id = Column(
        Integer, ForeignKey("skills.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    name = Column(String(120), nullable=False)
    version = Column(String(32), nullable=False)
    description = Column(String(500), nullable=False, default="")
    author = Column(String(100), nullable=False, default="")
    homepage = Column(String(500), nullable=False, default="")
    installed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    installed_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow)


class PluginVersion(Base):
    """插件某个已发布版本对应的 SkillVersion 与磁盘代码目录。"""

    __tablename__ = "plugin_versions"
    __table_args__ = (UniqueConstraint("plugin_id", "version", name="uq_plugin_version"),)

    id = Column(Integer, primary_key=True)
    plugin_id = Column(
        Integer, ForeignKey("plugins.id", ondelete="CASCADE"), nullable=False, index=True
    )
    skill_version_id = Column(
        Integer, ForeignKey("skill_versions.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    version = Column(String(32), nullable=False)
    # 例如 plugins/weekly_report_plugin/1.0.0（相对 DATA_DIR）
    path = Column(String(500), nullable=False)
    entry = Column(String(200), nullable=False)
    manifest_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
