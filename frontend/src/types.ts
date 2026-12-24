/**
 * 全局类型定义（集中维护）。
 *
 * 字段与 docs/API.md 契约一一对应；少量带 `?` 的字段是后端实际返回的扩展信息
 * （例如 User.role_label、Skill 版本上的 change_note），仅用于展示，不改变契约语义。
 * 时间字段统一为 ISO 8601 UTC 字符串。
 */

/* -------------------------------------------------------------------------- */
/* 账号与认证                                                                  */
/* -------------------------------------------------------------------------- */

export type Role = 'user' | 'content_admin' | 'platform_admin'

export interface User {
  id: number
  employee_no: string
  name: string
  department: string
  role: Role
  retention_days: number
  is_active?: boolean
  created_at?: string
  /** 后端附带的中文角色名（可选扩展） */
  role_label?: string
}

export interface LoginPayload {
  employee_no: string
  password: string
}

export interface LoginResponse {
  token: string
  user: User
}

/* -------------------------------------------------------------------------- */
/* 智能体                                                                      */
/* -------------------------------------------------------------------------- */

export interface AgentSkillRef {
  id: number
  name: string
  kind: string
}

export interface AgentMcpToolRef {
  server_id: number
  server_name: string
  tool_name: string
}

export interface Agent {
  id: number
  name: string
  description: string
  category: string
  icon: string
  is_public: boolean
  is_active: boolean
  owner_id: number
  owner_name: string
  current_version_id: number | null
  version: string
  prompt: string
  skills: AgentSkillRef[]
  mcp_tools: AgentMcpToolRef[]
  created_at: string
  updated_at: string
}

export interface AgentVersion {
  id: number
  version: string
  name: string
  description: string
  prompt: string
  created_by_name: string
  created_at: string
}

export interface AgentImportPreview {
  name: string
  description: string
  prompt: string
  raw: string
}

export interface AgentMcpToolInput {
  server_id: number
  tool_name: string
}

export interface AgentPayload {
  name: string
  description?: string
  prompt: string
  category?: string
  icon?: string
  is_public?: boolean
  skill_ids?: number[]
  mcp_tools?: AgentMcpToolInput[]
}

export interface AgentPatchPayload {
  is_active?: boolean
  is_public?: boolean
}

export type AgentScope = 'mine' | 'store'

/* -------------------------------------------------------------------------- */
/* 技能组件与任务                                                              */
/* -------------------------------------------------------------------------- */

export type SkillKind = 'builtin_document' | 'builtin_analysis' | 'builtin_query' | 'markdown' | 'plugin'
export type SkillStatus = 'draft' | 'published'

/** 技能插件（管理员上传 ZIP 安装的 Python 插件） */
export interface Plugin {
  id: number
  slug: string
  name: string
  version: string
  description: string
  author: string
  homepage: string
  skill_id: number
  skill_name: string
  entry: string
  input_schema: Record<string, unknown>
  manifest: Record<string, unknown>
  installed_at: string
  updated_at: string
}

/** 技能对象上附带的插件摘要（仅 kind === 'plugin' 的技能有值） */
export interface SkillPluginInfo {
  id: number
  slug: string
  version: string
  author?: string
  description?: string
  installed_at?: string
  updated_at?: string
}

export interface PluginInstallResult {
  ok: boolean
  action: 'installed' | 'upgraded' | string
  plugin: Plugin
  skill: Skill
}

export interface Skill {
  id: number
  name: string
  description: string
  kind: SkillKind | string
  kind_label: string
  status: SkillStatus
  version: string
  current_version_id: number | null
  input_schema: Record<string, unknown>
  definition: string
  example?: unknown
  is_active: boolean
  is_public: boolean
  owner_id: number | null
  can_edit: boolean
  can_run: boolean
  created_at: string
  updated_at: string
  /** 插件技能附带的来源信息 */
  plugin?: SkillPluginInfo | null
}

export interface SkillVersion {
  id: number
  version: string
  description: string
  definition: string
  input_schema: Record<string, unknown>
  created_at: string
  is_current: boolean
  /** 以下为后端扩展字段，可选 */
  change_note?: string
  status?: string
}

