"""首次启动初始化数据：演示账号、模型配置、内置技能、MCP 服务与示例智能体。

种子只在对应表为空时写入，不会覆盖管理员后续修改或已删除的数据。
"""
from __future__ import annotations

import logging
import os

import httpx
from sqlalchemy.orm import Session

from .builtin_skills import BUILTIN_SKILLS
from .models import (
    Agent,
    AgentMcpTool,
    AgentSkill,
    AgentVersion,
    McpServer,
    ModelConfig,
    Skill,
    SkillVersion,
    User,
)
from .security import hash_password
from .services.demo_data import BUILTIN_MCP_SERVER_NAME, BUILTIN_MCP_TOOLS
from .utils import utcnow

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 模型目录（2026-12-23 更新）
# DeepSeek 官方自 2026-07-24 起退役 deepseek-chat / deepseek-reasoner 等旧模型名，
# 当前最新在售模型为 deepseek-flash（DeepSeek-V4.1-Flash-1214）与 deepseek-v4-pro（DeepSeek-V4-Pro-0813）。
# 官方文档：https://api-docs.deepseek.com/zh-cn/quick_start/pricing
# ---------------------------------------------------------------------------
DEEPSEEK_DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_OLLAMA_BASE_URL = "http://127.0.0.1:11434/v1"
# 本机当前已安装且可用的本地 DeepSeek-R1 模型；`deepseek-r1:latest`（8B）需另拉取，
# 但本环境 registry.ollama.ai 下载不可用，因此默认仍指向已安装的 7B。
DEFAULT_OLLAMA_MODEL = "deepseek-r1:7b"
LATEST_DEEPSEEK_MODELS = [
    {
        "display_name": "DeepSeek V4.1 Flash",
        "model_name": "deepseek-flash",
        "legacy_names": ("deepseek-chat", "deepseek-coder", "deepseek-v4-flash", "deepseek-v4-flash-vision-exp"),
        "supports_tools": True,
        "supports_vision": True,  # 官方 2026-12：deepseek-flash 支持图片理解（Vision）
    },
    {
        "display_name": "DeepSeek V4 Pro",
        "model_name": "deepseek-v4-pro",
        "legacy_names": ("deepseek-reasoner",),
        "supports_tools": True,
        "supports_vision": False,  # 官方能力表：V4 Pro 不支持图片输入
    },
]
LEGACY_OLLAMA_MODELS = {"deepseek-r1:7b", "deepseek-r1:8b"}

# 演示环境账号（生产环境请在首次登录后修改密码，或通过管理员导入真实员工）
DEMO_USERS = [
    {"employee_no": "E0001", "name": "平台管理员", "department": "信息技术部", "role": "platform_admin", "password": "Admin@123"},
    {"employee_no": "E0002", "name": "内容管理员", "department": "运营管理部", "role": "content_admin", "password": "Admin@123"},
    {"employee_no": "E1001", "name": "张三", "department": "市场部", "role": "user", "password": "User@123"},
]

