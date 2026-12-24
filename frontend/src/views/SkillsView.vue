<script setup lang="ts">
/**
 * 技能组件页：
 * - 展示内置可执行技能（文档生成 / 数据分析 / 业务查询）与我的文本技能；
 * - 管理员可一键导入/升级/卸载 Python 技能插件（kind=plugin），插件与内置技能都可试运行；
 * - 文本技能（markdown 且 can_edit）支持编辑、发布、版本历史与回滚；
 * - 内置技能仅只读查看输入 Schema 与定义（不出现编辑/保存按钮），可试运行与查看版本；
 * - 新建 / 导入组件：只创建“文本技能”草稿，导入只导入说明、不执行代码；
 * - 试运行由 RunSkillModal 负责提交任务、轮询、取消、结果与产物下载、最近任务。
 */
import { computed, onMounted, ref } from 'vue'
import Icon from '../components/Icon.vue'
import EmptyState from '../components/EmptyState.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import SkillFormModal from '../components/SkillFormModal.vue'
import SkillDetailModal from '../components/SkillDetailModal.vue'
import RunSkillModal from '../components/RunSkillModal.vue'
import VersionHistoryModal from '../components/VersionHistoryModal.vue'
import {
  deletePlugin,
  downloadPluginTemplate,
  getErrorMessage,
  installPlugin,
  listPlugins,
  listSkillVersions,
  listSkills,
  normalizeSkillVersion,
  previewSkillImport,
  publishSkill,
  rollbackSkill,
} from '../api'
import { authState } from '../auth'
import { toast } from '../toast'
import type { Plugin, Skill, SkillImportPreview, VersionEntry } from '../types'
import {
  formatRelativeTime,
  isBuiltinSkillKind,
  skillKindSymbol,
  skillKindTone,
} from '../utils'

const skills = ref<Skill[]>([])
const loading = ref(true)
const refreshing = ref(false)
const errorText = ref('')
const importing = ref(false)
const fileInput = ref<HTMLInputElement | null>(null)
const isAdmin = computed(() => authState.user?.role === 'platform_admin')

/* 技能插件（仅管理员可安装/卸载/下载模板） */
const plugins = ref<Plugin[]>([])
const pluginFileInput = ref<HTMLInputElement | null>(null)
const pluginInstalling = ref(false)
const downloadingTemplate = ref(false)
const pluginDeleteTarget = ref<Skill | null>(null)
const pluginDeleting = ref(false)

/* 编辑器 / 详情 / 试运行弹窗 */
const editorOpen = ref(false)
const editingSkill = ref<Skill | null>(null)
const importPreview = ref<SkillImportPreview | null>(null)
const detailSkill = ref<Skill | null>(null)
const runSkill = ref<Skill | null>(null)

/* 发布确认 */
const publishTarget = ref<Skill | null>(null)
const publishNote = ref('')
const publishing = ref(false)

/* 版本历史 */
const historyOpen = ref(false)
const historySkill = ref<Skill | null>(null)
const versions = ref<VersionEntry[]>([])
const versionsLoading = ref(false)
const versionsError = ref('')
const rollingBack = ref(false)

const currentUserId = computed(() => authState.user?.id ?? null)

/* ------------------------------ 权限与来源判断 ------------------------------ */

/** 仅“文本技能 + 有编辑权限”可编辑/发布/回滚；内置技能即便管理员 can_edit=true 也按只读处理 */
function isEditable(skill: Skill): boolean {
  return skill.kind === 'markdown' && skill.can_edit === true
}

function isPluginSkill(skill: Skill): boolean {
  return skill.kind === 'plugin'
}

function pluginVersion(skill: Skill): string {
  return skill.plugin?.version || skill.version || '—'
}

function pluginMetaDescription(skill: Skill): string {
  const pluginDescription = (skill.plugin?.description || '').trim()
  if (pluginDescription && pluginDescription !== (skill.description || '').trim()) return pluginDescription
  return 'Python 技能插件 · 可绑定智能体并支持工具调用'
}

function sourceIcon(skill: Skill): string {
  if (isPluginSkill(skill)) return 'plug'
  if (isBuiltinSkillKind(skill.kind)) return 'shield'
  return 'user'
}

function sourceLabel(skill: Skill): string {
  if (isPluginSkill(skill)) return '插件'
  if (isBuiltinSkillKind(skill.kind)) return '内置'
  if (skill.owner_id != null && skill.owner_id === currentUserId.value) return '我的'
  return '其他用户'
}

