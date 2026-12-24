<script setup lang="ts">
/**
 * 模型管理页：
 * - 模型：管理员通过 /api/models/admin 查看全部（含停用）；普通用户通过 /api/models 仅看启用模型；
 *   所有登录用户可“连接测试”；管理员可新增、编辑、设为默认、启停、删除（默认模型禁停禁删）；
 * - MCP 服务：展示服务状态、工具数量与工具清单（参数 Schema 可展开预览）；
 *   管理员可刷新工具发现、启停、新增 HTTP 服务、删除（内置服务不可删）；
 * - 密钥明文不在任何界面出现，只展示 api_key_env 环境变量名与 configured 状态。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import Icon from '../components/Icon.vue'
import EmptyState from '../components/EmptyState.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import ModelFormModal from '../components/ModelFormModal.vue'
import McpFormModal from '../components/McpFormModal.vue'
import {
  deleteMcpServer,
  deleteModel,
  getErrorMessage,
  listAdminModels,
  listMcpServers,
  listModels,
  patchMcpServer,
  patchModel,
  refreshMcpServer,
  testModel,
} from '../api'
import { authState } from '../auth'
import { toast } from '../toast'
import type { McpServer, Model, ModelTestResult } from '../types'
import {
  formatDateTime,
  mcpStatusLabel,
  mcpStatusTone,
  providerLabel,
  providerTone,
} from '../utils'

const isAdmin = computed(() => authState.user?.role === 'platform_admin')

/* ------------------------------ 模型状态 ------------------------------ */

const models = ref<Model[]>([])
const loadingModels = ref(true)
const modelsError = ref('')

interface TestState {
  loading: boolean
  result: ModelTestResult | null
  error: string
}
const testState = reactive<Record<number, TestState>>({})

const modelBusy = ref<{ id: number; action: 'default' | 'active' } | null>(null)
const modelFormOpen = ref(false)
const editingModel = ref<Model | null>(null)
const deleteTarget = ref<Model | null>(null)
const deletingModel = ref(false)

/* ------------------------------ MCP 状态 ------------------------------ */

const servers = ref<McpServer[]>([])
const loadingMcp = ref(true)
const mcpError = ref('')
const mcpBusy = ref<{ id: number; action: 'refresh' | 'toggle' } | null>(null)
const mcpFormOpen = ref(false)
const mcpDeleteTarget = ref<McpServer | null>(null)
const deletingMcp = ref(false)

/* ------------------------------ 其他状态 ------------------------------ */

const refreshing = ref(false)

const stats = computed(() => ({
  models: models.value.length,
  configured: models.value.filter((model) => model.configured).length,
  active: models.value.filter((model) => model.is_active).length,
  mcp: servers.value.length,
  mcpConnected: servers.value.filter((server) => server.status === 'connected' && server.enabled).length,
}))

/* ------------------------------ 加载 ------------------------------ */

async function loadModels(silent = false): Promise<void> {
  if (!silent) loadingModels.value = true
  try {
    // 管理员看全部（含停用）；普通用户仅看启用模型
    models.value = isAdmin.value ? await listAdminModels() : await listModels()
    modelsError.value = ''
  } catch (error) {
    modelsError.value = getErrorMessage(error, '加载模型配置失败，请稍后重试')
    if (!silent) toast.error(modelsError.value)
  } finally {
    loadingModels.value = false
  }
}

async function loadMcp(silent = false): Promise<void> {
  if (!silent) loadingMcp.value = true
  try {
    servers.value = await listMcpServers()
    mcpError.value = ''
  } catch (error) {
    mcpError.value = getErrorMessage(error, '加载 MCP 服务失败，请稍后重试')
    if (!silent) toast.error(mcpError.value)
  } finally {
    loadingMcp.value = false
  }
}

async function refreshAll(): Promise<void> {
  if (refreshing.value) return
  refreshing.value = true
  await Promise.all([loadModels(true), loadMcp(true)])
  refreshing.value = false
}

/* ------------------------------ 工具函数 ------------------------------ */

function isModelBusy(id: number, action?: string): boolean {
  const current = modelBusy.value
  if (!current || current.id !== id) return false
  return action ? current.action === action : true
}

function isMcpBusy(id: number, action?: string): boolean {
  const current = mcpBusy.value
  if (!current || current.id !== id) return false
  return action ? current.action === action : true
}

function isTesting(id: number): boolean {
  return !!testState[id]?.loading
}
function testResult(id: number): ModelTestResult | null {
  return testState[id]?.result ?? null
}
function testError(id: number): string {
  return testState[id]?.error ?? ''
}

function mcpTransportLabel(server: McpServer): string {
  if (server.transport === 'builtin') return '内置'
  if (server.transport === 'http') return 'HTTP'
  return server.transport || '未知'
}

/** MCP 工具参数 Schema 的 JSON 预览文本；空 Schema 返回空串（界面显示“无参数”） */
function schemaText(schema: Record<string, unknown> | null | undefined): string {
  if (!schema || typeof schema !== 'object' || Object.keys(schema).length === 0) return ''
  try {
    return JSON.stringify(schema, null, 2)
  } catch {
    return String(schema)
  }
}

function upsertModel(updated: Model): void {
  const exists = models.value.some((item) => item.id === updated.id)
  if (!exists) {
    models.value.push(updated)
    return
  }
  models.value = models.value.map((item) => {
    if (item.id === updated.id) return updated
    // 新默认模型生效后，其余模型的默认标记会被后端清除
    if (updated.is_default) return { ...item, is_default: false }
    return item
  })
}

function upsertMcp(updated: McpServer): void {
  const index = servers.value.findIndex((item) => item.id === updated.id)
  if (index !== -1) servers.value.splice(index, 1, updated)
  else servers.value.push(updated)
}

