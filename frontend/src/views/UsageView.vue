<script setup lang="ts">
/**
 * 用量统计页：
 * - 筛选：近 7 / 30 / 90 天；平台管理员可切换“我的 / 全员”；
 * - 四个统计卡：总 token、输入、输出、请求数，并提示成功请求与未知用量；
 * - 按日柱状图使用纯 CSS 堆叠柱（不引入图表库）；悬停 / 聚焦查看当日明细；
 * - 按模型表、按用户表（仅管理员全员视图）、最近请求表；
 * - 缺失用量（status=unknown）明确显示“待核对 / 未知”，不伪装成 0 用量。
 */
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import Icon from '../components/Icon.vue'
import EmptyState from '../components/EmptyState.vue'
import { getErrorMessage, getUsageSummary } from '../api'
import { authState } from '../auth'
import { toast } from '../toast'
import type {
  UsageByDay,
  UsageByModel,
  UsageByUser,
  UsageRecent,
  UsageSummary,
  UsageTotals,
} from '../types'
import {
  formatDateTime,
  formatDayLabel,
  formatNumber,
  formatPercent,
} from '../utils'

const isAdmin = computed(() => authState.user?.role === 'platform_admin')

const DAY_OPTIONS = [7, 30, 90]
const days = ref<number>(30)
const scope = ref<'mine' | 'all'>('mine')

const summary = ref<UsageSummary | null>(null)
const loading = ref(true)
const refreshing = ref(false)
const errorText = ref('')
const hoveredDay = ref('')
const userKeyword = ref('')

let requestSeq = 0

const effectiveScope = computed<'mine' | 'all'>(() =>
  isAdmin.value && scope.value === 'all' ? 'all' : 'mine',
)
const scopeLabel = computed(() => (effectiveScope.value === 'all' ? '全员' : '我的'))

const EMPTY_TOTALS: UsageTotals = {
  input_tokens: 0,
  output_tokens: 0,
  total_tokens: 0,
  requests: 0,
  success_requests: 0,
  unknown_requests: 0,
}

const totals = computed<UsageTotals>(() => summary.value?.totals ?? EMPTY_TOTALS)
const byDay = computed<UsageByDay[]>(() => summary.value?.by_day ?? [])
const byModel = computed<UsageByModel[]>(() => summary.value?.by_model ?? [])
const byUser = computed<UsageByUser[]>(() => summary.value?.by_user ?? [])
const recent = computed<UsageRecent[]>(() => summary.value?.recent ?? [])

/** 是否存在请求记录（即使 token 全为 0、全部待核对，也视为有数据） */
const hasData = computed(() => (summary.value?.totals.requests ?? 0) > 0)
const showByUser = computed(() => isAdmin.value && effectiveScope.value === 'all')

const maxDayTokens = computed(() => {
  let max = 0
  for (const day of byDay.value) {
    const value = (day.input_tokens || 0) + (day.output_tokens || 0)
    if (value > max) max = value
  }
  return Math.max(1, max)
})

const labelEvery = computed(() => {
  const count = byDay.value.length
  if (count <= 8) return 1
  if (count <= 31) return 5
  return 15
})

const hoveredDayData = computed<UsageByDay | null>(
  () => byDay.value.find((day) => day.date === hoveredDay.value) ?? null,
)

const rangeText = computed(() => {
  if (byDay.value.length === 0) return `近 ${days.value} 天`
  return `${byDay.value[0].date} 至 ${byDay.value[byDay.value.length - 1].date}`
})

/** 悬停的当天有请求但 token 全为 0：说明用量待核对而非真的没有调用 */
const unknownOnly = computed(() => {
  if (!summary.value) return false
  return totals.value.unknown_requests > 0 && totals.value.total_tokens === 0
})

const filteredUsers = computed<UsageByUser[]>(() => {
  const keyword = userKeyword.value.trim().toLowerCase()
  if (!keyword) return byUser.value
  return byUser.value.filter((row) =>
    [row.name, row.employee_no, row.department].join(' ').toLowerCase().includes(keyword),
  )
})

/* ------------------------------ 数据加载 ------------------------------ */

async function loadSummary(): Promise<void> {
  if (!summary.value) loading.value = true
  refreshing.value = true
  errorText.value = ''
  const seq = (requestSeq += 1)
  try {
    const data = await getUsageSummary(days.value, effectiveScope.value)
    if (seq !== requestSeq) return
    summary.value = data
  } catch (error) {
    if (seq !== requestSeq) return
    errorText.value = getErrorMessage(error, '加载用量统计失败，请稍后重试')
    if (!summary.value) toast.error(errorText.value)
  } finally {
    if (seq === requestSeq) {
      loading.value = false
      refreshing.value = false
    }
  }
}