function sourceTone(skill: Skill): string {
  if (isPluginSkill(skill)) return 'violet'
  if (isBuiltinSkillKind(skill.kind)) return 'violet'
  if (skill.owner_id != null && skill.owner_id === currentUserId.value) return 'teal'
  return 'amber'
}

/** 可发布：自己的文本技能且当前最新版本是草稿（编辑已发布技能后会变为 draft） */
function canPublish(skill: Skill): boolean {
  return isEditable(skill) && skill.status === 'draft'
}

const stats = computed(() => {
  const total = skills.value.length
  const published = skills.value.filter((skill) => skill.status === 'published').length
  const drafts = skills.value.filter((skill) => skill.status === 'draft').length
  const runnable = skills.value.filter((skill) => skill.can_run).length
  const pluginSkills = skills.value.filter((skill) => isPluginSkill(skill)).length
  return { total, published, drafts, runnable, plugins: Math.max(pluginSkills, plugins.value.length) }
})

const historyCanRollback = computed(() => !!historySkill.value && isEditable(historySkill.value))
const historySubtitle = computed(() => {
  const skill = historySkill.value
  if (!skill) return ''
  if (isEditable(skill)) {
    return '回滚会基于所选历史版本生成一个新的已发布版本并立即生效；历史版本记录不会丢失。内置技能不可在线编辑。'
  }
  if (isPluginSkill(skill)) {
    return '技能插件由安装包管理，历史版本仅供查看，不支持在线回滚；升级或卸载请使用本页插件操作。'
  }
  return '内置技能由平台代码实现，历史版本仅供查看，不支持在线回滚。'
})
const historyRollbackHint = computed(() =>
  historySkill.value && isPluginSkill(historySkill.value)
    ? '技能插件由安装包管理，历史版本仅供查看，不支持在线回滚。'
    : '内置技能由平台代码实现，历史版本仅供查看，不支持在线回滚。',
)

/* ------------------------------ 列表加载 ------------------------------ */

function upsertSkill(skill: Skill): void {
  const index = skills.value.findIndex((item) => item.id === skill.id)
  if (index !== -1) skills.value.splice(index, 1, skill)
  else skills.value.unshift(skill)
}

async function loadSkills(silent = false): Promise<void> {
  if (!silent && skills.value.length === 0) loading.value = true
  if (silent) refreshing.value = true
  try {
    const data = await listSkills()
    skills.value = data
    errorText.value = ''
    if (isAdmin.value) void loadPlugins()
  } catch (error) {
    errorText.value = getErrorMessage(error, '加载技能组件失败，请稍后重试')
    if (!silent) toast.error(errorText.value)
  } finally {
    loading.value = false
    refreshing.value = false
  }
}

async function reloadSilently(): Promise<void> {
  refreshing.value = true
  try {
    skills.value = await listSkills()
    errorText.value = ''
    if (isAdmin.value) void loadPlugins()
  } catch {
    /* 静默刷新失败保留现有列表 */
  } finally {
    refreshing.value = false
  }
}

/* ------------------------------ 技能插件（管理员） ------------------------------ */

async function loadPlugins(): Promise<void> {
  if (!isAdmin.value) return
  try {
    plugins.value = await listPlugins()
  } catch {
    /* 插件清单加载失败不阻塞技能列表；技能列表中仍会显示已安装的插件技能 */
  }
}

function triggerPluginImport(): void {
  if (!isAdmin.value || pluginInstalling.value) return
  pluginFileInput.value?.click()
}

async function handlePluginFile(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (!isAdmin.value) {
    toast.warning('只有平台管理员可以安装技能插件')
    return
  }
  if (pluginInstalling.value) return
  if (!file.name.toLowerCase().endsWith('.zip')) {
    toast.warning('技能插件仅支持 .zip 安装包')
    return
  }
  if (file.size <= 0) {
    toast.warning('插件安装包为空，请重新选择')
    return
  }
  if (file.size > 10 * 1024 * 1024) {
    toast.warning('插件安装包不能超过 10MB')
    return
  }
  pluginInstalling.value = true
  try {
    const result = await installPlugin(file)
    upsertSkill(result.skill)
    await Promise.all([loadSkills(true), loadPlugins()])
    const actionLabel = result.action === 'upgraded' ? '已升级' : '已安装'
    toast.success(`${actionLabel}技能插件「${result.plugin.name}」v${result.plugin.version}`)
  } catch (error) {
    toast.error(getErrorMessage(error, '安装技能插件失败，请检查安装包后重试'))
  } finally {
    pluginInstalling.value = false
  }
}

