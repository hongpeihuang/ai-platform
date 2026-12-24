/**
 * 应用入口：挂载 Vue、注册路由、初始化全局 401 处理与异常兜底。
 */
import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import './styles.css'
import { authState, clearSession } from './auth'
import { setUnauthorizedHandler } from './api'
import { toast } from './toast'

const app = createApp(App)
app.use(router)

/**
 * 任意请求返回 401 时：
 * 1. 清理本地 token 与用户信息（api.ts 已清 token）；
 * 2. 提示“登录已过期”；
 * 3. 跳转登录页并带上 redirect，登录后可回到原页面。
 * 登录接口自身的 401 不会走到这里（由登录页展示“员工编号或密码错误”）。
 */
setUnauthorizedHandler(() => {
  clearSession()
  authState.user = null
  const current = router.currentRoute.value
  toast.error('登录已过期，请重新登录')
  if (current.path !== '/login') {
    const redirect =
      current.fullPath && current.fullPath !== '/' && current.fullPath !== '/login'
        ? current.fullPath
        : undefined
    void router.replace({ path: '/login', query: redirect ? { redirect } : {} })
  }
})

// 渲染期未捕获异常兜底：开发环境输出到控制台，同时给出用户可见提示，避免白屏无反馈
app.config.errorHandler = (error, instance, info) => {
  // 生产环境也保留控制台错误与组件名，便于运维/测试通过浏览器日志定位页面异常
  let componentName = '未知组件'
  try {
    // Vue 内部实例字段无稳定类型，这里做只读探测；失败不影响错误提示
    const internal = (instance as unknown as { $?: { type?: Record<string, unknown> } })?.$
    const type = internal?.type || {}
    componentName = String(type.__name || type.name || type.__file || '未知组件')
  } catch {
    /* ignore */
  }
  console.error('[app] 未捕获异常：', info, `component=${componentName}`, error)
  toast.error('页面出现异常，请刷新后重试')
}

// 等首次路由解析（含登录态恢复）完成后再挂载，避免登录页/工作台闪烁
void router
  .isReady()
  .catch(() => undefined)
  .finally(() => {
    app.mount('#app')
  })
