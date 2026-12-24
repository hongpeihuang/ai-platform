<script setup lang="ts">
/**
 * 智能体广场：
 * - 从 /api/agents?scope=store 拉取“公开且启用”的智能体；
 * - Hero 搜索 + 动态分类（推荐 + 数据中的分类 + 我的智能体）；
 * - 卡片点击 / “开启对话”按钮进入 /chat?agent=<id>；
 * - 支持加载骨架、失败重试、空状态与搜索无结果。
 */
import { computed, onMounted, ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import Icon from '../components/Icon.vue'
import EmptyState from '../components/EmptyState.vue'
import { getErrorMessage, listAgents } from '../api'
import { authState } from '../auth'
import { toast } from '../toast'
import type { Agent } from '../types'
import { categoryTone, truncateText } from '../utils'

const router = useRouter()

const agents = ref<Agent[]>([])
const loading = ref(true)
const refreshing = ref(false)
const errorText = ref('')
const searchQuery = ref('')
const activeTab = ref('推荐')

const currentUserId = computed(() => authState.user?.id ?? null)

function agentCategory(agent: Agent): string {
  return (agent.category || '').trim() || '未分类'
}

/** 我的公开智能体数量（用于决定是否展示“我的智能体”分类） */
const myPublicCount = computed(
  () => agents.value.filter((agent) => agent.owner_id === currentUserId.value).length,
)

/** 动态分类：来自返回数据（“我的智能体”作为按所有者筛选的特殊分类单独处理） */
const dynamicCategories = computed<string[]>(() => {
  const list: string[] = []
  for (const agent of agents.value) {
    const category = agentCategory(agent)
    if (category === '我的智能体') continue
    if (!list.includes(category)) list.push(category)
  }
  return list
})

/** 分类标签：推荐 + 动态分类 + 我的智能体（仅当我有公开智能体时出现） */
const tabs = computed<string[]>(() => {
  const list = ['推荐', ...dynamicCategories.value]
  if (myPublicCount.value > 0) list.push('我的智能体')
  return list
})

function agentMatchesTab(agent: Agent, tab: string): boolean {
  if (tab === '推荐') return true
  if (tab === '我的智能体') return agent.owner_id === currentUserId.value
  return agentCategory(agent) === tab
}

function tabCount(tab: string): number {
  return agents.value.filter((agent) => agentMatchesTab(agent, tab)).length
}

const filteredAgents = computed<Agent[]>(() => {
  const keyword = searchQuery.value.trim().toLowerCase()
  return agents.value.filter((agent) => {
    if (!agentMatchesTab(agent, activeTab.value)) return false
    if (!keyword) return true
    const haystack = [
      agent.name,
      agent.description,
      agentCategory(agent),
      agent.owner_name,
      agent.version,
      ...agent.skills.map((skill) => skill.name),
    ]
      .join(' ')
      .toLowerCase()
    return haystack.includes(keyword)
  })
})

const hasKeyword = computed(() => searchQuery.value.trim().length > 0)
const isFilteredEmpty = computed(
  () => !loading.value && !errorText.value && agents.value.length > 0 && filteredAgents.value.length === 0,
)

function ownerInitial(name: string): string {
  return (name || '?').trim().slice(0, 1).toUpperCase()
}

function setTab(tab: string): void {
  activeTab.value = tab
}

function clearSearch(): void {
  searchQuery.value = ''
}

async function loadAgents(): Promise<void> {
  if (agents.value.length === 0) loading.value = true
  refreshing.value = true
  errorText.value = ''
  try {
    const data = await listAgents('store')
    agents.value = data
    // 当前分类在刷新后不存在时回到“推荐”
    if (activeTab.value !== '推荐' && !tabs.value.includes(activeTab.value)) {
      activeTab.value = '推荐'
    }
  } catch (error) {
    errorText.value = getErrorMessage(error, '加载智能体广场失败，请稍后重试')
    if (agents.value.length === 0) toast.error(errorText.value)
  } finally {
    loading.value = false
    refreshing.value = false
  }
}

function openAgent(agent: Agent): void {
  void router.push({ path: '/chat', query: { agent: String(agent.id) } })
}

function retry(): void {
  void loadAgents()
}

onMounted(() => {
  void loadAgents()
})
</script>

<template>
  <div class="store-page">
    <!-- 欢迎 Hero -->
    <section class="store-hero" aria-labelledby="store-hero-title">
      <div class="hero-orb hero-orb-a" aria-hidden="true"></div>
      <div class="hero-orb hero-orb-b" aria-hidden="true"></div>

      <div class="hero-main">
        <span class="hero-eyebrow">
          <Icon name="sparkles" :size="14" />
          欢迎回来，{{ authState.user?.name || '同事' }}
        </span>
        <h2 id="store-hero-title" class="hero-title">智能体广场</h2>
        <p class="hero-sub">
          发现适合你的 AI 助手，快速开启工作。挑选一个智能体，即刻开始对话；也可以创建自己的智能体并与团队分享。
        </p>

        <div class="hero-search search-box">
          <span class="search-icon"><Icon name="search" :size="18" /></span>
          <input
            v-model="searchQuery"
            class="input hero-search-input"
            type="search"
            placeholder="搜索智能体名称、用途或分类…"
            aria-label="搜索智能体"
            autocomplete="off"
          />
          <button
            v-if="hasKeyword"
            type="button"
            class="icon-btn search-clear"
            aria-label="清空搜索"
            @click="clearSearch"
          >
            <Icon name="close" :size="15" />
          </button>
        </div>

        <div class="hero-meta">
          <span class="hero-meta-item">
            <span class="meta-dot"></span>
            {{ loading ? '正在加载智能体…' : `共 ${agents.length} 个公开智能体` }}
          </span>
          <span v-if="!loading && dynamicCategories.length > 0" class="hero-meta-item">
            <Icon name="grid" :size="13" />
            {{ dynamicCategories.length }} 个分类
          </span>
          <span v-if="!loading && myPublicCount > 0" class="hero-meta-item">
            <Icon name="user" :size="13" />
            我公开了 {{ myPublicCount }} 个
          </span>
        </div>
      </div>

      <div class="hero-art" aria-hidden="true">
        <div class="hero-ring hero-ring-a"></div>
        <div class="hero-ring hero-ring-b"></div>
        <div class="hero-float hero-float-main">
          <span class="float-avatar"><Icon name="sparkles" :size="20" /></span>
          <div class="float-text">
            <strong>AI 助手</strong>
            <span>随时待命，即刻开工</span>
          </div>
        </div>
        <div class="hero-float hero-float-a"><Icon name="layers" :size="13" /> 文档生成</div>
        <div class="hero-float hero-float-b"><Icon name="chart" :size="13" /> 数据分析</div>
        <div class="hero-float hero-float-c"><Icon name="search" :size="13" /> 业务查询</div>
      </div>
    </section>

    <!-- 分类筛选 -->
    <div v-if="!loading && agents.length > 0" class="store-filterbar">
      <div class="filter-tabs" role="tablist" aria-label="智能体分类">
        <button
          v-for="tab in tabs"
          :key="tab"
          type="button"
          class="filter-pill"
          :class="{ active: activeTab === tab }"
          role="tab"
          :aria-selected="activeTab === tab"
          @click="setTab(tab)"
        >
          <span>{{ tab }}</span>
          <span class="filter-count">{{ tabCount(tab) }}</span>
        </button>
      </div>
      <div class="filter-meta">
        <span class="result-count">
          {{ hasKeyword ? `找到 ${filteredAgents.length} 个结果` : `共 ${filteredAgents.length} 个` }}
        </span>
        <button
          type="button"
          class="icon-btn bordered"
          title="刷新广场"
          aria-label="刷新智能体广场"
          :disabled="refreshing"
          @click="loadAgents"
        >
          <Icon name="refresh" :size="16" :class="{ 'spin-icon': refreshing }" />
        </button>
      </div>
    </div>

    <!-- 已有数据但刷新失败：保留列表并提示 -->
    <div v-if="errorText && agents.length > 0" class="alert alert-error store-alert" role="alert">
      <span class="alert-icon"><Icon name="alert" :size="16" /></span>
      <span class="alert-body">刷新失败：{{ errorText }}。当前展示的是上一次加载的数据。</span>
      <button type="button" class="btn btn-sm btn-secondary" @click="retry">重新加载</button>
    </div>

    <!-- 首次加载骨架 -->
    <div v-if="loading" class="agent-grid" aria-busy="true" aria-label="正在加载智能体">
      <div v-for="index in 6" :key="index" class="skeleton-card agent-skeleton">
        <div class="skeleton-row">
          <div class="skeleton skeleton-circle" style="width: 48px; height: 48px"></div>
          <div style="flex: 1">
            <div class="skeleton skeleton-line h-18 w-55"></div>
            <div class="skeleton skeleton-line w-40" style="margin-bottom: 0"></div>
          </div>
        </div>
        <div class="skeleton skeleton-line w-100"></div>
        <div class="skeleton skeleton-line w-85"></div>
        <div class="skeleton skeleton-line w-70"></div>
        <div class="skeleton-row" style="margin: 16px 0 0; justify-content: space-between">
          <div class="skeleton skeleton-line w-40" style="margin: 0"></div>
          <div class="skeleton skeleton-line h-28" style="width: 92px; margin: 0"></div>
        </div>
      </div>
    </div>

    <!-- 首次加载失败 -->
    <div v-else-if="errorText && agents.length === 0" class="card store-state-card">
      <EmptyState
        icon="alert"
        title="智能体广场加载失败"
        :description="errorText"
      >
        <button type="button" class="btn btn-primary" @click="retry">
          <Icon name="refresh" :size="15" /> 重新加载
        </button>
      </EmptyState>
    </div>

    <!-- 广场暂无任何公开智能体 -->
    <div v-else-if="agents.length === 0" class="card store-state-card">
      <EmptyState
        icon="sparkles"
        title="广场暂时还没有公开的智能体"
        description="你可以先创建自己的智能体，或在“我的智能体”中把已有智能体设为公开并启用，让更多同事发现并使用它。"
      >
        <RouterLink to="/agents" class="btn btn-primary">
          <Icon name="plus" :size="15" /> 去创建智能体
        </RouterLink>
        <RouterLink to="/chat" class="btn btn-secondary">
          <Icon name="message" :size="15" /> 和通用助手聊聊
        </RouterLink>
      </EmptyState>
    </div>

    <!-- 分类 / 搜索无结果 -->
    <div v-else-if="isFilteredEmpty" class="card store-state-card">
      <EmptyState
        v-if="hasKeyword"
        icon="search"
        title="没有找到匹配的智能体"
        description="换个关键词试试，或清空搜索查看全部公开智能体；也可以直接和通用助手开始对话。"
      >
        <button type="button" class="btn btn-primary" @click="clearSearch">
          <Icon name="close" :size="15" /> 清空搜索
        </button>
        <RouterLink to="/chat" class="btn btn-secondary">
          <Icon name="message" :size="15" /> 和通用助手聊聊
        </RouterLink>
      </EmptyState>
      <EmptyState
        v-else-if="activeTab === '我的智能体'"
        icon="user"
        title="你还没有公开的智能体"
        description="在“我的智能体”中把智能体设为公开并保持启用，它就会出现在广场的“我的智能体”分类中。"
      >
        <RouterLink to="/agents" class="btn btn-primary">
          <Icon name="bot" :size="15" /> 前往我的智能体
        </RouterLink>
        <button type="button" class="btn btn-secondary" @click="setTab('推荐')">浏览全部智能体</button>
      </EmptyState>
      <EmptyState
        v-else
        icon="inbox"
        title="这个分类下暂时没有智能体"
        description="切换到其他分类看看，或清空搜索查看全部公开智能体。"
      >
        <button type="button" class="btn btn-primary" @click="setTab('推荐')">查看全部智能体</button>
        <button v-if="hasKeyword" type="button" class="btn btn-secondary" @click="clearSearch">
          清空搜索
        </button>
      </EmptyState>
    </div>

    <!-- 智能体卡片网格 -->
    <div v-else class="agent-grid">
      <article
        v-for="agent in filteredAgents"
        :key="agent.id"
        class="agent-card"
        role="link"
        tabindex="0"
        :aria-label="`${agent.name}，点击开启对话`"
        @click="openAgent(agent)"
        @keydown.enter.prevent="openAgent(agent)"
      >
        <div class="agent-card-top">
          <span
            class="agent-avatar"
            :class="`tone-${categoryTone(agentCategory(agent))}`"
            aria-hidden="true"
          >
            {{ agent.icon || '✦' }}
          </span>
          <span class="badge badge-lg agent-category" :class="`tone-${categoryTone(agentCategory(agent))}`">
            <span class="cat-dot"></span>{{ agentCategory(agent) }}
          </span>
        </div>

        <div class="agent-card-body">
          <h3 class="agent-name">{{ agent.name }}</h3>
          <p class="agent-desc clamp-3">
            {{ agent.description || '这个智能体还没有填写说明，点击开启对话体验一下。' }}
          </p>
          <div v-if="agent.skills.length > 0 || agent.mcp_tools.length > 0" class="agent-skills">
            <span
              v-for="skill in agent.skills.slice(0, 2)"
              :key="`skill-${skill.id}`"
              class="mini-chip"
              :title="`已绑定技能：${skill.name}`"
            >
              <Icon name="layers" :size="11" />{{ skill.name }}
            </span>
            <span v-if="agent.skills.length > 2" class="mini-chip mini-more">
              +{{ agent.skills.length - 2 }}
            </span>
            <span
              v-if="agent.mcp_tools.length > 0"
              class="mini-chip"
              :title="`已绑定 ${agent.mcp_tools.length} 个 MCP 工具`"
            >
              <Icon name="plug" :size="11" />MCP · {{ agent.mcp_tools.length }}
            </span>
          </div>
        </div>

        <div class="agent-card-foot">
          <div class="agent-owner" :title="`所有者：${agent.owner_name}`">
            <span class="owner-avatar" aria-hidden="true">{{ ownerInitial(agent.owner_name) }}</span>
            <span class="owner-meta">
              <span class="owner-name truncate">{{ agent.owner_name }}</span>
              <span class="owner-sub">
                <template v-if="agent.owner_id === currentUserId">我创建的</template>
                <template v-else>{{ agent.version || 'v1' }}</template>
              </span>
            </span>
          </div>
          <button
            type="button"
            class="btn btn-soft btn-sm agent-cta"
            :aria-label="`与 ${agent.name} 开启对话`"
            @click.stop="openAgent(agent)"
          >
            开启对话
            <Icon name="arrow-right" :size="14" />
          </button>
        </div>
      </article>
    </div>

    <p v-if="!loading && !errorText && filteredAgents.length > 0" class="store-foot-note">
      <Icon name="info" :size="13" />
      点击任意智能体卡片即可开始对话；对话记录仅你自己可见，可在“对话工作台”中管理。
    </p>
  </div>
</template>

<style scoped>
.store-page {
  padding-bottom: 8px;
}

/* ------------------------------ Hero ------------------------------ */
.store-hero {
  position: relative;
  overflow: hidden;
  display: flex;
  align-items: center;
  gap: 24px;
  padding: 32px 36px 30px;
  margin-bottom: 24px;
  border-radius: 26px;
  border: 1px solid #c7e0f8;
  background:
    radial-gradient(520px 300px at 88% 12%, rgba(255, 255, 255, 0.8), transparent 70%),
    linear-gradient(118deg, #d9edff 0%, #e9f5ff 46%, #d7ecff 100%);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.75), 0 14px 36px rgba(58, 110, 170, 0.09);
}
.hero-orb {
  position: absolute;
  border-radius: 50%;
  pointer-events: none;
}
.hero-orb-a {
  width: 340px;
  height: 340px;
  right: 60px;
  top: -180px;
  background: radial-gradient(circle at 50% 50%, rgba(255, 255, 255, 0.85), rgba(169, 208, 250, 0.25) 58%, transparent 72%);
}
.hero-orb-b {
  width: 260px;
  height: 260px;
  left: -120px;
  bottom: -160px;
  background: radial-gradient(circle at 50% 50%, rgba(168, 210, 252, 0.5), transparent 68%);
}
.hero-main {
  position: relative;
  z-index: 2;
  flex: 1;
  min-width: 0;
  max-width: 700px;
}
.hero-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 11px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.78);
  border: 1px solid rgba(190, 220, 249, 0.9);
  color: #32679f;
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.01em;
  line-height: 1.6;
}
.hero-title {
  margin: 11px 0 8px;
  font-size: clamp(26px, 3vw, 34px);
  font-weight: 700;
  letter-spacing: -0.025em;
  color: #183a5e;
  line-height: 1.25;
}
.hero-sub {
  max-width: 560px;
  font-size: 13.5px;
  line-height: 1.75;
  color: #56718d;
}
.hero-search {
  margin-top: 18px;
  max-width: 540px;
}
.hero-search-input {
  height: 48px;
  padding-top: 11px;
  padding-bottom: 11px;
  padding-left: 42px;
  border-radius: 14px;
  border-color: rgba(194, 220, 246, 0.95);
  background: #fff;
  font-size: 14px;
  box-shadow: 0 10px 26px rgba(43, 92, 150, 0.12), inset 0 1px 0 rgba(255, 255, 255, 0.6);
}
.hero-search .search-icon {
  left: 15px;
  color: #6486a8;
}
.hero-search-input:focus {
  border-color: #7fb2ea;
  box-shadow: 0 0 0 4px rgba(80, 148, 226, 0.16), 0 10px 26px rgba(43, 92, 150, 0.12);
}
.hero-search .search-clear {
  right: 9px;
}
.hero-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px 16px;
  margin-top: 14px;
  font-size: 11.5px;
  color: #6885a2;
}
.hero-meta-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.meta-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #2ba47b;
  box-shadow: 0 0 0 3px rgba(43, 164, 123, 0.14);
}