async function triggerDownloadTemplate(): Promise<void> {
  if (downloadingTemplate.value) return
  if (!isAdmin.value) {
    toast.warning('只有平台管理员可以下载插件模板')
    return
  }
  downloadingTemplate.value = true
  try {
    const filename = await downloadPluginTemplate()
    toast.success(`模板已下载：${filename}`)
  } catch (error) {
    toast.error(getErrorMessage(error, '下载插件模板失败，请稍后重试'))
  } finally {
    downloadingTemplate.value = false
  }
}

function askUninstallPlugin(skill: Skill): void {
  if (!isAdmin.value || !isPluginSkill(skill) || !skill.plugin) return
  pluginDeleteTarget.value = skill
}

function cancelUninstallPlugin(): void {
  if (pluginDeleting.value) return
  pluginDeleteTarget.value = null
}

async function confirmUninstallPlugin(): Promise<void> {
  const target = pluginDeleteTarget.value
  const plugin = target?.plugin
  if (!target || !plugin || pluginDeleting.value) return
  pluginDeleting.value = true
  try {
    await deletePlugin(plugin.id)
    if (detailSkill.value?.id === target.id) detailSkill.value = null
    pluginDeleteTarget.value = null
    await Promise.all([loadSkills(true), loadPlugins()])
    toast.success(`已卸载技能插件「${target.name}」及其智能体绑定`)
  } catch (error) {
    toast.error(getErrorMessage(error, '卸载技能插件失败，请稍后重试'))
  } finally {
    pluginDeleting.value = false
  }
}

/* ------------------------------ 新建 / 编辑 / 导入 ------------------------------ */

function openCreate(): void {
  editingSkill.value = null
  importPreview.value = null
  editorOpen.value = true
}

function openEdit(skill: Skill): void {
  if (!isEditable(skill)) return
  editingSkill.value = skill
  importPreview.value = null
  editorOpen.value = true
}

function closeEditor(): void {
  editorOpen.value = false
  editingSkill.value = null
  importPreview.value = null
}

function triggerImport(): void {
  if (importing.value) return
  fileInput.value?.click()
}

async function handleImportFile(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  const lower = file.name.toLowerCase()
  if (!lower.endsWith('.json') && !lower.endsWith('.md') && !lower.endsWith('.markdown')) {
    toast.warning('仅支持 .json / .md / .markdown 文件')
    return
  }
  if (file.size > 1024 * 1024) {
    toast.warning('组件文件不能超过 1MB')
    return
  }
  importing.value = true
  try {
    const preview = await previewSkillImport(file)
    editingSkill.value = null
    importPreview.value = preview
    editorOpen.value = true
    toast.info(`已解析「${file.name}」，请核对后保存为草稿（只导入说明，不执行代码）`)
  } catch (error) {
    toast.error(getErrorMessage(error, '解析组件文件失败，请检查文件内容后重试'))
  } finally {
    importing.value = false
  }
}

async function handleSaved(skill: Skill): Promise<void> {
  const wasEdit = !!editingSkill.value
  const wasImport = !!importPreview.value
  closeEditor()
  upsertSkill(skill)
  if (wasImport) {
    toast.success('已导入并保存为草稿（仅导入说明，未执行任何代码）')
  } else if (wasEdit) {
    toast.success(
      skill.status === 'draft' ? '修改已保存为草稿，发布后生效' : '技能已保存',
    )
  } else {
    toast.success('草稿已创建，发布后可被智能体绑定')
  }
  void reloadSilently()
}

/* ------------------------------ 查看详情 / 试运行 ------------------------------ */

function openDetail(skill: Skill): void {
  detailSkill.value = skill
}

function openRun(skill: Skill): void {
  if (!skill.can_run) {
    toast.warning('该技能为文本指导类技能，不支持直接运行；发布后可绑定到智能体使用')
    return
  }
  runSkill.value = skill
}

/* ------------------------------ 发布 ------------------------------ */

function openPublish(skill: Skill): void {
  if (!canPublish(skill)) return
  publishNote.value = ''
  publishTarget.value = skill
}

