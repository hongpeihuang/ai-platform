/**
 * 路由配置与访问守卫。
 *
 * - 使用 HTML5 History 模式（createWebHistory），构建 base 为 '/'；后端对非 /api 路径做 SPA 回退；
 * - 除 /login 外所有页面均需登录；/admin 额外要求 platform_admin；
 * - 启动时先恢复登录态（/api/auth/me），再决定放行或跳转登录页；
 * - 登录后默认进入 /store；带 redirect 参数时（如登录过期被踢回）登录成功后回到原页面。
 */
import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { authState, restoreSession } from './auth'
import { getToken } from './api'
import { toast } from './toast'

declare module 'vue-router' {
  interface RouteMeta {
    /** 顶栏与浏览器标题 */
    title?: string
    /** 顶栏左侧的小分类标签（工作空间 / 平台管理） */
    eyebrow?: string
    /** 无需登录即可访问（仅登录页） */
    public?: boolean
    /** 仅平台管理员可访问 */
    requiresAdmin?: boolean
  }
}

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('./views/LoginView.vue'),
    meta: { title: '登录', public: true },
  },
  {
    path: '/',
    component: () => import('./components/Layout.vue'),
    children: [
      { path: '', redirect: { name: 'store' } },
      {
        path: 'store',
        name: 'store',
        component: () => import('./views/StoreView.vue'),
        meta: { title: '智能体广场', eyebrow: '工作空间' },
      },
      {
        path: 'chat',
        name: 'chat',
        component: () => import('./views/ChatView.vue'),
        meta: { title: '对话工作台', eyebrow: '工作空间' },
      },
      {
        path: 'agents',
        name: 'agents',
        component: () => import('./views/AgentsView.vue'),
        meta: { title: '我的智能体', eyebrow: '工作空间' },
      },
      {
        path: 'skills',
        name: 'skills',
        component: () => import('./views/SkillsView.vue'),
        meta: { title: '技能组件', eyebrow: '工作空间' },
      },
      {
        path: 'models',
        name: 'models',
        component: () => import('./views/ModelsView.vue'),
        meta: { title: '模型管理', eyebrow: '平台管理' },
      },
      {
        path: 'usage',
        name: 'usage',
        component: () => import('./views/UsageView.vue'),
        meta: { title: '用量统计', eyebrow: '平台管理' },
      },
      {
        path: 'admin',
        name: 'admin',
        component: () => import('./views/AdminView.vue'),
        meta: { title: '管理中心', eyebrow: '平台管理', requiresAdmin: true },
      },
      {
        path: ':pathMatch(.*)*',
        name: 'not-found',
        component: () => import('./views/NotFoundView.vue'),
        meta: { title: '页面未找到', eyebrow: '工作空间' },
      },
    ],
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
  scrollBehavior(_to, _from, savedPosition) {
    if (savedPosition) return savedPosition
    return { top: 0 }
  },
})

/** 仅允许站内绝对路径作为登录后的 redirect，防止开放重定向与跳回登录页 */
function safeRedirect(value: unknown): string | null {
  if (typeof value !== 'string') return null
  if (!value.startsWith('/') || value.startsWith('//')) return null
  if (value.startsWith('/login')) return null
  return value
}

router.beforeEach(async (to) => {
  // 首次进入时先恢复登录态（有 token 时请求 /api/auth/me）
  if (!authState.initialized) await restoreSession()

  const loggedIn = !!authState.user && !!getToken()

  if (!loggedIn) {
    if (to.meta.public) return true
    // 记录原目标，登录成功后回跳；根路径无意义，不记录
    const redirect = to.fullPath && to.fullPath !== '/' ? to.fullPath : undefined
    return { path: '/login', query: redirect ? { redirect } : {} }
  }

  // 已登录访问登录页：回到 redirect 或智能体广场
  if (to.name === 'login') {
    const redirect = safeRedirect(to.query.redirect)
    return redirect ?? { path: '/store' }
  }

  // 管理中心仅平台管理员可进入
  const requiresAdmin = to.matched.some((record) => record.meta.requiresAdmin)
  if (requiresAdmin && authState.user?.role !== 'platform_admin') {
    toast.error('仅平台管理员可访问管理中心')
    return { path: '/store' }
  }

  return true
})

router.afterEach((to) => {
  const title = to.meta.title
  document.title = title ? `${title} · 企业 AI 工作台` : '企业 AI 工作台'
})

export default router
