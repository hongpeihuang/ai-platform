/**
 * 统一 API 客户端。
 *
 * 约定：
 * - 所有业务接口以 `/api` 为前缀；除登录外自动附加 `Authorization: Bearer <token>`；
 * - 请求/响应字段严格遵循 docs/API.md，不在组件里散落 fetch；
 * - 错误统一整理为 ApiError（优先展示后端 `{detail}` 中文说明）；
 * - 401 自动清除登录态并触发全局登出回调（登录接口自身除外）；
 * - 下载（产物/导出）使用带 Authorization 的 fetch -> Blob，因为 <a href> 无法携带 Bearer Token；
 * - SSE 流式对话的读取也在这里封装，解析在 sse.ts。
 */
import type {
  AdminUserImportPreview,
  AdminUserImportResult,
  AdminUserPatchPayload,
  Agent,
  AgentImportPreview,
  AgentPatchPayload,
  AgentPayload,
  AgentScope,
  AgentVersion,
  Artifact,
  Attachment,
  ChatStreamPayload,
  Conversation,
  ConversationCreatePayload,
  ConversationDetail,
  ConversationPatchPayload,
  FileUploadResult,
  Job,
  LoginPayload,
  LoginResponse,
  McpServer,
  McpServerCreatePayload,
  McpServerPatchPayload,
  Model,
  ModelPatchPayload,
  ModelPayload,
  ModelTestResult,
  Plugin,
  PluginInstallResult,
  Skill,
  SkillImportPreview,
  SkillPayload,
  SkillVersion,
  UsageSummary,
  User,
  VersionEntry,
} from './types'
import { readSseStream, type SseEvent } from './sse'
import { isAbortError, saveBlob, stringifyUnknown } from './utils'

export const API_BASE = '/api'
/** 登录态在 localStorage 中的键名（README 与测试脚本共同约定） */
export const AUTH_TOKEN_KEY = 'ai_platform_token'

/* -------------------------------------------------------------------------- */
/* Token 存取与 401 处理                                                       */
/* -------------------------------------------------------------------------- */

function readStoredToken(): string | null {
  try {
    return window.localStorage.getItem(AUTH_TOKEN_KEY)
  } catch {
    return null
  }
}

let authToken: string | null = readStoredToken()
let unauthorizedHandler: (() => void) | null = null
let unauthorizedHandling = false

export function getToken(): string | null {
  return authToken
}

/** 写入/清除 token（同步写入 localStorage） */
export function setToken(token: string | null): void {
  authToken = token
  if (token) unauthorizedHandling = false
  try {
    if (token) window.localStorage.setItem(AUTH_TOKEN_KEY, token)
    else window.localStorage.removeItem(AUTH_TOKEN_KEY)
  } catch {
    /* 隐私模式等场景下 localStorage 可能不可用，此时仅保留内存态 */
  }
}

export function clearToken(): void {
  setToken(null)
}

/** 注册 401 后的全局处理（main.ts 中清理用户态、跳转登录页并提示） */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler
}

function handleUnauthorized(): void {
  // 并发请求同时 401 时只触发一次，避免重复提示/跳转
  if (unauthorizedHandling) return
  unauthorizedHandling = true
  setToken(null)
  if (unauthorizedHandler) {
    try {
      unauthorizedHandler()
    } catch {
      /* 回调异常不影响错误抛出 */
    }
  }
  window.setTimeout(() => {
    unauthorizedHandling = false
  }, 1200)
}

/* -------------------------------------------------------------------------- */
/* 错误类型与解析                                                              */
/* -------------------------------------------------------------------------- */

/** 统一的接口错误：message 为可直接展示的中文说明，status 为 HTTP 状态码（网络错误为 0） */
export class ApiError extends Error {
  status: number