function cancelPublish(): void {
  if (publishing.value) return
  publishTarget.value = null
  publishNote.value = ''
}

async function handlePublish(): Promise<void> {
  const target = publishTarget.value
  if (!target || publishing.value) return
  publishing.value = true
  try {
    const updated = await publishSkill(target.id, publishNote.value.trim() || undefined)
    publishTarget.value = null
    publishNote.value = ''
    upsertSkill(updated)
    toast.success(`已发布「${updated.name}」v${updated.version}`)
    void reloadSilently()
  } catch (error) {
    toast.error(getErrorMessage(error, '发布技能失败，请稍后重试'))
  } finally {
    publishing.value = false
  }
}

/* ------------------------------ 版本历史与回滚 ------------------------------ */

async function loadVersions(): Promise<void> {
  const skill = historySkill.value
  if (!skill) return
  versionsLoading.value = true
  versionsError.value = ''
  try {
    const data = await listSkillVersions(skill.id)
    versions.value = data.map((item) => normalizeSkillVersion(item, skill.current_version_id))
  } catch (error) {
    versionsError.value = getErrorMessage(error, '加载版本历史失败，请稍后重试')
  } finally {
    versionsLoading.value = false
  }
}

async function openHistory(skill: Skill): Promise<void> {
  historySkill.value = skill
  historyOpen.value = true
  versions.value = []
  versionsError.value = ''
  await loadVersions()
}

function closeHistory(): void {
  if (rollingBack.value) return
  historyOpen.value = false
  historySkill.value = null
  versions.value = []
  versionsError.value = ''
}

async function handleRollback(versionId: number): Promise<void> {
  const skill = historySkill.value
  if (!skill || rollingBack.value || !isEditable(skill)) return
  const targetLabel = versions.value.find((item) => item.id === versionId)?.version || ''
  rollingBack.value = true
  try {
    const updated = await rollbackSkill(skill.id, versionId)
    upsertSkill(updated)
    historySkill.value = updated
    toast.success(
      targetLabel
        ? `已回滚到版本 ${targetLabel} 的内容，并生成新的已发布版本 v${updated.version}`
        : '已回滚到所选历史版本，并生成新的已发布版本',
    )
    await loadVersions()
    void reloadSilently()
  } catch (error) {
    toast.error(getErrorMessage(error, '回滚失败，请稍后重试'))
  } finally {
    rollingBack.value = false
  }
}

onMounted(() => {
  void loadSkills()
})
</script>