.hero-art {
  position: relative;
  z-index: 1;
  width: 300px;
  height: 190px;
  flex: none;
  display: none;
}
.hero-ring {
  position: absolute;
  border-radius: 50%;
  border: 1px dashed rgba(87, 141, 200, 0.35);
}
.hero-ring-a {
  width: 230px;
  height: 230px;
  right: 24px;
  top: -22px;
}
.hero-ring-b {
  width: 160px;
  height: 160px;
  right: 60px;
  top: 20px;
  border-style: solid;
  border-color: rgba(87, 141, 200, 0.18);
}
.hero-float {
  position: absolute;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 11px;
  border-radius: 11px;
  background: rgba(255, 255, 255, 0.9);
  border: 1px solid rgba(203, 225, 247, 0.95);
  box-shadow: 0 10px 24px rgba(48, 92, 146, 0.12);
  font-size: 11px;
  font-weight: 600;
  color: #47688a;
  backdrop-filter: blur(8px);
}
.hero-float-main {
  top: 40px;
  right: 70px;
  padding: 11px 15px 11px 11px;
  gap: 10px;
  border-radius: 16px;
  box-shadow: 0 16px 34px rgba(48, 92, 146, 0.16);
}
.float-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  border-radius: 12px;
  color: #fff;
  background: linear-gradient(145deg, #62a5ea, #3578cb);
  box-shadow: 0 6px 14px rgba(53, 121, 207, 0.28);
}
.float-text {
  display: flex;
  flex-direction: column;
  line-height: 1.35;
}
.float-text strong {
  font-size: 12.5px;
  color: #21466c;
}
.float-text span {
  font-size: 10px;
  font-weight: 500;
  color: #8199b1;
  margin-top: 2px;
}
.hero-float-a {
  top: 8px;
  left: 18px;
  transform: rotate(-4deg);
}
.hero-float-b {
  bottom: 16px;
  left: 4px;
  transform: rotate(3deg);
}
.hero-float-c {
  bottom: 6px;
  right: 14px;
  transform: rotate(-2deg);
}