  constructor(message: string, status = 0) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

const STATUS_FALLBACK: Record<number, string> = {
  400: '请求参数有误，请检查后重试',
  401: '登录已过期，请重新登录',
  403: '无权执行该操作',
  404: '请求的资源不存在',
  409: '数据冲突，请刷新后重试',
  422: '提交的数据格式不正确',
  500: '服务暂时不可用，请稍后重试',
}

/** 从错误响应中提取可展示的中文 detail（兼容 FastAPI 校验错误数组与纯文本响应） */
async function parseErrorDetail(response: Response): Promise<string> {
  const fallback = STATUS_FALLBACK[response.status] ?? `请求失败（HTTP ${response.status}）`
  let text = ''
  try {
    text = await response.text()
  } catch {
    return fallback
  }
  if (!text) return fallback
  try {
    const data = JSON.parse(text) as { detail?: unknown; message?: unknown }
    const detail = data && (data.detail ?? data.message)
    if (typeof detail === 'string' && detail.trim()) return detail.trim()
    if (Array.isArray(detail)) {
      const parts = detail.map((item) => {
        if (typeof item === 'string') return item
        if (item && typeof item === 'object' && 'msg' in item) {
          return String((item as { msg: unknown }).msg)
        }
        return stringifyUnknown(item)
      })
      const joined = parts.filter(Boolean).join('；')
      if (joined) return joined
    }
    if (detail !== undefined && detail !== null) {
      const textValue = stringifyUnknown(detail)
      if (textValue) return textValue
    }
  } catch {
    /* 非 JSON 错误响应，按文本处理 */
  }
  return text.trim().slice(0, 300) || fallback
}

/** 从任意异常中提取适合展示给用户的文案 */
export function getErrorMessage(error: unknown, fallback = '操作失败，请稍后重试'): string {
  if (error instanceof ApiError) return error.message || fallback
  if (isAbortError(error)) return '请求已取消'
  if (error instanceof Error) return error.message || fallback
  if (typeof error === 'string' && error.trim()) return error
  return fallback
}

export function isUnauthorizedError(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401
}

/* -------------------------------------------------------------------------- */
/* 底层请求封装                                                                */
/* -------------------------------------------------------------------------- */

type QueryValue = string | number | boolean | undefined | null

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  /** JSON 请求体；与 formData 二选一 */
  body?: unknown
  /** multipart 请求体 */
  formData?: FormData
  query?: Record<string, QueryValue>
  signal?: AbortSignal
  /** 为 true 时 401 不触发全局登出（登录 / 启动时校验 token 使用） */
  skipUnauthorizedHandling?: boolean
}

function buildUrl(path: string, query?: Record<string, QueryValue>): string {
  const search = new URLSearchParams()
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== null && value !== '') search.set(key, String(value))
    }
  }
  const qs = search.toString()
  return `${API_BASE}${path}${qs ? `?${qs}` : ''}`
}

function authHeaders(extra?: Record<string, string>): Record<string, string> {
  const headers: Record<string, string> = { ...(extra ?? {}) }
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  return headers
}

/** 发起 JSON 请求并解析响应；所有接口调用的唯一入口 */
async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? 'GET'
  const headers = authHeaders({ Accept: 'application/json' })
  let body: BodyInit | undefined
  if (options.formData) {
    // 不手动设置 Content-Type，让浏览器自动生成 multipart boundary
    body = options.formData
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(options.body)
  }

  let response: Response
  try {
    response = await fetch(buildUrl(path, options.query), {
      method,
      headers,
      body,
      signal: options.signal,
    })
  } catch (error) {
    if (isAbortError(error)) throw error
    throw new ApiError('网络异常，无法连接服务，请检查网络后重试', 0)
  }

  if (!response.ok) {
    const detail = await parseErrorDetail(response)
    if (response.status === 401 && !options.skipUnauthorizedHandling) handleUnauthorized()
    throw new ApiError(detail, response.status)
  }

  if (response.status === 204) return undefined as T
  try {
    return (await response.json()) as T
  } catch {
    throw new ApiError('服务返回了无法解析的数据，请稍后重试', response.status)
  }
}

/** 登录接口：401 为账号密码错误，不触发全局登出 */
export async function login(payload: LoginPayload): Promise<LoginResponse> {
  return request<LoginResponse>('/auth/login', {
    method: 'POST',
    body: payload,
    skipUnauthorizedHandling: true,
  })
}