function setDays(value: number): void {
  if (days.value === value) return
  days.value = value
  hoveredDay.value = ''
  void loadSummary()
}

function setScope(value: 'mine' | 'all'): void {
  if (!isAdmin.value || scope.value === value) return
  scope.value = value
  userKeyword.value = ''
  void loadSummary()
}

/* ------------------------------ 展示辅助 ------------------------------ */

function barTotal(day: UsageByDay): number {
  return (day.input_tokens || 0) + (day.output_tokens || 0)
}

function barStackHeight(day: UsageByDay): string {
  const total = barTotal(day)
  if (total <= 0) return '0%'
  return `${Math.max(2, (total / maxDayTokens.value) * 100)}%`
}

function barSegHeight(day: UsageByDay, value: number): string {
  const total = barTotal(day)
  if (total <= 0 || value <= 0) return '0%'
  return `${(value / total) * 100}%`
}

function showBarLabel(index: number): boolean {
  const count = byDay.value.length
  return index === 0 || index === count - 1 || index % labelEvery.value === 0
}

function barAriaLabel(day: UsageByDay): string {
  return `${day.date}：输入 ${formatNumber(day.input_tokens)}，输出 ${formatNumber(day.output_tokens)}，共 ${formatNumber(day.total_tokens)} tokens，请求 ${day.requests} 次`
}

/** 聚合表（按模型 / 按用户）总 token 单元格：有请求但 token 为 0 时标记待核对 */
function aggregateTotalText(row: { total_tokens: number; requests: number }): string {
  if (row.requests > 0 && row.total_tokens === 0) return '待核对'
  return formatNumber(row.total_tokens)
}
function isAggregateUnknown(row: { total_tokens: number; requests: number }): boolean {
  return row.requests > 0 && row.total_tokens === 0
}

function recentStatusLabel(status: string): string {
  if (status === 'ok') return '正常'
  if (status === 'unknown') return '待核对'
  if (status === 'error') return '失败'
  if (status === 'stopped') return '已停止'
  return status || '未知'
}
function recentStatusTone(status: string): string {
  if (status === 'ok') return 'green'
  if (status === 'unknown') return 'amber'
  if (status === 'error') return 'red'
  if (status === 'stopped') return 'slate'
  return 'slate'
}
function recentSourceLabel(source: string): string {
  if (source === 'provider') return '模型返回'
  if (source === 'estimated') return '估算'
  if (source === 'unknown') return '未知'
  return source || '未知'
}
function recentTokenUnknown(row: UsageRecent): boolean {
  return row.status === 'unknown' || row.input_tokens == null || row.output_tokens == null
}
function recentTokenText(row: UsageRecent, key: 'input_tokens' | 'output_tokens'): string {
  if (row.status === 'unknown') return '待核对'
  const value = row[key]
  return typeof value === 'number' ? formatNumber(value) : '待核对'
}

onMounted(() => {
  void loadSummary()
})
</script>

