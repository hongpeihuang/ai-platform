<script setup lang="ts">
/**
 * 管理中心（仅平台管理员；路由守卫已拦截，页面内再做一次兜底）：
 * - CSV 批量导入用户：选择 .csv → preview（不写库）→ 展示每行 ok/duplicate/error 与摘要 →
 *   填写默认密码（默认 User@123）→ 再次上传同一 File 完成导入 → 展示导入结果；
 * - 用户列表：查看员工编号/姓名/部门/角色/状态；角色下拉与启用/停用通过 PATCH 修改；
 * - 当前登录账号的角色与启停被禁用（后端同样有保护）；至少保留一名启用状态的平台管理员。
 */
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import Icon from '../components/Icon.vue'
import EmptyState from '../components/EmptyState.vue'
import {
  getErrorMessage,
  importUsers,
  listAdminUsers,
  patchAdminUser,
  previewUserImport,
} from '../api'
import { authState } from '../auth'
import { toast } from '../toast'
import type {
  AdminUserImportPreview,
  AdminUserImportResult,
  AdminUserImportRow,
  Role,
  User,
} from '../types'
import { copyToClipboard, formatFileSize, roleLabel } from '../utils'

const isAdmin = computed(() => authState.user?.role === 'platform_admin')
const currentUserId = computed(() => authState.user?.id ?? null)

const ROLE_OPTIONS: Array<{ value: Role; label: string }> = [
  { value: 'user', label: '用户' },
  { value: 'content_admin', label: '内容管理员' },
  { value: 'platform_admin', label: '平台管理员' },
]

const CSV_SAMPLE = '员工编号,姓名,部门,角色\nE2001,李四,市场部,用户\nE2002,王五,财务部,内容管理员\nE2003,赵六,信息技术部,平台管理员'
const MAX_CSV_BYTES = 2 * 1024 * 1024

/* ------------------------------ 用户列表 ------------------------------ */

const users = ref<User[]>([])
const loadingUsers = ref(true)
const refreshingUsers = ref(false)
const usersError = ref('')
const userKeyword = ref('')
const userBusy = ref<{ id: number; action: 'role' | 'active' } | null>(null)

/* ------------------------------ CSV 导入 ------------------------------ */

const csvInput = ref<HTMLInputElement | null>(null)
const csvFile = ref<File | null>(null)
const csvMeta = ref<{ name: string; size: number } | null>(null)
const preview = ref<AdminUserImportPreview | null>(null)
const previewLoading = ref(false)
const previewError = ref('')
const defaultPassword = ref('User@123')
const passwordError = ref('')
const importing = ref(false)
const importError = ref('')
const importResult = ref<AdminUserImportResult | null>(null)

const anyUserBusy = computed(() => userBusy.value !== null)

const stats = computed(() => ({
  total: users.value.length,
  active: users.value.filter((user) => user.is_active !== false).length,
  inactive: users.value.filter((user) => user.is_active === false).length,
  admins: users.value.filter((user) => user.role === 'platform_admin').length,
}))

const filteredUsers = computed<User[]>(() => {
  const keyword = userKeyword.value.trim().toLowerCase()
  if (!keyword) return users.value
  return users.value.filter((user) =>
    [user.employee_no, user.name, user.department, roleLabel(user.role), user.role]
      .join(' ')
      .toLowerCase()
      .includes(keyword),
  )
})

const previewOkCount = computed(() => preview.value?.summary.ok ?? 0)
const canConfirmImport = computed(
  () => !!csvFile.value && !!preview.value && previewOkCount.value > 0 && !importing.value && !previewLoading.value,
)

/* ------------------------------ 用户加载 ------------------------------ */

async function loadUsers(silent = false): Promise<void> {
  if (!silent) loadingUsers.value = true
  try {
    users.value = await listAdminUsers()
    usersError.value = ''
  } catch (error) {
    usersError.value = getErrorMessage(error, '加载用户列表失败，请稍后重试')
    if (!silent) toast.error(usersError.value)
  } finally {
    loadingUsers.value = false
    refreshingUsers.value = false
  }
}

async function refreshUsers(): Promise<void> {
  if (refreshingUsers.value) return
  refreshingUsers.value = true
  await loadUsers(true)
}

function replaceUser(updated: User): void {
  const index = users.value.findIndex((item) => item.id === updated.id)
  if (index !== -1) users.value.splice(index, 1, updated)
  else users.value.push(updated)
}

function isUserBusy(id: number, action?: string): boolean {
  const current = userBusy.value
  if (!current || current.id !== id) return false
  return action ? current.action === action : true
}

/* ------------------------------ 用户角色 / 启停 ------------------------------ */

async function handleRoleChange(user: User, event: Event): Promise<void> {
  const el = event.target as HTMLSelectElement
  const previous = user.role
  if (el.value === previous || anyUserBusy.value) {
    el.value = previous
    return
  }
  if (user.id === currentUserId.value) {
    el.value = previous
    toast.warning('不能修改当前登录管理员自己的角色')
    return
  }
  const nextRole = el.value as Role
  userBusy.value = { id: user.id, action: 'role' }
  try {
    const updated = await patchAdminUser(user.id, { role: nextRole })
    replaceUser(updated)
    toast.success(`已将「${updated.name}」的角色修改为${roleLabel(updated.role)}`)
  } catch (error) {
    el.value = previous
    toast.error(getErrorMessage(error, '修改用户角色失败，请稍后重试'))
  } finally {
    userBusy.value = null
  }
}

