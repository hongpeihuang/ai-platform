<script setup lang="ts">
/**
 * 版本历史弹窗（智能体 / 技能共用）。
 *
 * 展示新 → 旧的版本列表（版本号、时间、作者、说明、正文预览），
 * 支持在弹窗内二次确认后回滚到历史版本；是否允许回滚由调用方通过 canRollback 控制。
 * 回滚过程中禁止关闭弹窗与重复点击；回滚成功后由父组件重新拉取版本列表。
 */
import { computed, ref, watch } from 'vue'
import Modal from './Modal.vue'
import Icon from './Icon.vue'
import EmptyState from './EmptyState.vue'
import type { VersionEntry } from '../types'
import { formatDateTime } from '../utils'

const props = withDefaults(
  defineProps<{
    title: string
    subtitle?: string
    versions: VersionEntry[]
    loading: boolean
    error?: string
    /** 是否允许回滚（内置/只读内容为 false） */
    canRollback?: boolean
    rollbackLoading?: boolean
    /** 只读时的提示文案 */
    rollbackHint?: string
  }>(),
  {
    subtitle: '',
    error: '',
    canRollback: true,
    rollbackLoading: false,
    rollbackHint: '',
  },
)

const emit = defineEmits<{
  (e: 'close'): void
  (e: 'retry'): void
  (e: 'rollback', versionId: number): void
}>()

const pendingId = ref<number | null>(null)
const pendingVersion = computed(
  () => props.versions.find((version) => version.id === pendingId.value) ?? null,
)

function askRollback(version: VersionEntry): void {
  if (props.rollbackLoading || version.is_current) return
  pendingId.value = version.id
}

function cancelPending(): void {
  if (props.rollbackLoading) return
  pendingId.value = null
}

function confirmPending(): void {
  if (pendingId.value == null || props.rollbackLoading) return
  emit('rollback', pendingId.value)
}

// 版本列表刷新（回滚成功 / 手动重试）后自动收起确认条；回滚失败时列表不变，确认条保留便于重试
watch(
  () => props.versions,
  () => {
    pendingId.value = null
  },
)
</script>

<template>
  <Modal
    :open="true"
    :title="title"
    :subtitle="subtitle"
    size="lg"
    :closable="!rollbackLoading"
    @close="emit('close')"
  >
    <div class="history-body">
      <div v-if="!loading && !error" class="history-hint" :class="{ readonly: !canRollback }">
        <Icon :name="canRollback ? 'info' : 'lock'" :size="14" />
        <span v-if="canRollback">
          回滚后当前生效版本将切换为所选版本，历史版本记录不会丢失。请确认所选版本内容无误。
        </span>
        <span v-else>{{ rollbackHint || '当前内容为只读，历史版本仅供查看，不支持回滚。' }}</span>
      </div>

      <!-- 加载骨架 -->
      <div v-if="loading" class="version-list" aria-busy="true">
        <div v-for="index in 3" :key="index" class="version-item">
          <div class="skeleton skeleton-line w-40" style="height: 16px"></div>
          <div class="skeleton skeleton-line w-85"></div>
          <div class="skeleton skeleton-line w-70" style="margin-bottom: 0"></div>
        </div>
      </div>

      <!-- 加载失败 -->
      <EmptyState v-else-if="error" icon="alert" title="版本历史加载失败" :description="error" compact>
        <button type="button" class="btn btn-primary btn-sm" @click="emit('retry')">
          <Icon name="refresh" :size="13" /> 重新加载
        </button>
      </EmptyState>

      <!-- 无版本 -->
      <EmptyState
        v-else-if="versions.length === 0"
        icon="history"
        title="暂无历史版本"
        description="首次保存后会自动生成版本记录。"
        compact
      />

      <!-- 版本列表（新 → 旧） -->
      <div v-else class="version-list">
        <article
          v-for="version in versions"
          :key="version.id"
          class="version-item"
          :class="{ current: version.is_current }"
        >
          <div class="version-head">
            <span class="version-tag">{{ version.version }}</span>
            <span v-if="version.is_current" class="badge tone-green">
              <Icon name="check" :size="11" /> 当前版本
            </span>
            <span v-if="version.status === 'draft'" class="badge tone-amber">草稿</span>
            <span class="version-time">
              <Icon name="clock" :size="11" />
              {{ formatDateTime(version.created_at) }}
            </span>
            <span v-if="version.created_by_name" class="version-author">
              <Icon name="user" :size="11" />
              {{ version.created_by_name }}
            </span>
          </div>

          <p class="version-desc">{{ version.description || '（无说明）' }}</p>
          <p v-if="version.change_note" class="version-note">
            <Icon name="edit" :size="11" /> 变更说明：{{ version.change_note }}
          </p>

          <details class="version-detail">
            <summary>查看{{ version.contentLabel }}（{{ version.content.length }} 字）</summary>
            <pre class="version-content">{{ version.content || '（空）' }}</pre>
          </details>

          <div v-if="canRollback && !version.is_current" class="version-actions">
            <button
              type="button"
              class="btn btn-secondary btn-sm"
              :disabled="rollbackLoading"
              @click="askRollback(version)"
            >
              <Icon name="rollback" :size="13" /> 回滚到此版本
            </button>
          </div>
        </article>
      </div>

      <!-- 回滚二次确认条 -->
      <div v-if="pendingVersion" class="rollback-confirm" role="alertdialog" aria-label="确认回滚">
        <span class="rollback-icon"><Icon name="alert" :size="17" /></span>
        <div class="rollback-text">
          <strong>确认回滚到版本 {{ pendingVersion.version }}？</strong>
          <span>
            确认后当前生效内容将恢复为该版本的历史内容；
            <template v-if="pendingVersion.change_note">变更说明：{{ pendingVersion.change_note }}。</template>
            此操作会立即生效。
          </span>
        </div>
        <div class="rollback-actions">
          <button
            type="button"
            class="btn btn-secondary btn-sm"
            :disabled="rollbackLoading"
            @click="cancelPending"
          >
            取消
          </button>
          <button
            type="button"
            class="btn btn-primary btn-sm"
            :disabled="rollbackLoading"
            @click="confirmPending"
          >
            <span v-if="rollbackLoading" class="spinner spinner-sm spinner-on-primary" aria-hidden="true"></span>
            {{ rollbackLoading ? '正在回滚…' : '确认回滚' }}
          </button>
        </div>
      </div>
    </div>

    <template #footer>
      <button
        type="button"
        class="btn btn-secondary btn-sm"
        :disabled="loading || rollbackLoading"
        @click="emit('retry')"
      >
        <Icon name="refresh" :size="13" /> 刷新列表
      </button>
      <button type="button" class="btn btn-secondary" :disabled="rollbackLoading" @click="emit('close')">
        关闭
      </button>
    </template>
  </Modal>
