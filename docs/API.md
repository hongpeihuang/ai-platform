# 企业 AI 工作台 API 约定（MVP）

> 本文档是前后端共同遵守的接口契约。所有业务接口以 `/api` 为前缀，除登录、健康检查外均需要请求头：
> `Authorization: Bearer <token>`。错误响应统一为 `{"detail": "中文错误说明"}`，HTTP 状态码 400/401/403/404/409/422/500。
> 时间字段均为 ISO 8601 UTC 字符串（以 `Z` 结尾，前端用 `new Date()` 展示）。

## 0. 账号与通用约定

演示账号（首次启动自动创建）：

| 员工编号 | 密码 | 姓名 | 角色 | 角色标识 |
|---|---|---|---|---|
| E0001 | Admin@123 | 平台管理员 | 平台管理员 | platform_admin |
| E0002 | Admin@123 | 内容管理员 | 内容管理员 | content_admin |
| E1001 | User@123 | 张三 | 普通用户 | user |

角色：`user`（普通用户）、`content_admin`（内容管理员）、`platform_admin`（平台管理员）。
平台管理员可管理用户、模型、MCP 服务和所有内容。

`User`：`{id, employee_no, name, department, role, retention_days, is_active?}`
角色中文：`user`→用户，`content_admin`→内容管理员，`platform_admin`→平台管理员。

## 1. 认证

- `POST /api/auth/login` 请求 `{employee_no, password}` → `{token, user: User}`
- `GET /api/auth/me` → `User`
- `PATCH /api/auth/me` 请求 `{retention_days?: 30|90|180}` → `User`
- `GET /api/health`（无需登录）→ `{status:"ok", version:"0.1.0", database:"sqlite|postgresql", time}`

## 2. 智能体 Agent

`Agent`：

```json
{
  "id": 1, "name": "月度报告助手", "description": "整理业务月报", "category": "办公效率",
  "icon": "▤", "is_public": true, "is_active": true, "owner_id": 1, "owner_name": "平台管理员",
  "current_version_id": 2, "version": "v1", "prompt": "# 角色 ...",
  "skills": [{"id": 1, "name": "文档生成", "kind": "builtin_document"}],
  "mcp_tools": [{"server_id": 1, "server_name": "内置业务数据（MCP）", "tool_name": "query_monthly_sales"}],
  "created_at": "...", "updated_at": "..."
}
```

- `GET /api/agents?scope=mine` → `Agent[]`（我创建的，含停用和私有）
- `GET /api/agents?scope=store` → `Agent[]`（公开且启用的智能体广场）
- `GET /api/agents/{id}` → `Agent`
- `POST /api/agents` 请求 `{name, description?, prompt, category?, icon?, is_public?, skill_ids?: number[], mcp_tools?: [{server_id, tool_name}]}` → `Agent`
- `PUT /api/agents/{id}` 同上（全量更新；提示词/名称/描述变化会生成新版本）→ `Agent`
- `PATCH /api/agents/{id}` 请求 `{is_active?, is_public?}` → `Agent`
- `POST /api/agents/{id}/duplicate` → `Agent`（复制为当前用户的私有副本）
- `GET /api/agents/{id}/versions` → `[{id, version, name, description, prompt, created_by_name, created_at}]`（新→旧）
- `POST /api/agents/{id}/rollback` 请求 `{version_id}` → `Agent`
- `POST /api/agents/import/preview`（multipart，字段名 `file`，.md/.markdown）→ `{name, description, prompt, raw}`
- 新建时若使用 Markdown 导入：先调用 preview，再调用 `POST /api/agents` 保存。导入不授予任何技能权限，默认私有。

## 3. 技能组件 Skill 与任务 Job

`Skill`：

```json
{
  "id": 1, "name": "文档生成", "description": "根据标题与正文生成 DOCX 文档",
  "kind": "builtin_document", "kind_label": "文档生成",
  "status": "published", "version": "1.0.0", "current_version_id": 1,
  "input_schema": {"type":"object","properties":{...},"required":[...]},
  "definition": "输入输出说明（Markdown）", "example": {"title": "...", "paragraphs": ["..."]},
  "is_active": true, "is_public": true, "owner_id": 1, "can_edit": false, "can_run": true,
  "plugin": null,
  "created_at": "...", "updated_at": "..."
}
```

