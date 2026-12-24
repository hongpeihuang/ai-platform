<script setup lang="ts">
/**
 * 技能试运行弹窗（仅 can_run=true 的内置可执行技能可打开）。
 *
 * 流程：按技能类型填写输入 → POST /api/jobs → 每 800ms 轮询 GET /api/jobs/{id}
 * 直到 succeeded / failed / cancelled → 展示进度、状态、错误、结果摘要与产物下载。
 * 支持取消任务（POST /api/jobs/{id}/cancel）；弹窗卸载时停止轮询（任务仍会在后台继续）。
 * 下方展示“最近任务”（GET /api/jobs?limit=20），可刷新并下载产物。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import Modal from './Modal.vue'
import Icon from './Icon.vue'
import EmptyState from './EmptyState.vue'
import {
  cancelJob,
  createJob,
  getErrorMessage,
  getJob,
  listJobs,
  uploadCsv,
} from '../api'
import { toast } from '../toast'
import { useArtifactDownload } from '../composables/useArtifactDownload'
import type { Artifact, FileUploadResult, Job, Skill } from '../types'
import {
  formatDateTime,
  formatFileSize,
  jobStatusLabel,
  jobStatusTone,
  skillKindSymbol,
  skillKindTone,
} from '../utils'

const props = defineProps<{ skill: Skill }>()
const emit = defineEmits<{ (e: 'close'): void }>()

const kind = computed(() => props.skill.kind)
const isDocument = computed(() => kind.value === 'builtin_document')
const isAnalysis = computed(() => kind.value === 'builtin_analysis')
const isQuery = computed(() => kind.value === 'builtin_query')
const isPlugin = computed(() => kind.value === 'plugin')
const isSupported = computed(
  () => isDocument.value || isAnalysis.value || isQuery.value || isPlugin.value,
)
const displayVersion = computed(
  () => (isPlugin.value ? props.skill.plugin?.version : props.skill.version) || props.skill.version || '—',
)

const modalTitle = computed(() => `试运行 · ${props.skill.name}`)
const modalSubtitle = computed(() => {
  const author =
    isPlugin.value && props.skill.plugin?.author ? ` · 作者 ${props.skill.plugin.author}` : ''
  return `${props.skill.kind_label || '技能'} · v${displayVersion.value}${author} · 提交后后台执行，约每 800ms 刷新进度；关闭弹窗会停止轮询，但任务会继续在后台执行。`
})

/* ------------------------------ 输入表单 ------------------------------ */

const QUERY_OPTIONS = [
  { value: 'monthly_sales', label: '月度销售', desc: '按月 / 部门查看销售数据' },
  { value: 'employee_lookup', label: '员工查询', desc: '按员工编号 / 关键词 / 部门查询' },
  { value: 'inventory', label: '库存查询', desc: '按仓库 / 品类 / 关键词查询' },
]

const docForm = reactive({ title: '', subtitle: '', paragraphs: '' })
const analysisForm = reactive({ metric: '', groupBy: '', goal: '' })
const queryForm = reactive({ query: 'monthly_sales', params: '', page: '1', pageSize: '10' })

function formatPluginExample(example: unknown): string {
  if (example === undefined || example === null) return '{}'
  try {
    return JSON.stringify(example, null, 2)
  } catch {
    return '{}'
  }
}
const pluginInput = ref(isPlugin.value ? formatPluginExample(props.skill.example) : '')

const errors = reactive({
  title: '',
  subtitle: '',
  paragraphs: '',
  file: '',
  query: '',
  params: '',
  page: '',
  pageSize: '',
  plugin: '',
})

const submitError = ref('')

/* ------------------------------ 文件上传 ------------------------------ */

const csvInput = ref<HTMLInputElement | null>(null)
const uploadingFile = ref(false)
const uploadedFile = ref<FileUploadResult | null>(null)
const uploadError = ref('')

function pickCsv(): void {
  if (uploadingFile.value) return
  csvInput.value?.click()
}

function removeCsv(): void {
  if (uploadingFile.value) return
  uploadedFile.value = null
  uploadError.value = ''
  errors.file = ''
}

async function handleCsvChange(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  uploadError.value = ''
  errors.file = ''
  if (!file.name.toLowerCase().endsWith('.csv')) {
    uploadError.value = '仅支持 .csv 文件'
    toast.warning(uploadError.value)
    return
  }
  if (file.size === 0) {
    uploadError.value = '文件为空，请选择包含数据的 CSV 文件'
    toast.warning(uploadError.value)
    return
  }
  if (file.size > 10 * 1024 * 1024) {
    uploadError.value = 'CSV 文件不能超过 10MB'
    toast.warning(uploadError.value)
    return
  }
  uploadingFile.value = true
  try {
    const result = await uploadCsv(file)
    if (!mounted) return
    uploadedFile.value = result
    toast.success(`CSV 已上传：${result.filename}`)
  } catch (error) {
    if (!mounted) return
    uploadError.value = getErrorMessage(error, 'CSV 上传失败，请检查文件后重试')
    toast.error(uploadError.value)
    uploadedFile.value = null
  } finally {
    uploadingFile.value = false
  }
}

/* ------------------------------ 任务与轮询 ------------------------------ */

const currentJob = ref<Job | null>(null)
const submitting = ref(false)
const cancelling = ref(false)
const pollError = ref('')

const recentJobs = ref<Job[]>([])
const recentLoading = ref(false)
const recentError = ref('')

const { downloading, artifactKey, download: downloadArtifactFile } = useArtifactDownload()

let pollTimer: number | null = null
let pollSeq = 0
let mounted = true

function isTerminal(status: string): boolean {
  return status === 'succeeded' || status === 'failed' || status === 'cancelled'
}

const activeJob = computed<Job | null>(() =>
  currentJob.value && !isTerminal(currentJob.value.status) ? currentJob.value : null,
)

const progressPercent = computed(() => {
  const raw = Number(currentJob.value?.progress ?? 0)
  if (!Number.isFinite(raw)) return 0
  return Math.max(0, Math.min(100, Math.round(raw)))
})

