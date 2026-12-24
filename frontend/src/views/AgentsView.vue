<script setup lang="ts">
/**
 * 我的智能体：
 * - 列表展示状态（公开/私有、启用/停用、版本、技能与 MCP 徽标）；
 * - 新建 / 编辑（AgentFormModal，包含技能与 MCP 绑定、提示词字数统计）；
 * - 导入 Markdown（preview → 可编辑预览 → POST 保存，导入不授予技能权限、默认私有）；
 * - 复制、启用/停用、公开/私有切换（PATCH）、版本历史与回滚；
 * - 页面操作按钮（导入/新建/刷新）位于导语区，避免跨组件 Teleport 带来的运行时异常。
 */
import { computed, onMounted, ref } from 'vue'
import Icon from '../components/Icon.vue'
import EmptyState from '../components/EmptyState.vue'
import AgentFormModal from '../components/AgentFormModal.vue'
import VersionHistoryModal from '../components/VersionHistoryModal.vue'
import {
  duplicateAgent,
  getErrorMessage,
  listAgentVersions,
  listAgents,
  normalizeAgentVersion,
  patchAgent,
  previewAgentImport,
  rollbackAgent,
} from '../api'
import { toast } from '../toast'
import type { Agent, AgentImportPreview, VersionEntry } from '../types'
import { categoryTone, formatDateTime, formatRelativeTime } from '../utils'

const agents = ref<Agent[]>([])
const loading = ref(true)
const refreshing = ref(false)
const errorText = ref('')
const importing = ref(false)

/* 新建 / 编辑 / 导入弹窗 */
const formOpen = ref(false)
const editingAgent = ref<Agent | null>(null)
const importPreview = ref<AgentImportPreview | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)

/* 行内操作 busy 状态（同一时间只允许一个行内操作） */
const busy = ref<{ id: number; action: 'active' | 'public' | 'duplicate' } | null>(null)

/* 版本历史 */
const historyOpen = ref(false)
const historyAgent = ref<Agent | null>(null)
const versions = ref<VersionEntry[]>([])
const versionsLoading = ref(false)
const versionsError = ref('')
const rollingBack = ref(false)

const stats = computed(() => {
  const total = agents.value.length
  const published = agents.value.filter((agent) => agent.is_public).length
  const active = agents.value.filter((agent) => agent.is_active).length
  return { total, published, active, private: total - published, inactive: total - active }
})

function isBusy(id: number, action?: string): boolean {
  const current = busy.value
  if (!current || current.id !== id) return false
  return action ? current.action === action : true
}

function ownerInitial(name: string): string {
  return (name || '?').trim().slice(0, 1).toUpperCase()
}

/* ------------------------------ 加载 ------------------------------ */

async function loadAgents(silent = false): Promise<void> {
  if (!silent && agents.value.length === 0) loading.value = true
  if (silent) refreshing.value = true
  if (!silent) errorText.value = ''
  try {
    const data = await listAgents('mine')
    agents.value = data
    errorText.value = ''
  } catch (error) {
    errorText.value = getErrorMessage(error, '加载我的智能体失败，请稍后重试')
    if (!silent) toast.error(errorText.value)
  } finally {
    loading.value = false
    refreshing.value = false
  }
}

async function reloadSilently(): Promise<void> {
  refreshing.value = true
  try {
    const data = await listAgents('mine')
    agents.value = data
    errorText.value = ''
  } catch {
    /* 静默刷新失败保留现有列表；下次操作/手动刷新再试 */
  } finally {
    refreshing.value = false
  }
}

/* ------------------------------ 新建 / 编辑 / 导入 ------------------------------ */

function openCreate(): void {
  editingAgent.value = null
  importPreview.value = null
  formOpen.value = true
}

function openEdit(agent: Agent): void {
  editingAgent.value = agent
  importPreview.value = null
  formOpen.value = true
}

function closeForm(): void {
  formOpen.value = false
  editingAgent.value = null
  importPreview.value = null
}

function triggerImport(): void {
  if (importing.value) return
  fileInput.value?.click()
}