</template>

<style scoped>
.history-body {
  display: flex;
  flex-direction: column;
  gap: 11px;
}
.history-hint {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 8px 11px;
  border-radius: 10px;
  background: #f2f8ff;
  border: 1px solid #d8e9fb;
  color: #3c6391;
  font-size: 11.5px;
  line-height: 1.65;
}
.history-hint .icon {
  margin-top: 2px;
  flex: none;
}
.history-hint.readonly {
  background: #f7f9fc;
  border-color: #e6edf6;
  color: #6b829a;
}
.version-list {
  display: flex;
  flex-direction: column;
  gap: 9px;
}
.version-item {
  padding: 12px 13px;
  border-radius: 14px;
  border: 1px solid var(--line-soft);
  background: #fbfdff;
  transition: border-color 0.16s ease, background 0.16s ease;
}
.version-item.current {
  border-color: #c5e0f8;
  background: linear-gradient(135deg, #f6fbff 0%, #edf6ff 100%);
  box-shadow: 0 5px 14px rgba(70, 132, 200, 0.07);
}
.version-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px 7px;
  line-height: 1.5;
}
.version-tag {
  display: inline-flex;
  align-items: center;
  padding: 1px 8px;
  border-radius: 7px;
  background: #e5f1ff;
  border: 1px solid #cbe2fa;
  color: #255aa4;
  font-family: var(--font-mono);
  font-size: 11.5px;
  font-weight: 700;
  line-height: 1.65;
}
.version-time,
.version-author {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 10.5px;
  color: #8a9eb4;
  white-space: nowrap;
}
.version-author {
  margin-left: auto;
}
.version-desc {
  margin-top: 6px;
  font-size: 12.5px;
  color: #3c5773;
  line-height: 1.65;
  word-break: break-word;
}
.version-note {
  display: flex;
  align-items: flex-start;
  gap: 4px;
  margin-top: 4px;
  font-size: 11px;
  color: #7c8fa5;
  line-height: 1.6;
}
.version-note .icon {
  margin-top: 2px;
  flex: none;
}
.version-detail {
  margin-top: 7px;
  border-radius: 9px;
  border: 1px solid #e7eff8;
  background: #fff;
  overflow: hidden;
}
.version-detail summary {
  padding: 6px 9px;
  cursor: pointer;
  font-size: 11px;
  font-weight: 550;
  color: #587594;
  list-style: none;
  user-select: none;
}
.version-detail summary::-webkit-details-marker {
  display: none;
}
.version-detail summary::before {
  content: '▸';
  display: inline-block;
  margin-right: 5px;
  color: #7d9bb9;
  transition: transform 0.15s ease;
}
.version-detail[open] summary::before {
  transform: rotate(90deg);
}
.version-detail summary:hover {
  color: #2a63a8;
}
.version-content {
  margin: 0;
  padding: 9px 11px;
  max-height: 200px;
  overflow: auto;
  border-top: 1px solid #eef3f9;
  background: #f9fbfe;
  color: #3c5570;
  font-family: var(--font-mono);
  font-size: 11px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-word;
}
.version-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 8px;
}
.rollback-confirm {
  display: flex;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 9px;
  margin-top: 2px;
  padding: 11px 12px;
  border-radius: 13px;
  background: #fff9ee;
  border: 1px solid #f4e2bf;
  color: #8a5c16;
}
.rollback-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  flex: none;
  border-radius: 9px;
  background: #ffefcf;
  color: #b9781a;
}
.rollback-text {
  flex: 1;
  min-width: 180px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  line-height: 1.6;
}
.rollback-text strong {
  font-size: 12.5px;
  font-weight: 650;
  color: #7c5213;
}
.rollback-text span {
  font-size: 11.5px;
  color: #96702f;
}
.rollback-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-left: auto;
  align-self: center;
}
</style>
