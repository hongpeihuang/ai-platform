<script setup lang="ts">
/**
 * 登录后应用外壳：
 * - 左侧浅蓝渐变侧栏（品牌、工作空间/平台管理导航、当前用户信息与退出）；
 * - 顶部栏显示当前页面标题与日期、移动端用户入口；各页面的操作按钮放在页面导语区（避免跨组件 Teleport 触发运行时异常）；
 * - 窄屏（<1100px）侧栏变为抽屉，顶部出现菜单按钮；对话页使用全高工作区布局。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Icon from './Icon.vue'
import { authState, clearSession, currentRoleLabel } from '../auth'
import { toast } from '../toast'
import { formatTodayLabel, lockBodyScroll, unlockBodyScroll } from '../utils'

interface NavItem {
  name: string
  label: string
  icon: string
  to: string
}

const route = useRoute()
const router = useRouter()

const mobileNavOpen = ref(false)
const todayLabel = formatTodayLabel()
let navScrollLocked = false

const isChat = computed(() => route.name === 'chat')
const pageTitle = computed(() => route.meta.title || '企业 AI 工作台')
const eyebrow = computed(() => route.meta.eyebrow || '工作空间')
const user = computed(() => authState.user)
const isAdmin = computed(() => authState.user?.role === 'platform_admin')
const roleText = computed(() => currentRoleLabel())
const avatarText = computed(() => (user.value?.name || '访客').trim().slice(0, 1).toUpperCase())

const navGroups = computed<Array<{ title: string; items: NavItem[] }>>(() => {
  const workspace: NavItem[] = [
    { name: 'store', label: '智能体广场', icon: 'sparkles', to: '/store' },
    { name: 'chat', label: '对话工作台', icon: 'message', to: '/chat' },
    { name: 'agents', label: '我的智能体', icon: 'bot', to: '/agents' },
    { name: 'skills', label: '技能组件', icon: 'layers', to: '/skills' },
  ]
  const platform: NavItem[] = [
    { name: 'models', label: '模型管理', icon: 'cpu', to: '/models' },
    { name: 'usage', label: '用量统计', icon: 'chart', to: '/usage' },
  ]
  // 管理中心仅平台管理员可见（路由守卫也会再次拦截直接访问）
  if (isAdmin.value) {
    platform.push({ name: 'admin', label: '管理中心', icon: 'shield', to: '/admin' })
  }
  return [
    { title: '工作空间', items: workspace },
    { title: '平台管理', items: platform },
  ]
})

function isActive(item: NavItem): boolean {
  return route.path === item.to || route.path.startsWith(`${item.to}/`)
}

/* ------------------------------ 移动端抽屉 ------------------------------ */

function releaseNavLock(): void {
  if (navScrollLocked) {
    unlockBodyScroll()
    navScrollLocked = false
  }
}

function closeMobileNav(): void {
  mobileNavOpen.value = false
  releaseNavLock()
}

function openMobileNav(): void {
  if (mobileNavOpen.value) return
  mobileNavOpen.value = true
  if (!navScrollLocked) {
    lockBodyScroll()
    navScrollLocked = true
  }
}

function toggleMobileNav(): void {
  if (mobileNavOpen.value) closeMobileNav()
  else openMobileNav()
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape' && mobileNavOpen.value) closeMobileNav()
}

function onResize(): void {
  if (window.innerWidth >= 1100 && mobileNavOpen.value) closeMobileNav()
}

/* ------------------------------ 退出登录 -------------------------------- */

function handleLogout(): void {
  closeMobileNav()
  clearSession()
  toast.success('已退出登录')
  void router.replace('/login')
}

// 路由变化时自动收起移动端侧栏
watch(
  () => route.fullPath,
  () => {
    closeMobileNav()
  },
)

onMounted(() => {
  document.addEventListener('keydown', onKeydown)
  window.addEventListener('resize', onResize)
})