<template>
  <div class="usage-page">
    <div class="page-lead">
      <div class="page-lead-main">
        <p class="lead-text">
          按账号统计模型调用用量，支持近 7 / 30 / 90 天查看。缺失用量的请求（如中途停止、失败或供应商未返回 usage）会标记为
          <strong>待核对</strong>，token 暂按 0 计入，并在请求数中单独提示，不伪装成真实用量。
        </p>
      </div>
    </div>

    <!-- 筛选条 -->
    <div class="usage-toolbar card">
      <div class="toolbar-filters">
        <div class="filter-group">
          <span class="filter-label"><Icon name="clock" :size="13" /> 时间范围</span>
          <div class="segmented" role="group" aria-label="时间范围">
            <button
              v-for="option in DAY_OPTIONS"
              :key="option"
              type="button"
              class="seg-btn"
              :class="{ active: days === option }"
              :aria-pressed="days === option"
              :disabled="loading"
              @click="setDays(option)"
            >
              近 {{ option }} 天
            </button>
          </div>
        </div>
        <div v-if="isAdmin" class="filter-group">
          <span class="filter-label"><Icon name="users" :size="13" /> 统计范围</span>
          <div class="segmented" role="group" aria-label="统计范围">
            <button
              type="button"
              class="seg-btn"
              :class="{ active: effectiveScope === 'mine' }"
              :aria-pressed="effectiveScope === 'mine'"
              :disabled="loading"
              @click="setScope('mine')"
            >
              我的
            </button>
            <button
              type="button"
              class="seg-btn"
              :class="{ active: effectiveScope === 'all' }"
              :aria-pressed="effectiveScope === 'all'"
              :disabled="loading"
              @click="setScope('all')"
            >
              全员
            </button>
          </div>
        </div>
        <span v-if="isAdmin" class="scope-badge" :class="{ all: effectiveScope === 'all' }">
          <Icon :name="effectiveScope === 'all' ? 'users' : 'user'" :size="12" />
          {{ effectiveScope === 'all' ? '管理员 · 全员视图' : '管理员 · 我的视图' }}
        </span>
      </div>
      <div class="toolbar-meta">
        <span class="range-text">
          <template v-if="refreshing"><span class="spinner spinner-sm" aria-hidden="true"></span> 正在更新…</template>
          <template v-else>{{ scopeLabel }} · {{ rangeText }}</template>
        </span>
        <button
          type="button"
          class="icon-btn bordered"
          title="刷新用量统计"
          aria-label="刷新用量统计"
          :disabled="loading || refreshing"
          @click="loadSummary"
        >
          <Icon name="refresh" :size="15" :class="{ 'spin-icon': refreshing }" />
        </button>
      </div>
    </div>

    <!-- 刷新失败但保留旧数据 -->
    <div v-if="errorText && summary" class="alert alert-error usage-alert" role="alert">
      <span class="alert-icon"><Icon name="alert" :size="16" /></span>
      <span class="alert-body">刷新失败：{{ errorText }}。当前展示的是上一次加载的数据。</span>
      <button type="button" class="btn btn-sm btn-secondary" @click="loadSummary">
        <Icon name="refresh" :size="13" /> 重试
      </button>
    </div>

    <!-- 首次加载骨架 -->
    <div v-if="loading" class="usage-skeleton" aria-busy="true" aria-label="正在加载用量统计">
      <div class="stats-grid">
        <div v-for="index in 4" :key="index" class="skeleton-card stat-skeleton">
          <div class="skeleton skeleton-line w-40"></div>
          <div class="skeleton skeleton-line h-36 w-70"></div>
          <div class="skeleton skeleton-line w-55" style="margin-bottom: 0"></div>
        </div>
      </div>
      <div class="skeleton-card chart-skeleton">
        <div class="skeleton skeleton-line w-40" style="height: 16px"></div>
        <div class="skeleton skeleton-line w-70"></div>
        <div class="skeleton skeleton-line" style="height: 150px; margin-bottom: 0"></div>
      </div>
      <div class="skeleton-card">
        <div class="skeleton skeleton-line w-30" style="height: 16px"></div>
        <div class="skeleton skeleton-line w-100"></div>
        <div class="skeleton skeleton-line w-100"></div>
        <div class="skeleton skeleton-line w-85" style="margin-bottom: 0"></div>
      </div>
    </div>

    <!-- 首次加载失败 -->
    <div v-else-if="errorText && !summary" class="card state-card">
      <EmptyState icon="alert" title="用量统计加载失败" :description="errorText">
        <button type="button" class="btn btn-primary" @click="loadSummary">
          <Icon name="refresh" :size="15" /> 重新加载
        </button>
      </EmptyState>
    </div>

    <!-- 空状态 -->
    <div v-else-if="summary && !hasData" class="card state-card">
      <EmptyState
        icon="chart"
        title="所选时间范围内暂无用量数据"
        :description="`${scopeLabel}在近 ${days} 天还没有模型调用记录。发起一次对话后，输入、输出 token 与请求数会自动汇总到这里。`"
      >
        <RouterLink to="/chat" class="btn btn-primary">
          <Icon name="message" :size="15" /> 去对话工作台
        </RouterLink>
        <button
          v-if="isAdmin && effectiveScope === 'all'"
          type="button"
          class="btn btn-secondary"
          @click="setScope('mine')"
        >
          <Icon name="user" :size="15" /> 查看我的用量
        </button>
        <button v-if="days !== 30" type="button" class="btn btn-secondary" @click="setDays(30)">
          查看近 30 天
        </button>
      </EmptyState>
    </div>

    <!-- 数据内容 -->
    <div v-else-if="summary" class="usage-content" :class="{ 'is-refreshing': refreshing }">
      <!-- 未知用量提示 -->
      <div v-if="totals.unknown_requests > 0" class="alert alert-warning usage-note" role="status">
        <span class="alert-icon"><Icon name="alert" :size="16" /></span>
        <span class="alert-body">
          有 <strong>{{ totals.unknown_requests }}</strong> 次请求的用量待核对（如中途停止、失败或供应商未返回 usage）。
          这些请求已计入请求数，token 暂按 0 统计；下方明细中标记为“待核对 / 未知”。
        </span>
      </div>

      <!-- 四个统计卡 -->
      <div class="stats-grid">
        <div class="stat-card tone-blue">
          <div class="stat-head">
            <span class="stat-label">总 Token</span>
            <span class="stat-icon"><Icon name="chart" :size="17" /></span>
          </div>
          <div class="stat-value">{{ formatNumber(totals.total_tokens) }}</div>
          <div class="stat-sub">
            输入 {{ formatNumber(totals.input_tokens) }} · 输出 {{ formatNumber(totals.output_tokens) }}
          </div>
        </div>
        <div class="stat-card tone-teal">
          <div class="stat-head">
            <span class="stat-label">输入 Token</span>
            <span class="stat-icon"><Icon name="upload" :size="17" /></span>
          </div>
          <div class="stat-value">{{ formatNumber(totals.input_tokens) }}</div>
          <div class="stat-sub">占总 token 的 {{ formatPercent(totals.input_tokens, totals.total_tokens) }}</div>
        </div>
        <div class="stat-card tone-violet">
          <div class="stat-head">
            <span class="stat-label">输出 Token</span>
            <span class="stat-icon"><Icon name="download" :size="17" /></span>
          </div>
          <div class="stat-value">{{ formatNumber(totals.output_tokens) }}</div>
          <div class="stat-sub">占总 token 的 {{ formatPercent(totals.output_tokens, totals.total_tokens) }}</div>
        </div>
        <div class="stat-card tone-green">
          <div class="stat-head">
            <span class="stat-label">请求数</span>
            <span class="stat-icon"><Icon name="send" :size="17" /></span>
          </div>
          <div class="stat-value">{{ formatNumber(totals.requests) }}</div>
          <div class="stat-sub stat-sub-split">
            <span class="ok-text"><Icon name="check" :size="11" /> 成功 {{ formatNumber(totals.success_requests) }}</span>
            <span v-if="totals.unknown_requests > 0" class="warn-text">
              <Icon name="alert" :size="11" /> 待核对 {{ formatNumber(totals.unknown_requests) }}
            </span>
            <span v-else class="muted-text">无未知用量</span>
          </div>
        </div>
      </div>

      <!-- 按日柱状图 -->
      <section class="card chart-card" aria-labelledby="usage-chart-title">
        <div class="chart-head">
          <div>
            <h3 id="usage-chart-title" class="card-title">
              <span class="card-title-icon"><Icon name="chart" :size="15" /></span>
              按日用量趋势
              <span class="card-title-sub">{{ scopeLabel }} · 近 {{ days }} 天</span>
            </h3>
            <p class="card-sub">柱高表示当日 token 总量（输入 + 输出堆叠）；悬停或聚焦柱体查看当日输入、输出与请求数。</p>
          </div>
          <div class="chart-legend">
            <span class="legend-item"><span class="legend-dot input"></span>输入 tokens</span>
            <span class="legend-item"><span class="legend-dot output"></span>输出 tokens</span>
            <span v-if="unknownOnly" class="legend-item unknown"><Icon name="alert" :size="11" /> 待核对</span>
          </div>
        </div>

        <div class="chart-readout" aria-live="polite">
          <template v-if="hoveredDayData">
            <span class="readout-date">{{ hoveredDayData.date }}</span>
            <span class="readout-item"><span class="legend-dot input"></span>输入 {{ formatNumber(hoveredDayData.input_tokens) }}</span>
            <span class="readout-item"><span class="legend-dot output"></span>输出 {{ formatNumber(hoveredDayData.output_tokens) }}</span>
            <span class="readout-item">合计 <strong>{{ formatNumber(hoveredDayData.total_tokens) }}</strong> tokens</span>
            <span class="readout-item">请求 <strong>{{ formatNumber(hoveredDayData.requests) }}</strong> 次</span>
          </template>
          <span v-else class="readout-hint"><Icon name="info" :size="13" /> 悬停或聚焦柱体查看当日明细</span>
        </div>

        <div v-if="unknownOnly" class="alert alert-warning chart-note" role="status">
          <span class="alert-icon"><Icon name="alert" :size="14" /></span>
          <span class="alert-body">所选范围内有 {{ totals.unknown_requests }} 次请求的 token 待核对，因此柱状图暂无高度；请求数已在下方明细中展示。</span>
        </div>

        <div class="bar-chart-scroll">
          <div class="bar-chart" :class="{ dense: byDay.length > 31 }" role="group" aria-label="按日 token 用量柱状图">
            <div
              v-for="(day, index) in byDay"
              :key="day.date"
              class="bar-col"
              :class="{ active: hoveredDay === day.date, 'has-zero': barTotal(day) === 0 && day.requests > 0 }"
              tabindex="0"
              role="img"
              :aria-label="barAriaLabel(day)"
              :title="barAriaLabel(day)"
              @mouseenter="hoveredDay = day.date"
              @mouseleave="hoveredDay = ''"
              @focus="hoveredDay = day.date"
              @blur="hoveredDay = ''"
            >
              <div class="bar-area">
                <div
                  v-if="barTotal(day) > 0"
                  class="bar-stack"
                  :style="{ height: barStackHeight(day) }"
                >
                  <div
                    v-if="(day.output_tokens || 0) > 0"
                    class="bar-seg bar-output"
                    :style="{ height: barSegHeight(day, day.output_tokens) }"
                  ></div>
                  <div
                    v-if="(day.input_tokens || 0) > 0"
                    class="bar-seg bar-input"
                    :style="{ height: barSegHeight(day, day.input_tokens) }"
                  ></div>
                </div>
                <span v-else-if="day.requests > 0" class="bar-zero" aria-hidden="true"></span>
              </div>
              <span class="bar-label">{{ showBarLabel(index) ? formatDayLabel(day.date) : '' }}</span>
            </div>
          </div>
        </div>
        <div class="chart-foot">
          <span><Icon name="info" :size="12" /> 日期按服务端记录的 UTC 日期归集；柱体越多时仅每隔若干天显示刻度标签。</span>
          <span v-if="byDay.length > 31">可横向滚动查看全部 {{ byDay.length }} 天</span>
        </div>
      </section>

      <!-- 按模型 / 按用户 -->
      <div class="usage-tables" :class="{ 'single-col': !showByUser }">
        <!-- 按模型 -->
        <section class="card table-card" aria-labelledby="usage-by-model-title">
          <div class="table-card-head">
            <div>
              <h3 id="usage-by-model-title" class="card-title">
                <span class="card-title-icon"><Icon name="cpu" :size="15" /></span>
                按模型统计
                <span class="card-title-sub">{{ byModel.length }} 个模型</span>
              </h3>
              <p class="card-sub">按模型名称汇总；模型名为空时归入“未知模型”。</p>
            </div>
          </div>
          <div class="table-wrap">
            <table class="data-table usage-table">
              <thead>
                <tr>
                  <th>模型</th>
                  <th class="num">输入</th>
                  <th class="num">输出</th>
                  <th class="num">总 Token</th>
                  <th class="num">请求数</th>
                </tr>
              </thead>
              <tbody>
                <tr v-if="byModel.length === 0">
                  <td colspan="5" class="table-empty-row">暂无按模型汇总数据</td>
                </tr>
                <tr v-for="row in byModel" :key="row.model_name || 'unknown-model'">
                  <td class="cell-strong">
                    {{ row.model_name || '未知模型' }}
                  </td>
                  <td class="num">{{ formatNumber(row.input_tokens) }}</td>
                  <td class="num">{{ formatNumber(row.output_tokens) }}</td>
                  <td class="num">
                    <span v-if="isAggregateUnknown(row)" class="unknown-cell">
                      <Icon name="alert" :size="11" /> 待核对
                    </span>
                    <template v-else>{{ formatNumber(row.total_tokens) }}</template>
                  </td>
                  <td class="num">{{ formatNumber(row.requests) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p class="table-foot-note">
            <Icon name="info" :size="12" />
            若某行请求数大于 0 但 token 为 0，总 Token 列显示“待核对”，通常表示这些请求未返回 usage。
          </p>
        </section>

        <!-- 按用户（管理员全员视图） -->
        <section v-if="showByUser" class="card table-card" aria-labelledby="usage-by-user-title">
          <div class="table-card-head">
            <div>
              <h3 id="usage-by-user-title" class="card-title">
                <span class="card-title-icon"><Icon name="users" :size="15" /></span>
                按用户统计
                <span class="card-title-sub">全员 · {{ byUser.length }} 人</span>
              </h3>
              <p class="card-sub">仅平台管理员在“全员”视图可见；可按姓名、员工编号或部门筛选。</p>
            </div>
            <div class="search-box user-search">
              <span class="search-icon"><Icon name="search" :size="14" /></span>
              <input
                v-model="userKeyword"
                class="input input-sm"
                type="search"
                placeholder="筛选用户…"
                aria-label="筛选用量的用户"
                autocomplete="off"
              />
            </div>
          </div>
          <div class="table-wrap">
            <table class="data-table usage-table">
              <thead>
                <tr>
                  <th>员工</th>
                  <th>部门</th>
                  <th class="num">输入</th>
                  <th class="num">输出</th>
                  <th class="num">总 Token</th>
                  <th class="num">请求数</th>
                </tr>
              </thead>
              <tbody>
                <tr v-if="filteredUsers.length === 0">
                  <td colspan="6" class="table-empty-row">
                    {{ byUser.length === 0 ? '全员视图暂无用户用量数据' : '没有匹配的用户' }}
                  </td>
                </tr>
                <tr v-for="row in filteredUsers" :key="row.user_id">
                  <td>
                    <span class="cell-strong">{{ row.name || '未知用户' }}</span>
                    <span class="cell-sub user-no">{{ row.employee_no || '—' }}</span>
                  </td>
                  <td>{{ row.department || '—' }}</td>
                  <td class="num">{{ formatNumber(row.input_tokens) }}</td>
                  <td class="num">{{ formatNumber(row.output_tokens) }}</td>
                  <td class="num">
                    <span v-if="isAggregateUnknown(row)" class="unknown-cell">
                      <Icon name="alert" :size="11" /> 待核对
                    </span>
                    <template v-else>{{ formatNumber(row.total_tokens) }}</template>
                  </td>
                  <td class="num">{{ formatNumber(row.requests) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p class="table-foot-note">
            <Icon name="info" :size="12" />
            按用户汇总与“我的”视图口径一致：token 为 0 且请求数大于 0 时总 Token 列显示“待核对”。
          </p>
        </section>
      </div>

      <!-- 最近请求 -->
      <section class="card table-card recent-card" aria-labelledby="usage-recent-title">
        <div class="table-card-head">
          <div>
            <h3 id="usage-recent-title" class="card-title">
              <span class="card-title-icon"><Icon name="history" :size="15" /></span>
              最近请求
              <span class="card-title-sub">最多展示 20 条 · {{ scopeLabel }}</span>
            </h3>
            <p class="card-sub">
              时间、用户、模型、输入/输出 token、用量状态与来源；缺失用量显示“待核对”，来源显示“未知”。
            </p>
          </div>
        </div>
        <div class="table-wrap">
          <table class="data-table usage-table recent-table">
            <thead>
              <tr>
                <th>时间</th>
                <th>用户</th>
                <th>模型</th>
                <th class="num">输入</th>
                <th class="num">输出</th>
                <th>状态</th>
                <th>来源</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="recent.length === 0">
                <td colspan="7" class="table-empty-row">暂无请求记录</td>
              </tr>
              <tr v-for="row in recent" :key="row.id">
                <td class="nowrap time-cell">{{ formatDateTime(row.created_at) }}</td>
                <td>
                  <span class="cell-strong">{{ row.user_name || '未知用户' }}</span>
                </td>
                <td>
                  <span class="model-cell">{{ row.model_name || '未知模型' }}</span>
                </td>
                <td class="num" :class="{ 'unknown-cell': recentTokenUnknown(row) }">
                  <template v-if="recentTokenUnknown(row)">
                    <Icon name="alert" :size="11" /> {{ recentTokenText(row, 'input_tokens') }}
                  </template>
                  <template v-else>{{ recentTokenText(row, 'input_tokens') }}</template>
                </td>
                <td class="num" :class="{ 'unknown-cell': recentTokenUnknown(row) }">
                  <template v-if="recentTokenUnknown(row)">
                    <Icon name="alert" :size="11" /> {{ recentTokenText(row, 'output_tokens') }}
                  </template>
                  <template v-else>{{ recentTokenText(row, 'output_tokens') }}</template>
                </td>
                <td>
                  <span class="badge" :class="`tone-${recentStatusTone(row.status)}`">
                    <span class="badge-dot"></span>{{ recentStatusLabel(row.status) }}
                  </span>
                </td>
                <td>
                  <span class="source-text" :class="{ unknown: !row.source || row.source === 'unknown' }">
                    {{ recentSourceLabel(row.source) }}
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p class="table-foot-note">
          <Icon name="info" :size="12" />
          “模型返回”表示供应商返回的真实 usage；“估算”用于演示模型；“未知”表示请求未返回用量，token 显示为“待核对”。
        </p>
      </section>
    </div>
  </div>
</template>

<style scoped>
.usage-page {
  padding-bottom: 8px;
}
.spin-icon {
  animation: spin 0.8s linear infinite;
}

/* 筛选条 */
.usage-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 10px 13px;
  margin-bottom: 14px;
  border-radius: 15px;
  box-shadow: 0 6px 18px rgba(48, 92, 146, 0.06);
}
.toolbar-filters {
  display: flex;
  align-items: center;
  gap: 8px 16px;
  flex-wrap: wrap;
  min-width: 0;
}
.filter-group {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}
.filter-label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  font-weight: 600;
  color: #7b93ab;
  white-space: nowrap;
}
.scope-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 9px;
  border-radius: 999px;
  background: #f4f8fd;
  border: 1px solid #e5eef8;
  font-size: 10px;
  font-weight: 550;
  color: #7189a2;
  line-height: 1.6;
  white-space: nowrap;
}
.scope-badge.all {
  background: #eef6ff;
  border-color: #cfe4fa;
  color: #2b63a5;
}
.toolbar-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
}
.range-text {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11px;
  color: #859bb2;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.usage-alert {
  margin-bottom: 12px;
}
.usage-alert .btn {
  flex: none;
  align-self: center;
}
.state-card {
  padding: 8px;
  border-style: dashed;
  background: rgba(255, 255, 255, 0.72);
  box-shadow: none;
}