const progressToneClass = computed(() => {
  const status = currentJob.value?.status
  if (status === 'succeeded') return 'is-success'
  if (status === 'failed') return 'is-error'
  if (status === 'cancelled') return 'is-amber'
  return ''
})

const currentArtifacts = computed<Artifact[]>(() => currentJob.value?.artifacts ?? [])

const resultSummary = computed<string>(() => {
  const result = currentJob.value?.result
  if (result && typeof result === 'object' && 'summary' in result) {
    const summary = (result as Record<string, unknown>).summary
    if (typeof summary === 'string') return summary
  }
  return ''
})

const resultJson = computed<string>(() => {
  const result = currentJob.value?.result
  if (result === null || result === undefined) return ''
  try {
    return JSON.stringify(result, null, 2)
  } catch {
    return String(result)
  }
})

const canSubmit = computed(
  () => isSupported.value && !submitting.value && !activeJob.value && !uploadingFile.value,
)

const submitHint = computed(() => {
  if (!isSupported.value) return '该技能类型暂不支持在线试运行'
  if (submitting.value) return '正在提交任务…'
  if (activeJob.value) return '当前任务尚未结束，请等待完成或先取消任务'
  if (uploadingFile.value) return 'CSV 正在上传，请稍候'
  if (isPlugin.value) return '提交后由后台任务执行 Python 技能插件；可随时取消，关闭弹窗不会取消任务'
  return '提交后任务在后台执行，可随时取消；关闭弹窗不会取消任务'
})

async function loadRecent(silent = false): Promise<void> {
  if (!silent) recentLoading.value = true
  recentError.value = ''
  try {
    recentJobs.value = await listJobs(20)
  } catch (error) {
    recentError.value = getErrorMessage(error, '加载最近任务失败，请稍后重试')
    if (!silent && mounted) toast.error(recentError.value)
  } finally {
    recentLoading.value = false
  }
}

function stopPolling(): void {
  pollSeq += 1
  if (pollTimer !== null) {
    window.clearTimeout(pollTimer)
    pollTimer = null
  }
}

async function handleJobFinished(job: Job): Promise<void> {
  stopPolling()
  void loadRecent(true)
  if (!mounted) return
  if (job.status === 'succeeded') {
    toast.success('任务已完成，可查看结果与下载产物')
  } else if (job.status === 'failed') {
    toast.error(`任务失败：${job.error || '未返回错误详情'}`)
  } else if (job.status === 'cancelled') {
    toast.info('任务已取消')
  }
}

async function pollJob(jobId: number, seq: number): Promise<void> {
  if (!mounted || seq !== pollSeq) return
  try {
    const latest = await getJob(jobId)
    if (!mounted || seq !== pollSeq) return
    currentJob.value = latest
    pollError.value = ''
    if (isTerminal(latest.status)) {
      pollTimer = null
      await handleJobFinished(latest)
      return
    }
    pollTimer = window.setTimeout(() => {
      void pollJob(jobId, seq)
    }, 800)
  } catch (error) {
    if (!mounted || seq !== pollSeq) return
    pollError.value = getErrorMessage(error, '任务状态查询失败，请稍后重试')
    pollTimer = null
  }
}

function startPolling(jobId: number): void {
  stopPolling()
  pollError.value = ''
  const seq = ++pollSeq
  pollTimer = window.setTimeout(() => {
    void pollJob(jobId, seq)
  }, 800)
}

function resumePolling(): void {
  const job = currentJob.value
  if (!job || isTerminal(job.status) || submitting.value) return
  startPolling(job.id)
}

async function handleCancel(): Promise<void> {
  const job = currentJob.value
  if (!job || isTerminal(job.status) || cancelling.value) return
  cancelling.value = true
  try {
    const updated = await cancelJob(job.id)
    if (!mounted) return
    currentJob.value = updated
    if (isTerminal(updated.status)) {
      stopPolling()
      void loadRecent(true)
      if (updated.status === 'cancelled') toast.info('任务已取消')
      else if (updated.status === 'succeeded') toast.success('任务已完成（取消请求到达前已结束）')
      else if (updated.status === 'failed') toast.error(`任务失败：${updated.error || '未返回错误详情'}`)
    }
  } catch (error) {
    if (mounted) toast.error(getErrorMessage(error, '取消任务失败，请稍后重试'))
  } finally {
    cancelling.value = false
  }
}

/* ------------------------------ 校验与提交 ------------------------------ */

function resetErrors(): void {
  errors.title = ''
  errors.subtitle = ''
  errors.paragraphs = ''
  errors.file = ''
  errors.query = ''
  errors.params = ''
  errors.page = ''
  errors.pageSize = ''
  errors.plugin = ''
  submitError.value = ''
}

function buildDocumentInput(): Record<string, unknown> | null {
  const title = docForm.title.trim()
  const subtitle = docForm.subtitle.trim()
  if (!title) errors.title = '请输入文档标题'
  else if (title.length > 200) errors.title = '标题最多 200 个字符'
  if (subtitle.length > 200) errors.subtitle = '副标题最多 200 个字符'
  const paragraphs = docForm.paragraphs
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0)
  if (paragraphs.length === 0) errors.paragraphs = '请至少填写一段正文（每行一段）'
  if (errors.title || errors.subtitle || errors.paragraphs) return null
  const input: Record<string, unknown> = { title, paragraphs }
  if (subtitle) input.subtitle = subtitle
  return input
}

function buildAnalysisInput(): Record<string, unknown> | null {
  if (!uploadedFile.value) {
    errors.file = '请先上传 CSV 文件'
    return null
  }
  const input: Record<string, unknown> = { file_id: uploadedFile.value.id }
  const metric = analysisForm.metric.trim()
  const groupBy = analysisForm.groupBy.trim()
  const goal = analysisForm.goal.trim()
  if (metric) input.metric = metric
  if (groupBy) input.group_by = groupBy
  if (goal) input.goal = goal
  return input
}