<template>
  <div class="skills-page">
    <input
      ref="fileInput"
      class="sr-only"
      type="file"
      accept=".json,.md,.markdown,application/json,text/markdown"
      tabindex="-1"
      aria-hidden="true"
      @change="handleImportFile"
    />
    <input
      ref="pluginFileInput"
      id="plugin-file-input"
      data-testid="plugin-file-input"
      class="sr-only"
      type="file"
      accept=".zip,application/zip,application/x-zip-compressed"
      tabindex="-1"
      aria-hidden="true"
      @change="handlePluginFile"
    />

    <!-- 页面导语与统计 -->
    <div class="page-lead">
      <div class="page-lead-main">
        <p class="lead-text">
          管理可供智能体调用的技能组件。内置的文档生成、数据分析、业务查询可直接试运行；平台管理员可一键导入 Python 技能插件
          （脚本插件，可绑定智能体并支持工具调用）；你也可以新建或导入文本技能草稿，发布后绑定到智能体。
          <strong>导入 Markdown/JSON 只导入说明，不执行代码</strong>；文本技能仅作提示词，不能直接运行。
          插件开发说明见 <code>docs/07-技能插件开发指南.md</code>。
        </p>
        <div class="lead-stats">
          <span class="stat-chip"><span class="chip-dot tone-blue"></span>全部 <strong>{{ stats.total }}</strong></span>
          <span class="stat-chip"><span class="chip-dot tone-green"></span>已发布 <strong>{{ stats.published }}</strong></span>
          <span class="stat-chip"><span class="chip-dot tone-amber"></span>草稿 <strong>{{ stats.drafts }}</strong></span>
          <span class="stat-chip"><span class="chip-dot tone-teal"></span>可试运行 <strong>{{ stats.runnable }}</strong></span>
          <span class="stat-chip"><span class="chip-dot tone-violet"></span>技能插件 <strong>{{ stats.plugins }}</strong></span>
        </div>
      </div>
      <div class="lead-tools">
        <template v-if="isAdmin">
          <button
            type="button"
            id="plugin-import-btn"
            data-testid="plugin-import-btn"
            class="btn btn-secondary btn-sm"
            :disabled="pluginInstalling"
            title="上传 .zip 安装或升级 Python 技能插件（仅平台管理员）"
            @click="triggerPluginImport"
          >
            <span v-if="pluginInstalling" class="spinner spinner-sm" aria-hidden="true"></span>
            <Icon v-else name="plug" :size="15" />
            {{ pluginInstalling ? '安装中…' : '导入插件' }}
          </button>
          <button
            type="button"
            id="plugin-template-btn"
            data-testid="plugin-template-btn"
            class="btn btn-secondary btn-sm"
            :disabled="downloadingTemplate"
            title="下载可直接上传安装的示例插件 ZIP（需登录鉴权）"
            @click="triggerDownloadTemplate"
          >
            <span v-if="downloadingTemplate" class="spinner spinner-sm" aria-hidden="true"></span>
            <Icon v-else name="download" :size="15" />
            {{ downloadingTemplate ? '下载中…' : '下载模板' }}
          </button>
        </template>
        <button
          type="button"
          class="btn btn-secondary btn-sm"
          :disabled="refreshing || loading"
          @click="loadSkills(true)"
        >
          <Icon name="refresh" :size="14" :class="{ 'spin-icon': refreshing }" />
          {{ refreshing ? '刷新中…' : '刷新' }}
        </button>
        <button
          type="button"
          class="btn btn-secondary btn-sm"
          :disabled="importing"
          title="上传 .json / .md 组件说明，解析后可编辑并保存为草稿（不执行代码）"
          @click="triggerImport"
        >
          <span v-if="importing" class="spinner spinner-sm" aria-hidden="true"></span>
          <Icon v-else name="upload" :size="15" />
          {{ importing ? '解析中…' : '导入组件' }}
        </button>
        <button type="button" class="btn btn-primary btn-sm" @click="openCreate">
          <Icon name="plus" :size="15" /> 新建组件
        </button>
      </div>
    </div>

    <!-- 刷新失败但已有数据 -->
    <div v-if="errorText && skills.length > 0" class="alert alert-error skills-alert" role="alert">
      <span class="alert-icon"><Icon name="alert" :size="16" /></span>
      <span class="alert-body">{{ errorText }}</span>
      <button type="button" class="btn btn-sm btn-secondary" @click="loadSkills(true)">重新加载</button>
    </div>

    <!-- 加载骨架 -->
    <div v-if="loading" class="skills-grid" aria-busy="true" aria-label="正在加载技能组件">
      <div v-for="index in 6" :key="index" class="skeleton-card skill-skeleton">
        <div class="skeleton-row">
          <div class="skeleton skeleton-circle" style="width: 44px; height: 44px"></div>
          <div style="flex: 1">
            <div class="skeleton skeleton-line h-18 w-55"></div>
            <div class="skeleton skeleton-line w-70" style="margin-bottom: 0"></div>
          </div>
        </div>
        <div class="skeleton skeleton-line w-100"></div>
        <div class="skeleton skeleton-line w-85"></div>
        <div class="skeleton skeleton-row" style="margin: 12px 0 0">
          <div class="skeleton skeleton-line h-28" style="width: 82px; margin: 0"></div>
          <div class="skeleton skeleton-line h-28" style="width: 82px; margin: 0"></div>
        </div>
      </div>
    </div>

    <!-- 加载失败 -->
    <div v-else-if="errorText && skills.length === 0" class="card state-card">
      <EmptyState icon="alert" title="技能组件加载失败" :description="errorText">
        <button type="button" class="btn btn-primary" @click="loadSkills()">
          <Icon name="refresh" :size="15" /> 重新加载
        </button>
      </EmptyState>
    </div>

    <!-- 空状态 -->
    <div v-else-if="skills.length === 0" class="card state-card">
      <EmptyState
        icon="layers"
        title="还没有技能组件"
        description="新建一个文本技能草稿，或导入 .json / .md 说明文件。发布后可绑定到智能体；导入只导入说明，不执行代码。"
      >
        <button type="button" class="btn btn-primary" @click="openCreate">
          <Icon name="plus" :size="15" /> 新建组件
        </button>
        <button type="button" class="btn btn-secondary" :disabled="importing" @click="triggerImport">
          <span v-if="importing" class="spinner spinner-sm" aria-hidden="true"></span>
          <Icon v-else name="upload" :size="15" /> 导入组件
        </button>
      </EmptyState>
    </div>

    <!-- 技能卡片网格 -->
    <div v-else class="skills-grid">
      <article
        v-for="skill in skills"
        :key="skill.id"
        class="skill-card"
        :class="{
          'is-builtin': isBuiltinSkillKind(skill.kind),
          'is-plugin': isPluginSkill(skill),
          'is-draft': skill.status === 'draft',
        }"
        :data-skill-kind="skill.kind"
        :data-plugin-id="skill.plugin?.id || undefined"
      >
        <div class="skill-head">
          <span
            class="skill-avatar"
            :class="`tone-${skillKindTone(skill.kind)}`"
            aria-hidden="true"
          >
            {{ skillKindSymbol(skill.kind) }}
          </span>
          <div class="skill-title-wrap">
            <div class="skill-name-row">
              <h3 class="skill-name" :title="skill.name">{{ skill.name }}</h3>
              <span class="badge" :class="skill.status === 'published' ? 'tone-green' : 'tone-amber'">
                <Icon :name="skill.status === 'published' ? 'check' : 'edit'" :size="11" />
                {{ skill.status === 'published' ? '已发布' : '草稿' }}
              </span>
            </div>
            <div class="skill-badges">
              <span class="badge" :class="`tone-${skillKindTone(skill.kind)}`">{{ skill.kind_label || skill.kind }}</span>
              <span class="badge tone-blue">v{{ pluginVersion(skill) }}</span>
              <span
                v-if="isPluginSkill(skill)"
                class="badge tone-violet"
                data-testid="plugin-badge"
                :title="skill.plugin?.slug ? `插件标识：${skill.plugin.slug}` : '技能插件'"
              >
                <Icon name="plug" :size="10" /> 插件
                <template v-if="skill.plugin?.version"> · v{{ skill.plugin.version }}</template>
                <template v-if="skill.plugin?.author"> · {{ skill.plugin.author }}</template>
              </span>
              <span class="badge" :class="`tone-${sourceTone(skill)}`">
                <Icon :name="sourceIcon(skill)" :size="10" /> {{ sourceLabel(skill) }}
              </span>
              <span v-if="skill.can_run" class="badge tone-green"><Icon name="play" :size="10" /> 可试运行</span>
              <span v-if="!isEditable(skill)" class="badge tone-slate"><Icon name="lock" :size="10" /> 只读</span>
            </div>
          </div>
        </div>

        <p class="skill-desc clamp-2" :title="skill.description">
          {{ skill.description || '暂无用途说明' }}
        </p>
        <div v-if="isPluginSkill(skill)" class="plugin-meta-row" data-testid="plugin-meta">
          <span class="plugin-meta-slug mono" :title="skill.plugin?.slug || ''">
            <Icon name="plug" :size="11" />
            {{ skill.plugin?.slug || 'plugin' }}
          </span>
          <span class="plugin-meta-desc">{{ pluginMetaDescription(skill) }}</span>
        </div>

        <div class="skill-meta">
          <span class="skill-meta-item"><Icon name="clock" :size="11" /> 更新于 {{ formatRelativeTime(skill.updated_at) }}</span>
          <span v-if="skill.status === 'draft'" class="skill-meta-note draft">
            <Icon name="info" :size="11" /> 草稿不会进入运行流程，发布后才能被智能体绑定
          </span>
          <span v-else-if="skill.kind === 'markdown'" class="skill-meta-note">
            <Icon name="info" :size="11" /> 文本指导 · 不可直接运行
          </span>
          <span v-else-if="isPluginSkill(skill)" class="skill-meta-note plugin">
            <Icon name="plug" :size="11" /> Python 技能插件 · 可试运行 / 可绑定智能体
          </span>
          <span v-else class="skill-meta-note">
            <Icon name="check" :size="11" /> 可执行 · 产物可下载
          </span>
        </div>

        <div class="skill-actions">
          <button
            v-if="skill.can_run"
            type="button"
            class="btn btn-primary btn-sm"
            title="填写输入并提交任务试运行"
            @click="openRun(skill)"
          >
            <Icon name="play" :size="13" /> 试运行
          </button>
          <button
            v-if="isEditable(skill)"
            type="button"
            class="btn btn-soft btn-sm"
            @click="openEdit(skill)"
          >
            <Icon name="edit" :size="13" /> 编辑
          </button>
          <button
            v-else
            type="button"
            class="btn btn-soft btn-sm"
            title="只读查看输入 Schema 与技能定义"
            @click="openDetail(skill)"
          >
            <Icon name="eye" :size="13" /> 查看详情
          </button>
          <button
            v-if="canPublish(skill)"
            type="button"
            class="btn btn-primary btn-sm"
            title="发布最新草稿版本，发布后可被智能体绑定"
            @click="openPublish(skill)"
          >
            <Icon name="upload" :size="13" /> 发布
          </button>
          <button
            type="button"
            class="btn btn-secondary btn-sm"
            title="查看历史版本；文本技能可回滚"
            @click="openHistory(skill)"
          >
            <Icon name="history" :size="13" /> 版本历史
          </button>
          <button
            v-if="isAdmin && isPluginSkill(skill) && skill.plugin"
            :id="`plugin-uninstall-${skill.plugin.id}`"
            type="button"
            class="btn btn-danger-soft btn-sm"
            data-testid="plugin-uninstall-btn"
            :data-plugin-id="skill.plugin.id"
            :title="`卸载技能插件「${skill.name}」及其智能体绑定`"
            @click="askUninstallPlugin(skill)"
          >
            <Icon name="trash" :size="13" /> 卸载插件
          </button>
        </div>
      </article>
    </div>

    <p v-if="!loading && skills.length > 0" class="skills-foot-note">
      <Icon name="info" :size="13" />
      内置技能由平台代码实现；Python 技能插件由管理员上传 ZIP 安装，可试运行并可绑定智能体；自己创建的文本技能需先发布，才会出现在智能体编辑页的“绑定已发布技能”中。
      导入 Markdown/JSON 仅解析说明，不执行代码。
    </p>

    <!-- 新建 / 编辑 / 导入弹窗 -->
    <SkillFormModal
      v-if="editorOpen"
      :skill="editingSkill"
      :import-preview="importPreview"
      @close="closeEditor"
      @saved="handleSaved"
    />

    <!-- 只读详情弹窗 -->
    <SkillDetailModal v-if="detailSkill" :skill="detailSkill" @close="detailSkill = null" />

    <!-- 试运行弹窗 -->
    <RunSkillModal v-if="runSkill" :skill="runSkill" @close="runSkill = null" />

    <!-- 发布确认（含可选发布说明） -->
    <ConfirmDialog
      :open="!!publishTarget"
      :title="publishTarget ? `发布技能「${publishTarget.name}」` : '发布技能'"
      :message="
        publishTarget
          ? `发布后版本 v${publishTarget.version} 将立即成为正式版本，绑定该技能的智能体将使用此版本；后续修改并再次发布时版本号会自动递增。`
          : ''
      "
      confirm-text="确认发布"
      icon="upload"
      :loading="publishing"
      @confirm="handlePublish"
      @cancel="cancelPublish"
    >
      <div class="field">
        <div class="form-label-row">
          <label class="form-label" for="publish-note">发布说明 <span class="optional">选填</span></label>
          <span class="form-counter">{{ publishNote.length }} / 500</span>
        </div>
        <textarea
          id="publish-note"
          v-model="publishNote"
          class="textarea"
          rows="2"
          maxlength="500"
          placeholder="例如：补充周报结构与示例，供智能体引用"
        ></textarea>
        <p class="form-hint">将记录在该版本的变更说明中；留空则保留原有说明。</p>
      </div>
    </ConfirmDialog>

    <!-- 卸载技能插件确认 -->
    <ConfirmDialog
      :open="!!pluginDeleteTarget"
      :title="pluginDeleteTarget ? `卸载技能插件「${pluginDeleteTarget.name}」` : '卸载技能插件'"
      :message="
        pluginDeleteTarget
          ? `将同时删除插件「${pluginDeleteTarget.plugin?.slug || pluginDeleteTarget.name}」、对应技能与智能体绑定；此操作不可撤销。若正在试运行弹窗中查看该插件，已提交的任务不受影响。`
          : ''
      "
      confirm-text="确认卸载"
      tone="danger"
      icon="trash"
      :loading="pluginDeleting"
      @confirm="confirmUninstallPlugin"
      @cancel="cancelUninstallPlugin"
    />

    <!-- 版本历史 -->
    <VersionHistoryModal
      v-if="historyOpen && historySkill"
      :title="`版本历史 · ${historySkill.name}`"
      :subtitle="historySubtitle"
      :versions="versions"
      :loading="versionsLoading"
      :error="versionsError"
      :can-rollback="historyCanRollback"
      :rollback-loading="rollingBack"
      :rollback-hint="historyRollbackHint"
      @close="closeHistory"
      @retry="loadVersions"
      @rollback="handleRollback"
    />
  </div>
