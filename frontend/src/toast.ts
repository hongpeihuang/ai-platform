/**
 * 轻量全局提示（toast）机制：任意模块调用 toast.success/error/... 即可，
 * 由 App.vue 中的 ToastHost 统一渲染。最多同时展示 5 条，自动消失。
 */
import { reactive } from 'vue'

export type ToastType = 'success' | 'error' | 'info' | 'warning'

export interface ToastItem {
  id: number
  type: ToastType
  message: string
}

export const toastState = reactive<{ items: ToastItem[] }>({
  items: [],
})

let seed = 0
const timers = new Map<number, number>()

/** 移除一条提示并清理定时器 */
export function dismissToast(id: number): void {
  const timer = timers.get(id)
  if (timer !== undefined) {
    window.clearTimeout(timer)
    timers.delete(id)
  }
  const index = toastState.items.findIndex((item) => item.id === id)
  if (index !== -1) toastState.items.splice(index, 1)
}

function pushToast(type: ToastType, message: string, duration = 3600): void {
  const text = (message || '').trim()
  if (!text) return
  // 相同内容已在展示时不重复堆叠（例如并发请求同时 401 时的重复提示）
  if (toastState.items.some((item) => item.type === type && item.message === text)) return
  const id = (seed += 1)
  toastState.items.push({ id, type, message: text })
  // 超出上限时先移除最早的提示
  while (toastState.items.length > 5) {
    const oldest = toastState.items[0]
    if (oldest) dismissToast(oldest.id)
    else break
  }
  if (duration > 0) {
    const timer = window.setTimeout(() => dismissToast(id), duration)
    timers.set(id, timer)
  }
}

/** 全局提示快捷方法 */
export const toast = {
  success(message: string, duration = 3200): void {
    pushToast('success', message, duration)
  },
  error(message: string, duration = 4600): void {
    pushToast('error', message, duration)
  },
  info(message: string, duration = 3600): void {
    pushToast('info', message, duration)
  },
  warning(message: string, duration = 4200): void {
    pushToast('warning', message, duration)
  },
}
