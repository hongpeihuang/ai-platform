<script setup lang="ts">
/**
 * 二次确认弹窗：用于发布技能、删除会话/模型/MCP 服务、回滚等不可逆或重要操作。
 * 支持默认插槽放额外表单（例如发布说明），加载中禁止关闭与重复提交。
 */
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import Icon from './Icon.vue'
import {
  isTopOverlay,
  lockBodyScroll,
  pushOverlay,
  removeOverlay,
  unlockBodyScroll,
} from '../utils'

const props = withDefaults(
  defineProps<{
    open: boolean
    title: string
    message?: string
    confirmText?: string
    cancelText?: string
    tone?: 'primary' | 'danger'
    loading?: boolean
    icon?: string
  }>(),
  {
    message: '',
    confirmText: '确认',
    cancelText: '取消',
    tone: 'primary',
    loading: false,
    icon: '',
  },
)

const emit = defineEmits<{ (e: 'confirm'): void; (e: 'cancel'): void }>()

const dialogRef = ref<HTMLDivElement | null>(null)
const overlayToken = Symbol('confirm')
let active = false
let previousActive: HTMLElement | null = null

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape' && props.open && isTopOverlay(overlayToken)) {
    event.preventDefault()
    requestCancel()
  }
}

function requestCancel(): void {
  if (props.loading) return
  emit('cancel')
}

function requestConfirm(): void {
  if (props.loading) return
  emit('confirm')
}

function activate(): void {
  if (active) return
  active = true
  previousActive = document.activeElement instanceof HTMLElement ? document.activeElement : null
  lockBodyScroll()
  pushOverlay(overlayToken)
  document.addEventListener('keydown', onKeydown)
  void nextTick(() => {
    dialogRef.value?.focus({ preventScroll: true })
  })
}

function deactivate(restoreFocus = true): void {
  if (!active) return
  active = false
  document.removeEventListener('keydown', onKeydown)
  removeOverlay(overlayToken)
  unlockBodyScroll()
  if (restoreFocus && previousActive && document.contains(previousActive)) {
    previousActive.focus({ preventScroll: true })
  }
  previousActive = null
}

watch(
  () => props.open,
  (open) => {
    if (open) activate()
    else deactivate()
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  deactivate(false)
})
</script>

<template>
  <Teleport to="body">
    <Transition name="modal">
      <div
        v-if="open"
        class="modal-backdrop confirm-backdrop"
        role="presentation"
        @mousedown.self="requestCancel"
      >
        <div
          ref="dialogRef"
          class="confirm-dialog"
          role="alertdialog"
          aria-modal="true"
          :aria-label="title"
          tabindex="-1"
        >
          <div class="confirm-head">
            <span class="confirm-icon" :class="tone === 'danger' ? 'tone-red' : 'tone-blue'">
              <Icon :name="icon || (tone === 'danger' ? 'alert' : 'info')" :size="20" />
            </span>
            <div class="confirm-text">
              <h3 class="confirm-title">{{ title }}</h3>
              <p v-if="message" class="confirm-message">{{ message }}</p>
            </div>
          </div>
          <div v-if="$slots.default" class="confirm-body">
            <slot />
          </div>
          <div class="confirm-actions">
            <button type="button" class="btn btn-secondary" :disabled="loading" @click="requestCancel">
              {{ cancelText }}
            </button>
            <button
              type="button"
              class="btn"
              :class="tone === 'danger' ? 'btn-danger' : 'btn-primary'"
              :disabled="loading"
              @click="requestConfirm"
            >
              <span v-if="loading" class="spinner spinner-sm" aria-hidden="true"></span>
              {{ loading ? '处理中…' : confirmText }}
            </button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>