/** 获取当前用户；启动恢复会话时使用，失败由调用方清理登录态 */
export async function fetchMe(): Promise<User> {
  return request<User>('/auth/me', { skipUnauthorizedHandling: true })
}

/* -------------------------------------------------------------------------- */
/* 智能体                                                                      */
/* -------------------------------------------------------------------------- */

export function listAgents(scope: AgentScope): Promise<Agent[]> {
  return request<Agent[]>('/agents', { query: { scope } })
}

export function getAgent(id: number): Promise<Agent> {
  return request<Agent>(`/agents/${id}`)
}

export function createAgent(payload: AgentPayload): Promise<Agent> {
  return request<Agent>('/agents', { method: 'POST', body: payload })
}

export function updateAgent(id: number, payload: AgentPayload): Promise<Agent> {
  return request<Agent>(`/agents/${id}`, { method: 'PUT', body: payload })
}

export function patchAgent(id: number, payload: AgentPatchPayload): Promise<Agent> {
  return request<Agent>(`/agents/${id}`, { method: 'PATCH', body: payload })
}

export function duplicateAgent(id: number): Promise<Agent> {
  return request<Agent>(`/agents/${id}/duplicate`, { method: 'POST' })
}

export function listAgentVersions(id: number): Promise<AgentVersion[]> {
  return request<AgentVersion[]>(`/agents/${id}/versions`)
}

export function rollbackAgent(id: number, versionId: number): Promise<Agent> {
  return request<Agent>(`/agents/${id}/rollback`, {
    method: 'POST',
    body: { version_id: versionId },
  })
}

/** Markdown 导入预览（multipart 字段名固定为 file） */
export function previewAgentImport(file: File): Promise<AgentImportPreview> {
  const formData = new FormData()
  formData.append('file', file)
  return request<AgentImportPreview>('/agents/import/preview', { method: 'POST', formData })
}

/* -------------------------------------------------------------------------- */
/* 技能组件与任务                                                              */
/* -------------------------------------------------------------------------- */

export function listSkills(): Promise<Skill[]> {
  return request<Skill[]>('/skills')
}

export function createSkill(payload: SkillPayload): Promise<Skill> {
  return request<Skill>('/skills', { method: 'POST', body: payload })
}

export function updateSkill(id: number, payload: Partial<SkillPayload>): Promise<Skill> {
  return request<Skill>(`/skills/${id}`, { method: 'PUT', body: payload })
}

export function publishSkill(id: number, changeNote?: string): Promise<Skill> {
  return request<Skill>(`/skills/${id}/publish`, {
    method: 'POST',
    body: { change_note: changeNote ?? '' },
  })
}

export function listSkillVersions(id: number): Promise<SkillVersion[]> {
  return request<SkillVersion[]>(`/skills/${id}/versions`)
}

export function rollbackSkill(id: number, versionId: number): Promise<Skill> {
  return request<Skill>(`/skills/${id}/rollback`, {
    method: 'POST',
    body: { version_id: versionId },
  })
}

export function previewSkillImport(file: File): Promise<SkillImportPreview> {
  const formData = new FormData()
  formData.append('file', file)
  return request<SkillImportPreview>('/skills/import/preview', { method: 'POST', formData })
}

/* ------------------------------ 技能插件（管理员） ------------------------------ */

export function listPlugins(): Promise<Plugin[]> {
  return request<Plugin[]>('/plugins')
}

/** 上传 ZIP 安装或升级 Python 技能插件（multipart 字段名 file） */
export function installPlugin(file: File): Promise<PluginInstallResult> {
  const formData = new FormData()
  formData.append('file', file)
  return request<PluginInstallResult>('/plugins/install', { method: 'POST', formData })
}

/** 卸载插件：后端会同时删除对应技能与智能体绑定 */
export function deletePlugin(id: number): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(`/plugins/${id}`, { method: 'DELETE' })
}