async function handleToggleActive(user: User): Promise<void> {
  if (anyUserBusy.value) return
  if (user.id === currentUserId.value) {
    toast.warning('不能停用当前登录的管理员账号')
    return
  }
  const next = user.is_active === false
  userBusy.value = { id: user.id, action: 'active' }
  try {
    const updated = await patchAdminUser(user.id, { is_active: next })
    replaceUser(updated)
    toast.success(
      updated.is_active === false ? `已停用用户「${updated.name}」` : `已启用用户「${updated.name}」`,
    )
  } catch (error) {
    toast.error(getErrorMessage(error, '切换用户状态失败，请稍后重试'))
  } finally {
    userBusy.value = null
  }
}

/* ------------------------------ CSV 导入流程 ------------------------------ */

function resetImportState(clearResult = true): void {
  preview.value = null
  csvFile.value = null
  csvMeta.value = null
  previewError.value = ''
  importError.value = ''
  passwordError.value = ''
  if (clearResult) importResult.value = null
}

function pickCsv(): void {
  if (previewLoading.value || importing.value) return
  csvInput.value?.click()
}

async function handleCsvChange(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  previewError.value = ''
  importError.value = ''
  importResult.value = null
  if (!file.name.toLowerCase().endsWith('.csv')) {
    previewError.value = '仅支持 .csv 文件，请重新选择'
    toast.warning(previewError.value)
    return
  }
  if (file.size === 0) {
    previewError.value = 'CSV 文件为空，请检查文件内容后重新选择'
    toast.warning(previewError.value)
    return
  }
  if (file.size > MAX_CSV_BYTES) {
    previewError.value = 'CSV 文件不能超过 2MB，请拆分后重新选择'
    toast.warning(previewError.value)
    return
  }
  csvFile.value = file
  csvMeta.value = { name: file.name, size: file.size }
  preview.value = null
  previewLoading.value = true
  try {
    const data = await previewUserImport(file)
    preview.value = data
    if (data.summary.ok === 0) {
      toast.warning('预览完成：没有可导入的行，请查看重复/错误说明后调整 CSV')
    } else {
      toast.success(`预览完成：共 ${data.summary.total} 行，其中 ${data.summary.ok} 行可导入`)
    }
  } catch (error) {
    previewError.value = getErrorMessage(error, 'CSV 预览失败，请检查表头与内容后重试')
    preview.value = null
    csvFile.value = null
    csvMeta.value = null
    toast.error(previewError.value)
  } finally {
    previewLoading.value = false
  }
}

function resetImport(): void {
  if (previewLoading.value || importing.value) return
  resetImportState(true)
}

function startAnotherImport(): void {
  if (previewLoading.value || importing.value) return
  resetImportState(true)
  pickCsv()
}

async function handleConfirmImport(): Promise<void> {
  const file = csvFile.value
  const currentPreview = preview.value
  if (!file || !currentPreview || importing.value) return
  if (currentPreview.summary.ok === 0) {
    toast.warning('没有可导入的行，请调整 CSV 后重新预览')
    return
  }
  const password = defaultPassword.value.trim()
  if (!password) {
    passwordError.value = '请输入默认密码'
    return
  }
  if (password.length < 6 || password.length > 128) {
    passwordError.value = '默认密码长度必须在 6 到 128 个字符之间'
    return
  }
  passwordError.value = ''
  importError.value = ''
  importing.value = true
  try {
    // 按契约再次上传同一个 File，并附带默认密码
    const result = await importUsers(file, password)
    importResult.value = result
    preview.value = null
    csvFile.value = null
    csvMeta.value = null
    if (result.created > 0) {
      toast.success(`导入完成：已创建 ${result.created} 名用户`)
    } else {
      toast.info('导入完成：没有新增用户（重复或错误行已跳过）')
    }
    if (result.errors.length > 0) {
      toast.warning(`有 ${result.errors.length} 行因错误被跳过，详情见导入结果`)
    }
    await loadUsers(true)
  } catch (error) {
    importError.value = getErrorMessage(error, '导入用户失败，请稍后重试')
    toast.error(importError.value)
  } finally {
    importing.value = false
  }
}

function rowStatusLabel(status: AdminUserImportRow['status']): string {
  if (status === 'ok') return '可导入'
  if (status === 'duplicate') return '重复跳过'
  return '校验失败'
}
function rowStatusTone(status: AdminUserImportRow['status']): string {
  if (status === 'ok') return 'green'
  if (status === 'duplicate') return 'amber'
  return 'red'
}

async function copySample(): Promise<void> {
  const ok = await copyToClipboard(CSV_SAMPLE)
  if (ok) toast.success('已复制 CSV 示例')
  else toast.error('复制失败，请手动选择示例内容复制')
}

onMounted(() => {
  if (isAdmin.value) void loadUsers()
})
</script>