function buildQueryInput(): Record<string, unknown> | null {
  const query = queryForm.query
  if (!QUERY_OPTIONS.some((item) => item.value === query)) errors.query = '请选择业务查询'

  let params: Record<string, unknown> | undefined
  const rawParams = queryForm.params.trim()
  if (rawParams) {
    try {
      const parsed: unknown = JSON.parse(rawParams)
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        errors.params = '查询参数必须是 JSON 对象，例如 {"month":"2026-12"}'
      } else {
        params = parsed as Record<string, unknown>
      }
    } catch {
      errors.params = '查询参数不是合法的 JSON，请检查引号、逗号与括号'
    }
  }

  const pageNum = Number(queryForm.page)
  if (!Number.isInteger(pageNum) || pageNum < 1) errors.page = '页码必须为大于等于 1 的整数'
  const sizeNum = Number(queryForm.pageSize)
  if (!Number.isInteger(sizeNum) || sizeNum < 1 || sizeNum > 100) {
    errors.pageSize = '每页条数必须为 1–100 的整数'
  }
  if (errors.query || errors.params || errors.page || errors.pageSize) return null

  const input: Record<string, unknown> = { query, page: pageNum, page_size: sizeNum }
  if (params) input.params = params
  return input
}

function buildPluginInput(): Record<string, unknown> | null {
  const raw = pluginInput.value.trim()
  if (!raw) {
    errors.plugin = '请输入插件输入（JSON 对象）'
    return null
  }
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    errors.plugin = '输入不是合法的 JSON，请检查引号、逗号与括号'
    return null
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    errors.plugin = '插件输入必须是 JSON 对象（{...}），不能是数组或基础类型'
    return null
  }
  return parsed as Record<string, unknown>
}

async function handleSubmit(): Promise<void> {
  if (submitting.value || activeJob.value) return
  if (uploadingFile.value) {
    toast.info('CSV 正在上传，请稍候')
    return
  }
  resetErrors()
  let input: Record<string, unknown> | null = null
  if (isDocument.value) input = buildDocumentInput()
  else if (isAnalysis.value) input = buildAnalysisInput()
  else if (isQuery.value) input = buildQueryInput()
  else if (isPlugin.value) input = buildPluginInput()
  else {
    submitError.value = '该技能类型暂不支持在线试运行（仅内置技能与技能插件支持）'
    return
  }
  if (!input) return

  submitting.value = true
  pollError.value = ''
  stopPolling()
  try {
    const job = await createJob(props.skill.id, input)
    if (!mounted) return
    currentJob.value = job
    toast.success('任务已提交，正在后台执行')
    void loadRecent(true)
    if (isTerminal(job.status)) {
      await handleJobFinished(job)
    } else {
      startPolling(job.id)
    }
  } catch (error) {
    if (!mounted) return
    submitError.value = getErrorMessage(error, '提交任务失败，请稍后重试')
    toast.error(submitError.value)
  } finally {
    submitting.value = false
  }
}

function handleClose(): void {
  if (submitting.value) return
  emit('close')
}

onMounted(() => {
  void loadRecent()
})

onBeforeUnmount(() => {
  mounted = false
  stopPolling()
})
</script>

