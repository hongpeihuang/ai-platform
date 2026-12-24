/**
 * 登录态管理。
 *
 * - token 由 api.ts 统一写入 localStorage（key: ai_platform_token），自动附带在请求头；
 * - 用户信息通过 /api/auth/me 在应用启动 / 刷新时恢复；
 * - 路由守卫读取 authState.initialized 与 user 做访问控制；
 * - 401 由 api.ts 触发全局登出回调（见 main.ts），这里提供 clearSession 清理状态。
 */
import { reactive } from 'vue'
import type { User } from './types'
import { clearToken, fetchMe, getToken, login as loginApi, setToken } from './api'

export const authState = reactive<{
  user: User | null
  /** 是否已完成启动时的会话恢复（路由守卫据此等待） */
  initialized: boolean
  /** 正在恢复会话 */
  restoring: boolean
}>({
  user: null,
  initialized: false,
  restoring: false,
})

let restorePromise: Promise<void> | null = null

/**
 * 启动/刷新时恢复登录态：
 * - 无 token：直接标记完成；
 * - 有 token：请求 /api/auth/me，失败（过期/被停用/服务不可用）则清理登录态。
 */
export function restoreSession(): Promise<void> {
  if (authState.initialized) return Promise.resolve()
  if (restorePromise) return restorePromise
  restorePromise = (async () => {
    authState.restoring = true
    const token = getToken()
    if (!token) {
      authState.user = null
      authState.initialized = true
      authState.restoring = false
      restorePromise = null
      return
    }
    try {
      const user = await fetchMe()
      authState.user = user
    } catch {
      // 即使只是网络异常也回到登录页，避免界面停留在“半登录”状态
      clearToken()
      authState.user = null
    } finally {
      authState.initialized = true
      authState.restoring = false
      restorePromise = null
    }
  })()
  return restorePromise
}

/** 登录：成功后写入 token 与用户信息 */
export async function login(employeeNo: string, password: string): Promise<User> {
  const result = await loginApi({ employee_no: employeeNo, password })
  setToken(result.token)
  authState.user = result.user
  authState.initialized = true
  return result.user
}

/** 清理本地登录态（退出登录 / 401 自动登出） */
export function clearSession(): void {
  clearToken()
  authState.user = null
  authState.initialized = true
}

/** 当前用户是否平台管理员 */
export function isAdminUser(): boolean {
  return authState.user?.role === 'platform_admin'
}

/** 当前用户角色中文名 */
export function currentRoleLabel(): string {
  const user = authState.user
  if (!user) return ''
  return user.role_label || (user.role === 'platform_admin' ? '平台管理员' : user.role === 'content_admin' ? '内容管理员' : '用户')
}
