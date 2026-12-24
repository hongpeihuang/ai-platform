<script setup lang="ts">
/**
 * 对话工作台。
 *
 * 结构：左侧会话列表（搜索 / 新建 / 高亮 / 删除） + 右侧对话主区（智能体与模型选择、
 * 新建、导出、保留期限、消息流、输入区）。
 *
 * 关键交互约定（与 docs/API.md、后端实现对齐）：
 * - 新建会话先 POST /api/conversations（带 agent_id / model_id）；未选择智能体时不带 agent_id；
 * - 智能体在创建会话时绑定，PATCH 不支持修改 agent_id，因此“切换智能体”会新建会话
 *   （若当前会话为空则顺带清理，避免产生大量空会话）；模型切换使用 PATCH { model_id }；
 * - 发送消息 / 重新生成统一走 POST /api/chat/stream 的 SSE：meta → token / tool / usage → done；
 *   建流前的 HTTP 错误（如模型未配置密钥）不会保存任何消息，前端回滚乐观消息并把输入放回输入框；
 * - 停止生成使用 AbortController 中止 fetch；后端保存已生成部分并标记为 stopped；
 * - 生成期间禁用会话/智能体/模型切换与删除、新建、导出，但允许停止生成与继续输入草稿；
 * - 重新生成：message 留空且不传，传 regenerate_message_id；
 * - 工具事件显示为消息内的小卡片，产物下载使用带 Authorization 的 fetch -> Blob。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Icon from '../components/Icon.vue'
import Markdown from '../components/Markdown.vue'
import MessageAttachments from '../components/MessageAttachments.vue'
import EmptyState from '../components/EmptyState.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import {
  createConversation,
  deleteConversation,
  exportConversation,
  getConversation,
  getErrorMessage,
  listAgents,
  listConversations,
  listModels,
  patchConversation,
  streamChat,
  uploadAttachment,
} from '../api'
import { authState } from '../auth'
import { toast } from '../toast'
import { useArtifactDownload } from '../composables/useArtifactDownload'
import type {
  Agent,
  Attachment,
  ChatMessage,
  ChatStreamPayload,
  Conversation,
  Message,
  MessageStatus,
  Model,
  StreamDone,
  StreamMeta,
  ToolArtifact,
  ToolEvent,
  UsageInfo,
} from '../types'
import {
  RETENTION_OPTIONS,
  categoryTone,
  copyToClipboard,
  formatDate,
  formatDateTime,
  formatNumber,
  formatRelativeTime,
  formatTime,
  isAbortError,
  nextLocalKey,
} from '../utils'

const route = useRoute()
const router = useRouter()

/* -------------------------------------------------------------------------- */
/* 基础状态                                                                    */
/* -------------------------------------------------------------------------- */

const agents = ref<Agent[]>([])
const models = ref<Model[]>([])
const conversations = ref<Conversation[]>([])
const currentConversation = ref<Conversation | null>(null)
const messages = ref<ChatMessage[]>([])

/** 智能体下拉选中值：null 表示“通用助手”（不绑定智能体） */
const selectedAgentId = ref<number | null>(null)
const selectedModelId = ref<number | null>(null)
const inputText = ref('')
const conversationSearch = ref('')

const loadingMeta = ref(true)
const metaError = ref('')
const loadingConversations = ref(true)
const conversationsError = ref('')
const loadingMessages = ref(false)
const messagesError = ref('')
const creatingConversation = ref(false)
const sending = ref(false)
const exporting = ref(false)
const retentionSaving = ref(false)
const errorNotice = ref('')
const mobileConvOpen = ref(false)
const autoScroll = ref(true)
const initialized = ref(false)

const messagesEl = ref<HTMLDivElement | null>(null)
const textareaEl = ref<HTMLTextAreaElement | null>(null)
const deleteTarget = ref<Conversation | null>(null)
const deleteLoading = ref(false)

const { downloading, artifactKey, download: downloadToolArtifact } = useArtifactDownload()

/* -------------------------------------------------------------------------- */
/* 图片附件（多模态）                                                          */
/* -------------------------------------------------------------------------- */

interface PendingAttachment {
  localId: string
  file: File
  filename: string
  size: number
  /** 本地 object URL，用于上传前预览；移除/发送结束后 revoke */
  previewUrl: string
  status: 'uploading' | 'ready'
  attachment?: Attachment
}

const IMAGE_ACCEPT = 'image/png,image/jpeg,image/webp,image/gif'
const IMAGE_ACCEPTED_TYPES = ['image/png', 'image/jpeg', 'image/webp', 'image/gif']
const IMAGE_ACCEPTED_EXTS = ['.png', '.jpg', '.jpeg', '.webp', '.gif']
const IMAGE_MAX_COUNT = 4
const IMAGE_MAX_BYTES = 10 * 1024 * 1024
const IMAGE_MODEL_UNSUPPORTED_TEXT =
  '当前模型不支持图片理解，请选择 DeepSeek V4.1 Flash 或演示模型'

const attachmentInput = ref<HTMLInputElement | null>(null)
const pendingAttachments = ref<PendingAttachment[]>([])

/* -------------------------------------------------------------------------- */
/* 派生状态                                                                    */
/* -------------------------------------------------------------------------- */

const currentConversationId = computed(() => currentConversation.value?.id ?? null)

/** 当前会话绑定的智能体是否仍在公开列表中；不在时用会话快照做“不可用”占位 */
const agentFallback = computed<{ id: number; name: string; icon: string } | null>(() => {
  const conv = currentConversation.value
  if (!conv || conv.agent_id == null) return null
  if (agents.value.some((agent) => agent.id === conv.agent_id)) return null
  return { id: conv.agent_id, name: conv.agent_name || '已失效的智能体', icon: conv.agent_icon || '✦' }
})

const currentStoreAgent = computed<Agent | null>(
  () => agents.value.find((agent) => agent.id === selectedAgentId.value) ?? null,
)

const displayedAgentName = computed(
  () => currentStoreAgent.value?.name ?? agentFallback.value?.name ?? '通用助手',
)
const displayedAgentIcon = computed(
  () => currentStoreAgent.value?.icon ?? agentFallback.value?.icon ?? '✦',
)
const chatAvatarTone = computed(() =>
  categoryTone(currentStoreAgent.value?.category || (agentFallback.value ? '未分类' : '通用')),
)
const agentDescription = computed(() => {
  if (currentStoreAgent.value) return currentStoreAgent.value.description || ''
  if (agentFallback.value) return '该智能体当前不可用（已停用或不再公开），你仍可以查看历史对话。'
  return '我可以协助日常问答、写作与信息整理。告诉我你的目标，我会尽力给出清晰、可执行的回答。'
})

const selectedModel = computed<Model | null>(
  () => models.value.find((model) => model.id === selectedModelId.value) ?? null,
)

/** 会话模型已不在启用列表（被停用/删除）时的占位项 */
const modelFallback = computed<{ id: number; name: string } | null>(() => {
  if (selectedModelId.value == null) return null
  if (models.value.some((model) => model.id === selectedModelId.value)) return null
  return {
    id: selectedModelId.value,
    name: currentConversation.value?.model_name || `模型 #${selectedModelId.value}`,
  }
})

const selectedModelConfigured = computed(() => selectedModel.value?.configured === true)
const selectedModelName = computed(
  () => selectedModel.value?.display_name || currentConversation.value?.model_name || '未选择模型',
)
const supportsVision = computed(() => selectedModel.value?.supports_vision === true)
const uploadingAttachments = computed(() =>
  pendingAttachments.value.some((item) => item.status === 'uploading'),
)
const pendingAttachmentCount = computed(() => pendingAttachments.value.length)

/** 未配置/不可用模型提示：显示在输入区上方并禁用发送 */
const modelNotice = computed<string>(() => {
  if (loadingMeta.value) return ''
  if (!currentConversation.value) return ''
  if (models.value.length === 0) {
    return '暂无可用模型，请联系管理员在“模型管理”中启用模型后再发送消息。'
  }
  if (selectedModelId.value == null) return '尚未选择模型，请从上方下拉框选择一个可用模型。'
  if (!selectedModelConfigured.value) {
    const name = selectedModel.value?.display_name || currentConversation.value.model_name || '当前模型'
    return `当前模型「${name}」尚未配置密钥，无法生成回复。请切换其他可用模型，或联系管理员在“模型管理”中完成配置。`
  }
  return ''
})

/** 已选图片后切到不支持视觉的模型：显示明确提示并禁用发送 */
const visionNotice = computed<string>(() => {
  if (pendingAttachmentCount.value === 0) return ''
  if (!currentConversation.value || !selectedModelConfigured.value) return ''
  if (supportsVision.value) return ''
  return `当前模型「${selectedModelName.value}」不支持图片理解，已选图片暂时无法发送。请切换到 DeepSeek V4.1 Flash 或演示模型，或移除已选图片。`
})

const showVisionUnsupportedHint = computed(
  () =>
    !!currentConversation.value &&
    !!selectedModel.value &&
    selectedModelConfigured.value &&
    !supportsVision.value,
)

/** 是否可继续添加图片：必须有可用且支持视觉的模型，未在生成，未在上传，且未到 4 张上限 */
const canAddImages = computed(
  () =>
    !!currentConversation.value &&
    selectedModelConfigured.value &&
    supportsVision.value &&
    !sending.value &&
    !uploadingAttachments.value &&
    pendingAttachmentCount.value < IMAGE_MAX_COUNT,
)

const imageAttachHint = computed(() => {
  if (!currentConversation.value) return '请先选择会话'
  if (!selectedModel.value) return '请先选择模型'
  if (!selectedModelConfigured.value) return '当前模型未配置密钥，暂不能添加图片'
  if (!supportsVision.value) return IMAGE_MODEL_UNSUPPORTED_TEXT
  if (sending.value) return '正在生成回复，暂不能添加图片'
  if (uploadingAttachments.value) return '图片正在上传，请稍候'
  if (pendingAttachmentCount.value >= IMAGE_MAX_COUNT) return '最多添加 4 张图片'
  return '添加图片（支持 PNG / JPEG / WebP / GIF，单张 ≤ 10MB，最多 4 张）'
})

const canSendMessage = computed(
  () =>
    !!currentConversation.value &&
    !sending.value &&
    selectedModelConfigured.value &&
    !uploadingAttachments.value &&
    (pendingAttachmentCount.value === 0 || supportsVision.value) &&
    (inputText.value.trim().length > 0 || pendingAttachmentCount.value > 0),
)

const sendDisabledHint = computed(() => {
  if (sending.value) return '正在生成回复，可点击“停止生成”'
  if (!currentConversation.value) return '请先新建或选择一个会话'
  if (loadingMeta.value) return '正在加载模型列表…'
  if (!selectedModelConfigured.value) return '当前模型未配置密钥，请先切换可用模型'
  if (uploadingAttachments.value) return '图片正在上传，请稍候'
  if (pendingAttachmentCount.value > 0 && !supportsVision.value) {
    return '当前模型不支持图片理解，请切换模型或移除已选图片'
  }
  if (!inputText.value.trim() && pendingAttachmentCount.value === 0) {
    return supportsVision.value ? '请输入消息内容，或添加图片' : '请输入消息内容；当前模型不支持图片理解'
  }
  return '发送消息（Enter）'
})

const retentionOptions = computed<number[]>(() => {
  const list: number[] = [...RETENTION_OPTIONS]
  const current = currentConversation.value?.retention_days
  if (current != null && !list.includes(current)) list.push(current)
  return list.sort((a, b) => a - b)
})

const showScrollBottom = computed(() => !autoScroll.value && messages.value.length > 0)

/** 空会话欢迎区的快捷提问（按智能体绑定的技能类型给出建议） */
const welcomeSuggestions = computed<string[]>(() => {
  const kinds = new Set((currentStoreAgent.value?.skills ?? []).map((skill) => skill.kind))
  const list: string[] = []
  if (kinds.has('builtin_document')) list.push('帮我整理一份项目周报，并生成可下载的文档')
  if (kinds.has('builtin_analysis')) list.push('我想分析一份 CSV 数据，请告诉我需要准备什么')
  if (kinds.has('builtin_query')) list.push('帮我查询本月销售数据')
  if (kinds.has('markdown')) list.push('按照你绑定的技能规范，帮我完成一项任务')
  if (list.length < 3) {
    for (const item of ['帮我梳理今天的工作重点', '把这段文字润色得更专业', '起草一封项目进展同步邮件']) {
      if (list.length >= 3) break
      if (!list.includes(item)) list.push(item)
    }
  }
  return list.slice(0, 3)
})

const userInitial = computed(() => (authState.user?.name || '我').trim().slice(0, 1).toUpperCase())

/* -------------------------------------------------------------------------- */
/* 轻量提示与工具函数                                                          */
/* -------------------------------------------------------------------------- */

function defaultConfiguredModelId(): number | null {
  const configured = models.value.filter((model) => model.configured)
  const defaultModel = models.value.find((model) => model.is_default)
  if (defaultModel?.configured) return defaultModel.id
  if (configured.length > 0) return configured[0].id
  return defaultModel?.id ?? models.value[0]?.id ?? null
}

/** 新建会话时的模型选择：优先沿用当前可用模型，其次默认/首个可用模型 */
function preferredModelIdForNew(): number | null {
  const current = models.value.find((model) => model.id === selectedModelId.value)
  if (current?.configured) return current.id
  return defaultConfiguredModelId()
}