/* ------------------------------ 连接测试 ------------------------------ */

async function handleTest(model: Model): Promise<void> {
  if (isTesting(model.id)) return
  testState[model.id] = { loading: true, result: null, error: '' }
  try {
    const result = await testModel(model.id)
    testState[model.id] = { loading: false, result, error: '' }
  } catch (error) {
    const detail = getErrorMessage(error, '连接测试失败，请稍后重试')
    testState[model.id] = { loading: false, result: null, error: detail }
    toast.error(detail)
  }
}

/* ------------------------------ 模型管理操作（管理员） ------------------------------ */

function openCreateModel(): void {
  editingModel.value = null
  modelFormOpen.value = true
}

function openEditModel(model: Model): void {
  if (!isAdmin.value || isModelBusy(model.id)) return
  editingModel.value = model
  modelFormOpen.value = true
}

function closeModelForm(): void {
  modelFormOpen.value = false
  editingModel.value = null
}

function handleModelSaved(updated: Model): void {
  const wasEdit = !!editingModel.value
  closeModelForm()
  upsertModel(updated)
  // 配置变化后旧的连接测试结果不再可靠，清除之
  delete testState[updated.id]
  toast.success(wasEdit ? `模型「${updated.display_name}」已更新` : `模型「${updated.display_name}」已新增`)
  void loadModels(true)
}

async function handleSetDefault(model: Model): Promise<void> {
  if (modelBusy.value || model.is_default || !model.is_active) return
  modelBusy.value = { id: model.id, action: 'default' }
  try {
    const updated = await patchModel(model.id, { is_default: true })
    upsertModel(updated)
    toast.success(`已将「${updated.display_name}」设为默认模型`)
    void loadModels(true)
  } catch (error) {
    toast.error(getErrorMessage(error, '设置默认模型失败，请稍后重试'))
  } finally {
    modelBusy.value = null
  }
}

async function handleToggleActive(model: Model): Promise<void> {
  if (modelBusy.value || model.is_default) return
  modelBusy.value = { id: model.id, action: 'active' }
  try {
    const updated = await patchModel(model.id, { is_active: !model.is_active })
    upsertModel(updated)
    toast.success(
      updated.is_active ? `已启用模型「${updated.display_name}」` : `已停用模型「${updated.display_name}」`,
    )
    void loadModels(true)
  } catch (error) {
    toast.error(getErrorMessage(error, '切换模型启用状态失败，请稍后重试'))
  } finally {
    modelBusy.value = null
  }
}

function askDeleteModel(model: Model): void {
  if (!isAdmin.value || isModelBusy(model.id)) return
  if (model.is_default) {
    toast.warning('默认模型不能删除，请先将其他模型设为默认')
    return
  }
  deleteTarget.value = model
}

function cancelDeleteModel(): void {
  if (deletingModel.value) return
  deleteTarget.value = null
}

async function confirmDeleteModel(): Promise<void> {
  const target = deleteTarget.value
  if (!target || deletingModel.value) return
  deletingModel.value = true
  try {
    await deleteModel(target.id)
    deleteTarget.value = null
    models.value = models.value.filter((item) => item.id !== target.id)
    delete testState[target.id]
    toast.success(`已删除模型「${target.display_name}」`)
    void loadModels(true)
  } catch (error) {
    toast.error(getErrorMessage(error, '删除模型失败，请稍后重试'))
  } finally {
    deletingModel.value = false
  }
}

/* ------------------------------ MCP 操作 ------------------------------ */

function openMcpCreate(): void {
  if (!isAdmin.value) return
  mcpFormOpen.value = true
}

function closeMcpForm(): void {
  mcpFormOpen.value = false
}

function handleMcpSaved(server: McpServer): void {
  closeMcpForm()
  upsertMcp(server)
  if (server.status === 'connected') {
    toast.success(`MCP 服务「${server.name}」已登记，发现 ${server.tools.length} 个工具`)
  } else {
    toast.warning(
      `MCP 服务「${server.name}」已登记，但工具发现失败：${server.last_error || '请稍后在服务卡片重试“刷新工具发现”'}`,
    )
  }
  void loadMcp(true)
}

async function handleMcpRefresh(server: McpServer): Promise<void> {
  if (mcpBusy.value) return
  mcpBusy.value = { id: server.id, action: 'refresh' }
  try {
    const updated = await refreshMcpServer(server.id)
    upsertMcp(updated)
    if (updated.status === 'connected') {
      toast.success(`「${updated.name}」工具发现完成，共 ${updated.tools.length} 个工具`)
    } else {
      toast.warning(
        `「${updated.name}」刷新完成，但连接异常：${updated.last_error || mcpStatusLabel(updated.status)}`,
      )
    }
  } catch (error) {
    toast.error(getErrorMessage(error, '刷新工具发现失败，请稍后重试'))
  } finally {
    mcpBusy.value = null
  }
}

async function handleMcpToggle(server: McpServer): Promise<void> {
  if (mcpBusy.value) return
  mcpBusy.value = { id: server.id, action: 'toggle' }
  const next = !server.enabled
  try {
    const updated = await patchMcpServer(server.id, { enabled: next })
    upsertMcp(updated)
    toast.success(
      next
        ? `已启用 MCP 服务「${updated.name}」，其工具可在智能体编辑页绑定`
        : `已停用 MCP 服务「${updated.name}」，其工具不可再被新绑定`,
    )
  } catch (error) {
    toast.error(getErrorMessage(error, '切换 MCP 服务状态失败，请稍后重试'))
  } finally {
    mcpBusy.value = null
  }
}

function askDeleteMcp(server: McpServer): void {
  if (!isAdmin.value || mcpBusy.value) return
  if (server.is_builtin) {
    toast.warning('内置 MCP 服务随平台提供，不可删除')
    return
  }
  mcpDeleteTarget.value = server
}