`kind`：`builtin_document`（文档生成）、`builtin_analysis`（数据分析）、`builtin_query`（业务查询）、`markdown`（文本技能，仅作指导，不能直接运行）、**`plugin`**（技能插件，管理员 ZIP 安装的 Python 工具；`can_run=true`、`can_edit=false`、`is_public=true`）。
`status`：`draft`（草稿）或 `published`（已发布）。普通用户新建 / 导入的技能都是 `markdown` 类型；后台可执行的是平台内置三类与 `plugin`。

**插件技能**额外带 `plugin` 对象（非插件为 `null`）：

```json
{
  "kind": "plugin", "kind_label": "技能插件", "status": "published", "version": "1.0.0",
  "input_schema": {"type":"object","properties":{...},"required":[...],"x-example":{...}},
  "example": {"title": "第 52 周工作周报", "highlights": ["..."]},
  "can_run": true, "can_edit": false, "is_public": true, "is_active": true,
  "plugin": {"id": 1, "slug": "weekly_report_plugin", "version": "1.0.0", "author": "AI 工作台官方示例",
             "description": "...", "installed_at": "...", "updated_at": "..."}
}
```

- `GET /api/skills` → `Skill[]`（内置公开技能 + 我的技能；管理员看到全部）
- `GET /api/skills/{id}` → `Skill`
- `POST /api/skills` 请求 `{name, description?, kind?: "markdown", definition, input_schema?}` → `Skill`（草稿）
- `PUT /api/skills/{id}` 请求 `{name?, description?, definition?, input_schema?}` → `Skill`（保存为草稿版本，不自动发布）
- `POST /api/skills/{id}/publish` 请求 `{change_note?}` → `Skill`（发布最新草稿，版本号自动递增）
- `GET /api/skills/{id}/versions` → `[{id, version, description, definition, input_schema, created_at, is_current}]`
- `POST /api/skills/{id}/rollback` 请求 `{version_id}` → `Skill`（复制目标历史版本内容，生成一个新的已发布版本并设为当前版本，版本号递增；历史记录不删除）
- `POST /api/skills/import/preview`（multipart，字段 `file`，.json/.md）→ `{name, description, kind:"markdown", definition, manifest?, warning?}`
- 新建导入：先 preview 再 `POST /api/skills`。导入永不执行任何代码。
- 插件技能的安装/升级/卸载走 `/api/plugins/*`（见下）；插件由安装包定义，`PUT/publish/rollback` 会拒绝（400“技能插件由安装包定义，不支持在线修改”）。

`Job`：

```json
{
  "id": 5, "title": "文档生成：月度报告", "skill_id": 1, "skill_name": "文档生成", "kind": "builtin_document",
  "status": "pending|running|succeeded|failed|cancelled", "progress": 0,
  "input": {...}, "result": {...} | null, "error": null,
  "artifacts": [{"id": 3, "filename": "月度报告.docx", "content_type": "...", "size": 12345, "url": "/api/artifacts/3/download"}],
  "created_at": "...", "started_at": null, "finished_at": null
}
```

- `POST /api/jobs` 请求 `{skill_id, input}` → `Job`（后台执行，需轮询）
- `GET /api/jobs?limit=20` → `Job[]`（我的；管理员可加 `&scope=all`）
- `GET /api/jobs/{id}` → `Job`
- `POST /api/jobs/{id}/cancel` → `Job`
- `POST /api/files`（multipart，字段 `file`，.csv ≤10MB）→ `{id, filename, size, content_type}`
- `GET /api/files` → 最近上传的 CSV 列表
- `GET /api/artifacts/{id}/download` → 文件流（前端需用 fetch + Authorization 下载为 Blob）

可执行技能输入：