.usage-content {
  display: flex;
  flex-direction: column;
  gap: 13px;
  transition: opacity 0.18s ease;
}
.usage-content.is-refreshing {
  opacity: 0.58;
  pointer-events: none;
}
.usage-note {
  padding: 9px 12px;
}

/* 统计卡 */
.stats-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 11px;
}
.stat-card {
  position: relative;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 14px 15px 13px;
  border-radius: 17px;
  background: #fff;
  border: 1px solid var(--line);
  box-shadow: var(--shadow-card);
}
.stat-card::before {
  content: '';
  position: absolute;
  inset: 0 0 auto 0;
  height: 3px;
  background: linear-gradient(90deg, var(--tone-solid, var(--blue)), transparent 86%);
  opacity: 0.72;
}
.stat-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.stat-label {
  font-size: 11.5px;
  font-weight: 600;
  color: #7089a3;
  letter-spacing: 0.01em;
}
.stat-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border-radius: 9px;
  background: var(--tone-bg, var(--blue-soft));
  color: var(--tone-fg, var(--blue-700));
  border: 1px solid var(--tone-line, var(--blue-line));
}
.stat-value {
  font-size: clamp(22px, 2.4vw, 28px);
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--ink-strong);
  line-height: 1.25;
  font-variant-numeric: tabular-nums;
}
.stat-value .stat-unit {
  font-size: 11px;
  font-weight: 500;
  color: #8a9eb4;
  margin-left: 3px;
}
.stat-sub {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 3px 8px;
  font-size: 10.5px;
  color: #8499b0;
  line-height: 1.55;
}
.stat-sub-split {
  gap: 4px 10px;
}
.ok-text {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: #1c8160;
  font-weight: 550;
}
.warn-text {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: #a17124;
  font-weight: 600;
}
.muted-text {
  color: #93a6ba;
}
.stat-skeleton {
  min-height: 112px;
  display: flex;
  flex-direction: column;
  gap: 9px;
}