/** 下载示例插件 ZIP（带 Authorization，fetch -> Blob -> 浏览器保存） */
export async function downloadPluginTemplate(): Promise<string> {
  const { blob, filename } = await fetchApiBlob('/api/plugins/template', 'weekly_report_plugin.zip')
  saveBlob(blob, filename)
  return filename
}

export function createJob(skillId: number, input: Record<string, unknown>): Promise<Job> {
  return request<Job>('/jobs', { method: 'POST', body: { skill_id: skillId, input } })
}

export function listJobs(limit = 20): Promise<Job[]> {
  return request<Job[]>('/jobs', { query: { limit } })
}

export function getJob(id: number): Promise<Job> {
  return request<Job>(`/jobs/${id}`)
}

export function cancelJob(id: number): Promise<Job> {
  return request<Job>(`/jobs/${id}/cancel`, { method: 'POST' })
}

/** 上传 CSV 供数据分析技能使用（multipart 字段名 file） */
export function uploadCsv(file: File): Promise<FileUploadResult> {
  const formData = new FormData()
  formData.append('file', file)
  return request<FileUploadResult>('/files', { method: 'POST', formData })
}

/* -------------------------------------------------------------------------- */
/* 模型                                                                        */
/* -------------------------------------------------------------------------- */

/** 已启用的模型（对话页 / 普通用户模型页） */
export function listModels(): Promise<Model[]> {
  return request<Model[]>('/models')
}

/** 全部模型（仅平台管理员，包含停用项） */
export function listAdminModels(): Promise<Model[]> {
  return request<Model[]>('/models/admin')
}

export function createModel(payload: ModelPayload): Promise<Model> {
  return request<Model>('/models', { method: 'POST', body: payload })
}

export function updateModel(id: number, payload: ModelPayload): Promise<Model> {
  return request<Model>(`/models/${id}`, { method: 'PUT', body: payload })
}

export function patchModel(id: number, payload: ModelPatchPayload): Promise<Model> {
  return request<Model>(`/models/${id}`, { method: 'PATCH', body: payload })
}

export function deleteModel(id: number): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(`/models/${id}`, { method: 'DELETE' })
}

export function testModel(id: number): Promise<ModelTestResult> {
  return request<ModelTestResult>(`/models/${id}/test`, { method: 'POST' })
}

/* -------------------------------------------------------------------------- */
/* MCP 服务                                                                    */
/* -------------------------------------------------------------------------- */

export function listMcpServers(): Promise<McpServer[]> {
  return request<McpServer[]>('/mcp/servers')
}

export function createMcpServer(payload: McpServerCreatePayload): Promise<McpServer> {
  return request<McpServer>('/mcp/servers', { method: 'POST', body: payload })
}

export function patchMcpServer(id: number, payload: McpServerPatchPayload): Promise<McpServer> {
  return request<McpServer>(`/mcp/servers/${id}`, { method: 'PATCH', body: payload })
}

export function refreshMcpServer(id: number): Promise<McpServer> {
  return request<McpServer>(`/mcp/servers/${id}/refresh`, { method: 'POST' })
}

export function deleteMcpServer(id: number): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(`/mcp/servers/${id}`, { method: 'DELETE' })
}

/* -------------------------------------------------------------------------- */
/* 对话与流式生成                                                              */
/* -------------------------------------------------------------------------- */

export function listConversations(q?: string): Promise<Conversation[]> {
  return request<Conversation[]>('/conversations', { query: { q: q?.trim() || undefined } })
}

export function createConversation(payload: ConversationCreatePayload): Promise<Conversation> {
  return request<Conversation>('/conversations', { method: 'POST', body: payload })
}

export function getConversation(id: number): Promise<ConversationDetail> {
  return request<ConversationDetail>(`/conversations/${id}`)
}

export function patchConversation(id: number, payload: ConversationPatchPayload): Promise<Conversation> {
  return request<Conversation>(`/conversations/${id}`, { method: 'PATCH', body: payload })
}

export function deleteConversation(id: number): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(`/conversations/${id}`, { method: 'DELETE' })
}