function updateConversationInList(conversation: Conversation): void {
  const index = conversations.value.findIndex((item) => item.id === conversation.id)
  if (index !== -1) conversations.value.splice(index, 1, conversation)
}

function toChatMessage(message: Message): ChatMessage {
  return {
    ...message,
    clientKey: nextLocalKey('msg'),
    usage: message.usage ? { ...message.usage } : null,
    attachments: Array.isArray(message.attachments) ? message.attachments : [],
    tools: [],
    error: undefined,
  }
}

function isUsageUnknown(message: ChatMessage): boolean {
  return message.status !== 'streaming' && (!message.usage || message.usage.status !== 'ok')
}

function usageText(message: ChatMessage): string {
  const usage = message.usage
  if (!usage || usage.status !== 'ok') return '用量待核对'
  const base = `输入 ${formatNumber(usage.input_tokens)} · 输出 ${formatNumber(usage.output_tokens)} · 共 ${formatNumber(usage.total_tokens)} tokens`
  return usage.source === 'estimated' ? `${base}（估算）` : base
}

function parseUsage(data: Record<string, unknown>): UsageInfo | null {
  if (
    typeof data.input_tokens !== 'number' &&
    typeof data.output_tokens !== 'number' &&
    typeof data.total_tokens !== 'number'
  ) {
    return null
  }
  return {
    input_tokens: typeof data.input_tokens === 'number' ? data.input_tokens : 0,
    output_tokens: typeof data.output_tokens === 'number' ? data.output_tokens : 0,
    total_tokens: typeof data.total_tokens === 'number' ? data.total_tokens : 0,
    status: typeof data.status === 'string' ? data.status : 'unknown',
    source: typeof data.source === 'string' ? data.source : 'unknown',
  }
}

/* -------------------------------------------------------------------------- */
/* 滚动控制                                                                    */
/* -------------------------------------------------------------------------- */

async function scrollToBottom(force = false): Promise<void> {
  if (!force && !autoScroll.value) return
  await nextTick()
  const el = messagesEl.value
  if (el) el.scrollTop = el.scrollHeight
}

function onMessagesScroll(): void {
  const el = messagesEl.value
  if (!el) return
  // 距底部 90px 内视为“跟随流式输出”；用户向上翻阅时不强制拉回
  autoScroll.value = el.scrollHeight - el.scrollTop - el.clientHeight < 90
}

function jumpToBottom(): void {
  autoScroll.value = true
  void scrollToBottom(true)
}

/* -------------------------------------------------------------------------- */
/* 数据加载                                                                    */
/* -------------------------------------------------------------------------- */

async function loadMeta(): Promise<void> {
  loadingMeta.value = true
  metaError.value = ''
  const [agentsResult, modelsResult] = await Promise.allSettled([listAgents('store'), listModels()])
  if (agentsResult.status === 'fulfilled') agents.value = agentsResult.value
  if (modelsResult.status === 'fulfilled') models.value = modelsResult.value
  const failures: string[] = []
  if (agentsResult.status === 'rejected') {
    failures.push(`公开智能体：${getErrorMessage(agentsResult.reason, '加载失败')}`)
  }
  if (modelsResult.status === 'rejected') {
    failures.push(`模型列表：${getErrorMessage(modelsResult.reason, '加载失败')}`)
  }
  if (failures.length > 0) metaError.value = failures.join('；')
  loadingMeta.value = false
}

async function loadConversations(silent = false): Promise<void> {
  const keyword = conversationSearch.value.trim()
  if (!silent) loadingConversations.value = true
  conversationsError.value = ''
  try {
    const data = await listConversations(keyword || undefined)
    conversations.value = data
    // 当前会话若仍在列表中，同步其标题/摘要/保留期限等最新信息（搜索过滤掉时保留当前会话）
    const found = currentConversation.value
      ? data.find((item) => item.id === currentConversation.value?.id)
      : undefined
    if (found) currentConversation.value = found
  } catch (error) {
    conversationsError.value = getErrorMessage(error, '加载会话列表失败，请稍后重试')
    if (!silent) toast.error(conversationsError.value)
  } finally {
    loadingConversations.value = false
  }
}

async function retryMeta(): Promise<void> {
  await loadMeta()
  const conversation = currentConversation.value
  if (conversation) {
    // 智能体/模型列表恢复后，尽量让下拉选中值与会话实际绑定保持一致
    if (conversation.agent_id != null && agents.value.some((agent) => agent.id === conversation.agent_id)) {
      selectedAgentId.value = conversation.agent_id
    }
    if (selectedModelId.value == null) {
      selectedModelId.value = conversation.model_id ?? defaultConfiguredModelId()
    }
  } else if (selectedModelId.value == null) {
    selectedModelId.value = defaultConfiguredModelId()
  }
}

/* -------------------------------------------------------------------------- */
/* 会话选择 / 新建 / 删除                                                      */
/* -------------------------------------------------------------------------- */

let selectSeq = 0
let searchTimer: number | null = null

function closeMobileConv(): void {
  mobileConvOpen.value = false
}

function openMobileConv(): void {
  mobileConvOpen.value = true
}

async function selectConversation(conversation: Conversation): Promise<void> {
  if (sending.value) {
    toast.info('正在生成回复，请先停止生成再切换会话')
    return
  }
  if (creatingConversation.value) return
  closeMobileConv()
  if (currentConversation.value?.id !== conversation.id) clearPendingAttachments()
  const seq = (selectSeq += 1)
  currentConversation.value = conversation
  selectedAgentId.value = conversation.agent_id ?? null
  selectedModelId.value = conversation.model_id ?? defaultConfiguredModelId()
  messages.value = []
  messagesError.value = ''
  errorNotice.value = ''
  loadingMessages.value = true
  autoScroll.value = true
  try {
    const detail = await getConversation(conversation.id)
    if (seq !== selectSeq || unmounted) return
    currentConversation.value = detail.conversation
    selectedAgentId.value = detail.conversation.agent_id ?? null
    selectedModelId.value = detail.conversation.model_id ?? defaultConfiguredModelId()
    messages.value = detail.messages.map(toChatMessage)
    updateConversationInList(detail.conversation)
    loadingMessages.value = false
    await scrollToBottom(true)
  } catch (error) {
    if (seq !== selectSeq || unmounted) return
    messagesError.value = getErrorMessage(error, '加载会话消息失败，请稍后重试')
    toast.error(messagesError.value)
  } finally {
    if (seq === selectSeq) loadingMessages.value = false
  }
}

function retryMessages(): void {
  if (sending.value || creatingConversation.value) return
  if (currentConversation.value) void selectConversation(currentConversation.value)
}

interface StartNewOptions {
  agentId: number | null
  modelId: number | null
  /** 若切换前会话为空会话，创建成功后后台清理它，避免列表堆积空会话 */
  deleteEmptyCurrent?: boolean
}

async function startNewConversation(options: StartNewOptions): Promise<boolean> {
  if (creatingConversation.value || sending.value) return false
  creatingConversation.value = true
  // 递增选择序号：作废仍在途的旧会话消息加载，避免其晚到后覆盖新会话
  const opSeq = (selectSeq += 1)
  errorNotice.value = ''
  try {
    const payload: { agent_id?: number; model_id?: number } = {}
    const agentAllowed =
      options.agentId != null && agents.value.some((agent) => agent.id === options.agentId)
    if (agentAllowed && options.agentId != null) payload.agent_id = options.agentId
    if (options.modelId != null) payload.model_id = options.modelId

    // 创建前记录旧会话状态，用于创建后决定是否清理空会话
    const prev = currentConversation.value
    const canDeletePrev =
      !!options.deleteEmptyCurrent &&
      !!prev &&
      !loadingMessages.value &&
      !messagesError.value &&
      messages.value.length === 0 &&
      (prev.message_count ?? 0) === 0
    const prevId = prev?.id ?? null

    const conversation = await createConversation(payload)
    if (unmounted) return true
    // 创建期间若用户已切换到其它会话，则不再抢占当前会话；新会话仍在列表中
    if (opSeq !== selectSeq) {
      void loadConversations(true)
      return true
    }

    // 新建会话成功：清空上一会话输入区里尚未发送的图片
    clearPendingAttachments()
    currentConversation.value = conversation
    selectedAgentId.value = conversation.agent_id ?? null
    selectedModelId.value = conversation.model_id ?? options.modelId ?? defaultConfiguredModelId()
    messages.value = []
    messagesError.value = ''
    loadingMessages.value = false
    autoScroll.value = true
    closeMobileConv()

    // 新会话不应被当前搜索条件过滤：清空搜索并更新列表
    if (conversationSearch.value) conversationSearch.value = ''
    if (searchTimer !== null) {
      window.clearTimeout(searchTimer)
      searchTimer = null
    }
    conversations.value = [conversation, ...conversations.value.filter((item) => item.id !== conversation.id)]
    // 静默同步列表（排序 / 标题等）；失败不影响当前会话
    void loadConversations(true)

    // 清理切换前的空会话（后台执行，失败忽略）
    if (canDeletePrev && prevId != null && prevId !== conversation.id) {
      void deleteConversation(prevId)
        .then(() => {
          conversations.value = conversations.value.filter((item) => item.id !== prevId)
        })
        .catch(() => {
          /* 清理空会话失败不影响主流程 */
        })
    }

    await nextTick()
    textareaEl.value?.focus()
    return true
  } catch (error) {
    if (unmounted) return false
    const detail = getErrorMessage(error, '新建会话失败，请稍后重试')
    errorNotice.value = detail
    toast.error(detail)
    return false
  } finally {
    creatingConversation.value = false
  }
}

async function handleNewConversation(): Promise<void> {
  if (sending.value) {
    toast.info('正在生成回复，请先停止生成再新建对话')
    return
  }
  if (creatingConversation.value) return
  // 沿用当前智能体（若仍可用）；通用助手则不带 agent_id；模型优先沿用可用模型
  const agentId = currentStoreAgent.value?.id ?? null
  await startNewConversation({ agentId, modelId: preferredModelIdForNew(), deleteEmptyCurrent: true })
}

function askDeleteConversation(conversation: Conversation): void {
  if (sending.value) {
    toast.info('正在生成回复，请先停止生成再删除会话')
    return
  }
  if (creatingConversation.value) return
  deleteTarget.value = conversation
}

function cancelDelete(): void {
  if (deleteLoading.value) return
  deleteTarget.value = null
}

async function confirmDelete(): Promise<void> {
  const target = deleteTarget.value
  if (!target || deleteLoading.value) return
  deleteLoading.value = true
  try {
    await deleteConversation(target.id)
    deleteTarget.value = null
    const wasCurrent = currentConversation.value?.id === target.id
    conversations.value = conversations.value.filter((item) => item.id !== target.id)
    if (wasCurrent) {
      selectSeq += 1
      clearPendingAttachments()
      currentConversation.value = null
      selectedAgentId.value = null
      selectedModelId.value = defaultConfiguredModelId()
      messages.value = []
      messagesError.value = ''
      loadingMessages.value = false
      errorNotice.value = ''
      // 优先打开列表中的下一个会话；没有则停留在“开始新对话”空状态
      const next = conversations.value[0]
      if (next) await selectConversation(next)
    }
    toast.success('会话已删除')
  } catch (error) {
    toast.error(getErrorMessage(error, '删除会话失败，请稍后重试'))
  } finally {
    deleteLoading.value = false
  }
}

/* -------------------------------------------------------------------------- */
/* 会话搜索                                                                    */
/* -------------------------------------------------------------------------- */

function onConversationSearchInput(): void {
  if (searchTimer !== null) window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => {
    searchTimer = null
    void loadConversations(true)
  }, 320)
}

function clearConversationSearch(): void {
  if (searchTimer !== null) {
    window.clearTimeout(searchTimer)
    searchTimer = null
  }
  conversationSearch.value = ''
  void loadConversations(true)
}

/* -------------------------------------------------------------------------- */
/* 路由 query 处理（/chat?agent=<id>、/chat?new=1）                            */
/* -------------------------------------------------------------------------- */

async function clearRouteQuery(): Promise<void> {
  if (route.name !== 'chat') return
  if (route.query.agent !== undefined || route.query.new !== undefined) {
    try {
      await router.replace({ path: '/chat' })
    } catch {
      /* 忽略重复导航 */
    }
  }
}

/**
 * 处理进入对话页时的 query：
 * - agent=<id>：优先选中该智能体的最近会话；没有则新建会话（绑定该智能体）；
 * - new=1：新建会话（若同时带 agent 则绑定之，否则沿用最近会话的智能体或通用助手）。
 * 处理完成后清掉 query，避免刷新时重复新建。
 */