<template>
  <div class="admin-page">
    <!-- 非管理员兜底 -->
    <div v-if="!isAdmin" class="card state-card">
      <EmptyState icon="lock" title="无权访问管理中心" description="管理中心仅平台管理员可访问，请使用平台管理员账号登录。">
        <RouterLink to="/store" class="btn btn-primary">
          <Icon name="sparkles" :size="15" /> 返回智能体广场
        </RouterLink>
      </EmptyState>
    </div>

    <template v-else>
      <!-- 页面导语与统计 -->
      <div class="page-lead">
        <div class="page-lead-main">
          <p class="lead-text">
            批量导入员工账号并维护角色与启停状态。CSV 先预览校验（<strong>可导入 / 重复跳过 / 校验失败</strong>），确认导入时再次上传同一文件并填写默认密码；
            重复员工编号与错误行会被跳过，不会影响其它行。
          </p>
          <div class="lead-stats">
            <span class="stat-chip"><span class="chip-dot tone-blue"></span>用户总数 <strong>{{ stats.total }}</strong></span>
            <span class="stat-chip"><span class="chip-dot tone-green"></span>启用 <strong>{{ stats.active }}</strong></span>
            <span class="stat-chip"><span class="chip-dot tone-amber"></span>停用 <strong>{{ stats.inactive }}</strong></span>
            <span class="stat-chip"><span class="chip-dot tone-violet"></span>平台管理员 <strong>{{ stats.admins }}</strong></span>
          </div>
        </div>
      </div>

      <!-- ============================ 批量导入用户 ============================ -->
      <section class="import-section" aria-labelledby="admin-import-title">
        <div class="section-head">
          <div>
            <h3 id="admin-import-title" class="section-title">
              <span class="section-icon"><Icon name="upload" :size="16" /></span>
              批量导入用户
              <span class="badge tone-blue">CSV</span>
            </h3>
            <p class="section-sub">预览只读、不写库；确认导入时才创建账号并再次上传同一文件。导入用户默认保留期限 180 天、状态为启用。</p>
          </div>
        </div>

        <input
          ref="csvInput"
          class="sr-only"
          type="file"
          accept=".csv,text/csv"
          tabindex="-1"
          aria-hidden="true"
          @change="handleCsvChange"
        />

        <div class="import-grid">
          <!-- 左侧：上传 / 预览 / 结果 -->
          <div class="import-main card">
            <!-- 导入结果 -->
            <div v-if="importResult" class="import-result">
              <div class="result-head">
                <span class="result-icon ok"><Icon name="check" :size="22" /></span>
                <div>
                  <h4>导入完成</h4>
                  <p>已根据预览结果完成导入；重复与错误行已跳过，用户列表已刷新。</p>
                </div>
              </div>
              <div class="result-stats">
                <div class="result-stat ok">
                  <span>成功创建</span>
                  <strong>{{ importResult.created }}</strong>
                  <span class="unit">人</span>
                </div>
                <div class="result-stat skip">
                  <span>跳过（重复）</span>
                  <strong>{{ importResult.skipped }}</strong>
                  <span class="unit">行</span>
                </div>
                <div class="result-stat fail">
                  <span>失败（校验错误）</span>
                  <strong>{{ importResult.errors.length }}</strong>
                  <span class="unit">行</span>
                </div>
              </div>
              <div v-if="importResult.errors.length > 0" class="result-errors">
                <div class="result-errors-title"><Icon name="alert" :size="13" /> 错误行明细（已跳过）</div>
                <ul>
                  <li v-for="(item, index) in importResult.errors" :key="index">{{ item }}</li>
                </ul>
              </div>
              <div class="result-password">
                <span class="result-password-icon"><Icon name="key" :size="15" /></span>
                <div>
                  <strong>默认密码：<code>{{ importResult.default_password }}</code></strong>
                  <span>新导入用户统一使用该密码登录；请通过安全渠道告知本人，并提醒首次登录后修改密码。</span>
                </div>
              </div>
              <div class="result-actions">
                <button type="button" class="btn btn-primary" @click="startAnotherImport">
                  <Icon name="plus" :size="15" /> 继续导入另一批
                </button>
                <button type="button" class="btn btn-secondary" @click="resetImport">
                  关闭结果
                </button>
              </div>
            </div>

            <!-- CSV 预览 -->
            <div v-else-if="preview" class="preview-panel">
              <div class="preview-head">
                <div class="file-meta">
                  <span class="file-icon"><Icon name="file" :size="18" /></span>
                  <div class="file-meta-text">
                    <strong class="truncate" :title="csvMeta?.name">{{ csvMeta?.name || 'users.csv' }}</strong>
                    <span>{{ formatFileSize(csvMeta?.size) }} · 已解析，仅预览、尚未写入数据库</span>
                  </div>
                </div>
                <div class="preview-head-actions">
                  <button type="button" class="btn btn-secondary btn-sm" :disabled="importing" @click="pickCsv">
                    <Icon name="refresh" :size="13" /> 重新选择
                  </button>
                  <button type="button" class="btn btn-ghost btn-sm" :disabled="importing" @click="resetImport">
                    <Icon name="close" :size="13" /> 移除
                  </button>
                </div>
              </div>

              <div class="preview-summary" role="status">
                <span class="summary-chip total">共 <strong>{{ preview.summary.total }}</strong> 行</span>
                <span class="summary-chip ok"><Icon name="check" :size="12" /> 可导入 <strong>{{ preview.summary.ok }}</strong></span>
                <span class="summary-chip duplicate"><Icon name="copy" :size="12" /> 重复跳过 <strong>{{ preview.summary.duplicate }}</strong></span>
                <span class="summary-chip error"><Icon name="alert" :size="12" /> 校验失败 <strong>{{ preview.summary.error }}</strong></span>
                <span v-if="preview.summary.ok === 0" class="summary-note">没有可导入的行，请调整 CSV 后重新选择</span>
              </div>

              <div class="table-wrap preview-table-wrap">
                <table class="data-table import-table">
                  <thead>
                    <tr>
                      <th>行号</th>
                      <th>员工编号</th>
                      <th>姓名</th>
                      <th>部门</th>
                      <th>角色</th>
                      <th>状态</th>
                      <th>说明</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr
                      v-for="row in preview.rows"
                      :key="`${row.line}-${row.employee_no}`"
                      :class="`row-${row.status}`"
                    >
                      <td class="line-cell">{{ row.line }}</td>
                      <td class="mono">{{ row.employee_no || '—' }}</td>
                      <td>{{ row.name || '—' }}</td>
                      <td>{{ row.department || '—' }}</td>
                      <td>
                        {{ row.role_label || row.role || '—' }}
                        <span v-if="row.role && row.role_label && row.role !== row.role_label" class="role-code">{{ row.role }}</span>
                      </td>
                      <td>
                        <span class="badge" :class="`tone-${rowStatusTone(row.status)}`">
                          <span class="badge-dot"></span>{{ rowStatusLabel(row.status) }}
                        </span>
                      </td>
                      <td class="message-cell" :class="{ 'has-error': row.status === 'error' }">{{ row.message || '—' }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>

              <!-- 确认导入：默认密码 + 再次上传 -->
              <div class="import-confirm">
                <div class="field password-field">
                  <div class="form-label-row">
                    <label class="form-label" for="import-default-password">默认密码 <span class="req">*</span></label>
                    <span class="form-counter">{{ defaultPassword.length }} 字符</span>
                  </div>
                  <input
                    id="import-default-password"
                    v-model="defaultPassword"
                    class="input"
                    :class="{ invalid: passwordError }"
                    type="text"
                    maxlength="128"
                    autocomplete="off"
                    spellcheck="false"
                    placeholder="默认 User@123"
                    @input="passwordError = ''; importError = ''"
                  />
                  <p v-if="passwordError" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ passwordError }}</p>
                  <p v-else class="form-hint">
                    6–128 个字符；新导入用户统一使用该密码。确认导入时会再次上传同一文件并附带默认密码，重复/错误行自动跳过。
                  </p>
                </div>
                <div class="confirm-side">
                  <button
                    type="button"
                    class="btn btn-primary import-submit"
                    :disabled="!canConfirmImport"
                    :title="preview.summary.ok === 0 ? '没有可导入的行' : '确认导入可导入的用户'"
                    @click="handleConfirmImport"
                  >
                    <span v-if="importing" class="spinner spinner-sm spinner-on-primary" aria-hidden="true"></span>
                    <Icon v-else name="check" :size="15" />
                    {{ importing ? '正在导入…' : `确认导入（${preview.summary.ok} 人）` }}
                  </button>
                  <span class="confirm-note">
                    <Icon name="shield" :size="12" /> 将跳过 {{ preview.summary.duplicate }} 行重复与 {{ preview.summary.error }} 行错误
                  </span>
                </div>
              </div>
              <div v-if="importError" class="alert alert-error import-error" role="alert">
                <span class="alert-icon"><Icon name="alert" :size="15" /></span>
                <span class="alert-body">{{ importError }}</span>
              </div>
            </div>

            <!-- 初始：选择文件 / 解析中 -->
            <div v-else class="upload-area">
              <div
                class="csv-drop"
                :class="{ 'is-loading': previewLoading }"
                role="button"
                tabindex="0"
                :aria-busy="previewLoading"
                aria-label="选择 CSV 文件并预览"
                @click="pickCsv"
                @keydown.enter.prevent="pickCsv"
                @keydown.space.prevent="pickCsv"
              >
                <span class="csv-drop-icon">
                  <span v-if="previewLoading" class="spinner"></span>
                  <Icon v-else name="upload" :size="24" />
                </span>
                <div class="csv-drop-text">
                  <strong>{{ previewLoading ? '正在解析并校验 CSV…' : '点击选择 CSV 文件' }}</strong>
                  <span>仅支持 .csv；UTF-8 / GBK 编码；文件不超过 2MB；单次最多 5000 行</span>
                </div>
                <span v-if="!previewLoading" class="csv-drop-arrow"><Icon name="arrow-right" :size="16" /></span>
              </div>
              <p class="upload-hint">
                <Icon name="info" :size="13" />
                选择后先进入预览（不写库），核对每行状态与错误说明后再确认导入。
                确认导入时会再次上传同一文件并填写默认密码（默认 <code>User@123</code>）。
              </p>
              <div v-if="previewError" class="alert alert-error" role="alert">
                <span class="alert-icon"><Icon name="alert" :size="15" /></span>
                <span class="alert-body">{{ previewError }}</span>
                <button type="button" class="btn btn-sm btn-secondary" @click="pickCsv">
                  <Icon name="refresh" :size="13" /> 重新选择
                </button>
              </div>
            </div>
          </div>

          <!-- 右侧：CSV 要求与示例 -->
          <aside class="csv-guide" aria-labelledby="csv-guide-title">
            <h4 id="csv-guide-title" class="guide-title">
              <span class="guide-icon"><Icon name="book" :size="15" /></span>
              CSV 格式要求
            </h4>
            <ul class="guide-list">
              <li>
                <strong>表头（第一行）</strong>：<code>员工编号,姓名,部门,角色</code> 或 <code>employee_no,name,department,role</code>；
                缺少必需列会导致预览失败。
              </li>
              <li>
                <strong>角色</strong>：支持中文 <code>用户</code> / <code>内容管理员</code> / <code>平台管理员</code>，
                或英文 <code>user</code> / <code>content_admin</code> / <code>platform_admin</code>。
              </li>
              <li><strong>编码与大小</strong>：CSV 使用 UTF-8（兼容 BOM）或 GBK；文件 ≤ 2MB，单次最多 5000 行。</li>
              <li><strong>重复与错误</strong>：系统中已存在或文件内重复的员工编号、缺必填项或角色无法识别的行会被跳过，并在预览中标明原因。</li>
              <li><strong>默认密码</strong>：确认导入时设置，长度 6–128 个字符，默认 <code>User@123</code>；新用户状态为启用、保留期限 180 天。</li>
              <li><strong>预览不写库</strong>：只有点击“确认导入”后才会创建账号；导入时不会修改已有用户。</li>
            </ul>
            <div class="sample-head">
              <span class="sample-label"><Icon name="file" :size="13" /> 示例 CSV</span>
              <button type="button" class="btn btn-secondary btn-sm" @click="copySample">
                <Icon name="copy" :size="12" /> 复制示例
              </button>
            </div>
            <pre class="csv-sample">{{ CSV_SAMPLE }}</pre>
          </aside>
        </div>
      </section>

      <!-- ============================ 用户列表 ============================ -->
      <section class="users-section" aria-labelledby="admin-users-title">
        <div class="section-head">
          <div>
            <h3 id="admin-users-title" class="section-title">
              <span class="section-icon"><Icon name="users" :size="16" /></span>
              用户列表
              <span class="section-count">{{ users.length }}</span>
            </h3>
            <p class="section-sub">
              角色下拉与启用/停用会立即生效（PATCH）。当前登录账号的角色与状态不可在此修改；至少保留一名启用状态的平台管理员。
            </p>
          </div>
          <div class="section-actions">
            <div class="search-box user-search">
              <span class="search-icon"><Icon name="search" :size="14" /></span>
              <input
                v-model="userKeyword"
                class="input input-sm"
                type="search"
                placeholder="搜索员工编号 / 姓名 / 部门…"
                aria-label="搜索用户"
                autocomplete="off"
              />
              <button
                v-if="userKeyword"
                type="button"
                class="icon-btn search-clear"
                aria-label="清空用户搜索"
                @click="userKeyword = ''"
              >
                <Icon name="close" :size="13" />
              </button>
            </div>
            <button
              type="button"
              class="btn btn-secondary btn-sm"
              :disabled="refreshingUsers || loadingUsers"
              @click="refreshUsers"
            >
              <Icon name="refresh" :size="14" :class="{ 'spin-icon': refreshingUsers }" />
              {{ refreshingUsers ? '刷新中…' : '刷新' }}
            </button>
          </div>
        </div>

        <div v-if="usersError && users.length > 0" class="alert alert-error section-alert" role="alert">
          <span class="alert-icon"><Icon name="alert" :size="15" /></span>
          <span class="alert-body">{{ usersError }}</span>
          <button type="button" class="btn btn-sm btn-secondary" @click="refreshUsers">重新加载</button>
        </div>

        <!-- 加载骨架 -->
        <div v-if="loadingUsers" class="card users-skeleton" aria-busy="true" aria-label="正在加载用户列表">
          <div v-for="index in 5" :key="index" class="user-skeleton-row">
            <div class="skeleton skeleton-line w-15" style="width: 72px; margin: 0"></div>
            <div class="skeleton skeleton-line w-15" style="width: 64px; margin: 0"></div>
            <div class="skeleton skeleton-line w-20" style="width: 96px; margin: 0"></div>
            <div class="skeleton skeleton-line" style="width: 110px; margin: 0"></div>
            <div class="skeleton skeleton-line" style="width: 68px; margin: 0"></div>
            <div class="skeleton skeleton-line" style="width: 70px; margin: 0 0 0 auto"></div>
          </div>
        </div>

        <!-- 加载失败 -->
        <div v-else-if="usersError && users.length === 0" class="card state-card">
          <EmptyState icon="alert" title="用户列表加载失败" :description="usersError">
            <button type="button" class="btn btn-primary" @click="loadUsers()">
              <Icon name="refresh" :size="15" /> 重新加载
            </button>
          </EmptyState>
        </div>

        <!-- 空状态 -->
        <div v-else-if="users.length === 0" class="card state-card">
          <EmptyState
            icon="users"
            title="还没有用户账号"
            description="使用上方 CSV 批量导入员工账号；系统初始化时通常已包含演示账号（E0001 / E0002 / E1001）。"
          >
            <button type="button" class="btn btn-primary" @click="pickCsv">
              <Icon name="upload" :size="15" /> 选择 CSV 文件
            </button>
          </EmptyState>
        </div>

        <!-- 用户表格 -->
        <div v-else class="card users-card">
          <div class="table-wrap users-table-wrap">
            <table class="data-table users-table">
              <thead>
                <tr>
                  <th>员工编号</th>
                  <th>姓名</th>
                  <th>部门</th>
                  <th>角色</th>
                  <th>状态</th>
                  <th class="actions-col">启用 / 停用</th>
                </tr>
              </thead>
              <tbody>
                <tr v-if="filteredUsers.length === 0">
                  <td colspan="6" class="table-empty-row">
                    没有匹配「{{ userKeyword }}」的用户
                    <button type="button" class="btn btn-sm btn-secondary" style="margin-left: 8px" @click="userKeyword = ''">
                      清空搜索
                    </button>
                  </td>
                </tr>
                <tr
                  v-for="user in filteredUsers"
                  :key="user.id"
                  :class="{ 'is-self': user.id === currentUserId, 'is-inactive': user.is_active === false }"
                >
                  <td>
                    <span class="emp-no mono">{{ user.employee_no }}</span>
                    <span v-if="user.id === currentUserId" class="self-tag">当前账号</span>
                  </td>
                  <td>
                    <span class="user-name-cell">{{ user.name }}</span>
                  </td>
                  <td>{{ user.department || '—' }}</td>
                  <td>
                    <div class="role-cell">
                      <select
                        class="select select-sm role-select"
                        :value="user.role"
                        :disabled="anyUserBusy || user.id === currentUserId"
                        :aria-label="`修改 ${user.name} 的角色`"
                        :title="user.id === currentUserId ? '不能修改当前登录管理员自己的角色' : '修改用户角色'"
                        @change="handleRoleChange(user, $event)"
                      >
                        <option v-for="option in ROLE_OPTIONS" :key="option.value" :value="option.value">
                          {{ option.label }}
                        </option>
                      </select>
                      <span v-if="isUserBusy(user.id, 'role')" class="spinner spinner-sm" aria-label="正在修改角色"></span>
                    </div>
                  </td>
                  <td>
                    <span class="badge" :class="user.is_active === false ? 'tone-amber' : 'tone-green'">
                      <span class="badge-dot"></span>
                      {{ user.is_active === false ? '已停用' : '启用中' }}
                    </span>
                  </td>
                  <td class="actions-col">
                    <button
                      type="button"
                      class="btn btn-sm"
                      :class="user.is_active === false ? 'btn-soft' : 'btn-danger-soft'"
                      :disabled="anyUserBusy || user.id === currentUserId"
                      :title="
                        user.id === currentUserId
                          ? '不能停用当前登录的管理员账号'
                          : user.is_active === false
                            ? '启用该用户'
                            : '停用后该用户将无法登录'
                      "
                      @click="handleToggleActive(user)"
                    >
                      <span v-if="isUserBusy(user.id, 'active')" class="spinner spinner-sm" aria-hidden="true"></span>
                      <Icon v-else :name="user.is_active === false ? 'play' : 'stop'" :size="13" />
                      {{ isUserBusy(user.id, 'active') ? '处理中…' : user.is_active === false ? '启用' : '停用' }}
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="users-foot">
            <span>
              <Icon name="info" :size="12" />
              共 {{ users.length }} 人<template v-if="userKeyword">，筛选出 {{ filteredUsers.length }} 人</template>；
              当前账号与最后一名启用状态的平台管理员受保护，停用或降级会由后端拒绝并提示原因。
            </span>
          </div>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.admin-page {
  padding-bottom: 8px;
}
.spin-icon {
  animation: spin 0.8s linear infinite;
}
.state-card {
  padding: 8px;
  border-style: dashed;
  background: rgba(255, 255, 255, 0.72);
  box-shadow: none;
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
.section-alert {
  margin-bottom: 11px;
}
.section-alert .btn {
  flex: none;
  align-self: center;
}
.import-section {
  margin-bottom: 26px;
}
.import-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.62fr) minmax(0, 1fr);
  gap: 13px;
  align-items: start;
}
.import-main {
  padding: 15px;
  border-radius: 18px;
  min-width: 0;
}