<template>
  <Modal
    :open="true"
    :title="modalTitle"
    :subtitle="modalSubtitle"
    size="xl"
    :closable="!submitting"
    @close="handleClose"
  >
    <div class="run-body">
      <!-- 技能信息条 -->
      <div class="run-skill-strip">
        <span class="run-skill-symbol" :class="`tone-${skillKindTone(skill.kind)}`" aria-hidden="true">
          {{ skillKindSymbol(skill.kind) }}
        </span>
        <div class="run-skill-text">
          <strong>{{ skill.name }}</strong>
          <span>{{ skill.description || '暂无用途说明' }}</span>
        </div>
        <div class="run-skill-badges">
          <span class="badge" :class="`tone-${skillKindTone(skill.kind)}`">{{ skill.kind_label }}</span>
          <span class="badge tone-blue">v{{ displayVersion }}</span>
          <span v-if="isPlugin && skill.plugin?.author" class="badge tone-violet">
            作者 {{ skill.plugin.author }}
          </span>
        </div>
      </div>

      <!-- 输入表单 -->
      <section class="run-form" aria-labelledby="run-form-title">
        <div class="run-section-head">
          <h4 id="run-form-title" class="run-section-title">
            <span class="run-section-icon"><Icon name="edit" :size="14" /></span>
            输入参数
          </h4>
          <span class="run-section-hint">带 * 为必填项；字段与技能输入 Schema 对应</span>
        </div>

        <div v-if="!isSupported" class="alert alert-warning" role="status">
          <span class="alert-icon"><Icon name="alert" :size="16" /></span>
          <span class="alert-body">当前技能类型不支持在线试运行。只有内置技能与技能插件（Python 脚本）可以提交任务。</span>
        </div>

        <!-- 文档生成 -->
        <template v-if="isDocument">
          <div class="form-grid form-grid-2">
            <div class="field">
              <div class="form-label-row">
                <label class="form-label" for="run-doc-title">文档标题 <span class="req">*</span></label>
                <span class="form-counter">{{ docForm.title.length }} / 200</span>
              </div>
              <input
                id="run-doc-title"
                v-model="docForm.title"
                class="input"
                :class="{ invalid: errors.title }"
                type="text"
                maxlength="200"
                placeholder="例如：月度业务报告"
                autocomplete="off"
                @input="errors.title = ''; submitError = ''"
              />
              <p v-if="errors.title" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.title }}</p>
            </div>
            <div class="field">
              <div class="form-label-row">
                <label class="form-label" for="run-doc-subtitle">副标题 <span class="optional">选填</span></label>
                <span class="form-counter">{{ docForm.subtitle.length }} / 200</span>
              </div>
              <input
                id="run-doc-subtitle"
                v-model="docForm.subtitle"
                class="input"
                :class="{ invalid: errors.subtitle }"
                type="text"
                maxlength="200"
                placeholder="例如：2026 年 12 月"
                autocomplete="off"
                @input="errors.subtitle = ''; submitError = ''"
              />
              <p v-if="errors.subtitle" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.subtitle }}</p>
            </div>
          </div>
          <div class="field">
            <div class="form-label-row">
              <label class="form-label" for="run-doc-paragraphs">正文段落 <span class="req">*</span></label>
              <span class="form-hint">每行一段；以 ## 开头可写小标题</span>
            </div>
            <textarea
              id="run-doc-paragraphs"
              v-model="docForm.paragraphs"
              class="textarea"
              :class="{ invalid: errors.paragraphs }"
              rows="7"
              placeholder="## 本月摘要&#10;本月整体业务保持增长，重点客户续约率稳定。&#10;## 关键指标&#10;销售额、回款率与新增客户数均达到预期目标。&#10;## 待确认事项&#10;请业务负责人补充下月预测与资源需求。"
              @input="errors.paragraphs = ''; submitError = ''"
            ></textarea>
            <p v-if="errors.paragraphs" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.paragraphs }}</p>
            <p v-else class="form-hint">生成结果为可下载的 DOCX 文档；空行会被忽略，每一行作为一个段落写入。</p>
          </div>
        </template>

        <!-- 数据分析 -->
        <template v-else-if="isAnalysis">
          <div class="field">
            <label class="form-label">CSV 文件 <span class="req">*</span></label>
            <input
              ref="csvInput"
              class="sr-only"
              type="file"
              accept=".csv,text/csv"
              tabindex="-1"
              aria-hidden="true"
              @change="handleCsvChange"
            />
            <div
              v-if="!uploadedFile"
              class="csv-drop"
              :class="{ 'is-uploading': uploadingFile, 'is-error': !!uploadError || !!errors.file }"
              role="button"
              tabindex="0"
              :aria-busy="uploadingFile"
              aria-label="选择并上传 CSV 文件"
              @click="pickCsv"
              @keydown.enter.prevent="pickCsv"
              @keydown.space.prevent="pickCsv"
            >
              <span class="csv-drop-icon">
                <span v-if="uploadingFile" class="spinner"></span>
                <Icon v-else name="upload" :size="21" />
              </span>
              <div class="csv-drop-text">
                <strong>{{ uploadingFile ? '正在上传 CSV…' : '点击选择 CSV 文件' }}</strong>
                <span>支持 UTF-8 / GBK 编码，文件不超过 10MB；上传成功后自动获得文件编号</span>
              </div>
            </div>
            <div v-else class="csv-selected">
              <span class="csv-file-icon"><Icon name="file" :size="18" /></span>
              <div class="csv-file-info">
                <strong class="truncate" :title="uploadedFile.filename">{{ uploadedFile.filename }}</strong>
                <span>{{ formatFileSize(uploadedFile.size) }} · 文件编号 #{{ uploadedFile.id }} · 上传成功</span>
              </div>
              <div class="csv-file-actions">
                <button type="button" class="btn btn-secondary btn-sm" :disabled="uploadingFile" @click="pickCsv">
                  <Icon name="refresh" :size="13" /> 更换
                </button>
                <button type="button" class="btn btn-ghost btn-sm" :disabled="uploadingFile" @click="removeCsv">
                  <Icon name="close" :size="13" /> 移除
                </button>
              </div>
            </div>
            <p v-if="uploadError" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ uploadError }}</p>
            <p v-if="errors.file" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.file }}</p>
            <p v-else-if="!uploadError" class="form-hint">可先按“指标列 / 分组列”填写 CSV 表头中的列名；留空时由系统自动选择数值列。</p>
          </div>
          <div class="form-grid form-grid-2">
            <div class="field">
              <label class="form-label" for="run-analysis-metric">指标列 <span class="optional">选填</span></label>
              <input
                id="run-analysis-metric"
                v-model="analysisForm.metric"
                class="input"
                type="text"
                placeholder="例如：amount"
                autocomplete="off"
                @input="submitError = ''"
              />
              <p class="form-hint">要分析的数值列名；留空时自动选择第一个数值列。</p>
            </div>
            <div class="field">
              <label class="form-label" for="run-analysis-group">分组列 <span class="optional">选填</span></label>
              <input
                id="run-analysis-group"
                v-model="analysisForm.groupBy"
                class="input"
                type="text"
                placeholder="例如：region"
                autocomplete="off"
                @input="submitError = ''"
              />
              <p class="form-hint">按该列分组统计（Top 10）；留空则只做整体统计。</p>
            </div>
          </div>
          <div class="field">
            <label class="form-label" for="run-analysis-goal">分析目标 <span class="optional">选填</span></label>
            <textarea
              id="run-analysis-goal"
              v-model="analysisForm.goal"
              class="textarea"
              rows="2"
              placeholder="例如：按区域查看销售额分布与异常"
              @input="submitError = ''"
            ></textarea>
            <p class="form-hint">填写你想关注的业务问题，会体现在任务标题与结果摘要中。</p>
          </div>
        </template>

        <!-- 业务查询 -->
        <template v-else-if="isQuery">
          <div class="form-grid form-grid-3">
            <div class="field">
              <label class="form-label" for="run-query-name">业务查询 <span class="req">*</span></label>
              <select
                id="run-query-name"
                v-model="queryForm.query"
                class="select"
                :class="{ invalid: errors.query }"
                @change="errors.query = ''; submitError = ''"
              >
                <option v-for="option in QUERY_OPTIONS" :key="option.value" :value="option.value">
                  {{ option.label }}（{{ option.value }}）
                </option>
              </select>
              <p v-if="errors.query" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.query }}</p>
              <p v-else class="form-hint">
                {{ QUERY_OPTIONS.find((item) => item.value === queryForm.query)?.desc || '选择预定义查询' }}
              </p>
            </div>
            <div class="field">
              <label class="form-label" for="run-query-page">页码</label>
              <input
                id="run-query-page"
                v-model="queryForm.page"
                class="input"
                :class="{ invalid: errors.page }"
                type="number"
                min="1"
                step="1"
                inputmode="numeric"
                @input="errors.page = ''; submitError = ''"
              />
              <p v-if="errors.page" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.page }}</p>
            </div>
            <div class="field">
              <label class="form-label" for="run-query-size">每页条数</label>
              <input
                id="run-query-size"
                v-model="queryForm.pageSize"
                class="input"
                :class="{ invalid: errors.pageSize }"
                type="number"
                min="1"
                max="100"
                step="1"
                inputmode="numeric"
                @input="errors.pageSize = ''; submitError = ''"
              />
              <p v-if="errors.pageSize" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.pageSize }}</p>
            </div>
          </div>
          <div class="field">
            <div class="form-label-row">
              <label class="form-label" for="run-query-params">查询参数（JSON） <span class="optional">选填</span></label>
              <span class="form-hint">必须是 JSON 对象</span>
            </div>
            <textarea
              id="run-query-params"
              v-model="queryForm.params"
              class="textarea code-textarea"
              :class="{ invalid: errors.params }"
              rows="3"
              spellcheck="false"
              placeholder='例如：{"month":"2026-12","department":"销售一部"}'
              @input="errors.params = ''; submitError = ''"
            ></textarea>
            <p v-if="errors.params" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.params }}</p>
            <p v-else class="form-hint">
              常用参数：月度销售 month / department；员工查询 employee_no / keyword / department；库存查询 keyword / warehouse / category。
            </p>
          </div>
        </template>

        <!-- 技能插件（Python）：通用 JSON 输入 -->
        <template v-else-if="isPlugin">
          <div class="plugin-run-info">
            <span class="badge tone-violet"><Icon name="plug" :size="11" /> 技能插件</span>
            <span v-if="skill.plugin?.slug" class="mono">插件标识：{{ skill.plugin.slug }}</span>
            <span v-if="skill.plugin?.author">作者：{{ skill.plugin.author }}</span>
            <span>版本：v{{ displayVersion }}</span>
          </div>
          <div class="field">
            <div class="form-label-row">
              <label class="form-label" for="run-plugin-input">插件输入（JSON） <span class="req">*</span></label>
              <span class="form-hint">必须是 JSON 对象；已按插件示例预填</span>
            </div>
            <textarea
              id="run-plugin-input"
              data-testid="run-plugin-input"
              v-model="pluginInput"
              class="textarea code-textarea plugin-input-area"
              :class="{ invalid: errors.plugin }"
              rows="12"
              spellcheck="false"
              placeholder='例如：{"values": [1, 2, 3]}'
              @input="errors.plugin = ''; submitError = ''"
            ></textarea>
            <p v-if="errors.plugin" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.plugin }}</p>
            <p v-else class="form-hint">
              按插件 manifest 的 input_schema 填写；示例来自 input_schema 的 x-example。
              提交后由后台任务执行插件并返回结果/产物；插件开发说明见 <code>docs/07-技能插件开发指南.md</code>。
            </p>
          </div>
        </template>
      </section>

      <!-- 提交错误 -->
      <div v-if="submitError" class="alert alert-error" role="alert">
        <span class="alert-icon"><Icon name="alert" :size="16" /></span>
        <span class="alert-body">{{ submitError }}</span>
      </div>

      <!-- 当前任务 -->
      <section v-if="currentJob" class="job-panel" :class="`job-${currentJob.status}`" aria-live="polite">
        <div class="job-head">
          <div class="job-head-text">
            <span class="job-eyebrow">当前任务 · #{{ currentJob.id }}</span>
            <h4 class="job-title">{{ currentJob.title }}</h4>
          </div>
          <span class="badge badge-lg" :class="`tone-${jobStatusTone(currentJob.status)}`">
            <span v-if="currentJob.status === 'running' || currentJob.status === 'pending'" class="spinner spinner-sm" aria-hidden="true"></span>
            {{ jobStatusLabel(currentJob.status) }}
          </span>
        </div>

        <div class="job-progress-row">
          <div class="progress" role="progressbar" :aria-valuenow="progressPercent" aria-valuemin="0" aria-valuemax="100" :aria-label="`任务进度 ${progressPercent}%`">
            <div class="progress-fill" :class="progressToneClass" :style="{ width: `${progressPercent}%` }"></div>
          </div>
          <span class="job-progress-text">{{ progressPercent }}%</span>
        </div>

        <div class="job-meta-row">
          <span><Icon name="clock" :size="11" /> 提交于 {{ formatDateTime(currentJob.created_at) }}</span>
          <span v-if="currentJob.started_at"><Icon name="play" :size="11" /> 开始于 {{ formatDateTime(currentJob.started_at) }}</span>
          <span v-if="currentJob.finished_at"><Icon name="check" :size="11" /> 结束于 {{ formatDateTime(currentJob.finished_at) }}</span>
        </div>

        <!-- 轮询失败提示 -->
        <div v-if="pollError" class="alert alert-warning" role="alert">
          <span class="alert-icon"><Icon name="alert" :size="15" /></span>
          <span class="alert-body">{{ pollError }}（已停止自动刷新，任务可能仍在后台执行）</span>
          <button type="button" class="btn btn-sm btn-secondary" @click="resumePolling">
            <Icon name="refresh" :size="13" /> 继续查询
          </button>
        </div>

        <!-- 失败 / 取消 -->
        <div v-if="currentJob.status === 'failed'" class="alert alert-error" role="alert">
          <span class="alert-icon"><Icon name="alert" :size="16" /></span>
          <div class="alert-body">
            <div class="alert-title">任务执行失败</div>
            {{ currentJob.error || '未返回错误详情，请检查输入后重试。' }}
          </div>
        </div>
        <div v-else-if="currentJob.status === 'cancelled'" class="alert alert-warning" role="status">
          <span class="alert-icon"><Icon name="info" :size="16" /></span>
          <span class="alert-body">任务已取消，不会继续执行。你可以调整输入后重新提交。</span>
        </div>

        <!-- 运行中：取消按钮 -->
        <div v-if="activeJob" class="job-running-bar">
          <span class="job-running-text">
            <span class="spinner spinner-sm" aria-hidden="true"></span>
            {{ currentJob.status === 'pending' ? '任务排队中，等待执行…' : '任务执行中，正在轮询进度…' }}
          </span>
          <button
            type="button"
            class="btn btn-danger-soft btn-sm"
            :disabled="cancelling"
            @click="handleCancel"
          >
            <span v-if="cancelling" class="spinner spinner-sm" aria-hidden="true"></span>
            <Icon v-else name="stop" :size="13" />
            {{ cancelling ? '正在取消…' : '取消任务' }}
          </button>
        </div>

        <!-- 成功：结果摘要与 JSON -->
        <template v-if="currentJob.status === 'succeeded'">
          <div class="job-result">
            <div class="job-subhead">
              <h5><Icon name="check" :size="14" /> 结果摘要</h5>
              <span v-if="currentJob.skill_name" class="job-result-skill">{{ currentJob.skill_name }}</span>
            </div>
            <p v-if="resultSummary" class="job-summary">{{ resultSummary }}</p>
            <p v-else-if="!resultJson" class="job-summary muted">任务已完成，未返回额外结果内容；如有产物请在下方下载。</p>
            <details v-if="resultJson" class="result-details" :open="!resultSummary">
              <summary>{{ resultSummary ? '查看完整结果 JSON' : '结果 JSON' }}</summary>
              <pre class="code-panel">{{ resultJson }}</pre>
            </details>
          </div>

          <!-- 产物 -->
          <div v-if="currentArtifacts.length > 0" class="job-artifacts">
            <div class="job-subhead">
              <h5><Icon name="file" :size="14" /> 产物（{{ currentArtifacts.length }}）</h5>
              <span class="job-artifacts-hint">下载使用带登录凭证的请求，保存为本地文件</span>
            </div>
            <div class="artifact-grid">
              <div v-for="artifact in currentArtifacts" :key="artifact.id" class="artifact-card">
                <span class="artifact-icon"><Icon name="file" :size="17" /></span>
                <div class="artifact-info">
                  <strong class="truncate" :title="artifact.filename">{{ artifact.filename }}</strong>
                  <span>
                    {{ formatFileSize(artifact.size) }}
                    <template v-if="artifact.content_type"> · {{ artifact.content_type }}</template>
                  </span>
                </div>
                <button
                  type="button"
                  class="btn btn-soft btn-sm artifact-download-btn"
                  :disabled="downloading.has(artifactKey(artifact))"
                  @click="downloadArtifactFile(artifact)"
                >
                  <span v-if="downloading.has(artifactKey(artifact))" class="spinner spinner-sm" aria-hidden="true"></span>
                  <Icon v-else name="download" :size="13" />
                  {{ downloading.has(artifactKey(artifact)) ? '下载中…' : '下载' }}
                </button>
              </div>
            </div>
          </div>
        </template>
      </section>

      <!-- 最近任务 -->
      <section class="recent-section" aria-labelledby="recent-jobs-title">
        <div class="recent-head">
          <div>
            <h4 id="recent-jobs-title" class="recent-title">
              <span class="run-section-icon"><Icon name="history" :size="14" /></span>
              最近任务
              <span class="badge tone-slate">{{ recentJobs.length }}</span>
            </h4>
            <p class="recent-sub">展示最近 20 条任务（含本次提交），可刷新状态并下载产物；历史运行中的任务可重新进入任务查询。</p>
          </div>
          <button
            type="button"
            class="btn btn-secondary btn-sm"
            :disabled="recentLoading"
            @click="loadRecent()"
          >
            <Icon name="refresh" :size="13" :class="{ 'spin-icon': recentLoading }" />
            {{ recentLoading ? '刷新中…' : '刷新' }}
          </button>
        </div>

        <div v-if="recentError" class="alert alert-error" role="alert">
          <span class="alert-icon"><Icon name="alert" :size="15" /></span>
          <span class="alert-body">{{ recentError }}</span>
          <button type="button" class="btn btn-sm btn-secondary" @click="loadRecent()">
            <Icon name="refresh" :size="13" /> 重试
          </button>
        </div>

        <div v-if="recentLoading && recentJobs.length === 0" class="recent-skeleton" aria-busy="true">
          <div v-for="index in 2" :key="index" class="recent-skeleton-row">
            <div class="skeleton skeleton-line w-55" style="height: 14px"></div>
            <div class="skeleton skeleton-line w-85"></div>
            <div class="skeleton skeleton-line w-40" style="margin-bottom: 0"></div>
          </div>
        </div>

        <EmptyState
          v-else-if="recentJobs.length === 0 && !recentError"
          compact
          icon="inbox"
          title="还没有任务记录"
          description="提交一次试运行后，任务会出现在这里，可与本次结果一起对比。"
        />

        <div v-else-if="recentJobs.length > 0" class="recent-list">
          <article v-for="job in recentJobs" :key="job.id" class="recent-job">
            <div class="recent-job-main">
              <div class="recent-job-top">
                <span class="badge" :class="`tone-${jobStatusTone(job.status)}`">
                  <span v-if="job.status === 'running' || job.status === 'pending'" class="spinner spinner-sm" aria-hidden="true"></span>
                  {{ jobStatusLabel(job.status) }}
                </span>
                <strong class="recent-job-title truncate" :title="job.title">{{ job.title }}</strong>
                <span class="recent-job-id">#{{ job.id }}</span>
              </div>
              <div class="recent-job-meta">
                <span><Icon name="clock" :size="11" /> {{ formatDateTime(job.created_at) }}</span>
                <span v-if="job.skill_name"><Icon name="layers" :size="11" /> {{ job.skill_name }}</span>
                <span v-if="job.status === 'failed' && job.error" class="recent-job-error" :title="job.error">
                  <Icon name="alert" :size="11" /> {{ job.error }}
                </span>
                <span v-else-if="job.result && typeof job.result === 'object' && typeof (job.result as Record<string, unknown>).summary === 'string'" class="recent-job-summary">
                  {{ (job.result as Record<string, unknown>).summary }}
                </span>
              </div>
            </div>
            <div v-if="job.artifacts.length > 0" class="recent-job-artifacts">
              <button
                v-for="artifact in job.artifacts"
                :key="artifact.id"
                type="button"
                class="artifact-btn"
                :disabled="downloading.has(artifactKey(artifact))"
                :title="`下载产物：${artifact.filename}`"
                @click="downloadArtifactFile(artifact)"
              >
                <span v-if="downloading.has(artifactKey(artifact))" class="spinner spinner-sm" aria-hidden="true"></span>
                <Icon v-else name="download" :size="12" />
                <span class="artifact-btn-name">{{ artifact.filename }}</span>
              </button>
            </div>
          </article>
        </div>
      </section>
    </div>

    <template #footer>
      <span class="foot-note">
        <Icon name="info" :size="13" />
        {{ submitHint }}
      </span>
      <button type="button" class="btn btn-secondary" :disabled="submitting" @click="handleClose">关闭</button>
      <button
        type="button"
        class="btn btn-primary"
        :disabled="!canSubmit"
        :title="canSubmit ? '提交任务并开始轮询' : submitHint"
        @click="handleSubmit"
      >
        <span v-if="submitting" class="spinner spinner-sm spinner-on-primary" aria-hidden="true"></span>
        <Icon v-else name="play" :size="14" />
        {{ submitting ? '正在提交…' : '提交试运行' }}
      </button>
    </template>
  </Modal>