function cancelDeleteMcp(): void {
  if (deletingMcp.value) return
  mcpDeleteTarget.value = null
}

async function confirmDeleteMcp(): Promise<void> {
  const target = mcpDeleteTarget.value
  if (!target || deletingMcp.value) return
  deletingMcp.value = true
  try {
    await deleteMcpServer(target.id)
    mcpDeleteTarget.value = null
    servers.value = servers.value.filter((item) => item.id !== target.id)
    toast.success(`已删除 MCP 服务「${target.name}」`)
    void loadMcp(true)
  } catch (error) {
    toast.error(getErrorMessage(error, '删除 MCP 服务失败，请稍后重试'))
  } finally {
    deletingMcp.value = false
  }
}

onMounted(() => {
  void Promise.all([loadModels(), loadMcp()])
})
</script>

<template>
  <div class="models-page">
    <!-- 页面导语与统计 -->
    <div class="page-lead">
      <div class="page-lead-main">
        <p class="lead-text">
          查看模型与 MCP 服务配置。密钥只通过服务端环境变量提供，界面不会读取或展示明文；普通用户可查看启用模型并做连接测试，
          新增、编辑、设为默认、启停、删除以及 MCP 服务管理仅平台管理员可操作。
        </p>
        <div class="lead-stats">
          <span class="stat-chip"><span class="chip-dot tone-blue"></span>{{ isAdmin ? '全部模型' : '启用模型' }} <strong>{{ stats.models }}</strong></span>
          <span class="stat-chip"><span class="chip-dot tone-green"></span>已配置 <strong>{{ stats.configured }}</strong></span>
          <span class="stat-chip"><span class="chip-dot tone-teal"></span>启用 <strong>{{ stats.active }}</strong></span>
          <span class="stat-chip"><span class="chip-dot tone-violet"></span>MCP 服务 <strong>{{ stats.mcp }}</strong></span>
          <span class="stat-chip"><span class="chip-dot tone-amber"></span>已连接 <strong>{{ stats.mcpConnected }}</strong></span>
        </div>
      </div>
      <div class="lead-tools">
        <span class="role-hint" :class="{ admin: isAdmin }">
          <Icon :name="isAdmin ? 'shield' : 'lock'" :size="12" />
          {{ isAdmin ? '管理员视图 · 含停用模型与全部管理操作' : '普通用户视图 · 仅启用模型，可连接测试' }}
        </span>
        <button
          type="button"
          class="btn btn-secondary btn-sm"
          :disabled="refreshing"
          @click="refreshAll"
        >
          <Icon name="refresh" :size="14" :class="{ 'spin-icon': refreshing }" />
          {{ refreshing ? '刷新中…' : '刷新' }}
        </button>
        <button v-if="isAdmin" type="button" class="btn btn-primary btn-sm" @click="openCreateModel">
          <Icon name="plus" :size="15" /> 新增模型
        </button>
      </div>
    </div>

    <!-- ============================ 模型配置 ============================ -->
    <section class="models-section" aria-labelledby="models-section-title">
      <div class="section-head">
        <div>
          <h3 id="models-section-title" class="section-title">
            <span class="section-icon"><Icon name="cpu" :size="16" /></span>
            模型配置
            <span class="section-count">{{ models.length }}</span>
          </h3>
          <p class="section-sub">
            默认模型用于未指定模型的会话；默认模型必须启用且不可删除。未配置密钥的模型在对话页会展示但禁用选择。
            支持图片理解的模型可在对话中发送图片（演示模型 Mock 仅验证图片链路，不识别图片内容）。
          </p>
        </div>
      </div>

      <div v-if="modelsError && models.length > 0" class="alert alert-error section-alert" role="alert">
        <span class="alert-icon"><Icon name="alert" :size="15" /></span>
        <span class="alert-body">{{ modelsError }}</span>
        <button type="button" class="btn btn-sm btn-secondary" @click="loadModels(true)">重新加载</button>
      </div>

      <!-- 模型骨架 -->
      <div v-if="loadingModels" class="models-grid" aria-busy="true" aria-label="正在加载模型配置">
        <div v-for="index in 3" :key="index" class="skeleton-card model-skeleton">
          <div class="skeleton-row">
            <div style="flex: 1">
              <div class="skeleton skeleton-line h-18 w-55"></div>
              <div class="skeleton skeleton-line w-70" style="margin-bottom: 0"></div>
            </div>
            <div class="skeleton skeleton-line h-28" style="width: 96px; margin: 0"></div>
          </div>
          <div class="skeleton skeleton-line h-36 w-100"></div>
          <div class="skeleton skeleton-line w-40" style="margin-bottom: 0"></div>
        </div>
      </div>

      <!-- 模型加载失败 -->
      <div v-else-if="modelsError && models.length === 0" class="card state-card">
        <EmptyState icon="alert" title="模型配置加载失败" :description="modelsError">
          <button type="button" class="btn btn-primary" @click="loadModels()">
            <Icon name="refresh" :size="15" /> 重新加载
          </button>
        </EmptyState>
      </div>

      <!-- 无模型 -->
      <div v-else-if="models.length === 0" class="card state-card">
        <EmptyState
          icon="cpu"
          title="暂无模型配置"
          :description="isAdmin ? '新增一个模型配置后，员工即可在对话页选择使用；密钥请通过服务端环境变量提供。' : '管理员尚未启用任何模型，请联系平台管理员在“模型管理”中配置。'"
        >
          <button v-if="isAdmin" type="button" class="btn btn-primary" @click="openCreateModel">
            <Icon name="plus" :size="15" /> 新增模型
          </button>
        </EmptyState>
      </div>

      <!-- 模型卡片 -->
      <div v-else class="models-grid">
        <article
          v-for="model in models"
          :key="model.id"
          class="model-card"
          :class="{ 'is-default': model.is_default, 'is-disabled': !model.is_active }"
        >
          <div class="model-head">
            <div class="model-head-main">
              <div class="model-title-row">
                <h4 class="model-name" :title="model.display_name">{{ model.display_name }}</h4>
                <span class="badge" :class="`tone-${providerTone(model.provider)}`">
                  {{ providerLabel(model.provider) }}
                </span>
                <span v-if="model.is_default" class="badge tone-amber">
                  <Icon name="star" :size="10" /> 默认
                </span>
                <span v-if="model.is_active" class="badge tone-green"><span class="badge-dot"></span>启用中</span>
                <span v-else class="badge tone-slate">已停用</span>
                <span v-if="model.supports_tools" class="badge tone-blue"><Icon name="layers" :size="10" /> 支持工具</span>
                <span v-if="model.supports_vision" class="badge tone-teal" data-testid="model-vision-badge">
                  <Icon name="eye" :size="10" /> 支持图片理解
                </span>
              </div>
              <div class="model-sub">
                <span class="mono model-id">{{ model.model_name }}</span>
                <span class="sub-sep">·</span>
                <span>范围 <code>{{ model.scope || 'chat' }}</code></span>
                <span class="sub-sep">·</span>
                <span>{{ model.supports_tools ? '可调用已绑定工具' : '不支持工具调用' }}</span>
                <span class="sub-sep">·</span>
                <span>{{ model.supports_vision ? '支持图片理解' : '不支持图片理解' }}</span>
              </div>
            </div>
            <span class="config-chip" :class="model.configured ? 'ok' : 'warn'">
              <Icon :name="model.configured ? 'check' : 'alert'" :size="12" />
              {{ model.configured ? '已配置' : '未配置密钥' }}
            </span>
          </div>

          <div class="model-info-grid">
            <div class="model-info">
              <span class="info-label">服务地址 base_url</span>
              <span class="info-value mono" :title="model.base_url">{{ model.base_url || '（无需地址）' }}</span>
            </div>
            <div class="model-info">
              <span class="info-label">密钥环境变量 api_key_env</span>
              <span class="info-value mono" :title="model.api_key_env">{{ model.api_key_env || '（无需密钥）' }}</span>
            </div>
          </div>

          <div v-if="!model.configured" class="model-warning" role="status">
            <Icon name="alert" :size="14" />
            <span>
              服务端尚未配置密钥：请在 <code>.env</code> 中设置
              <code>{{ model.api_key_env || '对应环境变量' }}</code> 并重启服务；配置完成前该模型在对话页不可选。
            </span>
          </div>

          <!-- 连接测试结果 -->
          <div v-if="isTesting(model.id)" class="test-result testing" role="status">
            <span class="spinner spinner-sm" aria-hidden="true"></span>
            <div class="test-text">
              <strong>正在测试连接与模型可用性…</strong>
              <span>访问模型服务的 /models 接口，请稍候</span>
            </div>
          </div>
          <template v-else>
            <div
              v-if="testResult(model.id)"
              class="test-result"
              :class="testResult(model.id)?.ok ? 'ok' : 'fail'"
              role="status"
            >
              <Icon :name="testResult(model.id)?.ok ? 'check' : 'alert'" :size="14" />
              <div class="test-text">
                <strong>
                  {{ testResult(model.id)?.ok ? '连接成功' : '连接失败' }}
                  <span class="test-latency">· 延迟 {{ testResult(model.id)?.latency_ms ?? 0 }} ms</span>
                </strong>
                <span>{{ testResult(model.id)?.detail || '—' }}</span>
              </div>
            </div>
            <div v-if="testError(model.id)" class="test-result fail" role="alert">
              <Icon name="alert" :size="14" />
              <div class="test-text">
                <strong>测试请求失败</strong>
                <span>{{ testError(model.id) }}</span>
              </div>
            </div>
          </template>

          <div class="model-actions">
            <button
              type="button"
              class="btn btn-secondary btn-sm"
              :disabled="isTesting(model.id)"
              title="请求模型服务的 /models 接口验证地址、密钥与模型名"
              @click="handleTest(model)"
            >
              <span v-if="isTesting(model.id)" class="spinner spinner-sm" aria-hidden="true"></span>
              <Icon v-else name="play" :size="13" />
              {{ isTesting(model.id) ? '测试中…' : '连接测试' }}
            </button>

            <template v-if="isAdmin">
              <button
                type="button"
                class="btn btn-secondary btn-sm"
                :disabled="isModelBusy(model.id) || model.is_default || !model.is_active"
                :title="
                  model.is_default
                    ? '已是默认模型'
                    : !model.is_active
                      ? '停用的模型不能设为默认，请先启用'
                      : '设为默认模型（其他模型的默认标记会被清除）'
                "
                @click="handleSetDefault(model)"
              >
                <span v-if="isModelBusy(model.id, 'default')" class="spinner spinner-sm" aria-hidden="true"></span>
                <Icon v-else name="star" :size="13" />
                {{ isModelBusy(model.id, 'default') ? '设置中…' : model.is_default ? '当前默认' : '设为默认' }}
              </button>
              <button
                type="button"
                class="btn btn-secondary btn-sm"
                :disabled="isModelBusy(model.id) || model.is_default"
                :title="
                  model.is_default
                    ? '默认模型不能停用，请先将其他模型设为默认'
                    : model.is_active
                      ? '停用后对话页不可选择该模型'
                      : '启用该模型'
                "
                @click="handleToggleActive(model)"
              >
                <span v-if="isModelBusy(model.id, 'active')" class="spinner spinner-sm" aria-hidden="true"></span>
                <Icon v-else :name="model.is_active ? 'stop' : 'play'" :size="13" />
                {{ isModelBusy(model.id, 'active') ? '处理中…' : model.is_active ? '停用' : '启用' }}
              </button>
              <button
                type="button"
                class="btn btn-secondary btn-sm"
                :disabled="isModelBusy(model.id)"
                title="编辑模型配置（不修改密钥明文与默认标记）"
                @click="openEditModel(model)"
              >
                <Icon name="edit" :size="13" /> 编辑
              </button>
              <button
                type="button"
                class="btn btn-danger-soft btn-sm"
                :disabled="isModelBusy(model.id) || model.is_default"
                :title="model.is_default ? '默认模型不能删除，请先将其他模型设为默认' : '删除该模型配置'"
                @click="askDeleteModel(model)"
              >
                <Icon name="trash" :size="13" /> 删除
              </button>
            </template>
          </div>
        </article>
      </div>
    </section>

    <!-- ============================ MCP 服务 ============================ -->
    <section class="mcp-section" aria-labelledby="mcp-section-title">
      <div class="section-head">
        <div>
          <h3 id="mcp-section-title" class="section-title">
            <span class="section-icon"><Icon name="plug" :size="16" /></span>
            MCP 服务
            <span class="section-count">{{ servers.length }}</span>
          </h3>
          <p class="section-sub">
            平台作为 MCP 客户端登记并发现工具，工具可在“我的智能体”编辑页绑定。
            {{ isAdmin ? '可刷新工具发现、启停、新增 HTTP 服务或删除非内置服务；认证头只保存在服务端，不会回显。' : 'MCP 服务由平台管理员维护，普通用户可查看工具清单作为绑定参考。' }}
          </p>
        </div>
        <div class="section-actions">
          <button v-if="isAdmin" type="button" class="btn btn-primary btn-sm" @click="openMcpCreate">
            <Icon name="plus" :size="15" /> 新增 HTTP 服务
          </button>
        </div>
      </div>

      <div v-if="mcpError && servers.length > 0" class="alert alert-error section-alert" role="alert">
        <span class="alert-icon"><Icon name="alert" :size="15" /></span>
        <span class="alert-body">{{ mcpError }}</span>
        <button type="button" class="btn btn-sm btn-secondary" @click="loadMcp(true)">重新加载</button>
      </div>

      <!-- MCP 骨架 -->
      <div v-if="loadingMcp" class="mcp-list" aria-busy="true" aria-label="正在加载 MCP 服务">
        <div v-for="index in 2" :key="index" class="skeleton-card mcp-skeleton">
          <div class="skeleton-row">
            <div class="skeleton skeleton-circle" style="width: 40px; height: 40px"></div>
            <div style="flex: 1">
              <div class="skeleton skeleton-line h-18 w-40"></div>
              <div class="skeleton skeleton-line w-70" style="margin-bottom: 0"></div>
            </div>
          </div>
          <div class="skeleton skeleton-line w-100"></div>
        </div>
      </div>

      <!-- MCP 加载失败 -->
      <div v-else-if="mcpError && servers.length === 0" class="card state-card">
        <EmptyState icon="alert" title="MCP 服务加载失败" :description="mcpError">
          <button type="button" class="btn btn-primary" @click="loadMcp()">
            <Icon name="refresh" :size="15" /> 重新加载
          </button>
        </EmptyState>
      </div>

      <!-- 无 MCP 服务 -->
      <div v-else-if="servers.length === 0" class="card state-card">
        <EmptyState
          icon="plug"
          title="还没有登记 MCP 服务"
          description="内置 MCP 演示服务通常随平台初始化；如被清空，管理员可新增 HTTP 服务或重启后端重新初始化。"
        >
          <button v-if="isAdmin" type="button" class="btn btn-primary" @click="openMcpCreate">
            <Icon name="plus" :size="15" /> 新增 HTTP 服务
          </button>
        </EmptyState>
      </div>

      <!-- 服务卡片 -->
      <div v-else class="mcp-list">
        <article
          v-for="server in servers"
          :key="server.id"
          class="mcp-card"
          :class="{ 'is-disabled': !server.enabled, 'is-error': server.status === 'error' }"
        >
          <div class="mcp-head">
            <span class="mcp-icon" :class="`tone-${server.transport === 'builtin' ? 'violet' : 'blue'}`" aria-hidden="true">
              <Icon :name="server.transport === 'builtin' ? 'server' : 'plug'" :size="18" />
            </span>
            <div class="mcp-main">
              <div class="mcp-title-row">
                <h4 class="mcp-name">{{ server.name }}</h4>
                <span class="badge tone-slate">{{ mcpTransportLabel(server) }}</span>
                <span class="badge" :class="`tone-${mcpStatusTone(server.status)}`">
                  <span class="badge-dot"></span>{{ mcpStatusLabel(server.status) }}
                </span>
                <span v-if="!server.enabled" class="badge tone-amber">已停用</span>
                <span v-if="server.is_builtin" class="badge tone-violet"><Icon name="shield" :size="10" /> 内置</span>
              </div>
              <p class="mcp-desc">{{ server.description || '暂无说明' }}</p>
              <div class="mcp-meta">
                <span><Icon name="server" :size="11" /> 版本 {{ server.version || '—' }}</span>
                <span><Icon name="layers" :size="11" /> {{ server.tools.length }} 个工具</span>
                <span v-if="server.last_checked_at">
                  <Icon name="clock" :size="11" /> 最近检查 {{ formatDateTime(server.last_checked_at) }}
                </span>
                <span v-if="server.url" class="mcp-url" :title="server.url">
                  <Icon name="external" :size="11" /> {{ server.url }}
                </span>
              </div>
              <p v-if="server.status === 'error' && server.last_error" class="mcp-error" role="alert">
                <Icon name="alert" :size="13" />
                <span>{{ server.last_error }}</span>
              </p>
            </div>
            <div v-if="isAdmin" class="mcp-actions">
              <button
                type="button"
                class="btn btn-secondary btn-sm"
                :disabled="isMcpBusy(server.id)"
                title="重新执行 initialize / tools/list，更新服务状态与工具清单"
                @click="handleMcpRefresh(server)"
              >
                <span v-if="isMcpBusy(server.id, 'refresh')" class="spinner spinner-sm" aria-hidden="true"></span>
                <Icon v-else name="refresh" :size="13" />
                {{ isMcpBusy(server.id, 'refresh') ? '发现中…' : '刷新工具发现' }}
              </button>
              <button
                type="button"
                class="btn btn-secondary btn-sm"
                :disabled="isMcpBusy(server.id)"
                :title="server.enabled ? '停用后其工具不可再被新绑定' : '启用该服务'"
                @click="handleMcpToggle(server)"
              >
                <span v-if="isMcpBusy(server.id, 'toggle')" class="spinner spinner-sm" aria-hidden="true"></span>
                <Icon v-else :name="server.enabled ? 'stop' : 'play'" :size="13" />
                {{ isMcpBusy(server.id, 'toggle') ? '处理中…' : server.enabled ? '停用' : '启用' }}
              </button>
              <button
                v-if="!server.is_builtin"
                type="button"
                class="btn btn-danger-soft btn-sm"
                :disabled="isMcpBusy(server.id)"
                title="删除该 MCP 服务及其工具绑定"
                @click="askDeleteMcp(server)"
              >
                <Icon name="trash" :size="13" /> 删除
              </button>
              <span v-else class="mcp-builtin-hint" title="内置 MCP 服务随平台提供，不可删除">
                <Icon name="lock" :size="11" /> 内置服务不可删除
              </span>
            </div>
          </div>

          <!-- 工具清单（可展开） -->
          <details v-if="server.tools.length > 0" class="mcp-tools">
            <summary>
              <span class="mcp-tools-title"><Icon name="layers" :size="13" /> 工具清单（{{ server.tools.length }}）</span>
              <span class="mcp-tools-hint">点击展开查看工具名、描述与参数 Schema</span>
            </summary>
            <div class="tool-list">
              <div v-for="tool in server.tools" :key="tool.name" class="tool-item">
                <div class="tool-item-head">
                  <span class="tool-item-name mono">{{ tool.name }}</span>
                  <span class="tool-item-desc">{{ tool.description || '暂无工具说明' }}</span>
                </div>
                <details v-if="schemaText(tool.input_schema)" class="tool-schema">
                  <summary>参数 Schema（JSON 预览）</summary>
                  <pre class="code-panel">{{ schemaText(tool.input_schema) }}</pre>
                </details>
                <span v-else class="tool-no-schema">该工具未声明参数</span>
              </div>
            </div>
          </details>
          <div v-else class="mcp-no-tools">
            <Icon name="info" :size="13" />
            <span>
              暂无工具：{{ server.status === 'error' ? '请检查服务地址与认证头后重试“刷新工具发现”。' : '可点击“刷新工具发现”重新拉取工具清单。' }}
            </span>
          </div>
        </article>
      </div>
    </section>

    <p v-if="!loadingModels && !loadingMcp && (models.length > 0 || servers.length > 0)" class="models-foot-note">
      <Icon name="info" :size="13" />
      连接测试会访问模型服务的 /models 接口；Ollama / 外部服务的网络策略需由 IT 确认。MCP 工具调用与智能体绑定请在“我的智能体”中配置。
    </p>

    <!-- 新增 / 编辑模型弹窗 -->
    <ModelFormModal
      v-if="modelFormOpen"
      :model="editingModel"
      @close="closeModelForm"
      @saved="handleModelSaved"
    />

    <!-- 新增 MCP 服务弹窗 -->
    <McpFormModal
      v-if="mcpFormOpen"
      @close="closeMcpForm"
      @saved="handleMcpSaved"
    />

    <!-- 删除模型确认 -->
    <ConfirmDialog
      :open="!!deleteTarget"
      title="删除模型配置"
      :message="
        deleteTarget
          ? `确定要删除模型「${deleteTarget.display_name}」吗？删除后，使用该模型的会话将回退为未选择模型；默认模型不可删除。`
          : ''
      "
      confirm-text="删除模型"
      tone="danger"
      icon="trash"
      :loading="deletingModel"
      @confirm="confirmDeleteModel"
      @cancel="cancelDeleteModel"
    />

    <!-- 删除 MCP 服务确认 -->
    <ConfirmDialog
      :open="!!mcpDeleteTarget"
      title="删除 MCP 服务"
      :message="
        mcpDeleteTarget
          ? `确定要删除 MCP 服务「${mcpDeleteTarget.name}」吗？已绑定该服务工具的智能体绑定将被移除，此操作不可恢复；内置服务不可删除。`
          : ''
      "
      confirm-text="删除服务"
      tone="danger"
      icon="trash"
      :loading="deletingMcp"
      @confirm="confirmDeleteMcp"
      @cancel="cancelDeleteMcp"
    />
  </div>