- 文档生成 `builtin_document`：`{title: string(必填), paragraphs: string[] (必填，至少一段), subtitle?: string}`。产物 DOCX。
- 数据分析 `builtin_analysis`：`{file_id: number(必填), metric?: string, group_by?: string, goal?: string}`。产物含摘要、统计表、SVG 图表。先通过 `POST /api/files` 上传 CSV。
- 业务查询 `builtin_query`：`{query: "monthly_sales" | "employee_lookup" | "inventory" (必填), params?: object, page?: number, page_size?: number}`。返回模拟业务数据。
- 技能插件 `plugin`：输入按插件 `input_schema` 定义；示例取 `input_schema["x-example"]`（`Skill.example`）。任务 `kind="plugin"`，`result` 为插件返回 dict（通常含 `summary`/`data`/`plugin`），产物行从 `artifacts` 获取。超时/执行错误写 `job.error`。

### 3.1 技能插件（Plugin）管理 API

`Plugin`：

```json
{
  "id": 1, "slug": "weekly_report_plugin", "name": "周报生成器", "version": "1.0.0",
  "description": "...", "author": "AI 工作台官方示例", "homepage": "https://...",
  "skill_id": 4, "skill_name": "周报生成器", "entry": "handler.py:run",
  "input_schema": {"type":"object","properties":{...}}, "manifest": {"schema_version":1,"id":"weekly_report_plugin","version":"1.0.0","entry":"handler.py:run"},
  "installed_at": "...", "updated_at": "...", "is_active": true, "is_public": true
}
```

- `GET /api/plugins`（登录）→ `Plugin[]`（已安装）
- `POST /api/plugins/install`（平台管理员；multipart `file`=`.zip`，≤10MB）→ `{ok:true, action:"installed"|"upgraded", plugin: Plugin, skill: Skill}`
  - 首次安装创建 `Skill(kind=plugin)` 与已发布版本；同 `id` 且版本更高 → 升级（复用 skill id/binding，保留旧版本目录）；同版本/低版本 → **409**；清单/ZIP 不合法 → 400 中文 detail。
- `DELETE /api/plugins/{id}`（平台管理员）→ `{ok:true, slug}`（同时删除技能、版本、智能体绑定与 `data/plugins/<slug>/`；历史 Job/产物保留）
- `GET /api/plugins/template`（平台管理员；需 Authorization）→ `application/zip` 示例插件包（`weekly_report_plugin.zip`）

插件包规范、`plugin.json` 字段、入口函数与安全边界见 [技能插件开发指南](07-技能插件开发指南.md)。

## 4. 模型

`Model`：`{id, display_name, provider, model_name, base_url, api_key_env, supports_tools, supports_vision, is_default, is_active, configured, scope, created_at}`
`provider`：`deepseek`、`ollama`、`mock`、`openai_compatible`。`configured` 表示服务端是否已具备调用条件（DeepSeek 看环境变量 API Key；Ollama 默认可配置；mock 永远可用）。

`supports_tools`：模型是否可接收 `tools`（OpenAI function calling）；`supports_vision`：模型是否可接收图片输入（OpenAI 多模态 content blocks）。种子/迁移值：`deepseek-flash`（tools=true, vision=true）、`deepseek-v4-pro`（tools=true, vision=false）、`demo-mock`（tools=false, vision=true，仅链路演示）、Ollama 默认均为 false；管理员可编辑。

- `GET /api/models` → 已启用的模型（所有登录用户）
- `GET /api/models/admin` → 全部模型（仅平台管理员）
- `POST /api/models`（管理员）请求 `{display_name, provider, model_name, base_url, api_key_env?, supports_tools?, supports_vision?, scope?, is_active?, is_default?}` → `Model`
- `PUT /api/models/{id}`（管理员）同上字段（api_key_env 可留空）→ `Model`
- `PATCH /api/models/{id}`（管理员）请求 `{is_active?, is_default?}` → `Model`
- `DELETE /api/models/{id}`（管理员，禁止删除默认模型）→ `{ok:true}`
- `POST /api/models/{id}/test` → `{ok: boolean, latency_ms: number, detail: string}`

密钥只通过 `api_key_env` 指定的服务端环境变量提供，任何接口都不返回密钥明文。

## 5. 对话与流式生成