/* 上传区 */
.upload-area {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.csv-drop {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 22px 18px;
  border-radius: 15px;
  border: 1.5px dashed #c7def6;
  background: linear-gradient(135deg, #fbfdff, #f4faff);
  cursor: pointer;
  transition: border-color 0.16s ease, background 0.16s ease, box-shadow 0.16s ease, transform 0.16s ease;
}
.csv-drop:hover,
.csv-drop:focus-visible {
  border-color: #86b6ed;
  background: linear-gradient(135deg, #f7fbff, #edf6ff);
  box-shadow: 0 8px 22px rgba(58, 110, 170, 0.1);
  transform: translateY(-1px);
  outline: none;
}
.csv-drop.is-loading {
  cursor: wait;
  border-color: #9cc5f2;
  background: #f4faff;
}
.csv-drop-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 52px;
  height: 52px;
  flex: none;
  border-radius: 15px;
  background: linear-gradient(145deg, #eaf4ff, #d8ecff);
  border: 1px solid #c9e2fa;
  color: #3171bb;
  box-shadow: 0 6px 14px rgba(53, 121, 207, 0.1);
}
.csv-drop-text {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
  line-height: 1.55;
}
.csv-drop-text strong {
  font-size: 14px;
  font-weight: 650;
  color: #254667;
}
.csv-drop-text span {
  font-size: 11px;
  color: #8499b0;
}
.csv-drop-arrow {
  display: inline-flex;
  flex: none;
  color: #93aec9;
}
.upload-hint {
  display: flex;
  align-items: flex-start;
  gap: 5px;
  font-size: 11px;
  color: #8499b0;
  line-height: 1.65;
}
.upload-hint .icon {
  margin-top: 2px;
  flex: none;
}
.upload-hint code {
  padding: 0 4px;
  border-radius: 4px;
  background: #eef5fd;
  font-family: var(--font-mono);
  font-size: 0.95em;
  color: #46658a;
}

/* 预览 */
.preview-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.preview-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 9px;
  flex-wrap: wrap;
}
.file-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex: 1;
}
.file-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  flex: none;
  border-radius: 10px;
  background: #eef6ff;
  border: 1px solid #dcebfa;
  color: #3171bb;
}
.file-meta-text {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
  line-height: 1.45;
}
.file-meta-text strong {
  font-size: 12.5px;
  font-weight: 650;
  color: #29496a;
}
.file-meta-text span {
  font-size: 10px;
  color: #8a9eb4;
}
.preview-head-actions {
  display: flex;
  align-items: center;
  gap: 5px;
  margin-left: auto;
}
.preview-head-actions .btn-sm {
  padding: 5px 8px;
  font-size: 11px;
}
.preview-summary {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px 7px;
  padding: 8px 9px;
  border-radius: 11px;
  background: #f9fcff;
  border: 1px solid #edf4fb;
}
.summary-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 8px;
  border-radius: 999px;
  font-size: 10.5px;
  font-weight: 550;
  line-height: 1.6;
  white-space: nowrap;
  border: 1px solid transparent;
}
.summary-chip strong {
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.summary-chip.total {
  background: #f1f6fc;
  border-color: #e4edf7;
  color: #5c7691;
}
.summary-chip.ok {
  background: #eefbf5;
  border-color: #cdeee0;
  color: #1b7c5a;
}
.summary-chip.duplicate {
  background: #fff9ee;
  border-color: #f6e5c2;
  color: #93641c;
}
.summary-chip.error {
  background: #fff5f5;
  border-color: #f7d9d7;
  color: #a13a3a;
}
.summary-note {
  font-size: 10.5px;
  color: #a17124;
  padding-left: 2px;
}
.preview-table-wrap {
  max-height: 300px;
  overflow: auto;
}
.import-table {
  min-width: 660px;
  font-size: 11.5px;
}
.import-table th {
  position: sticky;
  top: 0;
  z-index: 1;
  padding: 8px 9px;
  font-size: 10px;
}
.import-table td {
  padding: 7px 9px;
  line-height: 1.55;
}
.import-table tr.row-error td {
  background: #fffafa;
}
.import-table tr.row-duplicate td {
  background: #fffdf8;
}
.import-table tr.row-error:hover td {
  background: #fff5f5;
}
.import-table tr.row-duplicate:hover td {
  background: #fff9ee;
}
.line-cell {
  color: #93a6ba;
  font-family: var(--font-mono);
  font-size: 10px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.role-code {
  display: inline-block;
  margin-left: 3px;
  font-family: var(--font-mono);
  font-size: 9px;
  color: #93a6ba;
}
.message-cell {
  color: #6a829b;
  min-width: 130px;
  word-break: break-word;
}
.message-cell.has-error {
  color: #b23b3b;
  font-weight: 550;
}
.import-confirm {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  flex-wrap: wrap;
  padding: 10px 11px;
  border-radius: 13px;
  background: linear-gradient(135deg, #f8fbff, #f3f9ff);
  border: 1px solid #e5f0fb;
}
.password-field {
  flex: 1;
  min-width: 220px;
}
.password-field .input {
  max-width: 320px;
  font-family: var(--font-mono);
}
.confirm-side {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 5px;
  margin-left: auto;
  align-self: center;
}
.import-submit {
  min-width: 150px;
}
.confirm-note {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 10px;
  color: #8a9eb4;
  line-height: 1.5;
}
.import-error {
  margin-top: 0;
}

/* 导入结果 */
.import-result {
  display: flex;
  flex-direction: column;
  gap: 11px;
}
.result-head {
  display: flex;
  align-items: center;
  gap: 10px;
}
.result-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  flex: none;
  border-radius: 13px;
}
.result-icon.ok {
  background: #e8f9f1;
  border: 1px solid #c8eddc;
  color: #1c8a64;
}
.result-head h4 {
  font-size: 15px;
  font-weight: 700;
  color: #254667;
  line-height: 1.4;
}
.result-head p {
  margin-top: 2px;
  font-size: 11.5px;
  color: #8096ae;
  line-height: 1.6;
}
.result-stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}
.result-stat {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 3px;
  padding: 10px 11px;
  border-radius: 12px;
  border: 1px solid transparent;
  line-height: 1.4;
}
.result-stat > span:first-child {
  flex-basis: 100%;
  font-size: 10.5px;
  font-weight: 550;
  opacity: 0.82;
}
.result-stat strong {
  font-size: 23px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.02em;
}
.result-stat .unit {
  font-size: 10px;
  opacity: 0.75;
}
.result-stat.ok {
  background: #f1fbf7;
  border-color: #cfeee1;
  color: #1a7c5a;
}
.result-stat.skip {
  background: #fffaf0;
  border-color: #f5e6c6;
  color: #916219;
}
.result-stat.fail {
  background: #fff7f7;
  border-color: #f5d9d7;
  color: #a13a3a;
}
.result-errors {
  padding: 9px 11px;
  border-radius: 11px;
  background: #fff9f9;
  border: 1px solid #f5dddb;
}
.result-errors-title {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  font-weight: 650;
  color: #a13a3a;
  margin-bottom: 4px;
}
.result-errors ul {
  margin: 0;
  padding-left: 16px;
  max-height: 130px;
  overflow-y: auto;
  font-size: 11px;
  color: #8d4a4a;
  line-height: 1.7;
}
.result-password {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 9px 11px;
  border-radius: 11px;
  background: #f2f8ff;
  border: 1px solid #d9e9fb;
  color: #3d5f82;
}
.result-password-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  flex: none;
  border-radius: 9px;
  background: #e4f1ff;
  color: #2f6bb7;
}
.result-password div {
  display: flex;
  flex-direction: column;
  gap: 2px;
  line-height: 1.55;
}
.result-password strong {
  font-size: 12px;
  font-weight: 600;
}
.result-password code {
  padding: 1px 6px;
  border-radius: 5px;
  background: #fff;
  border: 1px solid #cfe3f8;
  font-family: var(--font-mono);
  font-size: 11.5px;
  color: #235a99;
  font-weight: 700;
}
.result-password span {
  font-size: 10.5px;
  color: #7f98b1;
}
.result-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
}