async function handleIncomingQuery(): Promise<boolean> {
  if (route.name !== 'chat') return false
  const agentParam = typeof route.query.agent === 'string' ? route.query.agent : ''
  const newParam = route.query.new === '1' || route.query.new === 'true'
  if (!agentParam && !newParam) return false

  const numericId = agentParam ? Number(agentParam) : NaN
  const agent = Number.isFinite(numericId)
    ? agents.value.find((item) => item.id === numericId)
    : undefined
  if (agentParam && !agent && !metaError.value) {
    toast.warning('该智能体暂不可用或未公开，已为你切换到通用助手')
  }

  if (newParam) {
    const recentAgentId = conversations.value[0]?.agent_id ?? null
    const selectedIsUsable =
      selectedAgentId.value != null && agents.value.some((item) => item.id === selectedAgentId.value)
    const preferredAgentId = selectedIsUsable
      ? selectedAgentId.value
      : recentAgentId != null && agents.value.some((item) => item.id === recentAgentId)
        ? recentAgentId
        : null
    const targetAgentId = agent ? agent.id : preferredAgentId
    await startNewConversation({
      agentId: targetAgentId,
      modelId: preferredModelIdForNew(),
      deleteEmptyCurrent: true,
    })
    await clearRouteQuery()
    return true
  }

  if (agent) {
    const existing = conversations.value.find((item) => item.agent_id === agent.id)
    if (existing) {
      await selectConversation(existing)
    } else {
      await startNewConversation({
        agentId: agent.id,
        modelId: defaultConfiguredModelId(),
        deleteEmptyCurrent: false,
      })
    }
    await clearRouteQuery()
    return true
  }

  await clearRouteQuery()
  return false
}

/* -------------------------------------------------------------------------- */
/* 顶栏 / 保留期限 / 切换处理                                                  */
/* -------------------------------------------------------------------------- */

function handleAgentSelect(event: Event): void {
  const el = event.target as HTMLSelectElement
  const raw = el.value
  // 先把 DOM 复位为当前选中值；成功创建新会话后再由响应式状态更新
  el.value = String(selectedAgentId.value ?? 0)
  if (sending.value || creatingConversation.value) return
  const next = raw === '0' || raw === '' ? null : Number(raw)
  if (next === selectedAgentId.value) return
  if (next != null && !agents.value.some((agent) => agent.id === next)) return
  void (async () => {
    const ok = await startNewConversation({
      agentId: next,
      modelId: preferredModelIdForNew(),
      deleteEmptyCurrent: true,
    })
    if (!ok) el.value = String(selectedAgentId.value ?? 0)
  })()
}

async function handleModelSelect(event: Event): Promise<void> {
  const el = event.target as HTMLSelectElement
  const prev = selectedModelId.value
  if (sending.value) {
    el.value = prev == null ? '' : String(prev)
    return
  }
  const raw = el.value
  const next = raw === '' ? null : Number(raw)
  if (next == null || next === prev) {
    el.value = prev == null ? '' : String(prev)
    return
  }
  const target = models.value.find((model) => model.id === next)
  if (!target || !target.configured) {
    el.value = prev == null ? '' : String(prev)
    if (target && !target.configured) toast.warning('该模型尚未配置密钥，暂不可选择')
    return
  }
  // 先乐观更新选中态；若 PATCH 失败再回滚
  selectedModelId.value = next
  if (pendingAttachments.value.length > 0 && target.supports_vision !== true) {
    toast.warning('当前模型不支持图片理解，已选图片暂时无法发送；请切换模型或移除图片')
  }
  const targetConversation = currentConversation.value
  if (!targetConversation) return
  try {
    const updated = await patchConversation(targetConversation.id, { model_id: next })
    updateConversationInList(updated)
    // 请求期间用户可能已切换会话：只更新原会话的数据，不覆盖当前会话
    if (currentConversation.value?.id === targetConversation.id) {
      currentConversation.value = updated
      errorNotice.value = ''
    }
  } catch (error) {
    if (currentConversation.value?.id === targetConversation.id) {
      selectedModelId.value = prev
      el.value = prev == null ? '' : String(prev)
    }
    toast.error(getErrorMessage(error, '切换模型失败，请稍后重试'))
  }
}

async function handleRetentionChange(event: Event): Promise<void> {
  const el = event.target as HTMLSelectElement
  const conv = currentConversation.value
  if (!conv) return
  const prev = conv.retention_days
  const next = Number(el.value)
  if (!Number.isFinite(next) || next === prev) {
    el.value = String(prev)
    return
  }
  if (sending.value) {
    el.value = String(prev)
    return
  }
  retentionSaving.value = true
  try {
    const updated = await patchConversation(conv.id, { retention_days: next })
    updateConversationInList(updated)
    // 请求期间用户可能已切换会话：避免把旧会话写回当前会话
    if (currentConversation.value?.id === conv.id) {
      currentConversation.value = updated
      toast.success(`已将会话保留期限设为 ${updated.retention_days} 天`)
    }
  } catch (error) {
    if (currentConversation.value?.id === conv.id) el.value = String(prev)
    toast.error(getErrorMessage(error, '更新保留期限失败，请稍后重试'))
  } finally {
    retentionSaving.value = false
  }
}

async function handleExport(): Promise<void> {
  const conv = currentConversation.value
  if (!conv) {
    toast.info('请先选择一个会话')
    return
  }
  if (sending.value) {
    toast.info('正在生成回复，请先停止生成再导出')
    return
  }
  if (exporting.value) return
  exporting.value = true
  try {
    const filename = await exportConversation(conv.id, conv.title || `对话-${conv.id}`)
    toast.success(`已导出对话：${filename}`)
  } catch (error) {
    toast.error(getErrorMessage(error, '导出对话失败，请稍后重试'))
  } finally {
    exporting.value = false
  }
}

/* -------------------------------------------------------------------------- */
/* 输入区：自适应高度、Enter 发送 / Shift+Enter 换行、输入法保护               */
/* -------------------------------------------------------------------------- */