`Conversation`：

```json
{
  "id": 1, "title": "整理本月业务报告", "agent_id": 1, "agent_name": "月度报告助手", "agent_icon": "▤",
  "model_id": 2, "model_name": "DeepSeek V4.1 Flash", "retention_days": 180,
  "created_at": "...", "updated_at": "...", "purge_at": "...",
  "message_count": 4, "last_message": "上次回复摘要..."
}
```

`Message`：`{id, role:"user"|"assistant", content, status:"done"|"streaming"|"stopped"|"error", model_id, model_name, agent_version_id, usage: {input_tokens, output_tokens, total_tokens, status, source}|null, attachments: Attachment[], created_at}`

`Attachment`：`{id, filename, content_type, size, url:"/api/attachments/{id}/content", created_at}`（仅用户消息可能有图片；无图时 `attachments=[]`）。

- `POST /api/conversations` 请求 `{agent_id?, model_id?, title?}` → `Conversation`（无 agent 时使用通用助手提示词）
- `GET /api/conversations?q=` → `Conversation[]`（按最近更新排序；`q` 搜索标题和消息全文）
- `GET /api/conversations/{id}` → `{conversation: Conversation, messages: Message[]}`
- `PATCH /api/conversations/{id}` 请求 `{title?, retention_days?: 30|90|180, model_id?}` → `Conversation`
- `DELETE /api/conversations/{id}` → `{ok:true}`
- `GET /api/conversations/{id}/export` → `text/markdown; charset=utf-8` 附件（对话导出）
- `POST /api/chat/stream` 请求 `{conversation_id, message?, regenerate_message_id?, model_id?, attachment_ids?: number[]}`，返回 SSE：
  - 事件 `meta`：`{conversation_id, assistant_message_id, user_message_id, model:{id,display_name,provider}}`
  - 事件 `token`：`{text}`（增量文本）
  - 事件 `tool`：`{name, display_name, status:"running"|"succeeded"|"failed", summary, job_id?, artifacts?: [{id, filename, url}]}`
  - 事件 `usage`：`{input_tokens, output_tokens, total_tokens, status, source}`
  - 事件 `done`：`{message_id, status:"done"|"stopped"|"error", usage?, error?}`
  - 事件 `error`：`{message}`
  - 正常消息：`message` 必填（若带 `attachment_ids`，`message` 可为空字符串，仅发图片）；重新生成：`regenerate_message_id`（要替换的 assistant 消息 id）必填且 `message` 留空、不得带 `attachment_ids`。
  - 前端停止生成：用 `AbortController` 中止 fetch 请求；后端会保存已生成的部分并标记为 `stopped`。
  - 可选模型调用工具：仅当模型 `supports_tools=true` 且智能体绑定了可执行技能/插件/MCP 工具时启用；工具事件与产物下载结构不变。
  - 图片规则：`attachment_ids` 必须为当前用户上传且未使用；最多 `MAX_IMAGES_PER_MESSAGE`（默认 4）张；当前模型 `supports_vision` 必须为 true 否则 400；服务端将用户消息中的附件转成 `content:[{type:"text"...},{type:"image_url",image_url:{url:"data:image/<mime>;base64,..."}}]` 发给模型；历史图片随上下文发送（非视觉模型省略历史图片并加说明）。

### 5.1 图片附件（多模态）API

- `POST /api/attachments`（登录；multipart 字段 `file`，只接受 PNG / JPEG / WebP / GIF，单张 ≤ `MAX_IMAGE_MB`=10MB，校验文件头）→ `Attachment`（`message_id` 为空，待发送）
- `GET /api/attachments/{id}/content`（需 `Authorization: Bearer`；仅上传者或平台管理员，否则 404）→ 图片二进制。由于需要鉴权，前端用 `fetch`→`Blob`→object URL 展示缩略图/大图，不直接设 `<img src>`。
- 发送时通过 `POST /api/chat/stream` 的 `attachment_ids` 绑定到新用户消息；重复使用已绑定附件 → 400；未使用/他人的附件 → 400。
- 删除会话/到期清理时同时删除附件记录与 `data/attachments/` 下文件；未发送的孤儿附件当前不自动清理。
- 尺寸/数量环境变量：`MAX_IMAGE_MB`（默认 10）、`MAX_IMAGES_PER_MESSAGE`（默认 4，1–8）。

