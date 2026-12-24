<script setup lang="ts">
/**
 * 全局轻提示容器：渲染 toast.ts 中的提示队列，固定在右上角（移动端居中铺开）。
 */
import Icon from './Icon.vue'
import { dismissToast, toastState, type ToastType } from '../toast'

const ICONS: Record<ToastType, string> = {
  success: 'check',
  error: 'alert',
  info: 'info',
  warning: 'alert',
}
</script>

<template>
  <Teleport to="body">
    <div class="toast-host" aria-live="polite" aria-atomic="false">
      <TransitionGroup name="toast">
        <div
          v-for="item in toastState.items"
          :key="item.id"
          class="toast-item"
          :class="`toast-${item.type}`"
          role="status"
        >
          <span class="toast-icon"><Icon :name="ICONS[item.type]" :size="16" /></span>
          <span class="toast-msg">{{ item.message }}</span>
          <button
            type="button"
            class="toast-close"
            aria-label="关闭提示"
            @click="dismissToast(item.id)"
          >
            <Icon name="close" :size="13" />
          </button>
        </div>
      </TransitionGroup>
    </div>
  </Teleport>
</template>