/* CSV 指南 */
.csv-guide {
  padding: 14px 15px;
  border-radius: 18px;
  background: linear-gradient(180deg, #fbfdff 0%, #f5faff 100%);
  border: 1px solid #dbeaf9;
  box-shadow: 0 6px 18px rgba(48, 92, 146, 0.05);
  min-width: 0;
}
.guide-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 700;
  color: #264a6d;
  margin-bottom: 8px;
}
.guide-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 8px;
  background: #e8f3ff;
  color: #2f6bb7;
}
.guide-list {
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 0;
  padding: 0;
}
.guide-list li {
  position: relative;
  padding-left: 12px;
  font-size: 11px;
  line-height: 1.68;
  color: #5b7691;
  word-break: break-word;
}
.guide-list li::before {
  content: '';
  position: absolute;
  left: 2px;
  top: 7px;
  width: 4px;
  height: 4px;
  border-radius: 50%;
  background: #8fb6e2;
}
.guide-list strong {
  font-weight: 650;
  color: #34557a;
}
.guide-list code {
  padding: 0 4px;
  border-radius: 4px;
  background: #eaf3fc;
  font-family: var(--font-mono);
  font-size: 10px;
  color: #3d5f83;
  word-break: break-all;
}
.sample-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 11px;
  margin-bottom: 5px;
}
.sample-label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 10.5px;
  font-weight: 600;
  color: #6c859f;
}
.sample-head .btn-sm {
  padding: 4px 8px;
  font-size: 10.5px;
  border-radius: 7px;
}
.csv-sample {
  margin: 0;
  padding: 9px 10px;
  border-radius: 10px;
  background: #fff;
  border: 1px solid #e4eef8;
  color: #3d5874;
  font-family: var(--font-mono);
  font-size: 10.5px;
  line-height: 1.75;
  white-space: pre-wrap;
  word-break: break-all;
}