## 6. 用量

- `GET /api/usage/summary?days=30&scope=mine|all`（`scope=all` 仅管理员有效）→

```json
{
  "scope": "mine", "days": 30,
  "totals": {"input_tokens": 1200, "output_tokens": 800, "total_tokens": 2000, "requests": 5, "success_requests": 4, "unknown_requests": 1},
  "by_day": [{"date":"2026-12-21","input_tokens":0,"output_tokens":0,"total_tokens":0,"requests":0}],
  "by_model": [{"model_name":"DeepSeek V4.1 Flash","input_tokens":1200,"output_tokens":800,"total_tokens":2000,"requests":5}],
  "by_user": [{"user_id":3,"name":"张三","employee_no":"E1001","department":"市场部","input_tokens":0,"output_tokens":0,"total_tokens":0,"requests":2}],
  "recent": [{"id":1,"created_at":"...","model_name":"DeepSeek V4.1 Flash","user_name":"张三","input_tokens":100,"output_tokens":50,"total_tokens":150,"status":"ok","source":"provider","conversation_id":1}]
}
```

`by_user` 仅在管理员 `scope=all` 时返回（否则可为空数组）。缺失用量的请求 `status="unknown"`、token 为 0，并在 `unknown_requests` 中计数。

## 7. MCP 服务登记

`McpServer`：`{id, name, description, transport:"builtin"|"http", url, version, status:"connected"|"disconnected"|"error", tools:[{name, description, input_schema}], enabled, is_builtin, last_checked_at, created_at}`

- `GET /api/mcp/servers` → `McpServer[]`
- `POST /api/mcp/servers`（管理员）请求 `{name, description?, transport:"http", url, headers?}` → `McpServer`（创建后自动尝试发现工具）
- `PATCH /api/mcp/servers/{id}`（管理员）请求 `{enabled?, description?, url?, headers?}` → `McpServer`
- `POST /api/mcp/servers/{id}/refresh`（管理员）→ `McpServer`
- `DELETE /api/mcp/servers/{id}`（管理员，内置服务不可删）→ `{ok:true}`

内置 MCP 服务（transport=`builtin`）由平台随包提供，演示工具发现与调用；远程 Streamable HTTP 服务由管理员登记，平台通过 initialize / tools/list 发现工具。

## 8. 管理员：用户与 CSV 导入

- `GET /api/admin/users`（管理员）→ `User[]`（含 `is_active`、`created_at`）
- `POST /api/admin/users/import/preview`（管理员，multipart `file`）→
  `{rows:[{line, employee_no, name, department, role, role_label, status:"ok"|"duplicate"|"error", message}], summary:{total, ok, duplicate, error}}`
  CSV 表头支持中文（员工编号,姓名,部门,角色）或英文（employee_no,name,department,role）。角色支持 用户/内容管理员/平台管理员 或 user/content_admin/platform_admin。
- `POST /api/admin/users/import`（管理员，multipart `file` + 表单字段 `default_password`，可选，默认 `User@123`）→
  `{created, skipped, errors:[...], default_password}`
- `PATCH /api/admin/users/{id}`（管理员）请求 `{is_active?, role?}` → `User`

## 9. 其他前端约定

- 模型测试、任务轮询、用户 CSV 导入预览均由前端直接调用上述接口。
- 页面导航：智能体广场 `/store`、对话工作台 `/chat`、我的智能体 `/agents`、技能组件 `/skills`、模型管理 `/models`、用量统计 `/usage`、管理中心 `/admin`（仅平台管理员可见）。
- 登录页需展示演示账号与一键填入按钮。
- 对话页用 `POST /api/chat/stream`，需要实现 SSE 解析（`event:` + `data:` 行，事件之间空行分隔）。
- 角色权限：普通用户看不到管理中心；模型管理页的增删改仅管理员可用，但普通用户仍可查看模型列表并测试。