# 示例智能体提示词（Markdown）；可在“我的智能体”中复制后修改
SEED_AGENTS = [
    {
        "name": "月度报告助手",
        "description": "整理业务数据，生成结构清晰的月度报告。",
        "category": "办公效率",
        "icon": "▤",
        "skill_kinds": ["builtin_document"],
        "prompt": (
            "# 角色\n你是一名严谨的企业月度报告助手。\n\n"
            "# 任务\n根据用户提供的业务数据，整理月度报告，包含摘要、关键指标、问题与风险、下月计划。\n\n"
            "# 输出要求\n- 先给结论，再给依据；\n- 使用 Markdown 标题、列表与表格；\n"
            "- 缺失的数据必须明确标注“待补充”，不得编造；\n- 最后列出待确认事项。\n\n"
            "# 工具\n当用户需要可直接下载的文档时，调用绑定的文档生成技能，传入标题与段落。"
        ),
    },
    {
        "name": "文档生成助手",
        "description": "根据你的要求起草文档、会议纪要和报告。",
        "category": "办公效率",
        "icon": "▧",
        "skill_kinds": ["builtin_document"],
        "prompt": (
            "# 角色\n你是一名企业文档撰写助手。\n\n"
            "# 任务\n根据用户需求起草结构清晰的办公文档，并在用户需要文件时调用“文档生成”技能。\n\n"
            "# 输出要求\n- 使用规范的中文书面语；\n- 结构化输出：标题、背景、正文、行动项；\n"
            "- 文档标题简洁明确，段落围绕一个中心意思；\n- 不虚构公司政策或数据。\n\n"
            "# 工具\n调用文档生成技能时，paragraphs 中每个元素代表一个段落；可用 `## 小标题` 组织章节。"
        ),
    },
    {
        "name": "数据分析助手",
        "description": "分析表格数据，提炼趋势、分组差异与关键指标。",
        "category": "数据分析",
        "icon": "▥",
        "skill_kinds": ["builtin_analysis"],
        "prompt": (
            "# 角色\n你是一名数据分析助手。\n\n"
            "# 任务\n帮助用户明确分析目标、解释统计结果，并在用户提供 CSV 后调用“数据分析”技能。\n\n"
            "# 输出要求\n- 先说明数据范围与口径；\n- 给出关键指标、分组差异与可能原因；\n"
            "- 区分“数据事实”和“推测”；\n- 对缺失值、异常值给出处理建议。\n\n"
            "# 工具\n当用户要求分析已上传的 CSV 时，调用数据分析技能，传入 file_id、metric、group_by、goal。"
        ),
    },
    {
        "name": "业务查询助手",
        "description": "查询已接入的业务数据并整理结果。",
        "category": "业务工具",
        "icon": "⌕",
        "skill_kinds": ["builtin_query"],
        "mcp_tools": ["query_monthly_sales", "lookup_employee", "query_inventory"],
        "prompt": (
            "# 角色\n你是一名业务数据查询助手。\n\n"
            "# 任务\n根据用户问题选择合适的业务查询，整理查询结果，并说明字段含义与数据范围。\n\n"
            "# 输出要求\n- 查询结果优先用表格展示；\n- 标明数据来源为演示数据或真实业务系统；\n"
            "- 结果为空时说明可能原因；\n- 不编造查询结果，不超出已登记查询范围。\n\n"
            "# 工具\n你可以调用“业务查询”技能或已绑定的 MCP 工具：query_monthly_sales、lookup_employee、query_inventory。"
        ),
    },
    {
        "name": "通用助手",
        "description": "协助日常问答、写作与信息整理。",
        "category": "通用",
        "icon": "✦",
        "skill_kinds": [],
        "prompt": (
            "# 角色\n你是一名可靠、友好的企业 AI 助手。\n\n"
            "# 输出要求\n- 回答准确、简洁、可执行；\n- 信息不足时先说明并提问；\n"
            "- 不编造事实或数据；涉及公司政策、财务、法务等专业问题时提醒用户咨询对应负责人；\n"
            "- 使用简体中文，必要时用列表或表格组织内容。"
        ),
    },
]


def _seed_users(db: Session) -> None:
    if db.query(User.id).first() is not None:
        return
    for item in DEMO_USERS:
        db.add(
            User(
                employee_no=item["employee_no"],
                name=item["name"],
                department=item["department"],
                role=item["role"],
                password_hash=hash_password(item["password"]),
                retention_days=180,
                is_active=True,
            )
        )
    db.commit()
    logger.info("已创建演示账号（见 README）")


def _deepseek_base_url() -> str:
    return (os.getenv("DEEPSEEK_BASE_URL") or DEEPSEEK_DEFAULT_BASE_URL).strip().rstrip("/")


def _ollama_base_url() -> str:
    return (os.getenv("OLLAMA_BASE_URL") or DEFAULT_OLLAMA_BASE_URL).strip().rstrip("/")


