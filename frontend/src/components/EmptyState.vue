<script setup lang="ts">
/**
 * 通用空状态：图标 + 标题 + 说明 + 可选操作按钮（默认插槽）。
 */
import Icon from './Icon.vue'

withDefaults(
  defineProps<{
    icon?: string
    title: string
    description?: string
    /** 紧凑模式：用于弹窗/表格内的空状态 */
    compact?: boolean
  }>(),
  { icon: 'inbox', description: '', compact: false },
)
</script>

<template>
  <div class="empty-state" :class="{ 'empty-compact': compact }">
    <div class="empty-icon"><Icon :name="icon" :size="compact ? 22 : 30" /></div>
    <h3 class="empty-title">{{ title }}</h3>
    <p v-if="description" class="empty-desc">{{ description }}</p>
    <div v-if="$slots.default" class="empty-actions"><slot /></div>
  </div>
</template>