</template>

<style scoped>
.run-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.run-skill-strip {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 10px 12px;
  border-radius: 13px;
  background: linear-gradient(135deg, #f7fbff, #f1f8ff);
  border: 1px solid #e5f0fb;
}
.run-skill-symbol {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  flex: none;
  border-radius: 11px;
  font-family: var(--font-symbol);
  font-size: 18px;
  line-height: 1;
  color: var(--tone-fg, var(--blue-700));
  background: var(--tone-bg, var(--blue-soft));
  border: 1px solid var(--tone-line, var(--blue-line));
}
.run-skill-text {
  flex: 1;
  min-width: 160px;
  display: flex;
  flex-direction: column;
  gap: 1px;
  line-height: 1.5;
}
.run-skill-text strong {
  font-size: 13px;
  font-weight: 650;
  color: #264563;
}
.run-skill-text span {
  font-size: 11px;
  color: #8499b0;
}
.run-skill-badges {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}

.run-form {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 13px 14px;
  border-radius: 15px;
  border: 1px solid var(--line-soft);
  background: #fff;
}
.run-section-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.run-section-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13.5px;
  font-weight: 700;
  color: var(--ink-strong);
  line-height: 1.5;
}
.run-section-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 8px;
  background: var(--blue-soft);
  color: #2f6bb7;
}
.run-section-hint {
  font-size: 10.5px;
  color: #93a6ba;
}
.run-form .form-grid {
  gap: 11px;
}
.run-form .form-hint {
  font-size: 10.5px;
}
.plugin-run-info {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 10px;
  padding: 7px 10px;
  border: 1px solid #eee8fb;
  border-radius: 10px;
  background: #f8f5ff;
  color: #74669a;
  font-size: 10.5px;
  line-height: 1.55;
}
.plugin-input-area {
  min-height: 190px;
}
.code-textarea {
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 1.65;
  min-height: 82px;
}