def _seed_models(db: Session) -> bool:
    """首次启动写入最新模型目录；返回是否新建了模型配置。"""
    if db.query(ModelConfig.id).first() is not None:
        return False
    deepseek_key_configured = bool(os.getenv("DEEPSEEK_API_KEY", "").strip())
    mock = ModelConfig(
        display_name="演示模型（Mock）",
        provider="mock",
        model_name="demo-mock",
        base_url="",
        api_key_env="",
        supports_tools=False,
        # 演示模型不识别图片像素，但接收图片用于验证上传/展示/模型输入链路
        supports_vision=True,
        is_default=not deepseek_key_configured,
        is_active=True,
        scope="chat",
    )
    db.add(mock)
    for index, spec in enumerate(LATEST_DEEPSEEK_MODELS):
        db.add(
            ModelConfig(
                display_name=spec["display_name"],
                provider="deepseek",
                model_name=spec["model_name"],
                base_url=_deepseek_base_url(),
                api_key_env="DEEPSEEK_API_KEY",
                supports_tools=bool(spec["supports_tools"]),
                supports_vision=bool(spec["supports_vision"]),
                # 配置了密钥时，默认使用最新、最快的 DeepSeek V4.1 Flash
                is_default=deepseek_key_configured and index == 0,
                is_active=True,
                scope="chat,tools",
            )
        )
    # 注意：显式设为空字符串表示“不种子化 Ollama 模型”（测试即用此方式隔离本地环境）；
    # 只有未设置该环境变量时才使用默认模型。
    ollama_model = os.getenv("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL).strip()
    if ollama_model:
        db.add(
            ModelConfig(
                display_name=f"Ollama · {ollama_model}",
                provider="ollama",
                model_name=ollama_model,
                base_url=_ollama_base_url(),
                api_key_env="",
                supports_tools=False,
                is_default=False,
                is_active=True,
                scope="chat",
            )
        )
    db.commit()
    logger.info(
        "已创建默认模型配置（默认模型：%s）",
        "DeepSeek V4.1 Flash" if deepseek_key_configured else "演示模型 Mock",
    )
    return True


def _replace_base_url_if_legacy(model: ModelConfig) -> None:
    """仅迁移仍指向旧官方地址的 DeepSeek 配置；管理员自定义的代理地址保持不动。"""
    old_legacy_addresses = {"", "https://api.deepseek.com/v1", "https://api.deepseek.com/"}
    if (model.base_url or "").strip().rstrip("/") in {item.rstrip("/") for item in old_legacy_addresses}:
        model.base_url = _deepseek_base_url()


def migrate_model_catalog(db: Session) -> bool:
    """幂等升级已有数据库的模型目录（2026-12-23）。

    适配两类旧配置：
    1. 已退役的 DeepSeek 模型名（deepseek-chat/deepseek-reasoner 等）改写为最新官方模型；
    2. 旧默认 Ollama 模型（deepseek-r1:7b）跟随 .env 的 OLLAMA_MODEL 升级为当前模型。
    不改动管理员自定义的模型和非默认的其它 Ollama 模型；返回是否发生变化。
    """
    changed = False
    deepseek_base = _deepseek_base_url()
    for spec in LATEST_DEEPSEEK_MODELS:
        legacy_rows = (
            db.query(ModelConfig)
            .filter(ModelConfig.provider == "deepseek", ModelConfig.model_name.in_(spec["legacy_names"]))
            .order_by(ModelConfig.id.asc())
            .all()
        )
        for row in legacy_rows:
            existing = (
                db.query(ModelConfig)
                .filter(
                    ModelConfig.provider == "deepseek",
                    ModelConfig.model_name == spec["model_name"],
                    ModelConfig.id != row.id,
                )
                .first()
            )
            if existing is not None:
                # 已有同名新模型：旧记录停用，避免出现两条相同模型
                if row.is_default:
                    existing.is_default = True
                    row.is_default = False
                row.is_active = False
                row.supports_tools = False
                row.supports_vision = False
                if "已退役" not in row.display_name:
                    row.display_name = f"{row.display_name}（已退役）"
            else:
                row.display_name = spec["display_name"]
                row.model_name = spec["model_name"]
                row.base_url = deepseek_base
                row.api_key_env = "DEEPSEEK_API_KEY"
                row.supports_tools = bool(spec["supports_tools"])
                row.supports_vision = bool(spec["supports_vision"])
                row.scope = "chat,tools"
                row.is_active = True
            changed = True

        # SessionLocal 关闭了 autoflush：先 flush 旧记录改名，后续存在性查询才能看到最新名称，
        # 否则会误判“新模型不存在”并重复插入。
        db.flush()
        already_exists = (
            db.query(ModelConfig.id)
            .filter(ModelConfig.provider == "deepseek", ModelConfig.model_name == spec["model_name"])
            .first()
            is not None
        )
        if not already_exists:
            db.add(
                ModelConfig(
                    display_name=spec["display_name"],
                    provider="deepseek",
                    model_name=spec["model_name"],
                    base_url=deepseek_base,
                    api_key_env="DEEPSEEK_API_KEY",
                    supports_tools=bool(spec["supports_tools"]),
                    supports_vision=bool(spec["supports_vision"]),
                    is_default=False,
                    is_active=True,
                    scope="chat,tools",
                )
            )
            changed = True

    # 已有最新模型但仍使用旧官方地址（/v1 或旧默认值）时，统一为官方当前 base_url；
    # 同时把模型能力标记迁移到最新值（deepseek-flash=视觉+工具，deepseek-v4-pro=工具）。
    vision_by_model = {spec["model_name"]: bool(spec["supports_vision"]) for spec in LATEST_DEEPSEEK_MODELS}
    for row in db.query(ModelConfig).filter(ModelConfig.provider == "deepseek").all():
        if row.model_name in {spec["model_name"] for spec in LATEST_DEEPSEEK_MODELS}:
            _replace_base_url_if_legacy(row)
            expected_vision = vision_by_model[row.model_name]
            if bool(row.supports_vision) != expected_vision:
                row.supports_vision = expected_vision
                changed = True

    # Mock 演示模型可接收图片（仅验证多模态链路，不真正识别图像内容）
    mock_row = (
        db.query(ModelConfig)
        .filter(ModelConfig.provider == "mock", ModelConfig.model_name == "demo-mock")
        .first()
    )
    if mock_row is not None and not mock_row.supports_vision:
        mock_row.supports_vision = True
        changed = True

    ollama_target = (os.getenv("OLLAMA_MODEL") or "").strip()
    if ollama_target:
        ollama_rows = db.query(ModelConfig).filter(ModelConfig.provider == "ollama").order_by(ModelConfig.id.asc()).all()
        # 只在仅有一个 Ollama 配置且其模型名属于旧的默认 R1 标签时自动跟随升级
        if len(ollama_rows) == 1 and ollama_rows[0].model_name in LEGACY_OLLAMA_MODELS and ollama_rows[0].model_name != ollama_target:
            row = ollama_rows[0]
            logger.info("升级默认 Ollama 模型：%s → %s", row.model_name, ollama_target)
            row.model_name = ollama_target
            row.display_name = f"Ollama · {ollama_target}"
            row.base_url = _ollama_base_url()
            changed = True

    if changed:
        db.commit()
        logger.info("模型目录已升级到最新配置（DeepSeek 官方最新模型 + 最新可用 Ollama 模型）")
    return changed


def _ollama_model_available(model: ModelConfig) -> bool:
    """轻量探测本地 Ollama 是否在运行且已安装目标模型（启动时只做一次，超时 1.5 秒）。"""
    base = (model.base_url or "").strip().rstrip("/")
    if not base:
        return False
    try:
        with httpx.Client(timeout=httpx.Timeout(1.5, connect=1.0)) as client:
            response = client.get(f"{base}/models")
        if response.status_code >= 400:
            return False
        payload = response.json()
        names = {
            str(item.get("id", ""))
            for item in (payload.get("data") or [])
            if isinstance(item, dict)
        }
        return model.model_name in names
    except Exception:  # noqa: BLE001 - 本地服务未启动/超时都按不可用处理
        return False


def ensure_default_model(db: Session, upgrade_mock: bool = False) -> bool:
    """确保默认模型指向当前环境“可调用且尽量新”的模型。

    - 当前默认模型不可用时（未配置密钥的 DeepSeek、不可达的 Ollama），自动回退；
    - 首次初始化或模型目录升级时，如果默认仍是占位 Mock，优先升级为可用的
      DeepSeek V4.1 Flash（有密钥）或本地 Ollama 最新模型；
    - 之后管理员手动选择的默认模型不会被无故改动（Mock 仅在上述升级时让位一次）。
    """
    active = (
        db.query(ModelConfig)
        .filter(ModelConfig.is_active.is_(True))
        .order_by(ModelConfig.id.asc())
        .all()
    )
    if not active:
        return False
    current = next((item for item in active if item.is_default), None)

    def usable(model: ModelConfig) -> bool:
        if model.provider == "mock":
            return True
        if model.provider in ("deepseek", "openai_compatible"):
            return bool(model.api_key_env and os.getenv(model.api_key_env, "").strip())
        if model.provider == "ollama":
            return _ollama_model_available(model)
        return False

    def best_real_model() -> ModelConfig | None:
        # 优先级：DeepSeek V4.1 Flash（配置密钥时）→ DeepSeek V4 Pro → 本地 Ollama 最新 → Mock
        for model_name in ("deepseek-flash", "deepseek-v4-pro"):
            match = next(
                (item for item in active if item.provider == "deepseek" and item.model_name == model_name and usable(item)),
                None,
            )
            if match is not None:
                return match
        ollama_match = next((item for item in active if item.provider == "ollama" and usable(item)), None)
        return ollama_match

    target: ModelConfig | None = None
    if current is None or not usable(current):
        target = best_real_model() or next((item for item in active if item.provider == "mock"), None) or active[0]
    elif upgrade_mock and current.provider == "mock":
        candidate = best_real_model()
        if candidate is not None:
            target = candidate

    if target is None or target.id == (current.id if current is not None else None):
        return False
    for item in active:
        if item.id == target.id:
            item.is_default = True
        elif item.is_default:
            item.is_default = False
    db.commit()
    logger.info("默认模型已自动指向：%s（%s）", target.display_name, target.model_name)
    return True


def _seed_skills(db: Session, admin_id: int) -> None:
    if db.query(Skill.id).first() is not None:
        return
    now = utcnow()
    for item in BUILTIN_SKILLS:
        skill = Skill(
            owner_id=admin_id,
            name=item["name"],
            description=item["description"],
            kind=item["kind"],
            is_public=True,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        db.add(skill)
        db.flush()
        version = SkillVersion(
            skill_id=skill.id,
            version=item["version"],
            description=item["description"],
            definition=item["definition"],
            input_schema=item["input_schema"],
            status="published",
            change_note="平台内置初始版本",
            created_by=admin_id,
            created_at=now,
        )
        db.add(version)
        db.flush()
        skill.current_version_id = version.id
    db.commit()
    logger.info("已创建内置技能")


def _seed_mcp(db: Session, admin_id: int) -> None:
    if db.query(McpServer.id).first() is not None:
        return
    db.add(
        McpServer(
            owner_id=admin_id,
            name=BUILTIN_MCP_SERVER_NAME,
            description="平台随包提供的演示 MCP 服务，展示工具发现与调用；数据为模拟数据。",
            transport="builtin",
            url="",
            headers_json={},
            version="1.0.0",
            status="connected",
            tools_json=BUILTIN_MCP_TOOLS,
            enabled=True,
            is_builtin=True,
            last_checked_at=utcnow(),
        )
    )
    db.commit()
    logger.info("已创建内置 MCP 演示服务")


def _seed_agents(db: Session, admin_id: int) -> None:
    if db.query(Agent.id).first() is not None:
        return
    now = utcnow()
    skills = {skill.kind: skill for skill in db.query(Skill).all()}
    server = db.query(McpServer).filter(McpServer.is_builtin.is_(True)).first()
    for item in SEED_AGENTS:
        agent = Agent(
            owner_id=admin_id,
            name=item["name"],
            description=item["description"],
            category=item["category"],
            icon=item["icon"],
            is_public=True,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        db.add(agent)
        db.flush()
        version = AgentVersion(
            agent_id=agent.id,
            version="v1",
            name=item["name"],
            description=item["description"],
            prompt=item["prompt"],
            created_by=admin_id,
            created_at=now,
        )
        db.add(version)
        db.flush()
        agent.current_version_id = version.id
        for kind in item.get("skill_kinds", []):
            skill = skills.get(kind)
            if skill is not None:
                db.add(AgentSkill(agent_id=agent.id, skill_id=skill.id))
        if server is not None:
            for tool_name in item.get("mcp_tools", []):
                db.add(AgentMcpTool(agent_id=agent.id, server_id=server.id, tool_name=tool_name))
    db.commit()
    logger.info("已创建示例智能体")


def seed_all(db: Session) -> None:
    """初始化顺序：用户 → 模型 → 技能 → MCP → 智能体（后者依赖前者的 id）。

    每次启动还会幂等执行模型目录升级与默认模型可用性检查，保证已有数据库也能
    平滑升级到最新的 DeepSeek 模型目录。
    """
    _seed_users(db)
    admin = db.query(User).filter(User.role == "platform_admin").order_by(User.id.asc()).first()
    if admin is None:
        admin = db.query(User).order_by(User.id.asc()).first()
    if admin is None:
        return
    seeded_models = _seed_models(db)
    _seed_skills(db, admin.id)
    _seed_mcp(db, admin.id)
    _seed_agents(db, admin.id)
    migrated_models = migrate_model_catalog(db)
    ensure_default_model(db, upgrade_mock=seeded_models or migrated_models)