</template>

<style scoped>
.models-page {
  padding-bottom: 8px;
}
.role-hint {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 10px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.78);
  border: 1px solid var(--line);
  font-size: 11px;
  color: #6c849d;
  line-height: 1.6;
  white-space: nowrap;
}
.role-hint.admin {
  color: #2b63a5;
  background: #edf6ff;
  border-color: #cfe4fa;
}
.spin-icon {
  animation: spin 0.8s linear infinite;
}
.section-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 20px;
  height: 19px;
  padding: 0 6px;
  border-radius: 999px;
  background: #eef5fd;
  color: #65819e;
  font-size: 10px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}
.models-section,
.mcp-section {
  margin-bottom: 26px;
}
.section-alert {
  margin-bottom: 12px;
}
.section-alert .btn {
  flex: none;
  align-self: center;
}
.state-card {
  padding: 8px;
  border-style: dashed;
  background: rgba(255, 255, 255, 0.72);
  box-shadow: none;
}

/* ------------------------------ 模型卡片 ------------------------------ */
.models-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(430px, 1fr));
  gap: 13px;
}
.model-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 15px 16px 13px;
  background: #fff;
  border: 1px solid var(--line);
  border-radius: 17px;
  box-shadow: var(--shadow-card);
  transition: border-color 0.18s ease, box-shadow 0.18s ease, transform 0.18s var(--ease);
}
.model-card:hover {
  transform: translateY(-2px);
  border-color: #c3ddf6;
  box-shadow: 0 14px 34px rgba(48, 92, 146, 0.11), 0 3px 8px rgba(48, 92, 146, 0.04);
}
.model-card.is-default {
  border-color: #ecd9b9;
  background: linear-gradient(180deg, #fffefa 0%, #ffffff 46%);
}
.model-card.is-disabled {
  background: linear-gradient(180deg, #fcfdff, #f8fafc);
  border-style: dashed;
}
.model-card.is-disabled .model-name {
  color: #63788e;
}
.model-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}
.model-head-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.model-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
}
.model-name {
  font-size: 15px;
  font-weight: 700;
  color: var(--ink-strong);
  letter-spacing: -0.01em;
  line-height: 1.4;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}