/* ------------------------------ 图片附件 ------------------------------ */

/** 上传图片附件（PNG/JPEG/WebP/GIF，multipart 字段名 file） */
export function uploadAttachment(file: File): Promise<Attachment> {
  const formData = new FormData()
  formData.append('file', file)
  return request<Attachment>('/attachments', { method: 'POST', formData })
}

/**
 * 带 Authorization 拉取图片附件二进制。
 * 附件接口需要 Bearer Token，因此不能直接用 <img src> 引用，需转成 Blob 对象 URL。
 */
export async function fetchAttachmentBlob(id: number): Promise<Blob> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}/attachments/${id}/content`, {
      headers: authHeaders({ Accept: 'image/*' }),
    })
  } catch {
    throw new ApiError('图片加载失败：无法连接服务，请检查网络后重试', 0)
  }
  if (response.status === 401) {
    handleUnauthorized()
    throw new ApiError('登录已过期，请重新登录', 401)
  }
  if (!response.ok) {
    throw new ApiError(await parseErrorDetail(response), response.status)
  }
  try {
    return await response.blob()
  } catch {
    throw new ApiError('图片加载失败：读取图片数据时出错', response.status)
  }
}

/**
 * 流式对话：fetch 建立 SSE 连接后，逐个产出解析后的 SSE 事件。
 *
 * - 建流前的 HTTP 错误（参数/权限/模型未配置等）会抛出 ApiError，由 ChatView 做“请求未发出”的清理；
 * - 用户点击停止时通过 AbortSignal 中止，抛出的 AbortError 由 ChatView 识别为“已停止”；
 * - 401 会触发全局登出。
 */
export async function* streamChat(
  payload: ChatStreamPayload,
  signal: AbortSignal,
): AsyncGenerator<SseEvent, void, unknown> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}/chat/stream`, {
      method: 'POST',
      headers: authHeaders({ Accept: 'text/event-stream', 'Content-Type': 'application/json' }),
      body: JSON.stringify(payload),
      signal,
    })
  } catch (error) {
    if (isAbortError(error)) throw error
    throw new ApiError('网络异常，无法连接对话服务，请检查网络后重试', 0)
  }

  if (response.status === 401) {
    handleUnauthorized()
    throw new ApiError('登录已过期，请重新登录', 401)
  }
  if (!response.ok) {
    throw new ApiError(await parseErrorDetail(response), response.status)
  }
  if (!response.body) {
    throw new ApiError('服务未返回数据流，请稍后重试', 500)
  }
  yield* readSseStream(response.body)
}

/* -------------------------------------------------------------------------- */
/* 用量统计                                                                    */
/* -------------------------------------------------------------------------- */

export function getUsageSummary(days: number, scope: 'mine' | 'all' = 'mine'): Promise<UsageSummary> {
  return request<UsageSummary>('/usage/summary', { query: { days, scope } })
}

/* -------------------------------------------------------------------------- */
/* 管理员：用户与 CSV 导入                                                     */
/* -------------------------------------------------------------------------- */

export function listAdminUsers(): Promise<User[]> {
  return request<User[]>('/admin/users')
}

export function previewUserImport(file: File): Promise<AdminUserImportPreview> {
  const formData = new FormData()
  formData.append('file', file)
  return request<AdminUserImportPreview>('/admin/users/import/preview', { method: 'POST', formData })
}

/** 确认导入：按契约再次上传同一个 File，并附带默认密码 */
export function importUsers(file: File, defaultPassword: string): Promise<AdminUserImportResult> {
  const formData = new FormData()
  formData.append('file', file)
  formData.append('default_password', defaultPassword)
  return request<AdminUserImportResult>('/admin/users/import', { method: 'POST', formData })
}

export function patchAdminUser(id: number, payload: AdminUserPatchPayload): Promise<User> {
  return request<User>(`/admin/users/${id}`, { method: 'PATCH', body: payload })
}

/* -------------------------------------------------------------------------- */
/* 带鉴权的 Blob 下载（产物 / 对话导出）                                       */
/* -------------------------------------------------------------------------- */

