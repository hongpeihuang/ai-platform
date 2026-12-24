/**
 * 通用工具函数：时间/数字格式化、复制、Blob 下载、滚动锁、状态文案与配色。
 * 仅放与业务无关或跨页面复用的纯函数，接口调用统一在 api.ts。
 */
import type { Role } from './types'

/** 角色中文名（与 docs/API.md 第 0 节一致） */
export const ROLE_LABELS: Record<string, string> = {
  user: '用户',
  content_admin: '内容管理员',
  platform_admin: '平台管理员',
}

export function roleLabel(role: string | null | undefined): string {
  if (!role) return '未知角色'
  return ROLE_LABELS[role] ?? role
}

/* ------------------------------ 数字与文本 ------------------------------ */

/** 千分位数字；空值或非数字显示 0 */
export function formatNumber(value: number | null | undefined): string {
  const num = typeof value === 'number' && Number.isFinite(value) ? value : 0
  return num.toLocaleString('zh-CN')
}

/** 安全的百分比文本（保留 1 位小数） */
export function formatPercent(part: number, total: number): string {
  if (!total) return '0%'
  return `${((part / total) * 100).toFixed(1)}%`
}

/** 文件大小展示 */
export function formatFileSize(bytes: number | null | undefined): string {
  const size = typeof bytes === 'number' && Number.isFinite(bytes) ? bytes : 0
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(2)} MB`
}

/** 截断文本并追加省略号 */
export function truncateText(text: string, max = 80): string {
  const value = (text || '').trim()
  if (value.length <= max) return value
  return `${value.slice(0, max)}…`
}

/** 去掉文件名中的非法字符，用于导出/下载时的兜底命名 */
export function safeFilename(name: string, fallback = 'download'): string {
  const cleaned = (name || '')
    .replace(/[\\/:*?"<>|\r\n\t]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  return cleaned || fallback
}

/* -------------------------------- 时间 ---------------------------------- */

function parseDate(value: string | null | undefined): Date | null {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

const pad2 = (num: number): string => String(num).padStart(2, '0')

/** 本地时间 `YYYY-MM-DD HH:mm` */
export function formatDateTime(value: string | null | undefined): string {
  const date = parseDate(value)
  if (!date) return '—'
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${pad2(date.getHours())}:${pad2(date.getMinutes())}`
}

/** 本地日期 `YYYY-MM-DD` */
export function formatDate(value: string | null | undefined): string {
  const date = parseDate(value)
  if (!date) return '—'
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`
}

/** 本地时间 `HH:mm` */
export function formatTime(value: string | null | undefined): string {
  const date = parseDate(value)
  if (!date) return '—'
  return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`
}

/** 会话列表用的相对时间：刚刚 / N 分钟前 / N 小时前 / 昨天 / MM-DD */
export function formatRelativeTime(value: string | null | undefined): string {
  const date = parseDate(value)
  if (!date) return '—'
  const now = Date.now()
  const diff = now - date.getTime()
  if (diff < 60 * 1000) return '刚刚'
  if (diff < 60 * 60 * 1000) return `${Math.floor(diff / (60 * 1000))} 分钟前`
  if (diff < 24 * 60 * 60 * 1000) return `${Math.floor(diff / (60 * 60 * 1000))} 小时前`
  if (diff < 48 * 60 * 60 * 1000) return '昨天'
  if (date.getFullYear() === new Date().getFullYear()) {
    return `${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`
  }
  return formatDate(value)
}

/**
 * 日期字符串（YYYY-MM-DD）的短标签。
 * 直接截取字符串而不经过 Date，避免纯日期被按 UTC 解析后在西半球时区偏移一天。
 */
export function formatDayLabel(dateStr: string): string {
  if (/^\d{4}-\d{2}-\d{2}$/.test(dateStr)) return dateStr.slice(5)
  return dateStr || '—'
}