async function handleImportFile(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  // 立即清空，允许再次选择同一个文件
  input.value = ''
  if (!file) return
  const lower = file.name.toLowerCase()
  if (!lower.endsWith('.md') && !lower.endsWith('.markdown')) {
    toast.warning('仅支持 .md / .markdown 文件')
    return
  }
  if (file.size > 1024 * 1024) {
    toast.warning('Markdown 文件不能超过 1MB')
    return
  }
  importing.value = true
  try {
    const preview = await previewAgentImport(file)
    editingAgent.value = null
    importPreview.value = preview
    formOpen.value = true
    toast.info(`已解析「${file.name}」，请核对名称、说明与提示词后保存`)
  } catch (error) {
    toast.error(getErrorMessage(error, '解析 Markdown 失败，请检查文件内容后重试'))
  } finally {
    importing.value = false
  }
}

async function handleSaved(agent: Agent): Promise<void> {
  const wasEdit = !!editingAgent.value
  const wasImport = !!importPreview.value
  formOpen.value = false
  editingAgent.value = null
  importPreview.value = null
  if (wasEdit) {
    const index = agents.value.findIndex((item) => item.id === agent.id)
    if (index !== -1) agents.value.splice(index, 1, agent)
    else agents.value.unshift(agent)
  } else {
    agents.value = [agent, ...agents.value.filter((item) => item.id !== agent.id)]
  }
  if (wasImport) {
    toast.success('已导入并保存为智能体（默认私有，未绑定任何技能）')
  } else if (wasEdit) {
    toast.success('智能体已更新')
  } else {
    toast.success('智能体已创建')
  }
  // 静默刷新以同步后端排序与版本信息
  void reloadSilently()
}

/* ------------------------------ 行内操作 ------------------------------ */

async function handleToggleActive(agent: Agent): Promise<void> {
  if (busy.value) return
  busy.value = { id: agent.id, action: 'active' }
  const next = !agent.is_active
  try {
    const updated = await patchAgent(agent.id, { is_active: next })
    const index = agents.value.findIndex((item) => item.id === agent.id)
    if (index !== -1) agents.value.splice(index, 1, updated)
    if (!next) {
      toast.success(
        updated.is_public
          ? `已停用「${updated.name}」，广场将不再展示该智能体`
          : `已停用「${updated.name}」`,
      )
    } else {
      toast.success(
        updated.is_public
          ? `已启用「${updated.name}」，并已在广场展示`
          : `已启用「${updated.name}」`,
      )
    }
  } catch (error) {
    toast.error(getErrorMessage(error, '切换启用状态失败，请稍后重试'))
  } finally {
    busy.value = null
  }
}

async function handleTogglePublic(agent: Agent): Promise<void> {
  if (busy.value) return
  busy.value = { id: agent.id, action: 'public' }
  const next = !agent.is_public
  try {
    const updated = await patchAgent(agent.id, { is_public: next })
    const index = agents.value.findIndex((item) => item.id === agent.id)
    if (index !== -1) agents.value.splice(index, 1, updated)
    if (next) {
      toast.success(
        updated.is_active
          ? `「${updated.name}」已设为公开，将在智能体广场展示`
          : `「${updated.name}」已设为公开；启用后将在广场展示`,
      )
    } else {
      toast.success(`「${updated.name}」已设为私有，不再在广场展示`)
    }
  } catch (error) {
    toast.error(getErrorMessage(error, '切换公开状态失败，请稍后重试'))
  } finally {
    busy.value = null
  }
}

async function handleDuplicate(agent: Agent): Promise<void> {
  if (busy.value) return
  busy.value = { id: agent.id, action: 'duplicate' }
  try {
    const copy = await duplicateAgent(agent.id)
    agents.value = [copy, ...agents.value.filter((item) => item.id !== copy.id)]
    toast.success(`已复制为私有副本「${copy.name}」`)
    void reloadSilently()
  } catch (error) {
    toast.error(getErrorMessage(error, '复制智能体失败，请稍后重试'))
  } finally {
    busy.value = null
  }
}

/* ------------------------------ 版本历史 ------------------------------ */

async function loadVersions(): Promise<void> {
  const agent = historyAgent.value
  if (!agent) return
  versionsLoading.value = true
  versionsError.value = ''
  try {
    const data = await listAgentVersions(agent.id)
    versions.value = data.map((item) => normalizeAgentVersion(item, agent.current_version_id))
  } catch (error) {
    versionsError.value = getErrorMessage(error, '加载版本历史失败，请稍后重试')
  } finally {
    versionsLoading.value = false
  }
}