/* ------------------------------ 筛选条 ------------------------------ */
.store-filterbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}
.filter-tabs {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  min-width: 0;
}
.filter-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.82);
  color: #5f7893;
  font-family: inherit;
  font-size: 12.5px;
  font-weight: 550;
  line-height: 1.55;
  transition: all 0.16s ease;
}
.filter-pill:hover {
  border-color: #bcd9f6;
  color: #2a63a8;
  background: #fff;
}
.filter-pill.active {
  color: #1f579b;
  font-weight: 650;
  background: linear-gradient(135deg, #d9ecff, #cae4fc);
  border-color: #b4d7f8;
  box-shadow: 0 4px 12px rgba(70, 132, 200, 0.14), inset 0 1px 0 rgba(255, 255, 255, 0.65);
}
.filter-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: 999px;
  background: rgba(59, 127, 212, 0.1);
  color: #4a79ae;
  font-size: 10px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}
.filter-pill.active .filter-count {
  background: rgba(255, 255, 255, 0.68);
  color: #2a63a8;
}
.filter-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
}
.result-count {
  font-size: 11.5px;
  color: #8298b0;
  white-space: nowrap;
}
.spin-icon {
  animation: spin 0.8s linear infinite;
}
.store-alert {
  margin-bottom: 14px;
}
.store-alert .btn {
  flex: none;
}