</template>

<style scoped>
.skills-page {
  padding-bottom: 8px;
}
.skills-alert {
  margin-bottom: 14px;
}
.skills-alert .btn {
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
.skills-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(330px, 1fr));
  gap: 16px;
}
.skill-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 18px 18px 15px;
  background: linear-gradient(180deg, #ffffff 0%, #fdfeff 100%);
  border: 1px solid var(--line);
  border-radius: 19px;
  box-shadow: var(--shadow-card);
  transition: transform 0.18s var(--ease), box-shadow 0.18s ease, border-color 0.18s ease;
}
.skill-card:hover {
  transform: translateY(-3px);
  border-color: #c3ddf6;
  box-shadow: 0 18px 40px rgba(48, 92, 146, 0.13), 0 4px 10px rgba(48, 92, 146, 0.05);
}
.skill-card.is-builtin {
  background: linear-gradient(180deg, #ffffff 0%, #fbfdff 100%);
  border-color: #dbe9f9;
}
.skill-card.is-draft {
  border-style: dashed;
  border-color: #e4d8c2;
  background: linear-gradient(180deg, #fffefb 0%, #fffdf8 100%);
}
.skill-card.is-plugin {
  border-color: #ddd6f4;
  background: linear-gradient(180deg, #ffffff 0%, #fbfaff 100%);
}
.skill-head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.skill-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  flex: none;
  border-radius: 13px;
  font-family: var(--font-symbol);
  font-size: 21px;
  line-height: 1;
  color: var(--tone-fg, var(--blue-700));
  background: linear-gradient(145deg, #ffffff, var(--tone-bg, var(--blue-soft)));
  border: 1px solid var(--tone-line, var(--blue-line));
  box-shadow: 0 6px 14px rgba(48, 92, 146, 0.08);
}
.skill-title-wrap {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.skill-name-row {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.skill-name {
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
.skill-badges {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}
.skill-desc {
  font-size: 12.5px;
  line-height: 1.7;
  color: #627b95;
  min-height: 21px;
  word-break: break-word;
}
.plugin-meta-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 3px 8px;
  padding: 6px 9px;
  border: 1px solid #eee8fb;
  border-radius: 9px;
  background: #f8f5ff;
  color: #75669b;
  font-size: 10.5px;
  line-height: 1.55;
}
.plugin-meta-slug {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: #5f52a0;
  font-weight: 600;
  overflow-wrap: anywhere;
}
.plugin-meta-desc {
  color: #887ca6;
  overflow-wrap: anywhere;
}
.skill-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 10px;
  padding: 8px 10px;
  border-radius: 10px;
  background: #f9fcff;
  border: 1px solid #eef4fb;
  font-size: 10.5px;
  color: #859bb2;
  line-height: 1.55;
}
.skill-meta-item {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  white-space: nowrap;
}
.skill-meta-note {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  line-height: 1.5;
}
.skill-meta-note.draft {
  color: #a47a32;
}
.skill-meta-note.plugin {
  color: #6a5a9b;
}
.skill-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: auto;
  padding-top: 10px;
  border-top: 1px dashed #e8f0f9;
}
.skill-actions .btn-sm {
  padding: 5px 10px;
  font-size: 11.5px;
  border-radius: 8px;
  gap: 4px;
}
.skills-foot-note {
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
.skills-foot-note .icon {
  margin-top: 2px;
  flex: none;
}
.skill-skeleton {
  min-height: 215px;
  display: flex;
  flex-direction: column;
  gap: 9px;
}

@media (max-width: 720px) {
  .skills-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: 11px;
  }
  .skill-card {
    padding: 14px 13px 12px;
    border-radius: 16px;
  }
  .skill-avatar {
    width: 39px;
    height: 39px;
    font-size: 18px;
    border-radius: 11px;
  }
  .skill-name {
    font-size: 14.5px;
  }
  .skill-actions .btn-sm {
    padding: 5px 8px;
  }
}
</style>