export interface SkillPayload {
  name: string
  description?: string
  kind?: 'markdown'
  definition: string
  input_schema?: Record<string, unknown>
}

export interface SkillImportPreview {
  name: string
  description: string
  kind: 'markdown'
  definition: string
  manifest?: unknown
  warning?: string
}

export type JobStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'cancelled'

export interface Artifact {
  id: number
  filename: string
  content_type?: string
  size?: number
  url?: string
}

export interface Job {
  id: number
  title: string
  skill_id: number | null
  skill_name: string
  kind: string
  status: JobStatus
  progress: number
  input: Record<string, unknown> | null
  result: Record<string, unknown> | null
  error: string | null
  artifacts: Artifact[]
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export interface FileUploadResult {
  id: number
  filename: string
  size: number
  content_type: string
}

/* -------------------------------------------------------------------------- */
/* 模型与 MCP 服务                                                             */
/* -------------------------------------------------------------------------- */

export type ModelProvider = 'deepseek' | 'ollama' | 'mock' | 'openai_compatible'

export interface Model {
  id: number
  display_name: string
  provider: ModelProvider | string
  model_name: string
  base_url: string
  api_key_env: string
  supports_tools: boolean
  supports_vision: boolean
  is_default: boolean
  is_active: boolean
  configured: boolean
  scope: string
  created_at: string
}

export interface ModelPayload {
  display_name: string
  provider: string
  model_name: string
  base_url: string
  api_key_env?: string
  supports_tools?: boolean
  supports_vision?: boolean
  scope?: string
  is_active?: boolean
  is_default?: boolean
}

export interface ModelPatchPayload {
  is_active?: boolean
  is_default?: boolean
}

export interface ModelTestResult {
  ok: boolean
  latency_ms: number
  detail: string
}

export interface McpTool {
  name: string
  description: string
  input_schema: Record<string, unknown>
}

export interface McpServer {
  id: number
  name: string
  description: string
  transport: 'builtin' | 'http' | string
  url: string
  version: string
  status: 'connected' | 'disconnected' | 'error' | string
  tools: McpTool[]
  enabled: boolean
  is_builtin: boolean
  last_checked_at: string | null
  created_at: string
  /** 后端扩展：最近一次连接错误，可选 */
  last_error?: string | null
}

export interface McpServerCreatePayload {
  name: string
  description?: string
  transport: 'http'
  url: string
  headers?: Record<string, string>
}

export interface McpServerPatchPayload {
  enabled?: boolean
  description?: string
  url?: string
  headers?: Record<string, string>
}

/* -------------------------------------------------------------------------- */
/* 对话、消息与流式事件                                                        */
/* -------------------------------------------------------------------------- */

export interface UsageInfo {
  input_tokens: number
  output_tokens: number
  total_tokens: number
  status: string
  source: string
}

export interface Conversation {
  id: number
  title: string
  agent_id: number | null
  agent_name: string
  agent_icon: string
  model_id: number | null
  model_name: string
  retention_days: number
  created_at: string
  updated_at: string
  purge_at: string
  message_count: number
  last_message: string
}

export type MessageStatus = 'done' | 'streaming' | 'stopped' | 'error'

/** 对话图片附件（需要 Authorization 才能读取 content 二进制） */
export interface Attachment {
  id: number
  filename: string
  content_type: string
  size: number
  url: string
  created_at: string
}

export interface Message {
  id: number
  role: 'user' | 'assistant'
  content: string
  status: MessageStatus
  model_id: number | null
  model_name: string
  agent_version_id: number | null
  usage: UsageInfo | null
  created_at: string
  /** 当前消息关联的图片附件；无图时为 [] */
  attachments?: Attachment[]
}

export interface ConversationDetail {
  conversation: Conversation
  messages: Message[]
}

export interface ConversationCreatePayload {
  agent_id?: number
  model_id?: number
  title?: string
}

export interface ConversationPatchPayload {
  title?: string
  retention_days?: number
  model_id?: number
}

/** 流式事件 `tool` 中附带的产物（契约字段） */
export interface ToolArtifact {
  id?: number
  filename?: string
  url?: string
}

/** SSE `tool` 事件：展示为消息流中的工具小卡片 */
export interface ToolEvent {
  /** 调用唯一键，前端本地生成，用于合并同一工具的状态更新 */
  key: string
  name: string
  display_name?: string
  status: 'running' | 'succeeded' | 'failed' | string
  summary?: string
  job_id?: number
  artifacts?: ToolArtifact[]
}

export interface StreamMeta {
  conversation_id: number
  assistant_message_id: number
  user_message_id?: number | null
  model: {
    id?: number
    display_name?: string
    provider?: string
  }
}

export interface StreamDone {
  message_id: number
  status: 'done' | 'stopped' | 'error'
  usage?: UsageInfo
  error?: string
}

export interface ChatStreamPayload {
  conversation_id: number
  message?: string
  regenerate_message_id?: number
  model_id?: number
  /** 本次用户消息携带的已上传图片附件 id（仅 supports_vision 模型允许） */
  attachment_ids?: number[]
}

/** 对话页本地消息：在契约 Message 基础上附加流式过程的临时信息 */
export interface ChatMessage {
  id: number
  role: 'user' | 'assistant'
  content: string
  status: MessageStatus
  model_id: number | null
  model_name: string
  agent_version_id: number | null
  usage: UsageInfo | null
  created_at: string
  /** 工具事件卡片（仅本地展示，不落库） */
  tools?: ToolEvent[]
  /** 生成失败时的错误说明（仅本地展示） */
  error?: string
  /** 本地稳定 key，避免用消息 id 做 v-for key 时因占位 id 变化导致重建 */
  clientKey?: string
  /** 用户消息关联的图片附件（历史/乐观消息共用） */
  attachments?: Attachment[]
}

/* -------------------------------------------------------------------------- */
/* 用量统计                                                                    */
/* -------------------------------------------------------------------------- */

export interface UsageTotals {
  input_tokens: number
  output_tokens: number
  total_tokens: number
  requests: number
  success_requests: number
  unknown_requests: number
}

export interface UsageByDay {
  date: string
  input_tokens: number
  output_tokens: number
  total_tokens: number
  requests: number
}

export interface UsageByModel {
  model_name: string
  input_tokens: number
  output_tokens: number
  total_tokens: number
  requests: number
}

export interface UsageByUser {
  user_id: number
  name: string
  employee_no: string
  department: string
  input_tokens: number
  output_tokens: number
  total_tokens: number
  requests: number
}

export interface UsageRecent {
  id: number
  created_at: string
  model_name: string
  user_name: string
  input_tokens: number | null
  output_tokens: number | null
  total_tokens: number | null
  status: string
  source: string
  conversation_id: number | null
}

export interface UsageSummary {
  scope: 'mine' | 'all' | string
  days: number
  totals: UsageTotals
  by_day: UsageByDay[]
  by_model: UsageByModel[]
  by_user: UsageByUser[]
  recent: UsageRecent[]
}

/* -------------------------------------------------------------------------- */
/* 管理员：用户导入                                                            */
/* -------------------------------------------------------------------------- */

export type UserImportRowStatus = 'ok' | 'duplicate' | 'error'

export interface AdminUserImportRow {
  line: number
  employee_no: string
  name: string
  department: string
  role: string
  role_label: string
  status: UserImportRowStatus
  message: string
}

export interface AdminUserImportPreview {
  rows: AdminUserImportRow[]
  summary: {
    total: number
    ok: number
    duplicate: number
    error: number
  }
}

export interface AdminUserImportResult {
  created: number
  skipped: number
  errors: string[]
  default_password: string
}

export interface AdminUserPatchPayload {
  is_active?: boolean
  role?: Role
}

/* -------------------------------------------------------------------------- */
/* 版本历史弹窗使用的归一化结构（智能体 / 技能共用）                           */
/* -------------------------------------------------------------------------- */

export interface VersionEntry {
  id: number
  version: string
  description: string
  /** 版本正文：智能体为提示词，技能为定义 */
  content: string
  contentLabel: string
  created_at: string
  created_by_name?: string
  change_note?: string
  /** 技能版本状态（draft / published）；智能体版本无此字段 */
  status?: string
  is_current: boolean
}