function resizeTextarea(): void {
  const el = textareaEl.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 180)}px`
}

function resetTextareaHeight(): void {
  const el = textareaEl.value
  if (el) el.style.height = ''
}

function onTextareaInput(): void {
  resizeTextarea()
}

function onTextareaKeydown(event: KeyboardEvent): void {
  if (event.key !== 'Enter') return
  if (event.shiftKey) return // Shift + Enter 换行
  if (event.isComposing || event.keyCode === 229) return // 中文输入法组词中，不触发发送
  event.preventDefault()
  if (sending.value) return
  void handleSend()
}

function useSuggestion(text: string): void {
  if (!currentConversation.value || sending.value) return
  inputText.value = text
  void nextTick(() => {
    resizeTextarea()
    textareaEl.value?.focus()
  })
}

/* -------------------------------------------------------------------------- */
/* 复制消息                                                                    */
/* -------------------------------------------------------------------------- */

async function copyMessage(message: ChatMessage): Promise<void> {
  if (!message.content) return
  const ok = await copyToClipboard(message.content)
  if (ok) toast.success('已复制消息内容')
  else toast.error('复制失败，请手动选择文本后复制')
}

/* -------------------------------------------------------------------------- */
/* 流式生成核心                                                                */
/* -------------------------------------------------------------------------- */

interface MessageSnapshot {
  id: number
  content: string
  status: MessageStatus
  usage: UsageInfo | null
  error?: string
  tools?: ToolEvent[]
  model_id: number | null
  model_name: string
  agent_version_id: number | null
}

interface RunStreamOptions {
  mode: 'send' | 'regenerate'
  assistantKey: string
  userKey?: string
  /** 发送失败时用于把原文放回输入框 */
  optimisticText?: string
  /** 发送失败时恢复待发送图片（本地预览 object URL 仍有效） */
  optimisticAttachments?: PendingAttachment[]
  /** 重新生成前的消息快照（建流前失败时恢复） */
  snapshot?: MessageSnapshot | null
}

let abortController: AbortController | null = null
let abortRequested = false
let unmounted = false

function findMessageByKey(key: string | undefined): ChatMessage | undefined {
  if (!key) return undefined
  return messages.value.find((message) => message.clientKey === key)
}

function restoreSnapshot(target: ChatMessage, snapshot: MessageSnapshot): void {
  target.id = snapshot.id
  target.content = snapshot.content
  target.status = snapshot.status
  target.usage = snapshot.usage
  target.error = snapshot.error
  target.tools = snapshot.tools
  target.model_id = snapshot.model_id
  target.model_name = snapshot.model_name
  target.agent_version_id = snapshot.agent_version_id
}

/** 合并同一工具调用的 running -> succeeded/failed 状态更新（保留产物与任务号） */
function mergeToolEvent(target: ChatMessage, data: Record<string, unknown>): void {
  const name = typeof data.name === 'string' && data.name ? data.name : 'tool'
  const status = typeof data.status === 'string' ? data.status : 'running'
  const displayName = typeof data.display_name === 'string' && data.display_name ? data.display_name : undefined
  const summary = typeof data.summary === 'string' ? data.summary : undefined
  const jobId = typeof data.job_id === 'number' ? data.job_id : undefined
  const artifacts = Array.isArray(data.artifacts)
    ? (data.artifacts as ToolArtifact[]).filter((item) => item && typeof item === 'object')
    : undefined

  const tools = target.tools ?? (target.tools = [])
  let existing: ToolEvent | undefined
  if (jobId != null) {
    existing =
      tools.find((tool) => tool.name === name && tool.job_id === jobId) ??
      [...tools].reverse().find((tool) => tool.name === name && tool.status === 'running')
  } else {
    existing = [...tools].reverse().find((tool) => tool.name === name && tool.status === 'running')
  }
  if (existing) {
    if (displayName) existing.display_name = displayName
    existing.status = status
    if (summary !== undefined) existing.summary = summary
    if (jobId != null) existing.job_id = jobId
    if (artifacts !== undefined) existing.artifacts = artifacts
  } else {
    tools.push({
      key: nextLocalKey('tool'),
      name,
      display_name: displayName,
      status,
      summary,
      job_id: jobId,
      artifacts,
    })
  }
}

/**
 * 执行一次流式请求并更新本地消息。
 *
 * 失败分两类处理：
 * 1. 建流前失败（HTTP 4xx/5xx 或流内 meta 之前失败）：服务端没有保存消息，
 *    发送模式移除乐观消息并把内容放回输入框；重新生成模式恢复原消息快照；
 * 2. 建流后失败 / 服务端 error 事件：保留已生成内容，标记消息 error 并展示错误说明。
 */
async function runStream(payload: ChatStreamPayload, options: RunStreamOptions): Promise<void> {
  sending.value = true
  abortRequested = false
  abortController = new AbortController()
  errorNotice.value = ''
  autoScroll.value = true
  let metaReceived = false
  let sawDone = false
  let streamError = ''
  let refreshNeeded = false

  try {
    for await (const event of streamChat(payload, abortController.signal)) {
      if (unmounted) break
      let data: Record<string, unknown> = {}
      try {
        data = event.data ? (JSON.parse(event.data) as Record<string, unknown>) : {}
      } catch {
        continue // 单条事件解析失败不应中断整个流
      }
      const target = findMessageByKey(options.assistantKey)
      if (!target) continue

      if (event.event === 'meta') {
        metaReceived = true
        const meta = data as unknown as StreamMeta
        if (typeof meta.assistant_message_id === 'number') target.id = meta.assistant_message_id
        if (meta.model && typeof meta.model.display_name === 'string' && meta.model.display_name) {
          target.model_name = meta.model.display_name
        }
        if (meta.model && typeof meta.model.id === 'number') target.model_id = meta.model.id
        if (options.mode === 'send' && options.userKey && typeof meta.user_message_id === 'number') {
          const userMessage = findMessageByKey(options.userKey)
          if (userMessage) userMessage.id = meta.user_message_id
        }
        continue
      }

      if (event.event === 'token') {
        const text = typeof data.text === 'string' ? data.text : ''
        if (text) {
          target.content += text
          void scrollToBottom()
        }
        continue
      }

      if (event.event === 'tool') {
        mergeToolEvent(target, data)
        void scrollToBottom()
        continue
      }

      if (event.event === 'usage') {
        const usage = parseUsage(data)
        if (usage) target.usage = usage
        continue
      }

      if (event.event === 'error') {
        const message = typeof data.message === 'string' && data.message ? data.message : '生成失败，请稍后重试'
        streamError = message
        target.error = message
        continue
      }

      if (event.event === 'done') {
        sawDone = true
        const done = data as unknown as StreamDone
        if (typeof done.message_id === 'number') target.id = done.message_id
        const status: MessageStatus =
          done.status === 'done' || done.status === 'stopped' || done.status === 'error'
            ? done.status
            : 'error'
        target.status = status
        if (done.usage) target.usage = done.usage
        if (typeof done.error === 'string' && done.error) {
          streamError = done.error
          target.error = done.error
        } else if (status === 'error' && !target.error) {
          target.error = '生成失败，请稍后重试'
          streamError = target.error
        }
        // done 是最后一个业务事件，主动 break 并及时释放连接
        break
      }
      // 其它未知事件：忽略，保持向前兼容
    }

    // 用户主动停止：后端已保存已生成部分并标记 stopped（不会再发 done）
    // 若 done 已在停止前到达（sawDone），以 done 的最终状态为准
    if (!sawDone && (abortRequested || abortController?.signal.aborted)) {
      const target = findMessageByKey(options.assistantKey)
      if (target) {
        target.status = 'stopped'
        target.error = undefined
        if (target.tools) {
          target.tools = target.tools.map((tool) =>
            tool.status === 'running'
              ? { ...tool, status: 'failed', summary: tool.summary || '已停止生成' }
              : tool,
          )
        }
      }
      refreshNeeded = true
      return
    }

    if (!metaReceived) {
      // 200 流但没有任何 meta：按“请求未成功”处理，回滚乐观状态
      throw new Error(streamError || '服务未返回有效响应，请稍后重试')
    }

    const target = findMessageByKey(options.assistantKey)
    if (target) {
      if (!sawDone) {
        if (streamError) {
          target.status = 'error'
          target.error = streamError
        } else {
          target.status = 'error'
          target.error = '连接意外中断，生成未完成，请重新生成或重试'
          if (!unmounted) toast.error('生成中断：连接意外中断，请稍后重试')
        }
      } else if (target.status === 'error' && !target.error) {
        target.error = '生成失败，请稍后重试'
      }
      if (target.status === 'error' && target.error && !unmounted) {
        toast.error(`生成失败：${target.error}`)
      }
    }
    refreshNeeded = true
  } catch (error) {
    if (unmounted) return
    const aborted = abortRequested || isAbortError(error)
    if (aborted) {
      const target = findMessageByKey(options.assistantKey)
      if (target) {
        target.status = 'stopped'
        target.error = undefined
      }
      refreshNeeded = true
      return
    }

    const detail = getErrorMessage(error, '生成回复失败，请稍后重试')
    if (!metaReceived) {
      // 建流前失败：回滚到请求前的界面状态，并保留用户输入便于重试
      if (options.mode === 'send') {
        messages.value = messages.value.filter(
          (message) => message.clientKey !== options.userKey && message.clientKey !== options.assistantKey,
        )
        if (
          options.optimisticAttachments &&
          options.optimisticAttachments.length > 0 &&
          pendingAttachments.value.length === 0
        ) {
          // 图片已上传成功但消息尚未建流成功：恢复待发送区，用户可直接重试
          pendingAttachments.value = options.optimisticAttachments
        }
        if (!inputText.value.trim() && options.optimisticText) {
          inputText.value = options.optimisticText
          void nextTick(() => {
            resizeTextarea()
            textareaEl.value?.focus()
          })
        }
      } else {
        const target = findMessageByKey(options.assistantKey)
        if (target && options.snapshot) restoreSnapshot(target, options.snapshot)
      }
      errorNotice.value = detail
      toast.error(detail)
    } else {
      const target = findMessageByKey(options.assistantKey)
      if (target) {
        target.status = 'error'
        target.error = detail
      }
      errorNotice.value = detail
      toast.error(`生成失败：${detail}`)
      refreshNeeded = true
    }
  } finally {
    abortController = null
    abortRequested = false
    sending.value = false
    if (!unmounted) {
      if (refreshNeeded) void loadConversations(true)
      void nextTick(() => {
        textareaEl.value?.focus()
        if (refreshNeeded) void scrollToBottom()
      })
    }
  }
}

/* -------------------------------------------------------------------------- */
/* 图片附件：选择、校验、上传、移除                                            */
/* -------------------------------------------------------------------------- */

function revokePendingPreview(item: PendingAttachment): void {
  try {
    URL.revokeObjectURL(item.previewUrl)
  } catch {
    /* 忽略已失效的 object URL */
  }
}

/** 清空待发送图片并释放预览 object URL */
function clearPendingAttachments(): void {
  for (const item of pendingAttachments.value) revokePendingPreview(item)
  pendingAttachments.value = []
  if (attachmentInput.value) attachmentInput.value.value = ''
}

function isAcceptedImageFile(file: File): boolean {
  if (IMAGE_ACCEPTED_TYPES.includes(file.type)) return true
  // 少数浏览器/系统对图片 MIME 为空，退回按扩展名判断；最终仍由后端校验内容
  if (!file.type) {
    const lower = file.name.toLowerCase()
    return IMAGE_ACCEPTED_EXTS.some((ext) => lower.endsWith(ext))
  }
  return false
}

function pickAttachments(): void {
  if (!canAddImages.value) {
    const hint = imageAttachHint.value
    if (!supportsVision.value) toast.warning(hint)
    else toast.info(hint)
    return
  }
  attachmentInput.value?.click()
}

async function handleAttachmentInput(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  // 允许同一文件删除后再次选择：立即清空原生 input 的值
  input.value = ''
  if (files.length === 0) return
  await addAttachmentFiles(files)
}

async function addAttachmentFiles(files: File[]): Promise<void> {
  if (sending.value) {
    toast.info('正在生成回复，暂不能添加图片')
    return
  }
  if (!selectedModelConfigured.value) {
    toast.warning('当前模型未配置密钥，暂不能添加图片')
    return
  }
  if (!supportsVision.value) {
    toast.warning(IMAGE_MODEL_UNSUPPORTED_TEXT)
    return
  }
  if (uploadingAttachments.value) {
    toast.info('图片正在上传，请稍候')
    return
  }

  const remaining = IMAGE_MAX_COUNT - pendingAttachments.value.length
  if (remaining <= 0) {
    toast.warning('最多添加 4 张图片')
    return
  }

  const accepted: File[] = []
  let overflow = 0
  for (const file of files) {
    if (accepted.length >= remaining) {
      overflow += 1
      continue
    }
    if (!isAcceptedImageFile(file)) {
      toast.warning(`「${file.name}」格式不支持，仅支持 PNG / JPEG / WebP / GIF 图片`)
      continue
    }
    if (file.size <= 0) {
      toast.warning(`「${file.name}」是空文件，已跳过`)
      continue
    }
    if (file.size > IMAGE_MAX_BYTES) {
      toast.warning(`「${file.name}」超过 10MB，已跳过`)
      continue
    }
    accepted.push(file)
  }
  if (overflow > 0) {
    toast.warning(`每次最多添加 4 张图片，已忽略超出的 ${overflow} 张`)
  }

  for (const file of accepted) {
    const item: PendingAttachment = {
      localId: nextLocalKey('att'),
      file,
      filename: file.name,
      size: file.size,
      previewUrl: URL.createObjectURL(file),
      status: 'uploading',
    }
    pendingAttachments.value.push(item)
    void uploadPendingAttachment(item)
  }
}

async function uploadPendingAttachment(item: PendingAttachment): Promise<void> {
  try {
    const attachment = await uploadAttachment(item.file)
    if (unmounted) return
    const current = pendingAttachments.value.find((entry) => entry.localId === item.localId)
    if (!current) return // 上传期间已被用户移除
    current.attachment = attachment
    current.filename = attachment.filename || current.filename
    current.size = attachment.size ?? current.size
    current.status = 'ready'
  } catch (error) {
    if (unmounted) return
    const current = pendingAttachments.value.find((entry) => entry.localId === item.localId)
    if (!current) return
    removePendingAttachment(item.localId)
    toast.error(getErrorMessage(error, `图片「${item.filename}」上传失败，请重试`))
  }
}

function removePendingAttachment(localId: string): void {
  const index = pendingAttachments.value.findIndex((item) => item.localId === localId)
  if (index === -1) return
  const [removed] = pendingAttachments.value.splice(index, 1)
  revokePendingPreview(removed)
}

/* -------------------------------------------------------------------------- */
/* 发送 / 停止 / 重新生成                                                      */
/* -------------------------------------------------------------------------- */

async function handleSend(): Promise<void> {
  if (sending.value) return
  const text = inputText.value.trim()
  const conversation = currentConversation.value
  if (!conversation) {
    toast.info('请先新建或选择一个会话')
    return
  }
  if (uploadingAttachments.value) {
    toast.info('图片正在上传，请稍候')
    return
  }
  const readyItems = pendingAttachments.value.filter(
    (item): item is PendingAttachment & { attachment: Attachment } =>
      item.status === 'ready' && !!item.attachment,
  )
  if (readyItems.length > 0 && !supportsVision.value) {
    const notice = IMAGE_MODEL_UNSUPPORTED_TEXT
    errorNotice.value = `当前模型「${selectedModelName.value}」不支持图片理解，已选图片暂时无法发送。请切换模型或移除图片。`
    toast.warning(notice)
    return
  }
  if (!text && readyItems.length === 0) {
    textareaEl.value?.focus()
    return
  }
  if (!selectedModelConfigured.value) {
    const notice = modelNotice.value || '当前模型未配置密钥，无法发送消息'
    errorNotice.value = notice
    toast.warning(notice)
    return
  }

  errorNotice.value = ''
  const userKey = nextLocalKey('user')
  const assistantKey = nextLocalKey('assistant')
  const createdAt = new Date().toISOString()
  const modelName = selectedModel.value?.display_name || conversation.model_name || '模型'
  const modelId = selectedModelId.value
  // 发送时先清空待发送区（乐观消息中显示附件）；若建流前失败，runStream 会恢复这份快照
  const pendingSnapshot = [...pendingAttachments.value]
  const attachmentsToSend = readyItems.map((item) => item.attachment)
  if (pendingSnapshot.length > 0) {
    pendingAttachments.value = []
    if (attachmentInput.value) attachmentInput.value.value = ''
  }

  // 乐观插入用户消息与助手占位；meta 到达后回填真实 id
  const userMessage: ChatMessage = {
    id: -Date.now(),
    role: 'user',
    content: text,
    status: 'done',
    model_id: modelId,
    model_name: modelName,
    agent_version_id: null,
    usage: null,
    created_at: createdAt,
    clientKey: userKey,
    attachments: attachmentsToSend,
  }
  const assistantMessage: ChatMessage = {
    id: -Date.now() - 1,
    role: 'assistant',
    content: '',
    status: 'streaming',
    model_id: modelId,
    model_name: modelName,
    agent_version_id: null,
    usage: null,
    created_at: createdAt,
    clientKey: assistantKey,
    tools: [],
    error: undefined,
  }
  messages.value.push(userMessage, assistantMessage)
  inputText.value = ''
  resetTextareaHeight()
  autoScroll.value = true
  await scrollToBottom(true)

  const payload: ChatStreamPayload = {
    conversation_id: conversation.id,
    message: text,
  }
  if (modelId != null) payload.model_id = modelId
  if (attachmentsToSend.length > 0) payload.attachment_ids = attachmentsToSend.map((item) => item.id)

  try {
    await runStream(payload, {
      mode: 'send',
      assistantKey,
      userKey,
      optimisticText: text,
      optimisticAttachments: pendingSnapshot,
    })
  } finally {
    // 发送成功（或已在服务端建流）后释放旧预览 URL；建流前失败已被 runStream 恢复的则保留
    const restoredIds = new Set(pendingAttachments.value.map((item) => item.localId))
    for (const item of pendingSnapshot) {
      if (!restoredIds.has(item.localId)) revokePendingPreview(item)
    }
  }
}

function stopGeneration(): void {
  if (!sending.value) return
  abortRequested = true
  abortController?.abort()
}

async function handleRegenerate(message: ChatMessage): Promise<void> {
  if (sending.value) {
    toast.info('正在生成回复，请等待完成或先停止生成')
    return
  }
  const conversation = currentConversation.value
  if (!conversation) return
  if (message.role !== 'assistant' || message.status === 'streaming') return
  if (!Number.isFinite(message.id) || message.id <= 0) {
    toast.warning('该消息尚未保存完成，暂时无法重新生成；请重新发送消息')
    return
  }
  if (!selectedModelConfigured.value) {
    const notice = modelNotice.value || '当前模型未配置密钥，无法重新生成'
    errorNotice.value = notice
    toast.warning(notice)
    return
  }

  if (!message.clientKey) message.clientKey = nextLocalKey('assistant')
  // 记录快照：若建流前失败（如模型刚被停用），恢复原回复
  const snapshot: MessageSnapshot = {
    id: message.id,
    content: message.content,
    status: message.status,
    usage: message.usage ? { ...message.usage } : null,
    error: message.error,
    tools: message.tools
      ? message.tools.map((tool) => ({
          ...tool,
          artifacts: tool.artifacts ? tool.artifacts.map((item) => ({ ...item })) : undefined,
        }))
      : undefined,
    model_id: message.model_id,
    model_name: message.model_name,
    agent_version_id: message.agent_version_id,
  }

  errorNotice.value = ''
  message.content = ''
  message.status = 'streaming'
  message.error = undefined
  message.usage = null
  message.tools = []
  message.model_id = selectedModelId.value
  message.model_name = selectedModel.value?.display_name || message.model_name
  autoScroll.value = true
  await scrollToBottom(true)

  const payload: ChatStreamPayload = {
    conversation_id: conversation.id,
    regenerate_message_id: snapshot.id,
  }
  if (selectedModelId.value != null) payload.model_id = selectedModelId.value

  await runStream(payload, {
    mode: 'regenerate',
    assistantKey: message.clientKey,
    snapshot,
  })
}

/* -------------------------------------------------------------------------- */
/* 初始化与生命周期                                                            */
/* -------------------------------------------------------------------------- */

async function bootstrap(): Promise<void> {
  await Promise.all([loadMeta(), loadConversations(true)])
  if (unmounted) return
  if (selectedModelId.value == null) selectedModelId.value = defaultConfiguredModelId()

  const handled = await handleIncomingQuery()
  if (unmounted) return

  if (!handled) {
    const first = conversations.value[0]
    if (first) {
      await selectConversation(first)
    } else {
      await startNewConversation({ agentId: null, modelId: defaultConfiguredModelId(), deleteEmptyCurrent: false })
    }
  }
  initialized.value = true
}

watch(
  () => `${String(route.query.agent ?? '')}|${String(route.query.new ?? '')}`,
  () => {
    if (!initialized.value || sending.value || creatingConversation.value) return
    if (route.name !== 'chat') return
    if (route.query.agent === undefined && route.query.new === undefined) return
    void handleIncomingQuery()
  },
)

onMounted(() => {
  void bootstrap().catch((error) => {
    loadingMeta.value = false
    loadingConversations.value = false
    loadingMessages.value = false
    if (!unmounted) toast.error(getErrorMessage(error, '初始化对话工作台失败，请刷新后重试'))
  })
})

onBeforeUnmount(() => {
  unmounted = true
  clearPendingAttachments()
  if (abortController) {
    abortRequested = true
    abortController.abort()
  }
  if (searchTimer !== null) {
    window.clearTimeout(searchTimer)
    searchTimer = null
  }
})
</script>

<template>
  <div class="chat-page">
    <!-- 左侧会话列表（窄屏为抽屉） -->
    <aside class="conversation-panel" :class="{ open: mobileConvOpen }" aria-label="会话列表">
      <div class="conv-head">
        <div class="conv-head-row">
          <h2 class="conv-title">
            <Icon name="history" :size="16" /> 会话记录
            <span class="conv-count">{{ conversations.length }}</span>
          </h2>
          <button
            type="button"
            class="icon-btn conv-close-mobile"
            aria-label="收起会话列表"
            @click="closeMobileConv"
          >
            <Icon name="close" :size="17" />
          </button>
        </div>
        <button
          type="button"
          class="btn btn-primary btn-block conv-new-btn"
          :disabled="sending || creatingConversation"
          @click="handleNewConversation"
        >
          <span v-if="creatingConversation" class="spinner spinner-sm spinner-on-primary" aria-hidden="true"></span>
          <Icon v-else name="plus" :size="15" />
          {{ creatingConversation ? '正在新建…' : '新建对话' }}
        </button>
        <div class="search-box conv-search">
          <span class="search-icon"><Icon name="search" :size="15" /></span>
          <input
            v-model="conversationSearch"
            class="input"
            type="search"
            placeholder="搜索会话标题或消息…"
            aria-label="搜索会话"
            autocomplete="off"
            @input="onConversationSearchInput"
          />
          <button
            v-if="conversationSearch"
            type="button"
            class="icon-btn search-clear"
            aria-label="清空会话搜索"
            @click="clearConversationSearch"
          >
            <Icon name="close" :size="13" />
          </button>
        </div>
      </div>

      <div class="conv-list">
        <!-- 列表加载骨架 -->
        <template v-if="loadingConversations">
          <div v-for="index in 5" :key="index" class="conv-skeleton">
            <div class="skeleton skeleton-line" style="width: 32px; height: 32px; border-radius: 10px; flex: none"></div>
            <div style="flex: 1">
              <div class="skeleton skeleton-line w-70" style="margin-bottom: 6px"></div>
              <div class="skeleton skeleton-line w-100" style="height: 9px; margin-bottom: 6px"></div>
              <div class="skeleton skeleton-line w-40" style="height: 8px; margin-bottom: 0"></div>
            </div>
          </div>
        </template>

        <!-- 列表加载失败 -->
        <template v-else-if="conversationsError">
          <div class="conv-state">
            <Icon name="alert" :size="22" />
            <p>{{ conversationsError }}</p>
            <button type="button" class="btn btn-sm btn-secondary" @click="loadConversations(false)">
              <Icon name="refresh" :size="13" /> 重新加载
            </button>
          </div>
        </template>

        <!-- 无会话 / 搜索无结果 -->
        <template v-else-if="conversations.length === 0">
          <EmptyState
            compact
            :icon="conversationSearch.trim() ? 'search' : 'message'"
            :title="conversationSearch.trim() ? '没有匹配的会话' : '还没有会话'"
            :description="
              conversationSearch.trim()
                ? '换个关键词试试，或清空搜索查看全部会话。'
                : '点击上方“新建对话”，开始与智能体协作。'
            "
          >
            <button
              v-if="conversationSearch.trim()"
              type="button"
              class="btn btn-sm btn-secondary"
              @click="clearConversationSearch"
            >
              清空搜索
            </button>
          </EmptyState>
        </template>

        <!-- 会话条目 -->
        <template v-else>
          <div
            v-for="conversation in conversations"
            :key="conversation.id"
            class="conv-item"
            :class="{
              active: conversation.id === currentConversationId,
              'is-locked': sending || creatingConversation,
            }"
            role="button"
            tabindex="0"
            :aria-current="conversation.id === currentConversationId ? 'true' : undefined"
            :aria-label="`打开会话：${conversation.title || '新对话'}`"
            @click="selectConversation(conversation)"
            @keydown.enter.prevent="selectConversation(conversation)"
          >
            <span
              class="conv-icon"
              :class="`tone-${categoryTone(conversation.agent_name || '通用助手')}`"
              aria-hidden="true"
            >
              {{ conversation.agent_icon || '✦' }}
            </span>
            <div class="conv-info">
              <div class="conv-top">
                <span class="conv-name truncate" :title="conversation.title || '新对话'">
                  {{ conversation.title || '新对话' }}
                </span>
                <span class="conv-time" :title="formatDateTime(conversation.updated_at)">
                  {{ formatRelativeTime(conversation.updated_at) }}
                </span>
              </div>
              <p class="conv-preview">
                {{ conversation.last_message || (conversation.message_count ? '暂无消息摘要' : '尚未开始对话') }}
              </p>
              <div class="conv-tags">
                <span class="conv-agent" :title="`智能体：${conversation.agent_name || '通用助手'}`">
                  <Icon name="bot" :size="10" /> {{ conversation.agent_name || '通用助手' }}
                </span>
                <span class="conv-msg-count">{{ conversation.message_count }} 条消息</span>
              </div>
            </div>
            <button
              type="button"
              class="icon-btn conv-delete"
              :title="`删除会话：${conversation.title || '新对话'}`"
              :aria-label="`删除会话 ${conversation.title || '新对话'}`"
              :disabled="sending || creatingConversation"
              @click.stop="askDeleteConversation(conversation)"
            >
              <Icon name="trash" :size="14" />
            </button>
          </div>
        </template>
      </div>
    </aside>

    <div v-if="mobileConvOpen" class="conv-backdrop" @click="closeMobileConv"></div>

    <!-- 右侧对话主区 -->
    <section class="chat-main" aria-label="对话区">
      <!-- 工具栏：智能体 / 模型 / 新建 / 导出 -->
      <div class="chat-toolbar">
        <div class="toolbar-left">
          <button
            type="button"
            class="btn btn-secondary btn-sm conv-toggle"
            aria-label="打开会话列表"
            @click="openMobileConv"
          >
            <Icon name="history" :size="14" /> 会话
            <span class="conv-toggle-count">{{ conversations.length }}</span>
          </button>
          <div class="toolbar-select">
            <label class="toolbar-label" for="chat-agent-select">智能体</label>
            <select
              id="chat-agent-select"
              class="select toolbar-select-el"
              :value="selectedAgentId == null ? '0' : String(selectedAgentId)"
              :disabled="sending || creatingConversation || loadingMeta"
              aria-label="选择智能体"
              @change="handleAgentSelect"
            >
              <option value="0">✦ 通用助手</option>
              <option v-for="agent in agents" :key="agent.id" :value="String(agent.id)">
                {{ agent.icon || '✦' }} {{ agent.name }}
              </option>
              <option v-if="agentFallback" :value="String(agentFallback.id)" disabled>
                {{ agentFallback.icon }} {{ agentFallback.name }}（当前不可用）
              </option>
            </select>
          </div>
          <div class="toolbar-select">
            <label class="toolbar-label" for="chat-model-select">模型</label>
            <select
              id="chat-model-select"
              class="select toolbar-select-el"
              :value="selectedModelId == null ? '' : String(selectedModelId)"
              :disabled="sending || loadingMeta || models.length === 0"
              aria-label="选择模型"
              @change="handleModelSelect"
            >
              <option v-if="models.length === 0" value="" disabled>暂无可用模型</option>
              <option v-if="modelFallback" :value="String(modelFallback.id)" disabled>
                {{ modelFallback.name }}（不可用）
              </option>
              <option
                v-for="model in models"
                :key="model.id"
                :value="String(model.id)"
                :disabled="!model.configured"
              >
                {{ model.display_name }}{{ model.is_default ? ' · 默认' : '' }}{{ model.configured ? '' : ' · 未配置密钥' }}
              </option>
            </select>
          </div>
        </div>
        <div class="toolbar-right">
          <button
            type="button"
            class="btn btn-primary btn-sm"
            :disabled="sending || creatingConversation"
            @click="handleNewConversation"
          >
            <Icon name="plus" :size="15" /> 新建对话
          </button>
          <button
            type="button"
            class="btn btn-secondary btn-sm"
            :disabled="!currentConversation || sending || exporting"
            :title="sending ? '生成中，暂不能导出' : '导出为 Markdown'"
            @click="handleExport"
          >
            <span v-if="exporting" class="spinner spinner-sm" aria-hidden="true"></span>
            <Icon v-else name="download" :size="15" />
            {{ exporting ? '导出中…' : '导出' }}
          </button>
        </div>
      </div>

      <!-- 会话信息与保留期限 -->
      <div class="chat-meta-bar">
        <div class="chat-conv-info">
          <span class="chat-conv-icon" :class="`tone-${chatAvatarTone}`" aria-hidden="true">
            {{ displayedAgentIcon }}
          </span>
          <div class="chat-conv-text">
            <span class="chat-conv-title truncate" :title="currentConversation?.title || '新对话'">
              {{ currentConversation ? currentConversation.title || '新对话' : '尚未选择会话' }}
            </span>
            <span class="chat-conv-sub truncate">
              <template v-if="currentConversation">
                {{ displayedAgentName }} · {{ formatDateTime(currentConversation.created_at) }} 创建
                <template v-if="!currentConversation.message_count"> · 尚未开始对话</template>
              </template>
              <template v-else>新建或选择左侧会话开始对话</template>
            </span>
          </div>
        </div>
        <div class="chat-meta-right">
          <label class="retention-label" for="chat-retention">
            <Icon name="clock" :size="13" /> 保留期限
          </label>
          <select
            id="chat-retention"
            class="select retention-select"
            :value="String(currentConversation?.retention_days ?? 180)"
            :disabled="!currentConversation || sending || retentionSaving"
            aria-label="会话保留期限"
            :title="currentConversation ? `到期自动清理时间：${formatDateTime(currentConversation.purge_at)}` : '选择会话后可设置保留期限'"
            @change="handleRetentionChange"
          >
            <option v-for="days in retentionOptions" :key="days" :value="String(days)">{{ days }} 天</option>
          </select>
          <span
            v-if="currentConversation"
            class="retention-hint"
            :title="`会话保留至 ${formatDateTime(currentConversation.purge_at)} 后自动清理`"
          >
            到期：{{ formatDate(currentConversation.purge_at) }}
          </span>
        </div>
      </div>

      <!-- 元数据加载失败提示 -->
      <div v-if="metaError" class="alert alert-warning chat-inline-alert" role="alert">
        <span class="alert-icon"><Icon name="alert" :size="16" /></span>
        <span class="alert-body">智能体或模型列表加载失败：{{ metaError }}。可重试加载，或继续查看历史会话。</span>
        <button type="button" class="btn btn-sm btn-secondary" @click="retryMeta">
          <Icon name="refresh" :size="13" /> 重试
        </button>
      </div>

      <!-- 操作错误提示（建流前失败等） -->
      <div v-if="errorNotice" class="alert alert-error chat-inline-alert" role="alert">
        <span class="alert-icon"><Icon name="alert" :size="16" /></span>
        <span class="alert-body">{{ errorNotice }}</span>
        <button type="button" class="alert-close" aria-label="关闭错误提示" @click="errorNotice = ''">
          <Icon name="close" :size="14" />
        </button>
      </div>

      <!-- 消息流 -->
      <div class="chat-messages-wrap">
        <div ref="messagesEl" class="chat-messages" @scroll.passive="onMessagesScroll">
          <!-- 加载消息骨架 -->
          <div v-if="loadingMessages" class="msg-skeleton-list" aria-busy="true" aria-label="正在加载会话消息">
            <div class="msg-skeleton-row">
              <div class="skeleton skeleton-circle" style="width: 32px; height: 32px; flex: none"></div>
              <div class="msg-skeleton-bubble">
                <div class="skeleton skeleton-line w-40"></div>
                <div class="skeleton skeleton-line w-85"></div>
                <div class="skeleton skeleton-line w-70" style="margin-bottom: 0"></div>
              </div>
            </div>
            <div class="msg-skeleton-row right">
              <div class="msg-skeleton-bubble user">
                <div class="skeleton skeleton-line w-85" style="margin-bottom: 0"></div>
              </div>
              <div class="skeleton skeleton-circle" style="width: 32px; height: 32px; flex: none"></div>
            </div>
            <div class="msg-skeleton-row">
              <div class="skeleton skeleton-circle" style="width: 32px; height: 32px; flex: none"></div>
              <div class="msg-skeleton-bubble">
                <div class="skeleton skeleton-line w-55"></div>
                <div class="skeleton skeleton-line w-100"></div>
                <div class="skeleton skeleton-line w-70" style="margin-bottom: 0"></div>
              </div>
            </div>
          </div>

          <!-- 消息加载失败 -->
          <div v-else-if="messagesError" class="chat-state">
            <EmptyState icon="alert" title="加载会话消息失败" :description="messagesError">
              <button type="button" class="btn btn-primary" @click="retryMessages">
                <Icon name="refresh" :size="15" /> 重新加载
              </button>
            </EmptyState>
          </div>

          <!-- 没有选中会话（如删除了最后一个会话） -->
          <div v-else-if="!currentConversation" class="chat-state">
            <EmptyState
              icon="message"
              title="开始一段新对话"
              description="新建一个会话，选择智能体与模型后即可开始。你的会话记录仅自己可见，并会按保留期限自动清理。"
            >
              <button
                type="button"
                class="btn btn-primary"
                :disabled="creatingConversation"
                @click="handleNewConversation"
              >
                <span v-if="creatingConversation" class="spinner spinner-sm spinner-on-primary" aria-hidden="true"></span>
                <Icon v-else name="plus" :size="15" />
                {{ creatingConversation ? '正在新建…' : '新建对话' }}
              </button>
            </EmptyState>
          </div>

          <!-- 空会话欢迎区 -->
          <div v-else-if="messages.length === 0" class="chat-welcome">
            <span class="welcome-avatar" :class="`tone-${chatAvatarTone}`" aria-hidden="true">
              {{ displayedAgentIcon }}
            </span>
            <span class="welcome-eyebrow">新对话 · 准备就绪</span>
            <h2 class="welcome-title">你好，我是{{ displayedAgentName }}</h2>
            <p class="welcome-desc">{{ agentDescription }}</p>
            <div class="welcome-suggestions">
              <button
                v-for="suggestion in welcomeSuggestions"
                :key="suggestion"
                type="button"
                class="suggestion-chip"
                @click="useSuggestion(suggestion)"
              >
                <Icon name="sparkles" :size="13" />
                {{ suggestion }}
              </button>
            </div>
            <p class="welcome-hint">
              <Icon name="info" :size="13" />
              对话内容会按保留期限自动清理；当前保留 {{ currentConversation?.retention_days ?? 180 }} 天，可在右上角调整。
            </p>
          </div>

          <!-- 消息列表 -->
          <div v-else class="msg-list">
            <div
              v-for="message in messages"
              :key="message.clientKey || String(message.id)"
              class="msg-row"
              :class="message.role === 'user' ? 'msg-row-user' : 'msg-row-assistant'"
            >
              <div
                v-if="message.role === 'assistant'"
                class="msg-avatar msg-avatar-ai"
                :class="`tone-${chatAvatarTone}`"
                :title="displayedAgentName"
                aria-hidden="true"
              >
                {{ displayedAgentIcon }}
              </div>

              <div class="msg-main">
                <div class="msg-bubble" :class="message.role === 'user' ? 'bubble-user' : 'bubble-assistant'">
                  <MessageAttachments
                    v-if="message.attachments && message.attachments.length > 0"
                    :attachments="message.attachments"
                  />
                  <template v-if="message.role === 'assistant'">
                    <!-- 工具事件小卡片：技能名、状态、摘要、产物下载 -->
                    <div v-if="message.tools && message.tools.length > 0" class="msg-tools">
                      <div
                        v-for="tool in message.tools"
                        :key="tool.key"
                        class="tool-card"
                        :class="`tool-${tool.status}`"
                      >
                        <div class="tool-head">
                          <span class="tool-icon" :class="`tone-${tool.status === 'failed' ? 'red' : tool.status === 'succeeded' ? 'green' : 'blue'}`">
                            <Icon
                              :name="tool.status === 'running' ? 'refresh' : tool.status === 'failed' ? 'alert' : 'check'"
                              :size="13"
                              :class="{ 'spin-icon': tool.status === 'running' }"
                            />
                          </span>
                          <span class="tool-name">{{ tool.display_name || tool.name }}</span>
                          <span class="badge" :class="`tone-${tool.status === 'failed' ? 'red' : tool.status === 'succeeded' ? 'green' : 'blue'}`">
                            {{ tool.status === 'running' ? '运行中' : tool.status === 'succeeded' ? '已完成' : tool.status === 'failed' ? '失败' : tool.status }}
                          </span>
                          <span v-if="tool.job_id" class="tool-job">任务 #{{ tool.job_id }}</span>
                        </div>
                        <p v-if="tool.summary" class="tool-summary">{{ tool.summary }}</p>
                        <div v-if="tool.artifacts && tool.artifacts.length > 0" class="tool-artifacts">
                          <button
                            v-for="(artifact, artifactIndex) in tool.artifacts"
                            :key="`${tool.key}-${artifact.id ?? artifact.url ?? artifactIndex}`"
                            type="button"
                            class="artifact-btn"
                            :disabled="downloading.has(artifactKey(artifact))"
                            :title="`下载产物：${artifact.filename || '产物'}`"
                            @click="downloadToolArtifact(artifact)"
                          >
                            <span v-if="downloading.has(artifactKey(artifact))" class="spinner spinner-sm" aria-hidden="true"></span>
                            <Icon v-else name="download" :size="13" />
                            <span class="artifact-name">{{ artifact.filename || '下载产物' }}</span>
                          </button>
                        </div>
                      </div>
                    </div>

                    <Markdown v-if="message.content" :content="message.content" />

                    <!-- 流式状态：无内容时显示思考/工具执行提示 -->
                    <div v-if="message.status === 'streaming' && !message.content" class="typing-row">
                      <span class="typing-dots" aria-hidden="true"><i></i><i></i><i></i></span>
                      <span>
                        {{ message.tools && message.tools.some((tool) => tool.status === 'running') ? '正在调用工具，稍候…' : '正在思考并生成回复…' }}
                      </span>
                    </div>
                    <span
                      v-if="message.status === 'streaming' && message.content"
                      class="stream-caret"
                      aria-hidden="true"
                    ></span>

                    <!-- 错误说明（SSE error / done error / 中断） -->
                    <div v-if="message.error" class="msg-error" role="alert">
                      <Icon name="alert" :size="14" />
                      <span>{{ message.error }}</span>
                    </div>
                    <div
                      v-if="message.status === 'stopped' && !message.content && !message.error"
                      class="msg-stopped-note"
                    >
                      <Icon name="info" :size="13" />
                      <span>已停止生成，未产生回复内容。你可以点击下方的“重新生成”再试一次。</span>
                    </div>
                  </template>

                  <!-- 用户消息：同样使用 Markdown 渲染（白字气泡适配） -->
                  <template v-else>
                    <Markdown v-if="message.content" :content="message.content" />
                  </template>
                </div>

                <!-- 助手消息底部：模型、用量/状态、复制、重新生成 -->
                <div v-if="message.role === 'assistant'" class="msg-meta">
                  <span class="msg-model" :title="`模型：${message.model_name || '未知模型'}`">
                    <Icon name="cpu" :size="12" />
                    {{ message.model_name || '未知模型' }}
                  </span>
                  <span v-if="message.status === 'streaming'" class="msg-chip tone-blue">
                    <span class="chip-pulse"></span>生成中
                  </span>
                  <span v-else-if="message.status === 'stopped'" class="msg-chip tone-amber">已停止</span>
                  <span v-else-if="message.status === 'error'" class="msg-chip tone-red">生成失败</span>
                  <span
                    v-if="message.status !== 'streaming'"
                    class="msg-usage"
                    :class="{ 'is-unknown': isUsageUnknown(message) }"
                  >
                    <Icon v-if="isUsageUnknown(message)" name="alert" :size="11" />
                    {{ usageText(message) }}
                  </span>
                  <span class="msg-spacer"></span>
                  <div class="msg-actions">
                    <button
                      type="button"
                      class="msg-action"
                      :disabled="!message.content"
                      :title="message.content ? '复制回复内容' : '暂无可复制内容'"
                      @click="copyMessage(message)"
                    >
                      <Icon name="copy" :size="13" /> 复制
                    </button>
                    <button
                      type="button"
                      class="msg-action"
                      :disabled="sending || message.status === 'streaming' || message.id <= 0"
                      :title="
                        sending
                          ? '正在生成回复，请稍候'
                          : message.id <= 0
                            ? '该消息尚未保存完成，暂时无法重新生成'
                            : '基于当前模型重新生成这条回复'
                      "
                      @click="handleRegenerate(message)"
                    >
                      <Icon name="refresh" :size="13" /> 重新生成
                    </button>
                  </div>
                </div>

                <!-- 用户消息底部：时间与复制 -->
                <div v-else class="msg-user-meta">
                  <span>{{ formatTime(message.created_at) }}</span>
                  <button
                    type="button"
                    class="msg-action"
                    :disabled="!message.content"
                    title="复制消息内容"
                    @click="copyMessage(message)"
                  >
                    <Icon name="copy" :size="12" /> 复制
                  </button>
                </div>
              </div>

              <div
                v-if="message.role === 'user'"
                class="msg-avatar msg-avatar-user"
                :title="authState.user?.name || '我'"
                aria-hidden="true"
              >
                {{ userInitial }}
              </div>
            </div>
          </div>
        </div>

        <button
          v-if="showScrollBottom"
          type="button"
          class="scroll-bottom-btn"
          aria-label="回到最新消息"
          @click="jumpToBottom"
        >
          <Icon name="chevron-down" :size="14" /> 回到底部
        </button>
      </div>

      <!-- 输入区 -->
      <div v-if="currentConversation" class="chat-composer">
        <div v-if="modelNotice" class="alert alert-warning composer-alert" role="status">
          <span class="alert-icon"><Icon name="alert" :size="15" /></span>
          <span class="alert-body">{{ modelNotice }}</span>
        </div>
        <div
          v-if="visionNotice"
          class="alert alert-warning composer-alert"
          role="status"
          data-testid="chat-vision-notice"
        >
          <span class="alert-icon"><Icon name="alert" :size="15" /></span>
          <span class="alert-body">{{ visionNotice }}</span>
        </div>

        <div class="composer-box" :class="{ 'is-disabled': sending && !inputText }">
          <input
            ref="attachmentInput"
            id="chat-image-input"
            data-testid="chat-image-input"
            class="sr-only"
            type="file"
            :accept="IMAGE_ACCEPT"
            multiple
            tabindex="-1"
            aria-hidden="true"
            @change="handleAttachmentInput"
          />
          <div
            v-if="pendingAttachments.length > 0"
            id="chat-pending-attachments"
            class="composer-attachments"
            aria-label="待发送图片"
            data-testid="chat-pending-attachments"
          >
            <div
              v-for="(item, index) in pendingAttachments"
              :key="item.localId"
              class="pending-attachment"
              :class="{ 'is-uploading': item.status === 'uploading' }"
              :data-testid="`pending-attachment-${index}`"
            >
              <span class="pending-thumb">
                <img :src="item.previewUrl" :alt="item.filename" />
                <span v-if="item.status === 'uploading'" class="pending-uploading">
                  <span class="spinner spinner-sm" aria-hidden="true"></span>
                  上传中
                </span>
              </span>
              <span class="pending-name" :title="`${item.filename} · ${Math.max(1, Math.round(item.size / 1024))} KB`">
                {{ item.filename }}
              </span>
              <button
                type="button"
                class="pending-remove"
                data-testid="remove-pending-attachment"
                :aria-label="`移除图片 ${item.filename}`"
                :title="`移除图片 ${item.filename}`"
                @click="removePendingAttachment(item.localId)"
              >
                <Icon name="close" :size="11" />
              </button>
            </div>
            <span class="pending-count" aria-label="已选图片数量">{{ pendingAttachments.length }} / 4</span>
          </div>
          <textarea
            ref="textareaEl"
            v-model="inputText"
            class="composer-textarea"
            rows="1"
            placeholder="输入消息…（Enter 发送，Shift + Enter 换行；生成过程中可先输入下一条草稿）"
            aria-label="输入消息"
            maxlength="20000"
            :disabled="!currentConversation"
            @input="onTextareaInput"
            @keydown="onTextareaKeydown"
          ></textarea>
          <div class="composer-bar">
            <span class="composer-hint">
              <kbd>Enter</kbd> 发送
              <span class="hint-sep">·</span>
              <kbd>Shift</kbd> + <kbd>Enter</kbd> 换行
              <span v-if="sending" class="hint-generating">
                <span class="chip-pulse"></span> 正在生成，可随时停止
              </span>
            </span>
            <div class="composer-buttons">
              <button
                type="button"
                id="chat-attach-image-btn"
                data-testid="chat-attach-image-btn"
                class="btn btn-secondary composer-attach"
                :disabled="!canAddImages"
                :title="imageAttachHint"
                :aria-label="imageAttachHint"
                @click="pickAttachments"
              >
                <span v-if="uploadingAttachments" class="spinner spinner-sm" aria-hidden="true"></span>
                <Icon v-else name="image" :size="15" />
                图片
              </button>
              <button
                v-if="sending"
                type="button"
                class="btn btn-stop"
                title="停止生成（已生成内容会保留为“已停止”）"
                @click="stopGeneration"
              >
                <Icon name="stop" :size="14" /> 停止生成
              </button>
              <button
                v-else
                type="button"
                class="btn btn-primary composer-send"
                :disabled="!canSendMessage"
                :title="sendDisabledHint"
                @click="handleSend"
              >
                <Icon name="send" :size="15" /> 发送
              </button>
            </div>
          </div>
        </div>
        <p
          v-if="showVisionUnsupportedHint"
          class="composer-image-hint"
          data-testid="chat-vision-hint"
        >
          <Icon name="image" :size="12" />
          当前模型不支持图片理解，请选择 DeepSeek V4.1 Flash 或演示模型
        </p>
        <p class="composer-footnote">
          <Icon name="shield" :size="12" />
          内容由 AI 生成，请注意甄别；重要信息请人工核对。当前模型：{{ selectedModelName }}
        </p>
      </div>
    </section>

    <!-- 删除会话确认 -->
    <ConfirmDialog
      :open="!!deleteTarget"
      title="删除会话"
      :message="
        deleteTarget
          ? `确定要删除会话「${deleteTarget.title || '新对话'}」吗？删除后消息记录将无法恢复；已产生的用量统计仍会保留。`
          : ''
      "
      confirm-text="删除会话"
      tone="danger"
      icon="trash"
      :loading="deleteLoading"
      @confirm="confirmDelete"
      @cancel="cancelDelete"
    />
  </div>
</template>

<style scoped>
.chat-page {
  position: relative;
  flex: 1;
  min-height: 0;
  height: 100%;
  display: grid;
  grid-template-columns: 282px minmax(0, 1fr);
  gap: 14px;
}

/* ============================ 会话列表面板 ============================ */
.conversation-panel {
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
  background: #fff;
  border: 1px solid var(--line);
  border-radius: 20px;
  box-shadow: var(--shadow-card);
}
.conv-head {
  flex: none;
  padding: 14px 12px 10px;
  border-bottom: 1px solid var(--line-soft);
}
.conv-head-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 9px;
}
.conv-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13.5px;
  font-weight: 700;
  color: var(--ink-strong);
  letter-spacing: -0.01em;
}
.conv-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 20px;
  height: 18px;
  padding: 0 5px;
  border-radius: 999px;
  background: #eef5fd;
  color: #6b87a4;
  font-size: 10px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}
.conv-close-mobile {
  display: none;
}
.conv-new-btn {
  height: 38px;
  margin-bottom: 8px;
  font-size: 13px;
  border-radius: 11px;
}
.conv-search .input {
  height: 34px;
  padding: 5px 30px 5px 34px;
  font-size: 12px;
  border-radius: 10px;
  background-color: #f9fcff;
}
.conv-search .search-icon {
  left: 11px;
}
.conv-search .search-clear {
  right: 4px;
  width: 26px;
  height: 26px;
}
.conv-search .input::-webkit-search-cancel-button {
  display: none;
}
.conv-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 8px 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.conv-skeleton {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 9px 8px;
}
.conv-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 26px 10px;
  color: #8a9eb3;
  font-size: 12px;
  text-align: center;
}
.conv-state p {
  line-height: 1.65;
}
.conv-item {
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 9px 8px;
  border-radius: 12px;
  border: 1px solid transparent;
  cursor: pointer;
  outline: none;
  transition: background 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease;
}
.conv-item:hover {
  background: #f6faff;
}
.conv-item:focus-visible {
  border-color: #9cc7f2;
  box-shadow: 0 0 0 2px rgba(80, 148, 226, 0.16);
}
.conv-item.active {
  background: linear-gradient(135deg, #eaf4ff 0%, #e0f0ff 100%);
  border-color: #c3dff9;
  box-shadow: 0 4px 12px rgba(70, 132, 200, 0.09), inset 0 1px 0 rgba(255, 255, 255, 0.7);
}
.conv-item.is-locked {
  cursor: default;
}
.conv-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  flex: none;
  margin-top: 1px;
  border-radius: 10px;
  font-family: var(--font-symbol);
  font-size: 16px;
  line-height: 1;
  background: var(--tone-bg, var(--blue-soft));
  color: var(--tone-fg, var(--blue-700));
  border: 1px solid var(--tone-line, var(--blue-line));
}
.conv-info {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.conv-top {
  display: flex;
  align-items: baseline;
  gap: 6px;
  padding-right: 20px;
}
.conv-name {
  flex: 1;
  min-width: 0;
  font-size: 12.5px;
  font-weight: 600;
  color: #2b4865;
  line-height: 1.45;
}
.conv-item.active .conv-name {
  color: #1e4f88;
  font-weight: 650;
}
.conv-time {
  flex: none;
  font-size: 9.5px;
  color: #95a8bc;
  white-space: nowrap;
}
.conv-preview {
  font-size: 11px;
  line-height: 1.55;
  color: #849ab1;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  word-break: break-word;
}
.conv-tags {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-top: 1px;
  font-size: 9.5px;
  color: #93a6ba;
  min-width: 0;
}
.conv-agent {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.conv-msg-count {
  flex: none;
}
.conv-delete {
  position: absolute;
  top: 6px;
  right: 6px;
  width: 25px;
  height: 25px;
  border-radius: 7px;
  background: #fff;
  border: 1px solid var(--line-soft);
  color: #93a6ba;
  opacity: 0;
  transition: opacity 0.15s ease, background 0.15s ease, color 0.15s ease, border-color 0.15s ease;
}
.conv-item:hover .conv-delete,
.conv-item:focus-within .conv-delete {
  opacity: 1;
}
.conv-delete:hover {
  background: #fdeeee;
  color: var(--red);
  border-color: #f6d3d1;
}
.conv-delete:disabled {
  opacity: 0.35;
}
.conv-list :deep(.empty-state) {
  padding: 26px 8px;
}

/* ============================ 对话主区 ============================ */
.chat-main {
  position: relative;
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  background: #fff;
  border: 1px solid var(--line);
  border-radius: 20px;
  box-shadow: var(--shadow-card);
}
.chat-toolbar {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  padding: 10px 14px;
  border-bottom: 1px solid var(--line-soft);
  background: linear-gradient(180deg, #fbfdff, #f7fbff);
}
.toolbar-left,
.toolbar-right {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  min-width: 0;
}
.toolbar-right {
  margin-left: auto;
}
.conv-toggle {
  display: none;
  align-items: center;
  gap: 4px;
}
.conv-toggle-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 17px;
  height: 17px;
  padding: 0 4px;
  border-radius: 999px;
  background: #e9f2fb;
  color: #5f7f9f;
  font-size: 9.5px;
  font-weight: 650;
}
.toolbar-select {
  display: flex;
  align-items: center;
  gap: 5px;
  min-width: 0;
}
.toolbar-label {
  font-size: 10.5px;
  font-weight: 600;
  color: #7f96ae;
  white-space: nowrap;
}
.toolbar-select-el {
  width: auto;
  max-width: 200px;
  height: 32px;
  padding: 4px 25px 4px 9px;
  border-radius: 9px;
  background-color: #fff;
  font-size: 12px;
  font-weight: 550;
  color: #2f4d6c;
  background-position: right 7px center;
}
.toolbar-select-el:disabled {
  background-color: #f5f8fb;
  color: #8fa2b6;
}
.chat-toolbar .btn-sm {
  height: 32px;
  padding: 5px 10px;
  border-radius: 9px;
  font-size: 12px;
}

.chat-meta-bar {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  padding: 8px 15px;
  border-bottom: 1px solid var(--line-soft);
  background: #fff;
}
.chat-conv-info {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex: 1;
}
.chat-conv-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  flex: none;
  border-radius: 9px;
  font-family: var(--font-symbol);
  font-size: 14px;
  background: var(--tone-bg, var(--blue-soft));
  color: var(--tone-fg, var(--blue-700));
  border: 1px solid var(--tone-line, var(--blue-line));
}
.chat-conv-text {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
  line-height: 1.4;
}
.chat-conv-title {
  font-size: 12.5px;
  font-weight: 650;
  color: #254563;
  max-width: min(46vw, 420px);
}
.chat-conv-sub {
  font-size: 10px;
  color: #8b9fb4;
  max-width: min(52vw, 480px);
}
.chat-meta-right {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-left: auto;
}
.retention-label {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 10.5px;
  color: #7f96ae;
  white-space: nowrap;
}
.retention-select {
  width: auto;
  height: 28px;
  padding: 3px 24px 3px 8px;
  border-radius: 8px;
  font-size: 11.5px;
  background-position: right 6px center;
  background-color: #fff;
}
.retention-hint {
  font-size: 10px;
  color: #94a7bb;
  white-space: nowrap;
}
.chat-inline-alert {
  flex: none;
  margin: 8px 14px 0;
}
.chat-inline-alert .btn {
  flex: none;
  align-self: center;
}

.chat-messages-wrap {
  position: relative;
  flex: 1;
  min-height: 0;
  display: flex;
}
.chat-messages {
  flex: 1;
  min-width: 0;
  overflow-y: auto;
  padding: 18px 20px 14px;
  background: linear-gradient(180deg, #f8fbff 0%, #fbfdff 100%);
}
.chat-state {
  max-width: 560px;
  margin: 10px auto 0;
}
.scroll-bottom-btn {
  position: absolute;
  left: 50%;
  bottom: 12px;
  transform: translateX(-50%);
  z-index: 6;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 5px 11px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: #fff;
  color: #4b6f96;
  font-size: 11px;
  font-weight: 600;
  box-shadow: 0 8px 20px rgba(30, 66, 110, 0.14);
}
.scroll-bottom-btn:hover {
  border-color: var(--blue-line);
  color: var(--blue-700);
  background: var(--blue-softer);
}

/* ---------------------------- 消息骨架 ---------------------------- */
.msg-skeleton-list {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.msg-skeleton-row {
  display: flex;
  align-items: flex-start;
  gap: 9px;
}
.msg-skeleton-row.right {
  justify-content: flex-end;
}
.msg-skeleton-bubble {
  width: min(68%, 520px);
  padding: 12px 14px;
  border-radius: 14px;
  background: #fff;
  border: 1px solid var(--line-soft);
  box-shadow: 0 4px 12px rgba(48, 92, 146, 0.04);
}
.msg-skeleton-bubble.user {
  background: #eef6ff;
  border-color: #e0eefc;
}

/* ---------------------------- 欢迎区 ---------------------------- */
.chat-welcome {
  max-width: 640px;
  margin: 0 auto;
  padding: 26px 12px 14px;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
}
.welcome-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 64px;
  height: 64px;
  border-radius: 21px;
  font-family: var(--font-symbol);
  font-size: 30px;
  line-height: 1;
  color: var(--tone-fg, var(--blue-700));
  background: linear-gradient(145deg, #ffffff, var(--tone-bg, var(--blue-soft)));
  border: 1px solid var(--tone-line, var(--blue-line));
  box-shadow: 0 12px 28px rgba(48, 92, 146, 0.12), inset 0 1px 0 rgba(255, 255, 255, 0.9);
}
.welcome-eyebrow {
  margin-top: 13px;
  font-size: 10px;
  font-weight: 650;
  letter-spacing: 0.12em;
  color: #5b8cc4;
}
.welcome-title {
  margin: 6px 0 8px;
  font-size: 21px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--ink-strong);
  line-height: 1.4;
}
.welcome-desc {
  max-width: 500px;
  font-size: 13px;
  line-height: 1.75;
  color: #6b849e;
}
.welcome-suggestions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 7px;
  margin-top: 18px;
}
.suggestion-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 7px 12px;
  border-radius: 999px;
  border: 1px solid #d5e6f8;
  background: #fff;
  color: #3c6590;
  font-family: inherit;
  font-size: 12px;
  font-weight: 500;
  line-height: 1.5;
  box-shadow: 0 3px 10px rgba(48, 92, 146, 0.06);
  transition: all 0.16s ease;
}
.suggestion-chip:hover {
  border-color: #a9cef2;
  background: #f2f9ff;
  color: #245a96;
  transform: translateY(-1px);
  box-shadow: 0 6px 14px rgba(48, 92, 146, 0.1);
}
.welcome-hint {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin-top: 20px;
  font-size: 10.5px;
  color: #93a6ba;
  line-height: 1.6;
}

/* ---------------------------- 消息列表 ---------------------------- */
.msg-list {
  display: flex;
  flex-direction: column;
  gap: 17px;
}
.msg-row {
  display: flex;
  align-items: flex-start;
  gap: 9px;
}
.msg-row-user {
  justify-content: flex-end;
}
.msg-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  flex: none;
  margin-top: 2px;
  border-radius: 11px;
  font-family: var(--font-symbol);
  font-size: 16px;
  line-height: 1;
}
.msg-avatar-ai {
  color: var(--tone-fg, var(--blue-700));
  background: linear-gradient(145deg, #ffffff, var(--tone-bg, var(--blue-soft)));
  border: 1px solid var(--tone-line, var(--blue-line));
  box-shadow: 0 4px 10px rgba(48, 92, 146, 0.08);
}
.msg-avatar-user {
  font-family: var(--font-sans);
  font-size: 12px;
  font-weight: 700;
  color: #fff;
  background: linear-gradient(145deg, #5a9be2, #387bcd);
  box-shadow: 0 4px 10px rgba(53, 121, 207, 0.22);
}
.msg-main {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 5px;
  min-width: 0;
  max-width: min(84%, 860px);
}
.msg-row-user .msg-main {
  align-items: flex-end;
  max-width: min(78%, 720px);
}
.msg-bubble {
  max-width: 100%;
  min-width: 0;
  padding: 10px 14px;
  border-radius: 5px 16px 16px 16px;
  overflow-wrap: anywhere;
  word-break: break-word;
}
.bubble-assistant {
  background: #fff;
  border: 1px solid #dfeaf6;
  box-shadow: 0 5px 16px rgba(48, 92, 146, 0.06);
  color: var(--ink);
}
.bubble-assistant :deep(.markdown-body) {
  font-size: 13.5px;
  line-height: 1.75;
}
.bubble-user {
  color: #fff;
  background: linear-gradient(135deg, #4d91df 0%, #3b7dd2 55%, #3474c8 100%);
  border: 1px solid rgba(47, 110, 197, 0.38);
  border-radius: 16px 5px 16px 16px;
  box-shadow: 0 8px 18px rgba(53, 121, 207, 0.2);
}
.bubble-user :deep(.markdown-body) {
  font-size: 13.5px;
  line-height: 1.7;
}

/* 工具卡片 */
.msg-tools {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 9px;
}
.tool-card {
  padding: 8px 10px;
  border-radius: 11px;
  border: 1px solid #dbeaf9;
  background: #f8fbff;
}
.tool-card.tool-failed {
  border-color: #f2d4d2;
  background: #fff8f8;
}
.tool-card.tool-succeeded {
  border-color: #cfe9df;
  background: #f7fcfa;
}
.tool-head {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.tool-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 23px;
  height: 23px;
  flex: none;
  border-radius: 7px;
  background: var(--tone-bg, var(--blue-soft));
  color: var(--tone-fg, var(--blue-700));
}
.tool-name {
  font-size: 12px;
  font-weight: 650;
  color: #2b4a68;
  line-height: 1.45;
}
.tool-job {
  margin-left: auto;
  font-size: 9.5px;
  color: #93a6ba;
  white-space: nowrap;
}
.tool-summary {
  margin-top: 4px;
  font-size: 11.5px;
  line-height: 1.6;
  color: #5b748e;
  word-break: break-word;
}
.tool-artifacts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 7px;
}
.artifact-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  max-width: 100%;
  padding: 4px 8px;
  border-radius: 8px;
  border: 1px solid #cfe3f8;
  background: #fff;
  color: #2a66ad;
  font-family: inherit;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.5;
  transition: all 0.15s ease;
}
.artifact-btn:hover:not(:disabled) {
  border-color: #a9cef2;
  background: #f2f9ff;
  color: #1f579b;
}
.artifact-btn:disabled {
  opacity: 0.6;
  cursor: wait;
}
.artifact-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 200px;
}
.spin-icon {
  animation: spin 0.8s linear infinite;
}

/* 流式状态 */
.typing-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 2px 0;
  font-size: 12px;
  color: #7891aa;
}
.typing-dots {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.typing-dots i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #5a9be2;
  animation: typing-bounce 1.1s infinite ease-in-out;
}
.typing-dots i:nth-child(2) {
  animation-delay: 0.15s;
}
.typing-dots i:nth-child(3) {
  animation-delay: 0.3s;
}
.stream-caret {
  display: inline-block;
  width: 2px;
  height: 14px;
  margin-left: 3px;
  vertical-align: -2px;
  border-radius: 2px;
  background: #4a8bd8;
  animation: caret-blink 1s steps(2, start) infinite;
}
@keyframes caret-blink {
  to {
    visibility: hidden;
  }
}

/* 错误 / 停止说明 */
.msg-error {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-top: 8px;
  padding: 8px 10px;
  border-radius: 10px;
  background: #fff5f5;
  border: 1px solid #f7d9d7;
  color: #a13a3a;
  font-size: 12px;
  line-height: 1.6;
}
.msg-error .icon {
  margin-top: 2px;
  flex: none;
}
.msg-stopped-note {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 2px 0;
  font-size: 12px;
  line-height: 1.6;
  color: #8a6a2c;
}
.msg-stopped-note .icon {
  margin-top: 2px;
  flex: none;
}

/* 消息底部信息 */
.msg-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 8px;
  width: 100%;
  padding: 0 3px;
  font-size: 10.5px;
  color: #8198b1;
  line-height: 1.6;
}
.msg-model {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-weight: 550;
  color: #6b849e;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.msg-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 7px;
  border-radius: 999px;
  border: 1px solid var(--tone-line, var(--slate-line));
  background: var(--tone-bg, var(--slate-soft));
  color: var(--tone-fg, var(--slate));
  font-size: 9.5px;
  font-weight: 650;
  white-space: nowrap;
}
.chip-pulse {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: currentColor;
  animation: pulse-soft 1.2s ease-in-out infinite;
  flex: none;
}
.msg-usage {
  font-variant-numeric: tabular-nums;
  color: #8298b0;
}
.msg-usage.is-unknown {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: #b07a22;
  font-weight: 550;
}
.msg-spacer {
  flex: 1;
  min-width: 2px;
}
.msg-actions {
  display: inline-flex;
  align-items: center;
  gap: 1px;
  margin-left: auto;
}
.msg-action {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px 6px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: #7d94ad;
  font-family: inherit;
  font-size: 10.5px;
  font-weight: 550;
  line-height: 1.6;
  transition: background 0.14s ease, color 0.14s ease;
}
.msg-action:hover:not(:disabled) {
  background: #eef5fd;
  color: #2a63a8;
}
.msg-action:disabled {
  opacity: 0.42;
  cursor: not-allowed;
}
.msg-user-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 0 4px;
  font-size: 10px;
  color: #93a6ba;
}

/* ============================ 输入区 ============================ */
.chat-composer {
  flex: none;
  padding: 8px 15px 11px;
  border-top: 1px solid var(--line-soft);
  background: #fff;
}
.composer-alert {
  margin-bottom: 7px;
  padding: 7px 10px;
  font-size: 11.5px;
  border-radius: 10px;
}
.composer-box {
  padding: 9px 11px 7px;
  border: 1px solid var(--line);
  border-radius: 15px;
  background: #fbfdff;
  transition: border-color 0.16s ease, box-shadow 0.16s ease, background 0.16s ease;
}
.composer-box:focus-within {
  border-color: #8bbcf0;
  background: #fff;
  box-shadow: 0 0 0 3px rgba(80, 148, 226, 0.13), 0 8px 22px rgba(48, 92, 146, 0.07);
}
.composer-textarea {
  display: block;
  width: 100%;
  min-height: 42px;
  max-height: 180px;
  padding: 2px 2px 4px;
  border: 0;
  outline: none;
  background: transparent;
  resize: none;
  overflow-y: auto;
  color: var(--ink);
  font-family: inherit;
  font-size: 13.5px;
  line-height: 1.65;
}
.composer-textarea::placeholder {
  color: #a2b2c4;
}
.composer-textarea:disabled {
  color: #9aabbe;
  cursor: not-allowed;
}
.composer-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 1px;
}
.composer-hint {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 3px;
  font-size: 10px;
  color: #8fa3b8;
  line-height: 1.7;
}
.composer-hint kbd {
  display: inline-block;
  padding: 0 5px;
  border: 1px solid #dbe6f2;
  border-bottom-width: 2px;
  border-radius: 5px;
  background: #fff;
  font-family: var(--font-mono);
  font-size: 9px;
  color: #5d7894;
  line-height: 1.55;
}
.hint-sep {
  color: #b6c4d3;
  margin: 0 1px;
}
.hint-generating {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-left: 4px;
  color: #3b78bf;
  font-weight: 600;
}
.composer-buttons {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-left: auto;
}
.composer-send {
  min-width: 86px;
  height: 34px;
  padding: 6px 14px;
  border-radius: 10px;
  font-size: 12.5px;
}
.chat-composer .btn-stop {
  height: 34px;
  padding: 6px 13px;
  border-radius: 10px;
  font-size: 12.5px;
}
.composer-attach {
  height: 34px;
  padding: 6px 11px;
  border-radius: 10px;
  font-size: 12px;
  gap: 4px;
}
.composer-attach:disabled {
  opacity: 0.55;
}
.composer-attachments {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: 8px;
  margin: 0 0 7px;
  padding: 1px 2px 8px;
  border-bottom: 1px dashed #e7f0fa;
}
.pending-attachment {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 3px;
  width: 76px;
  min-width: 0;
}
.pending-thumb {
  position: relative;
  display: block;
  width: 76px;
  height: 60px;
  overflow: hidden;
  border: 1px solid #dfeaf6;
  border-radius: 9px;
  background: #eef5fd;
}
.pending-thumb img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.pending-uploading {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  background: rgba(20, 43, 72, 0.58);
  color: #fff;
  font-size: 9.5px;
  line-height: 1.2;
}
.pending-name {
  display: block;
  overflow: hidden;
  color: #728aa3;
  font-size: 9.5px;
  line-height: 1.4;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.pending-remove {
  position: absolute;
  top: -5px;
  right: -5px;
  z-index: 2;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  padding: 0;
  border: 1px solid #fff;
  border-radius: 50%;
  background: #5f7d9d;
  color: #fff;
  cursor: pointer;
  box-shadow: 0 2px 5px rgba(20, 50, 90, 0.2);
}
.pending-remove:hover {
  background: #d66555;
}
.pending-count {
  align-self: center;
  padding-left: 2px;
  color: #8fa3b8;
  font-size: 10px;
}
.composer-image-hint {
  display: flex;
  align-items: center;
  gap: 4px;
  margin: 5px 2px 0;
  color: #9a7a46;
  font-size: 10px;
  line-height: 1.5;
}
.composer-image-hint .icon {
  flex: none;
}
.composer-footnote {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-top: 6px;
  padding: 0 2px;
  font-size: 9.5px;
  color: #96a8bb;
  line-height: 1.5;
}
.composer-footnote .icon {
  flex: none;
}

/* ============================ 响应式 ============================ */
@media (max-width: 979px) {
  .chat-page {
    grid-template-columns: minmax(0, 1fr);
    gap: 0;
  }
  .conversation-panel {
    position: absolute;
    top: 0;
    left: 0;
    bottom: 0;
    z-index: 31;
    width: min(322px, 88%);
    border-radius: 18px;
    box-shadow: 0 22px 60px rgba(17, 42, 74, 0.28);
    transform: translateX(-106%);
    transition: transform 0.26s var(--ease);
  }
  .conversation-panel.open {
    transform: translateX(0);
  }
  .conv-backdrop {
    position: absolute;
    inset: 0;
    z-index: 30;
    border-radius: 18px;
    background: rgba(17, 38, 66, 0.36);
    backdrop-filter: blur(2px);
    -webkit-backdrop-filter: blur(2px);
    animation: fade-in 0.18s ease;
  }
  .conv-toggle {
    display: inline-flex;
  }
  .conv-close-mobile {
    display: inline-flex;
  }
  .chat-main {
    border-radius: 18px;
  }
  .chat-messages {
    padding: 14px 14px 12px;
  }
  .msg-main {
    max-width: 88%;
  }
  .msg-row-user .msg-main {
    max-width: 84%;
  }
}
@media (max-width: 720px) {
  .chat-toolbar {
    padding: 8px 9px;
    gap: 6px;
  }
  .chat-meta-bar {
    padding: 7px 10px;
  }
  .toolbar-label {
    display: none;
  }
  .toolbar-select-el {
    max-width: 150px;
    height: 31px;
    font-size: 11.5px;
    padding-left: 8px;
  }
  .toolbar-right {
    gap: 5px;
  }
  .chat-toolbar .btn-sm {
    height: 31px;
    padding: 4px 9px;
    font-size: 11.5px;
  }
  .chat-conv-sub {
    max-width: 64vw;
  }
  .retention-hint {
    display: none;
  }
  .chat-messages {
    padding: 12px 10px 10px;
  }
  .msg-row {
    gap: 7px;
  }
  .msg-avatar {
    width: 28px;
    height: 28px;
    border-radius: 9px;
    font-size: 14px;
  }
  .msg-avatar-user {
    font-size: 11px;
  }
  .msg-main {
    max-width: calc(100% - 36px);
  }
  .msg-row-user .msg-main {
    max-width: calc(100% - 36px);
  }
  .msg-bubble {
    padding: 9px 11px;
  }
  .msg-actions {
    margin-left: 0;
  }
  .msg-spacer {
    display: none;
  }
  .chat-composer {
    padding: 7px 9px 9px;
  }
  .composer-hint {
    font-size: 9.5px;
  }
  .composer-footnote {
    font-size: 9px;
  }
  .chat-welcome {
    padding: 16px 6px 10px;
  }
  .welcome-title {
    font-size: 18px;
  }
  .welcome-avatar {
    width: 54px;
    height: 54px;
    font-size: 25px;
    border-radius: 17px;
  }
  .chat-inline-alert {
    margin: 6px 8px 0;
  }
}
@media (max-width: 460px) {
  .composer-hint kbd {
    display: none;
  }
  .composer-hint .hint-sep {
    display: none;
  }
  .composer-hint::before {
    content: 'Enter 发送';
  }
  .composer-hint {
    font-size: 9px;
  }
  .composer-send {
    min-width: 72px;
  }
  .tool-artifacts .artifact-name {
    max-width: 140px;
  }
}

/* 触屏设备上始终显示删除按钮，避免无法删除会话 */
@media (hover: none) {
  .conv-delete {
    opacity: 1;
  }
}
</style>