/* 用户列表 */
.users-section {
  margin-bottom: 10px;
}
.section-actions {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}
.user-search {
  width: 230px;
  max-width: 100%;
}
.user-search .input {
  height: 32px;
  padding: 4px 32px 4px 33px;
  font-size: 11.5px;
  border-radius: 9px;
}
.user-search .search-icon {
  left: 10px;
}
.user-search .search-clear {
  right: 4px;
  width: 24px;
  height: 24px;
}
.user-search .input::-webkit-search-cancel-button {
  display: none;
}
.users-card {
  border-radius: 17px;
  overflow: hidden;
}
.users-table-wrap {
  border: 0;
  border-radius: 0;
}
.users-table {
  min-width: 760px;
  font-size: 12.5px;
}
.users-table th {
  padding: 10px 13px;
  font-size: 11px;
}
.users-table td {
  padding: 9px 13px;
}
.users-table tr.is-self td {
  background: #f8fcff;
}
.users-table tr.is-inactive td {
  background: #fcfdff;
}
.users-table tr.is-inactive .user-name-cell,
.users-table tr.is-inactive .emp-no {
  color: #8094a9;
}
.emp-no {
  font-size: 11.5px;
  font-weight: 650;
  color: #315373;
  background: #f2f7fc;
  border: 1px solid #e8f0f9;
  padding: 1px 6px;
  border-radius: 6px;
  line-height: 1.7;
}
.self-tag {
  display: inline-block;
  margin-left: 5px;
  padding: 1px 6px;
  border-radius: 999px;
  background: #e8f3ff;
  border: 1px solid #cfe4fa;
  color: #2b63a5;
  font-size: 9.5px;
  font-weight: 600;
  line-height: 1.65;
  white-space: nowrap;
}
.user-name-cell {
  font-weight: 600;
  color: #29496a;
}
.role-cell {
  display: flex;
  align-items: center;
  gap: 5px;
}
.role-select {
  width: 122px;
  height: 30px;
  padding: 3px 24px 3px 8px;
  font-size: 11.5px;
  border-radius: 8px;
  background-position: right 6px center;
  background-color: #fff;
}
.role-select:disabled {
  background-color: #f5f8fb;
  color: #8fa2b6;
}
.actions-col {
  text-align: right !important;
  white-space: nowrap;
}
.users-table .actions-col .btn {
  min-width: 68px;
}
.users-table .actions-col .btn-sm {
  padding: 5px 9px;
  font-size: 11.5px;
  border-radius: 8px;
  gap: 4px;
}
.users-foot {
  padding: 9px 13px 10px;
  border-top: 1px solid var(--line-soft);
  background: #fbfdff;
  font-size: 10.5px;
  color: #8a9eb4;
  line-height: 1.6;
}
.users-foot span {
  display: inline-flex;
  align-items: flex-start;
  gap: 4px;
}
.users-foot .icon {
  margin-top: 2px;
  flex: none;
}
.users-skeleton {
  padding: 14px 15px;
  border-radius: 17px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.user-skeleton-row {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}

@media (max-width: 1080px) {
  .import-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .csv-guide {
    order: -1;
  }
}
@media (max-width: 720px) {
  .import-main {
    padding: 11px 10px;
    border-radius: 15px;
  }
  .csv-drop {
    padding: 16px 12px;
    gap: 9px;
  }
  .csv-drop-icon {
    width: 42px;
    height: 42px;
    border-radius: 12px;
  }
  .csv-drop-text strong {
    font-size: 13px;
  }
  .csv-drop-arrow {
    display: none;
  }
  .import-confirm {
    padding: 9px;
  }
  .confirm-side {
    width: 100%;
    align-items: flex-start;
    margin-left: 0;
  }
  .import-submit {
    width: 100%;
  }
  .result-stats {
    gap: 5px;
  }
  .result-stat {
    padding: 8px;
  }
  .result-stat strong {
    font-size: 19px;
  }
  .csv-guide {
    padding: 11px 11px;
  }
  .section-actions {
    width: 100%;
  }
  .user-search {
    flex: 1;
    width: auto;
    min-width: 160px;
  }
  .users-table th,
  .users-table td {
    padding: 8px 10px;
  }
}
</style>