/* CSV 上传 */
.csv-drop {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 13px 14px;
  border-radius: 13px;
  border: 1.5px dashed #c9dff6;
  background: #fbfdff;
  cursor: pointer;
  transition: border-color 0.16s ease, background 0.16s ease, box-shadow 0.16s ease;
}
.csv-drop:hover,
.csv-drop:focus-visible {
  border-color: #8ebcef;
  background: #f5faff;
  box-shadow: 0 0 0 3px rgba(80, 148, 226, 0.1);
  outline: none;
}
.csv-drop.is-uploading {
  cursor: wait;
  background: #f5faff;
}
.csv-drop.is-error {
  border-color: #e9b7b4;
  background: #fffafa;
}
.csv-drop-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  flex: none;
  border-radius: 11px;
  background: #e9f3ff;
  color: #3473be;
}
.csv-drop-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  line-height: 1.5;
}
.csv-drop-text strong {
  font-size: 12.5px;
  font-weight: 650;
  color: #2b4a68;
}
.csv-drop-text span {
  font-size: 10.5px;
  color: #8499b0;
}
.csv-selected {
  display: flex;
  align-items: center;
  gap: 9px;
  flex-wrap: wrap;
  padding: 9px 11px;
  border-radius: 12px;
  border: 1px solid #cfe9df;
  background: #f7fcfa;
}
.csv-file-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  flex: none;
  border-radius: 9px;
  background: #e6f7f0;
  color: #1e8a63;
}
.csv-file-info {
  flex: 1;
  min-width: 140px;
  display: flex;
  flex-direction: column;
  gap: 1px;
  line-height: 1.45;
}
.csv-file-info strong {
  font-size: 12px;
  font-weight: 650;
  color: #2a4a67;
}
.csv-file-info span {
  font-size: 10px;
  color: #7f98b0;
}
.csv-file-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
  margin-left: auto;
}
.csv-file-actions .btn-sm {
  padding: 4px 8px;
  font-size: 11px;
}