async function openHistory(agent: Agent): Promise<void> {
  if (busy.value) return
  historyAgent.value = agent
  historyOpen.value = true
  versions.value = []
  versionsError.value = ''
  await loadVersions()
}

function closeHistory(): void {
  if (rollingBack.value) return
  historyOpen.value = false
  historyAgent.value = null
  versions.value = []
  versionsError.value = ''
}

async function handleRollback(versionId: number): Promise<void> {
  const agent = historyAgent.value
  if (!agent || rollingBack.value) return
  const targetLabel = versions.value.find((item) => item.id === versionId)?.version || ''
  rollingBack.value = true
  try {
    const updated = await rollbackAgent(agent.id, versionId)
    const index = agents.value.findIndex((item) => item.id === updated.id)
    if (index !== -1) agents.value.splice(index, 1, updated)
    historyAgent.value = updated
    toast.success(targetLabel ? `已回滚到版本 ${targetLabel}` : '已回滚到所选历史版本')
    await loadVersions()
    void reloadSilently()
  } catch (error) {
    toast.error(getErrorMessage(error, '回滚失败，请稍后重试'))
  } finally {
    rollingBack.value = false
  }
}

onMounted(() => {
  void loadAgents()
})
</script>

<template>
  <div class="agents-page">
    <!-- 隐藏的 Markdown 文件选择器 -->
    <input
      ref="fileInput"
      class="sr-only"
      type="file"
      accept=".md,.markdown,text/markdown"
      tabindex="-1"
      aria-hidden="true"
      @change="handleImportFile"
    />

    <!-- 页面导语与统计 -->
    <div class="page-lead">
      <div class="page-lead-main">
        <p class="lead-text">
          创建并管理你自己的智能体：设置提示词、绑定已发布技能与 MCP 工具，随时查看版本历史、复制、启停或公开到智能体广场。
          导入 Markdown 只会解析为说明与提示词，<strong>不会授予任何技能权限</strong>。
        </p>
        <div class="lead-stats">
          <span class="stat-chip"><span class="chip-dot tone-blue"></span>全部 <strong>{{ stats.total }}</strong></span>
          <span class="stat-chip"><span class="chip-dot tone-green"></span>公开 <strong>{{ stats.published }}</strong></span>
          <span class="stat-chip"><span class="chip-dot tone-teal"></span>启用 <strong>{{ stats.active }}</strong></span>
          <span class="stat-chip"><span class="chip-dot tone-slate"></span>私有 <strong>{{ stats.private }}</strong></span>
        </div>
      </div>
      <div class="lead-tools">
        <button
          type="button"
          class="btn btn-secondary btn-sm"
          :disabled="refreshing || loading"
          @click="loadAgents(true)"
        >
          <Icon name="refresh" :size="14" :class="{ 'spin-icon': refreshing }" />
          {{ refreshing ? '刷新中…' : '刷新' }}
        </button>
        <button
          type="button"
          class="btn btn-secondary btn-sm"
          :disabled="importing"
          title="上传 Markdown，解析名称/说明/提示词后保存为智能体"
          @click="triggerImport"
        >
          <span v-if="importing" class="spinner spinner-sm" aria-hidden="true"></span>
          <Icon v-else name="upload" :size="15" />
          {{ importing ? '解析中…' : '导入 Markdown' }}
        </button>
        <button type="button" class="btn btn-primary btn-sm" @click="openCreate">
          <Icon name="plus" :size="15" /> 新建智能体
        </button>
      </div>
    </div>

    <!-- 刷新失败但已有数据 -->
    <div v-if="errorText && agents.length > 0" class="alert alert-error agents-alert" role="alert">
      <span class="alert-icon"><Icon name="alert" :size="16" /></span>
      <span class="alert-body">{{ errorText }}</span>
      <button type="button" class="btn btn-sm btn-secondary" @click="loadAgents(true)">重新加载</button>
    </div>

    <!-- 首次加载骨架 -->
    <div v-if="loading" class="agents-grid" aria-busy="true" aria-label="正在加载我的智能体">
      <div v-for="index in 4" :key="index" class="skeleton-card manage-skeleton">
        <div class="skeleton-row">
          <div class="skeleton skeleton-circle" style="width: 46px; height: 46px"></div>
          <div style="flex: 1">
            <div class="skeleton skeleton-line h-18 w-55"></div>
            <div class="skeleton skeleton-line w-40" style="margin-bottom: 0"></div>
          </div>
        </div>
        <div class="skeleton skeleton-line w-100"></div>
        <div class="skeleton skeleton-line w-85"></div>
        <div class="skeleton skeleton-line w-70"></div>
        <div class="skeleton skeleton-line h-28 w-100" style="margin: 10px 0 0"></div>
      </div>
    </div>

    <!-- 首次加载失败 -->
    <div v-else-if="errorText && agents.length === 0" class="card state-card">
      <EmptyState icon="alert" title="我的智能体加载失败" :description="errorText">
        <button type="button" class="btn btn-primary" @click="loadAgents()">
          <Icon name="refresh" :size="15" /> 重新加载
        </button>
      </EmptyState>
    </div>

    <!-- 空状态 -->
    <div v-else-if="agents.length === 0" class="card state-card">
      <EmptyState
        icon="bot"
        title="还没有属于你的智能体"
        description="从零创建一个智能体，或导入现成的 Markdown 提示词。保存后即可在“对话工作台”中选择使用，也可以公开到广场与同事分享。"
      >
        <button type="button" class="btn btn-primary" @click="openCreate">
          <Icon name="plus" :size="15" /> 新建智能体
        </button>
        <button type="button" class="btn btn-secondary" :disabled="importing" @click="triggerImport">
          <span v-if="importing" class="spinner spinner-sm" aria-hidden="true"></span>
          <Icon v-else name="upload" :size="15" /> 导入 Markdown
        </button>
      </EmptyState>
    </div>

    <!-- 智能体卡片 -->
    <div v-else class="agents-grid">
      <article
        v-for="agent in agents"
        :key="agent.id"
        class="agent-manage-card"
        :class="{ 'is-inactive': !agent.is_active }"
      >
        <div class="manage-head">
          <span
            class="manage-avatar"
            :class="`tone-${categoryTone(agent.category)}`"
            aria-hidden="true"
          >
            {{ agent.icon || '✦' }}
          </span>
          <div class="manage-title">
            <div class="manage-name-row">
              <h3 class="manage-name" :title="agent.name">{{ agent.name }}</h3>
              <span class="badge tone-blue">v{{ agent.version || 'v1' }}</span>
            </div>
            <div class="manage-badges">
              <span class="badge" :class="agent.is_public ? 'tone-green' : 'tone-slate'">
                <Icon :name="agent.is_public ? 'sparkles' : 'lock'" :size="11" />
                {{ agent.is_public ? '公开' : '私有' }}
              </span>
              <span class="badge" :class="agent.is_active ? 'tone-blue' : 'tone-amber'">
                <span class="badge-dot"></span>{{ agent.is_active ? '启用中' : '已停用' }}
              </span>
              <span class="badge" :class="`tone-${categoryTone(agent.category)}`">
                {{ agent.category || '未分类' }}
              </span>
            </div>
          </div>
        </div>

        <p class="manage-desc clamp-2" :title="agent.description">
          {{ agent.description || '暂无说明，点击“编辑”补充智能体用途。' }}
        </p>

        <div class="manage-bindings">
          <div class="binding-row">
            <span class="binding-label"><Icon name="layers" :size="12" /> 技能</span>
            <div class="binding-chips">
              <template v-if="agent.skills.length > 0">
                <span
                  v-for="skill in agent.skills"
                  :key="`skill-${skill.id}`"
                  class="binding-chip skill-chip"
                  :title="`技能：${skill.name}`"
                >
                  {{ skill.name }}
                </span>
              </template>
              <span v-else class="binding-empty">未绑定技能</span>
            </div>
          </div>
          <div class="binding-row">
            <span class="binding-label"><Icon name="plug" :size="12" /> MCP</span>
            <div class="binding-chips">
              <template v-if="agent.mcp_tools.length > 0">
                <span
                  v-for="tool in agent.mcp_tools"
                  :key="`tool-${tool.server_id}-${tool.tool_name}`"
                  class="binding-chip mcp-chip"
                  :title="`MCP 工具：${tool.server_name} · ${tool.tool_name}`"
                >
                  {{ tool.tool_name }}
                </span>
              </template>
              <span v-else class="binding-empty">未绑定工具</span>
            </div>
          </div>
        </div>

        <div class="manage-foot">
          <div class="manage-meta-row">
            <span class="manage-owner">
              <span class="owner-mini">{{ ownerInitial(agent.owner_name) }}</span>
              {{ agent.owner_name || '我' }}
            </span>
            <span class="manage-updated" :title="`最近更新：${formatDateTime(agent.updated_at)}`">
              <Icon name="clock" :size="11" /> 更新于 {{ formatRelativeTime(agent.updated_at) }}
            </span>
          </div>
          <div class="manage-actions">
            <button
              type="button"
              class="btn btn-soft btn-sm"
              :disabled="isBusy(agent.id)"
              @click="openEdit(agent)"
            >
              <Icon name="edit" :size="13" /> 编辑
            </button>
            <button
              type="button"
              class="btn btn-secondary btn-sm"
              :disabled="isBusy(agent.id)"
              @click="openHistory(agent)"
            >
              <Icon name="history" :size="13" /> 版本历史
            </button>
            <button
              type="button"
              class="btn btn-secondary btn-sm"
              :disabled="isBusy(agent.id)"
              :title="`复制为我的私有副本`"
              @click="handleDuplicate(agent)"
            >
              <span v-if="isBusy(agent.id, 'duplicate')" class="spinner spinner-sm" aria-hidden="true"></span>
              <Icon v-else name="copy" :size="13" />
              {{ isBusy(agent.id, 'duplicate') ? '复制中…' : '复制' }}
            </button>
            <button
              type="button"
              class="btn btn-secondary btn-sm"
              :disabled="isBusy(agent.id)"
              @click="handleToggleActive(agent)"
            >
              <span v-if="isBusy(agent.id, 'active')" class="spinner spinner-sm" aria-hidden="true"></span>
              <Icon v-else :name="agent.is_active ? 'stop' : 'play'" :size="13" />
              {{ isBusy(agent.id, 'active') ? '处理中…' : agent.is_active ? '停用' : '启用' }}
            </button>
            <button
              type="button"
              class="btn btn-secondary btn-sm"
              :disabled="isBusy(agent.id)"
              :title="agent.is_public ? '设为私有后不再在广场展示' : '设为公开后将在广场展示（需处于启用状态）'"
              @click="handleTogglePublic(agent)"
            >
              <span v-if="isBusy(agent.id, 'public')" class="spinner spinner-sm" aria-hidden="true"></span>
              <Icon v-else :name="agent.is_public ? 'lock' : 'sparkles'" :size="13" />
              {{ isBusy(agent.id, 'public') ? '处理中…' : agent.is_public ? '设为私有' : '设为公开' }}
            </button>
          </div>
        </div>
      </article>
    </div>

    <p v-if="!loading && agents.length > 0" class="agents-foot-note">
      <Icon name="info" :size="13" />
      停用后的智能体不会出现在广场，也无法用于新建会话；已有会话仍可继续查看。私有智能体仅在“我的智能体”中可见。
    </p>

    <!-- 新建 / 编辑 / 导入弹窗 -->
    <AgentFormModal
      v-if="formOpen"
      :agent="editingAgent"
      :import-preview="importPreview"
      @close="closeForm"
      @saved="handleSaved"
    />

    <!-- 版本历史弹窗 -->
    <VersionHistoryModal
      v-if="historyOpen && historyAgent"
      :title="`版本历史 · ${historyAgent.name}`"
      subtitle="回滚会将智能体切换为所选历史版本；后续对话将使用回滚后的提示词与说明，历史版本记录仍会保留。"
      :versions="versions"
      :loading="versionsLoading"
      :error="versionsError"
      :can-rollback="true"
      :rollback-loading="rollingBack"
      @close="closeHistory"
      @retry="loadVersions"
      @rollback="handleRollback"
    />
  </div>