/** 顶部栏展示的今天：`12月21日 周日` */
export function formatTodayLabel(date = new Date()): string {
  const weekdays = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']
  return `${date.getMonth() + 1}月${date.getDate()}日 ${weekdays[date.getDay()]}`
}

/* ------------------------------ 状态文案 --------------------------------- */

export type Tone = 'blue' | 'green' | 'amber' | 'red' | 'violet' | 'teal' | 'slate' | 'rose'

export function jobStatusLabel(status: string): string {
  const map: Record<string, string> = {
    pending: '排队中',
    running: '执行中',
    succeeded: '已完成',
    failed: '失败',
    cancelled: '已取消',
  }
  return map[status] ?? status ?? '未知'
}

export function jobStatusTone(status: string): Tone {
  const map: Record<string, Tone> = {
    pending: 'amber',
    running: 'blue',
    succeeded: 'green',
    failed: 'red',
    cancelled: 'slate',
  }
  return map[status] ?? 'slate'
}

export function toolStatusLabel(status: string): string {
  const map: Record<string, string> = {
    running: '运行中',
    succeeded: '已完成',
    failed: '失败',
  }
  return map[status] ?? status ?? '未知'
}

export function toolStatusTone(status: string): Tone {
  const map: Record<string, Tone> = {
    running: 'blue',
    succeeded: 'green',
    failed: 'red',
  }
  return map[status] ?? 'slate'
}

/** 模型供应商展示名 */
export const PROVIDER_LABELS: Record<string, string> = {
  deepseek: 'DeepSeek',
  ollama: 'Ollama',
  mock: 'Mock 模拟',
  openai_compatible: 'OpenAI 兼容',
}

export function providerLabel(provider: string): string {
  return PROVIDER_LABELS[provider] ?? provider ?? '未知供应商'
}

export function providerTone(provider: string): Tone {
  const map: Record<string, Tone> = {
    deepseek: 'blue',
    ollama: 'teal',
    mock: 'amber',
    openai_compatible: 'violet',
  }
  return map[provider] ?? 'slate'
}

export function mcpStatusLabel(status: string): string {
  const map: Record<string, string> = {
    connected: '已连接',
    disconnected: '未连接',
    error: '连接异常',
  }
  return map[status] ?? status ?? '未知'
}

export function mcpStatusTone(status: string): Tone {
  const map: Record<string, Tone> = {
    connected: 'green',
    disconnected: 'slate',
    error: 'red',
  }
  return map[status] ?? 'slate'
}

/** 技能类型对应的内置符号与配色，保证卡片视觉统一 */
export function skillKindSymbol(kind: string): string {
  const map: Record<string, string> = {
    builtin_document: '▤',
    builtin_analysis: '▥',
    builtin_query: '⌕',
    markdown: '✎',
    plugin: '⬡',
  }
  return map[kind] ?? '◈'
}

export function skillKindTone(kind: string): Tone {
  const map: Record<string, Tone> = {
    builtin_document: 'blue',
    builtin_analysis: 'teal',
    builtin_query: 'violet',
    markdown: 'amber',
    plugin: 'violet',
  }
  return map[kind] ?? 'slate'
}

/** 是否为平台内置的可执行技能类型（文档生成 / 数据分析 / 业务查询） */
export function isBuiltinSkillKind(kind: string | null | undefined): boolean {
  return kind === 'builtin_document' || kind === 'builtin_analysis' || kind === 'builtin_query'
}

/** 智能体分类配色：常见分类固定色，其余按名称稳定散列 */
export function categoryTone(category: string | null | undefined): Tone {
  const value = (category || '').trim()
  const fixed: Record<string, Tone> = {
    办公效率: 'blue',
    数据分析: 'teal',
    业务工具: 'violet',
    通用: 'slate',
    我的智能体: 'amber',
    内容创作: 'rose',
    客户服务: 'green',
    未分类: 'slate',
  }
  if (fixed[value]) return fixed[value]
  const palette: Tone[] = ['blue', 'teal', 'violet', 'amber', 'rose', 'green']
  let hash = 0
  for (let i = 0; i < value.length; i += 1) hash = (hash * 31 + value.charCodeAt(i)) >>> 0
  return palette[hash % palette.length]
}