/* ------------------------------ 卡片网格 ------------------------------ */
.agent-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(274px, 1fr));
  gap: 17px;
}
.agent-card {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 13px;
  min-height: 230px;
  padding: 20px 20px 17px;
  border-radius: 20px;
  border: 1px solid var(--line);
  background: linear-gradient(180deg, #ffffff 0%, #fdfeff 100%);
  box-shadow: var(--shadow-card);
  cursor: pointer;
  transition: transform 0.2s var(--ease), box-shadow 0.2s ease, border-color 0.2s ease;
}
.agent-card::after {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: 20px;
  pointer-events: none;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.9);
}
.agent-card:hover,
.agent-card:focus-visible {
  transform: translateY(-4px);
  border-color: #b8d8f7;
  box-shadow: 0 20px 44px rgba(48, 92, 146, 0.15), 0 5px 12px rgba(48, 92, 146, 0.06);
  outline: none;
}
.agent-card:focus-visible {
  box-shadow: 0 0 0 3px rgba(80, 148, 226, 0.28), 0 20px 44px rgba(48, 92, 146, 0.15);
}
.agent-card-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}
.agent-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 48px;
  height: 48px;
  flex: none;
  border-radius: 15px;
  font-family: var(--font-symbol);
  font-size: 23px;
  line-height: 1;
  color: var(--tone-fg, #2a63a8);
  background: linear-gradient(145deg, #ffffff, var(--tone-bg, #eaf4ff));
  border: 1px solid var(--tone-line, #cfe4fa);
  box-shadow: 0 6px 14px rgba(48, 92, 146, 0.08);
  transition: transform 0.2s var(--ease);
}
.agent-card:hover .agent-avatar {
  transform: scale(1.04) rotate(-2deg);
}
.agent-category {
  flex: none;
  margin-top: 2px;
}
.cat-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--tone-solid, var(--blue));
}
.agent-card-body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.agent-name {
  font-size: 16.5px;
  font-weight: 700;
  letter-spacing: -0.015em;
  color: var(--ink-strong);
  line-height: 1.4;
  display: -webkit-box;
  -webkit-line-clamp: 1;
  line-clamp: 1;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.agent-desc {
  font-size: 12.5px;
  line-height: 1.72;
  color: #667f98;
  min-height: 43px;
}
.agent-skills {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 2px;
}
.mini-chip {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  max-width: 100%;
  padding: 2px 6px;
  border-radius: 6px;
  background: #f3f8fd;
  border: 1px solid #e7f0f9;
  color: #64809c;
  font-size: 10px;
  font-weight: 500;
  line-height: 1.65;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mini-more {
  color: #8b9fb5;
}
.agent-card-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-top: 12px;
  border-top: 1px dashed #e6eff8;
}
.agent-owner {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
  flex: 1;
}
.owner-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  flex: none;
  border-radius: 8px;
  background: #edf5fd;
  border: 1px solid #dfecf9;
  color: #5a7fa7;
  font-size: 11px;
  font-weight: 700;
}
.owner-meta {
  display: flex;
  flex-direction: column;
  min-width: 0;
  line-height: 1.35;
}
.owner-name {
  font-size: 11.5px;
  font-weight: 600;
  color: #4b6885;
  max-width: 100%;
}
.owner-sub {
  font-size: 9.5px;
  color: #94a6ba;
  letter-spacing: 0.01em;
}
.agent-cta {
  flex: none;
  border-radius: 10px;
  padding: 6px 11px;
  font-size: 12px;
  transition: all 0.18s ease;
}
.agent-card:hover .agent-cta {
  background: linear-gradient(135deg, #5297e2, #3576ca);
  border-color: transparent;
  color: #fff;
  box-shadow: 0 7px 15px rgba(53, 121, 207, 0.28);
}
.agent-cta .icon {
  transition: transform 0.18s ease;
}
.agent-card:hover .agent-cta .icon {
  transform: translateX(2px);
}

.store-state-card {
  padding: 8px;
  border-style: dashed;
  background: rgba(255, 255, 255, 0.72);
  box-shadow: none;
}
.store-foot-note {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  margin-top: 20px;
  font-size: 11.5px;
  color: #8ea2b7;
  text-align: center;
}
.agent-skeleton {
  min-height: 230px;
  display: flex;
  flex-direction: column;
  gap: 9px;
}

@media (min-width: 1180px) {
  .hero-art {
    display: block;
  }
}
@media (max-width: 760px) {
  .store-hero {
    padding: 24px 20px 22px;
    border-radius: 22px;
    margin-bottom: 18px;
  }
  .hero-title {
    font-size: 26px;
  }
  .hero-sub {
    font-size: 12.5px;
  }
  .hero-search-input {
    height: 44px;
    font-size: 13.5px;
  }
  .agent-grid {
    grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
    gap: 12px;
  }
  .agent-card {
    padding: 16px 15px 14px;
    min-height: 210px;
    border-radius: 17px;
  }
  .agent-avatar {
    width: 42px;
    height: 42px;
    font-size: 20px;
    border-radius: 13px;
  }
  .agent-name {
    font-size: 15px;
  }
  .store-filterbar {
    gap: 8px;
  }
  .filter-tabs {
    flex-wrap: nowrap;
    overflow-x: auto;
    width: 100%;
    padding-bottom: 4px;
    -webkit-overflow-scrolling: touch;
    scrollbar-width: none;
  }
  .filter-tabs::-webkit-scrollbar {
    display: none;
  }
  .filter-pill {
    flex: none;
  }
  .filter-meta {
    width: 100%;
    justify-content: space-between;
  }
}
</style>