/* 图表 */
.card-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 14.5px;
  font-weight: 700;
  color: var(--ink-strong);
  letter-spacing: -0.01em;
  line-height: 1.5;
}
.card-title-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 27px;
  height: 27px;
  border-radius: 8px;
  background: var(--blue-soft);
  color: #2f6bb7;
}
.card-title-sub {
  font-size: 10px;
  font-weight: 500;
  color: #8a9eb4;
  padding-left: 2px;
}
.card-sub {
  margin-top: 4px;
  font-size: 11px;
  color: #8499b0;
  line-height: 1.6;
}
.chart-card {
  padding: 15px 16px 13px;
  border-radius: 18px;
}
.chart-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.chart-legend {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px 12px;
  padding-top: 4px;
}
.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 10.5px;
  color: #7189a2;
  white-space: nowrap;
}
.legend-item.unknown {
  color: #a17124;
}
.legend-dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  flex: none;
  border-radius: 3px;
}
.legend-dot.input {
  background: linear-gradient(180deg, #6aa9ea, #3d7fd3);
}
.legend-dot.output {
  background: linear-gradient(180deg, #7fd7c7, #35ad9a);
}
.chart-readout {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 11px;
  min-height: 26px;
  padding: 5px 9px;
  margin-bottom: 6px;
  border-radius: 9px;
  background: #f8fbff;
  border: 1px solid #eef4fb;
  font-size: 10.5px;
  color: #5d7894;
  line-height: 1.6;
}
.readout-hint {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: #93a6ba;
}
.readout-date {
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 650;
  color: #2f5a88;
}
.readout-item {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.readout-item strong {
  font-weight: 650;
  color: #2e4f71;
}
.chart-note {
  margin-bottom: 8px;
  padding: 7px 9px;
  font-size: 11px;
}
.bar-chart-scroll {
  overflow-x: auto;
  padding-bottom: 2px;
}
.bar-chart {
  display: flex;
  align-items: stretch;
  gap: 3px;
  min-width: 100%;
  height: 178px;
  padding: 4px 2px 0;
}
.bar-chart.dense {
  min-width: 760px;
  gap: 2px;
}
.bar-col {
  flex: 1 1 0;
  min-width: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 5px;
  outline: none;
  border-radius: 6px;
  transition: background 0.14s ease;
}
.bar-col:hover,
.bar-col:focus-visible,
.bar-col.active {
  background: rgba(234, 244, 255, 0.72);
}
.bar-col:focus-visible {
  box-shadow: 0 0 0 2px rgba(80, 148, 226, 0.25);
}
.bar-area {
  position: relative;
  width: 100%;
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
  align-items: center;
  border-bottom: 1px solid #e9f0f8;
}
.bar-stack {
  width: 100%;
  max-width: 26px;
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
  overflow: hidden;
  border-radius: 4px 4px 2px 2px;
  box-shadow: 0 2px 6px rgba(61, 127, 211, 0.14);
  transition: filter 0.14s ease;
}
.bar-col:hover .bar-stack,
.bar-col:focus-visible .bar-stack {
  filter: brightness(1.06);
}
.bar-seg {
  width: 100%;
  flex: none;
  min-height: 1.5px;
}
.bar-input {
  background: linear-gradient(180deg, #69a7e9, #3d7fd3);
}
.bar-output {
  background: linear-gradient(180deg, #7fd7c7, #35ad9a);
}
.bar-zero {
  width: 6px;
  height: 5px;
  margin-bottom: 1px;
  border-radius: 2px;
  background: #e8b35e;
  box-shadow: 0 0 0 2px rgba(232, 179, 94, 0.16);
}
.bar-label {
  flex: none;
  height: 14px;
  font-size: 9px;
  color: #8a9eb4;
  line-height: 14px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  letter-spacing: -0.02em;
}
.chart-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px 12px;
  flex-wrap: wrap;
  margin-top: 7px;
  font-size: 10px;
  color: #93a6ba;
  line-height: 1.55;
}
.chart-foot span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.chart-skeleton {
  min-height: 250px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

/* 表格 */
.usage-tables {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 13px;
  align-items: start;
}
.usage-tables.single-col {
  grid-template-columns: minmax(0, 1fr);
}
.table-card {
  padding: 14px 15px 12px;
  border-radius: 18px;
  min-width: 0;
}
.table-car-head,
.table-card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.table-card-head .card-sub {
  margin-top: 3px;
}
.table-card .table-wrap {
  border-color: #eaf1f9;
  border-radius: 12px;
}
.usage-table {
  font-size: 12px;
}
.usage-table th {
  padding: 8px 10px;
  font-size: 10.5px;
}
.usage-table td {
  padding: 8px 10px;
}
.usage-table .num {
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.usage-table .cell-sub {
  display: block;
  font-size: 9.5px;
  color: #93a6ba;
  line-height: 1.45;
}
.user-no {
  font-family: var(--font-mono);
}
.unknown-cell {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: #a17124;
  font-weight: 600;
  white-space: nowrap;
}
.model-cell {
  font-weight: 550;
  color: #33526f;
  word-break: break-word;
}
.time-cell {
  font-size: 10.5px;
  color: #6f879f;
  font-variant-numeric: tabular-nums;
}
.source-text {
  font-size: 10.5px;
  color: #5f7c99;
}
.source-text.unknown {
  color: #a17124;
  font-weight: 600;
}
.user-search {
  width: 180px;
  max-width: 100%;
}
.user-search .input {
  height: 32px;
  padding: 4px 10px 4px 32px;
  font-size: 11.5px;
  border-radius: 9px;
}
.user-search .search-icon {
  left: 10px;
}
.user-search .input::-webkit-search-cancel-button {
  display: none;
}
.table-foot-note {
  display: flex;
  align-items: flex-start;
  gap: 4px;
  margin-top: 8px;
  font-size: 10px;
  color: #93a6ba;
  line-height: 1.55;
}
.table-foot-note .icon {
  margin-top: 1px;
  flex: none;
}
.recent-card {
  margin-bottom: 4px;
}
.recent-table {
  min-width: 680px;
}

.usage-skeleton {
  display: flex;
  flex-direction: column;
  gap: 13px;
}
.usage-skeleton .skeleton-card {
  border-radius: 17px;
}
.skeleton-line.w-30 {
  width: 30%;
}

@media (max-width: 1080px) {
  .stats-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .usage-tables {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 640px) {
  .stats-grid {
    gap: 8px;
  }
  .stat-card {
    padding: 11px 11px 10px;
    border-radius: 14px;
  }
  .stat-value {
    font-size: 21px;
  }
  .stat-icon {
    width: 26px;
    height: 26px;
    border-radius: 8px;
  }
  .chart-card,
  .table-card {
    padding: 11px 10px 10px;
    border-radius: 15px;
  }
  .usage-toolbar {
    padding: 9px 9px;
    border-radius: 13px;
  }
  .toolbar-meta {
    width: 100%;
    justify-content: space-between;
  }
  .chart-legend {
    padding-top: 0;
  }
  .bar-chart {
    height: 160px;
  }
  .user-search {
    width: 100%;
  }
  .usage-table th,
  .usage-table td {
    padding: 7px 8px;
  }
}
</style>