onBeforeUnmount(() => {
  closeMobileNav()
  document.removeEventListener('keydown', onKeydown)
  window.removeEventListener('resize', onResize)
})
</script>

<template>
  <div class="app-shell">
    <!-- 侧栏（窄屏为抽屉） -->
    <aside class="sidebar" :class="{ open: mobileNavOpen }" aria-label="主导航">
      <div class="sidebar-orb sidebar-orb-a" aria-hidden="true"></div>
      <div class="sidebar-orb sidebar-orb-b" aria-hidden="true"></div>

      <div class="brand">
        <span class="brand-mark"><Icon name="sparkles" :size="22" /></span>
        <div class="brand-text">
          <span class="brand-name">企业 AI 工作台</span>
          <span class="brand-sub">ENTERPRISE AI WORKSPACE</span>
        </div>
        <button
          type="button"
          class="icon-btn sidebar-close"
          aria-label="收起导航"
          @click="closeMobileNav"
        >
          <Icon name="close" :size="18" />
        </button>
      </div>

      <nav class="nav" aria-label="功能导航">
        <div v-for="group in navGroups" :key="group.title" class="nav-group">
          <div class="nav-group-title">{{ group.title }}</div>
          <RouterLink
            v-for="item in group.items"
            :key="item.name"
            :to="item.to"
            class="nav-item"
            :class="{ active: isActive(item) }"
            :aria-current="isActive(item) ? 'page' : undefined"
            @click="closeMobileNav"
          >
            <span class="nav-icon"><Icon :name="item.icon" :size="18" /></span>
            <span class="nav-label">{{ item.label }}</span>
            <span v-if="item.name === 'admin'" class="nav-admin-dot" title="仅平台管理员可见"></span>
          </RouterLink>
        </div>
      </nav>

      <div class="sidebar-foot">
        <div class="sidebar-tip">
          <span class="tip-orb"><Icon name="shield" :size="16" /></span>
          <div class="tip-text">
            <strong>内部演示环境</strong>
            <span>数据仅用于平台功能演示与验收</span>
          </div>
        </div>

        <div v-if="user" class="user-card">
          <div class="user-avatar" aria-hidden="true">{{ avatarText }}</div>
          <div class="user-meta">
            <div class="user-name" :title="user.name">{{ user.name }}</div>
            <div class="user-sub">
              <span class="role-pill">{{ roleText }}</span>
              <span class="user-dept" :title="user.department || '未设置部门'">
                {{ user.department || '未设置部门' }}
              </span>
            </div>
          </div>
          <button
            type="button"
            class="icon-btn logout-btn"
            title="退出登录"
            aria-label="退出登录"
            @click="handleLogout"
          >
            <Icon name="logout" :size="18" />
          </button>
        </div>
      </div>
    </aside>

    <div v-if="mobileNavOpen" class="sidebar-backdrop" @click="closeMobileNav"></div>

    <!-- 右侧主区域 -->
    <div class="app-main" :class="{ 'is-chat': isChat }">
      <header class="topbar">
        <button
          type="button"
          class="icon-btn menu-btn"
          aria-label="打开导航"
          @click="toggleMobileNav"
        >
          <Icon name="menu" :size="20" />
        </button>

        <div class="topbar-heading">
          <span class="topbar-eyebrow">{{ eyebrow }}</span>
          <h1 class="topbar-title">{{ pageTitle }}</h1>
        </div>

        <span class="topbar-date">{{ todayLabel }}</span>

        <button
          v-if="user"
          type="button"
          class="topbar-user"
          aria-label="打开导航与账号信息"
          @click="openMobileNav"
        >
          <span class="topbar-avatar">{{ avatarText }}</span>
          <span class="topbar-user-name">{{ user.name }}</span>
          <Icon name="chevron-down" :size="14" />
        </button>
      </header>

      <main class="page-content" :class="{ 'page-content-chat': isChat }">
        <router-view />
      </main>
    </div>
  </div>
</template>