/* ------------------------------ 复制与下载 ------------------------------ */

/** 复制文本：优先 Clipboard API，失败时回退到隐藏 textarea（http 局域网环境可用） */
export async function copyToClipboard(text: string): Promise<boolean> {
  if (!text) return false
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch {
    /* 继续尝试回退方案 */
  }
  try {
    const textarea = document.createElement('textarea')
    textarea.value = text
    textarea.setAttribute('readonly', 'readonly')
    textarea.style.position = 'fixed'
    textarea.style.top = '-9999px'
    textarea.style.left = '-9999px'
    document.body.appendChild(textarea)
    textarea.select()
    const ok = document.execCommand('copy')
    document.body.removeChild(textarea)
    return ok
  } catch {
    return false
  }
}

/** 触发浏览器下载 Blob（产物与导出统一走这里） */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = safeFilename(filename, 'download')
  link.style.display = 'none'
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  // 延迟释放，兼容部分浏览器下载尚未开始就 revoke 的情况
  window.setTimeout(() => URL.revokeObjectURL(url), 2000)
}

/** 将常见后端错误（字符串/数组）整理成可读文本 */
export function stringifyUnknown(value: unknown, fallback = ''): string {
  if (value === null || value === undefined) return fallback
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return fallback
  }
}

/* ------------------------------ 滚动锁 ---------------------------------- */

let scrollLockCount = 0
let previousBodyOverflow = ''

/**
 * 弹窗/抽屉打开时锁定页面滚动；使用计数以支持多层叠加（Modal 上再开 ConfirmDialog）。
 * 释放时恢复原 overflow，避免影响其它弹层。
 */
export function lockBodyScroll(): void {
  if (typeof document === 'undefined') return
  if (scrollLockCount === 0) {
    previousBodyOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
  }
  scrollLockCount += 1
}

export function unlockBodyScroll(): void {
  if (typeof document === 'undefined') return
  if (scrollLockCount === 0) return
  scrollLockCount -= 1
  if (scrollLockCount === 0) {
    document.body.style.overflow = previousBodyOverflow
    previousBodyOverflow = ''
  }
}

/* ------------------------------ 弹层栈 ---------------------------------- */

// 支持 Modal 上再弹 ConfirmDialog：只有栈顶弹层响应 Esc，避免一次关闭多层
const overlayStack: symbol[] = []

export function pushOverlay(token: symbol): void {
  overlayStack.push(token)
}

export function removeOverlay(token: symbol): void {
  const index = overlayStack.lastIndexOf(token)
  if (index !== -1) overlayStack.splice(index, 1)
}

export function isTopOverlay(token: symbol): boolean {
  return overlayStack.length > 0 && overlayStack[overlayStack.length - 1] === token
}

/* ------------------------------ 其他 ------------------------------------ */

/** 判断是否为中止请求错误（AbortController.abort() 触发） */
export function isAbortError(error: unknown): boolean {
  if (!error || typeof error !== 'object') return false
  const name = (error as { name?: string }).name
  return name === 'AbortError'
}

/** 简单延迟 */
export function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms))
}

/** 生成不重复的本地 key（用于乐观消息/工具卡片） */
let localKeySeed = 0
export function nextLocalKey(prefix = 'local'): string {
  localKeySeed += 1
  return `${prefix}-${Date.now()}-${localKeySeed}`
}

/** 角色是否为平台管理员 */
export function isPlatformAdmin(role: Role | string | null | undefined): boolean {
  return role === 'platform_admin'
}

/** 保留期限选项（与后端允许值一致） */
export const RETENTION_OPTIONS = [30, 90, 180] as const