/* 当前任务面板 */
.job-panel {
  display: flex;
  flex-direction: column;
  gap: 9px;
  padding: 13px 14px;
  border-radius: 15px;
  border: 1px solid #d6e8fb;
  background: linear-gradient(180deg, #fbfdff, #f7fbff);
}
.job-panel.job-failed {
  border-color: #f2d4d2;
  background: linear-gradient(180deg, #fffbfb, #fff7f7);
}
.job-panel.job-succeeded {
  border-color: #cfe9df;
  background: linear-gradient(180deg, #fbfffd, #f5fcf9);
}
.job-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 9px;
  flex-wrap: wrap;
}
.job-head-text {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.job-eyebrow {
  font-size: 9.5px;
  font-weight: 650;
  letter-spacing: 0.08em;
  color: #7f9ab5;
}
.job-title {
  font-size: 13.5px;
  font-weight: 700;
  color: #264563;
  line-height: 1.45;
  word-break: break-word;
}
.job-progress-row {
  display: flex;
  align-items: center;
  gap: 9px;
}
.job-progress-row .progress {
  flex: 1;
  height: 8px;
}
.job-progress-text {
  flex: none;
  width: 38px;
  text-align: right;
  font-size: 10.5px;
  font-weight: 650;
  color: #5f7c9a;
  font-variant-numeric: tabular-nums;
}
.job-meta-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 13px;
  font-size: 10px;
  color: #8a9fb5;
}
.job-meta-row span {
  display: inline-flex;
  align-items: center;
  gap: 3px;
}
.job-running-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 9px;
  flex-wrap: wrap;
  padding-top: 2px;
}
.job-running-text {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  color: #5d7c9b;
}
.job-result {
  padding-top: 3px;
  border-top: 1px dashed #e4eef8;
}
.job-subhead {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 6px;
}
.job-subhead h5 {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12.5px;
  font-weight: 700;
  color: #2c4a68;
  line-height: 1.5;
}
.job-result-skill,
.job-artifacts-hint {
  font-size: 10px;
  color: #93a6ba;
}
.job-summary {
  padding: 9px 11px;
  border-radius: 10px;
  background: #f2fbf7;
  border: 1px solid #d5eee3;
  color: #256a50;
  font-size: 12.5px;
  line-height: 1.7;
  word-break: break-word;
}
.job-summary.muted {
  background: #f8fafc;
  border-color: #e8eef5;
  color: #7f94aa;
}
.result-details {
  margin-top: 7px;
  border-radius: 10px;
  border: 1px solid #e7eff8;
  background: #fff;
  overflow: hidden;
}
.result-details summary {
  padding: 6px 9px;
  cursor: pointer;
  font-size: 11px;
  font-weight: 550;
  color: #587594;
  list-style: none;
  user-select: none;
}
.result-details summary::-webkit-details-marker {
  display: none;
}
.result-details summary::before {
  content: '▸';
  display: inline-block;
  margin-right: 5px;
  color: #7d9bb9;
  transition: transform 0.15s ease;
}
.result-details[open] summary::before {
  transform: rotate(90deg);
}
.result-details .code-panel {
  border: 0;
  border-top: 1px solid #eef3f9;
  border-radius: 0;
  max-height: 220px;
}
.job-artifacts {
  padding-top: 3px;
  border-top: 1px dashed #e4eef8;
}
.artifact-grid {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.artifact-card {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 9px;
  border-radius: 11px;
  background: #fff;
  border: 1px solid #e4eef8;
}
.artifact-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  flex: none;
  border-radius: 9px;
  background: #eef6ff;
  color: #3473be;
  border: 1px solid #dcebfa;
}
.artifact-info {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
  line-height: 1.4;
}
.artifact-info strong {
  font-size: 12px;
  font-weight: 600;
  color: #2b4a68;
}
.artifact-info span {
  font-size: 9.5px;
  color: #8a9fb5;
}
.artifact-download-btn {
  flex: none;
  padding: 5px 9px;
  font-size: 11px;
}

/* 最近任务 */
.recent-section {
  display: flex;
  flex-direction: column;
  gap: 9px;
  padding-top: 4px;
  border-top: 1px dashed #e5eef8;
  padding-top: 13px;
}
.recent-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 9px;
  flex-wrap: wrap;
}
.recent-title {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  font-size: 13px;
  font-weight: 700;
  color: var(--ink-strong);
  line-height: 1.5;
}
.recent-sub {
  margin-top: 3px;
  font-size: 10.5px;
  color: #8a9fb5;
  line-height: 1.6;
}
.recent-head .btn-sm {
  flex: none;
  padding: 5px 9px;
  font-size: 11.5px;
}
.recent-skeleton {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.recent-skeleton-row {
  padding: 10px 11px;
  border-radius: 11px;
  border: 1px solid var(--line-soft);
  background: #fbfdff;
}
.recent-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.recent-job {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px 10px;
  border-radius: 11px;
  border: 1px solid var(--line-soft);
  background: #fcfdff;
}
.recent-job-main {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.recent-job-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  min-width: 0;
}
.recent-job-top .badge {
  flex: none;
}
.recent-job-title {
  flex: 1;
  min-width: 60px;
  font-size: 12px;
  font-weight: 600;
  color: #2c4a68;
  line-height: 1.5;
}
.recent-job-id {
  flex: none;
  font-size: 10px;
  color: #9aabbe;
  font-family: var(--font-mono);
}
.recent-job-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 3px 10px;
  font-size: 10px;
  color: #8a9fb5;
  line-height: 1.55;
}
.recent-job-meta span {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  min-width: 0;
}
.recent-job-error {
  color: #b23b3b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}
.recent-job-summary {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
  color: #57738f;
}
.recent-job-artifacts {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.artifact-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 100%;
  padding: 3px 7px;
  border-radius: 7px;
  border: 1px solid #cfe3f8;
  background: #fff;
  color: #2a66ad;
  font-family: inherit;
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1.55;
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
.artifact-btn-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 190px;
}
.spin-icon {
  animation: spin 0.8s linear infinite;
}
.foot-note {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

@media (max-width: 720px) {
  .run-body {
    gap: 11px;
  }
  .run-form {
    padding: 11px 10px;
  }
  .job-panel {
    padding: 11px 10px;
  }
  .run-section-hint {
    display: none;
  }
  .artifact-btn-name {
    max-width: 130px;
  }
  .csv-file-actions {
    width: 100%;
    margin-left: 0;
    padding-left: 43px;
  }
}
</style>
