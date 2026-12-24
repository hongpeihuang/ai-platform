<script setup lang="ts">
/**
 * 通用弹窗组件（Teleport 到 body）。
 *
 * - 统一遮罩、圆角面板、标题/副标题、关闭按钮、底部操作区；
 * - 支持 Esc 关闭、点击遮罩关闭（closable=false 时禁用，用于保存中防误关）；
 * - 打开时锁定页面滚动、记录并恢复焦点；通过弹层栈保证只关闭最上层弹窗；
 * - 使用 v-if 由父组件控制挂载时，传 :open="true" 即可。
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
    title?: string
    subtitle?: string
    size?: 'sm' | 'md' | 'lg' | 'xl'
    closable?: boolean
    /** 追加到 .modal-body 的类名（用于特定弹窗布局） */
    bodyClass?: string
  }>(),
  { title: '', subtitle: '', size: 'md', closable: true, bodyClass: '' },
)

const emit = defineEmits<{ (e: 'close'): void }>()

const panelRef = ref<HTMLDivElement | null>(null)
const overlayToken = Symbol('modal')
let active = false
let previousActive: HTMLElement | null = null

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape' && props.open && isTopOverlay(overlayToken)) {
    event.preventDefault()
    requestClose()
  }
}

function requestClose(): void {
  if (!props.open || !props.closable) return
  emit('close')
}

function activate(): void {
  if (active) return
  active = true
  previousActive = document.activeElement instanceof HTMLElement ? document.activeElement : null
  lockBodyScroll()
  pushOverlay(overlayToken)
  document.addEventListener('keydown', onKeydown)
  void nextTick(() => {
    panelRef.value?.focus({ preventScroll: true })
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
        class="modal-backdrop"
        role="presentation"
        @mousedown.self="requestClose"
      >
        <div
          ref="panelRef"
          class="modal-panel"
          :class="`modal-${size}`"
          role="dialog"
          aria-modal="true"
          :aria-label="title || '弹窗'"
          tabindex="-1"
        >
          <header v-if="title || $slots.header" class="modal-head">
            <slot name="header">
              <div class="modal-head-text">
                <h3 class="modal-title">{{ title }}</h3>
                <p v-if="subtitle" class="modal-subtitle">{{ subtitle }}</p>
              </div>
            </slot>
            <button
              v-if="closable"
              type="button"
              class="icon-btn modal-close"
              aria-label="关闭弹窗"
              @click="requestClose"
            >
              <Icon name="close" :size="18" />
            </button>
          </header>
          <div class="modal-body" :class="bodyClass">
            <slot />
          </div>
          <footer v-if="$slots.footer" class="modal-foot">
            <slot name="footer" />
          </footer>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>