</template>

<style scoped>
.agents-page {
  padding-bottom: 8px;
}
.agents-alert {
  margin-bottom: 14px;
}
.agents-alert .btn {
  flex: none;
  align-self: center;
}
.state-card {
  padding: 8px;
  border-style: dashed;
  background: rgba(255, 255, 255, 0.72);
  box-shadow: none;
}
.spin-icon {
  animation: spin 0.8s linear infinite;
}
.agents-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(360px, 1fr));
  gap: 16px;
}
.agent-manage-card {
  display: flex;
  flex-direction: column;
  gap: 11px;
  padding: 18px 18px 15px;
  background: #fff;
  border: 1px solid var(--line);
  border-radius: 19px;
  box-shadow: var(--shadow-card);
  transition: transform 0.18s var(--ease), box-shadow 0.18s ease, border-color 0.18s ease;
}
.agent-manage-card:hover {
  transform: translateY(-2px);
  border-color: #c3ddf6;
  box-shadow: 0 16px 38px rgba(48, 92, 146, 0.12), 0 4px 10px rgba(48, 92, 146, 0.05);
}
.agent-manage-card.is-inactive {
  background: linear-gradient(180deg, #fcfdff, #f8fafc);
}
.agent-manage-card.is-inactive .manage-avatar,
.agent-manage-card.is-inactive .manage-name {
  opacity: 0.82;
}
.manage-head {
  display: flex;
  align-items: flex-start;
  gap: 11px;
}
.manage-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 46px;
  height: 46px;
  flex: none;
  border-radius: 14px;
  font-family: var(--font-symbol);
  font-size: 22px;
  line-height: 1;
  color: var(--tone-fg, var(--blue-700));
  background: linear-gradient(145deg, #ffffff, var(--tone-bg, var(--blue-soft)));
  border: 1px solid var(--tone-line, var(--blue-line));
  box-shadow: 0 6px 14px rgba(48, 92, 146, 0.08);
}
.manage-title {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.manage-name-row {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.manage-name {
  flex: 1;
  min-width: 0;
  font-size: 15.5px;
  font-weight: 700;
  color: var(--ink-strong);
  letter-spacing: -0.01em;
  line-height: 1.4;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.manage-badges {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}
.manage-desc {
  font-size: 12.5px;
  line-height: 1.7;
  color: #647d97;
  min-height: 20px;
  word-break: break-word;
}
.manage-bindings {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 10px 11px;
  border-radius: 12px;
  background: #f9fcff;
  border: 1px solid #edf4fb;
}
.binding-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  min-width: 0;
}
.binding-label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: none;
  width: 54px;
  padding-top: 2px;
  font-size: 10.5px;
  font-weight: 600;
  color: #7c93ab;
  white-space: nowrap;
}
.binding-chips {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}
.binding-chip {
  display: inline-flex;
  align-items: center;
  max-width: 100%;
  padding: 1px 7px;
  border-radius: 6px;
  font-size: 10.5px;
  font-weight: 500;
  line-height: 1.75;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.skill-chip {
  background: #eef6ff;
  border: 1px solid #d9eafb;
  color: #3c6a9e;
}
.mcp-chip {
  background: #f2f0ff;
  border: 1px solid #e0dcfa;
  color: #5b4fb3;
}
.binding-empty {
  font-size: 10.5px;
  color: #a0b0c2;
  line-height: 1.75;
}
.manage-foot {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: auto;
  padding-top: 11px;
  border-top: 1px dashed #e8f0f9;
}
.manage-meta-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 10px;
  color: #93a6ba;
}
.manage-owner {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: #6f88a2;
  font-weight: 550;
}
.owner-mini {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 17px;
  height: 17px;
  border-radius: 5px;
  background: #edf5fd;
  border: 1px solid #dfecf9;
  font-size: 8.5px;
  font-weight: 700;
  color: #5a7fa7;
}
.manage-updated {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  white-space: nowrap;
}
.manage-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
}
.manage-actions .btn-sm {
  padding: 5px 9px;
  font-size: 11.5px;
  border-radius: 8px;
  gap: 4px;
}
.agents-foot-note {
  display: flex;
  align-items: flex-start;
  justify-content: center;
  gap: 5px;
  margin-top: 18px;
  font-size: 11px;
  color: #93a6ba;
  line-height: 1.6;
  text-align: center;
}
.agents-foot-note .icon {
  margin-top: 2px;
  flex: none;
}
.manage-skeleton {
  min-height: 250px;
  display: flex;
  flex-direction: column;
  gap: 9px;
}

@media (max-width: 720px) {
  .agents-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: 11px;
  }
  .agent-manage-card {
    padding: 14px 13px 12px;
    border-radius: 16px;
  }
  .manage-avatar {
    width: 40px;
    height: 40px;
    font-size: 19px;
    border-radius: 12px;
  }
  .manage-name {
    font-size: 14.5px;
  }
  .manage-actions .btn-sm {
    padding: 5px 8px;
  }
  .binding-label {
    width: 48px;
  }
}
</style>