/** 解析 Content-Disposition 中的文件名（兼容 filename* 与普通 filename） */
function parseDispositionFilename(header: string | null): string | null {
  if (!header) return null
  const starMatch = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(header)
  if (starMatch && starMatch[1]) {
    try {
      return decodeURIComponent(starMatch[1].trim().replace(/^"|"$/g, ''))
    } catch {
      /* 尝试普通 filename */
    }
  }
  const plainMatch = /filename\s*=\s*"?([^";]+)"?/i.exec(header)
  if (plainMatch && plainMatch[1]) {
    const raw = plainMatch[1].trim()
    try {
      return decodeURIComponent(raw)
    } catch {
      return raw
    }
  }
  return null
}

function resolveDownloadUrl(url: string): string {
  if (/^https?:\/\//i.test(url)) return url
  if (url.startsWith('/api/')) return url
  return `${API_BASE}${url.startsWith('/') ? '' : '/'}${url}`
}

/**
 * 带 Bearer Token 的 fetch 下载，返回 Blob 与文件名。
 * 产物接口返回文件流；前端不能直接用 <a href>，否则无法携带 Authorization。
 */
async function fetchApiBlob(
  url: string,
  fallbackFilename: string,
): Promise<{ blob: Blob; filename: string }> {
  let response: Response
  try {
    response = await fetch(resolveDownloadUrl(url), { headers: authHeaders({ Accept: '*/*' }) })
  } catch {
    throw new ApiError('下载失败：无法连接服务，请检查网络后重试', 0)
  }
  if (response.status === 401) {
    handleUnauthorized()
    throw new ApiError('登录已过期，请重新登录', 401)
  }
  if (!response.ok) {
    throw new ApiError(await parseErrorDetail(response), response.status)
  }
  let blob: Blob
  try {
    blob = await response.blob()
  } catch {
    throw new ApiError('下载失败：读取文件数据时出错', response.status)
  }
  const filename = parseDispositionFilename(response.headers.get('Content-Disposition')) || fallbackFilename
  return { blob, filename }
}

/** 下载任务产物并触发浏览器保存 */
export async function downloadArtifact(
  artifact: Pick<Artifact, 'id' | 'filename' | 'url'>,
  fallbackFilename = '产物',
): Promise<string> {
  const url = artifact.url || `/api/artifacts/${artifact.id}/download`
  const { blob, filename } = await fetchApiBlob(url, artifact.filename || fallbackFilename)
  saveBlob(blob, filename)
  return filename
}

/** 导出会话为 Markdown 并触发浏览器保存 */
export async function exportConversation(
  conversationId: number,
  fallbackTitle: string,
): Promise<string> {
  const { blob, filename } = await fetchApiBlob(
    `/api/conversations/${conversationId}/export`,
    `${fallbackTitle || '对话'}.md`,
  )
  saveBlob(blob, filename)
  return filename
}

/* -------------------------------------------------------------------------- */
/* 版本历史归一化（供 VersionHistoryModal 复用）                               */
/* -------------------------------------------------------------------------- */

/** 智能体版本 -> 通用版本条目 */
export function normalizeAgentVersion(version: AgentVersion, currentVersionId: number | null): VersionEntry {
  return {
    id: version.id,
    version: version.version,
    description: version.description || '（无说明）',
    content: version.prompt || '',
    contentLabel: '提示词',
    created_at: version.created_at,
    created_by_name: version.created_by_name,
    is_current: version.id === currentVersionId,
  }
}

/** 技能版本 -> 通用版本条目 */
export function normalizeSkillVersion(version: SkillVersion, currentVersionId: number | null): VersionEntry {
  return {
    id: version.id,
    version: version.version,
    description: version.description || '（无说明）',
    content: version.definition || '',
    contentLabel: '技能定义',
    created_at: version.created_at,
    created_by_name: undefined,
    change_note: version.change_note,
    status: version.status,
    is_current: version.is_current || version.id === currentVersionId,
  }
}