.model-title-row .badge {
  font-size: 10px;
}
.model-sub {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  font-size: 10.5px;
  color: #7f96ae;
  line-height: 1.55;
}
.model-id {
  font-size: 10.5px;
  color: #4f6d8b;
  background: #f2f7fc;
  border: 1px solid #e7f0f9;
  padding: 0 5px;
  border-radius: 5px;
  line-height: 1.7;
}
.model-sub code {
  padding: 0 4px;
  border-radius: 4px;
  background: #f2f7fc;
  font-family: var(--font-mono);
  font-size: 10px;
  color: #4f6d8b;
}
.sub-sep {
  color: #bccada;
}
.config-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: none;
  padding: 4px 8px;
  border-radius: 9px;
  font-size: 10.5px;
  font-weight: 650;
  line-height: 1.5;
  white-space: nowrap;
  border: 1px solid transparent;
}
.config-chip.ok {
  color: #177a57;
  background: #edfbf5;
  border-color: #cdeee0;
}
.config-chip.warn {
  color: #9a6817;
  background: #fff8ec;
  border-color: #f4e2c0;
}
.model-info-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr);
  gap: 7px;
}
.model-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  padding: 7px 9px;
  border-radius: 10px;
  background: #f9fcff;
  border: 1px solid #edf4fb;
}
.info-label {
  font-size: 9.5px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: #8a9eb4;
  line-height: 1.5;
}
.info-value {
  font-size: 11px;
  color: #3d5b79;
  line-height: 1.55;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.model-warning {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 7px 9px;
  border-radius: 10px;
  background: #fff9ee;
  border: 1px solid #f6e5c2;
  color: #8f601b;
  font-size: 10.5px;
  line-height: 1.65;
}
.model-warning .icon {
  margin-top: 2px;
  flex: none;
}
.model-warning code {
  padding: 0 4px;
  border-radius: 4px;
  background: rgba(185, 120, 26, 0.1);
  font-family: var(--font-mono);
  font-size: 0.95em;
}
.test-result {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  padding: 8px 10px;
  border-radius: 11px;
  border: 1px solid #e5eef8;
  background: #f8fbff;
  color: #3f5f7e;
  font-size: 11px;
  line-height: 1.6;
}
.test-result .icon {
  margin-top: 2px;
  flex: none;
}
.test-result.testing {
  align-items: center;
  color: #537594;
}
.test-result.ok {
  background: #f3fcf8;
  border-color: #cdeee0;
  color: #216f55;
}
.test-result.fail {
  background: #fff7f7;
  border-color: #f5d9d7;
  color: #a13a3a;
}
.test-text {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
  line-height: 1.6;
}
.test-text strong {
  font-size: 11.5px;
  font-weight: 650;
}
.test-latency {
  font-weight: 500;
  opacity: 0.82;
}
.test-text span {
  font-size: 10.5px;
  word-break: break-word;
  opacity: 0.92;
}
.model-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: auto;
  padding-top: 9px;
  border-top: 1px dashed #e8f0f9;
}
.model-actions .btn-sm {
  padding: 5px 9px;
  font-size: 11.5px;
  border-radius: 8px;
  gap: 4px;
}
.model-skeleton {
  min-height: 180px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

/* ------------------------------ MCP 卡片 ------------------------------ */
.mcp-list {
  display: flex;
  flex-direction: column;
  gap: 11px;
}
.mcp-card {
  display: flex;
  flex-direction: column;
  gap: 9px;
  padding: 15px 16px 13px;
  background: #fff;
  border: 1px solid var(--line);
  border-radius: 17px;
  box-shadow: var(--shadow-card);
  transition: border-color 0.18s ease, box-shadow 0.18s ease;
}
.mcp-card:hover {
  border-color: #c3ddf6;
  box-shadow: 0 14px 34px rgba(48, 92, 146, 0.1), 0 3px 8px rgba(48, 92, 146, 0.04);
}
.mcp-card.is-disabled {
  background: linear-gradient(180deg, #fcfdff, #f8fafc);
  border-style: dashed;
}
.mcp-card.is-error {
  border-color: #f0d4d2;
}
.mcp-head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  flex-wrap: wrap;
}
.mcp-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  flex: none;
  border-radius: 12px;
  background: var(--tone-bg, var(--blue-soft));
  color: var(--tone-fg, var(--blue-700));
  border: 1px solid var(--tone-line, var(--blue-line));
  box-shadow: 0 4px 10px rgba(48, 92, 146, 0.07);
}
.mcp-main {
  flex: 1;
  min-width: 240px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.mcp-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
}
.mcp-name {
  font-size: 14.5px;
  font-weight: 700;
  color: var(--ink-strong);
  letter-spacing: -0.01em;
  line-height: 1.4;
}
.mcp-title-row .badge {
  font-size: 10px;
}
.mcp-desc {
  font-size: 12px;
  line-height: 1.65;
  color: #627b95;
  word-break: break-word;
}
.mcp-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 3px 11px;
  font-size: 10px;
  color: #8a9eb4;
  line-height: 1.55;
}
.mcp-meta span {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  min-width: 0;
}
.mcp-url {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: #7289a1;
}
.mcp-error {
  display: flex;
  align-items: flex-start;
  gap: 5px;
  padding: 6px 8px;
  border-radius: 9px;
  background: #fff7f7;
  border: 1px solid #f5d9d7;
  color: #a13a3a;
  font-size: 10.5px;
  line-height: 1.6;
  word-break: break-word;
}
.mcp-error .icon {
  margin-top: 1px;
  flex: none;
}
.mcp-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  margin-left: auto;
  align-self: flex-start;
}
.mcp-actions .btn-sm {
  padding: 5px 9px;
  font-size: 11.5px;
  border-radius: 8px;
  gap: 4px;
}
.mcp-builtin-hint {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 7px;
  border-radius: 7px;
  background: #f6f8fb;
  border: 1px dashed #dfe8f2;
  font-size: 10px;
  color: #90a1b4;
  white-space: nowrap;
}
.mcp-tools {
  border-radius: 12px;
  border: 1px solid #e9f1fa;
  background: #fbfdff;
  overflow: hidden;
}
.mcp-tools summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  padding: 8px 11px;
  cursor: pointer;
  list-style: none;
  user-select: none;
}
.mcp-tools summary::-webkit-details-marker {
  display: none;
}
.mcp-tools-title {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11.5px;
  font-weight: 650;
  color: #365676;
}
.mcp-tools-title::before {
  content: '▸';
  display: inline-block;
  color: #7d9bb9;
  transition: transform 0.15s ease;
  font-weight: 400;
}
.mcp-tools[open] .mcp-tools-title::before {
  transform: rotate(90deg);
}
.mcp-tools-hint {
  font-size: 10px;
  color: #93a6ba;
}
.tool-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 0 9px 9px;
}
.tool-item {
  padding: 8px 9px;
  border-radius: 10px;
  background: #fff;
  border: 1px solid #eaf1f9;
}
.tool-item-head {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 8px;
  line-height: 1.55;
}
.tool-item-name {
  font-size: 11px;
  font-weight: 650;
  color: #2f5782;
  background: #eef6ff;
  border: 1px solid #deecfa;
  padding: 0 5px;
  border-radius: 5px;
  line-height: 1.7;
}
.tool-item-desc {
  flex: 1;
  min-width: 160px;
  font-size: 11px;
  color: #647d97;
  line-height: 1.6;
}
.tool-schema {
  margin-top: 6px;
  border-radius: 8px;
  border: 1px solid #edf3fa;
  background: #fbfdff;
  overflow: hidden;
}
.tool-schema summary {
  padding: 4px 8px;
  font-size: 10px;
  font-weight: 550;
  color: #5d7894;
  cursor: pointer;
  list-style: none;
}
.tool-schema summary::-webkit-details-marker {
  display: none;
}
.tool-schema summary::before {
  content: '▸';
  display: inline-block;
  margin-right: 4px;
  color: #85a0bb;
  transition: transform 0.15s ease;
}
.tool-schema[open] summary::before {
  transform: rotate(90deg);
}
.tool-schema .code-panel {
  margin: 0;
  border: 0;
  border-top: 1px solid #eef3f9;
  border-radius: 0;
  max-height: 190px;
  font-size: 10.5px;
}
.tool-no-schema {
  display: inline-block;
  margin-top: 4px;
  font-size: 10px;
  color: #9aabbe;
}
.mcp-no-tools {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 7px 9px;
  border-radius: 9px;
  background: #fafcff;
  border: 1px dashed #dfeaf6;
  font-size: 10.5px;
  color: #8a9eb4;
  line-height: 1.6;
}
.mcp-skeleton {
  min-height: 120px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.models-foot-note {
  display: flex;
  align-items: flex-start;
  justify-content: center;
  gap: 5px;
  margin-top: 6px;
  font-size: 11px;
  color: #93a6ba;
  line-height: 1.6;
  text-align: center;
}
.models-foot-note .icon {
  margin-top: 2px;
  flex: none;
}

@media (max-width: 1080px) {
  .models-grid {
    grid-template-columns: repeat(auto-fill, minmax(360px, 1fr));
  }
}
@media (max-width: 720px) {
  .models-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: 11px;
  }
  .model-card,
  .mcp-card {
    padding: 12px 11px 11px;
    border-radius: 15px;
  }
  .model-info-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .mcp-main {
    min-width: 0;
    flex-basis: calc(100% - 50px);
  }
  .mcp-actions {
    width: 100%;
    margin-left: 0;
  }
  .mcp-tools-hint {
    display: none;
  }
  .role-hint {
    white-space: normal;
  }
}
</style>
