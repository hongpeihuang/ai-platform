<script setup lang="ts">
/**
 * 智能体新建 / 编辑 / Markdown 导入表单弹窗。
 *
 * - 新建 / 编辑：名称、说明、分类、内置图标、提示词（带字数统计）、是否公开、
 *   绑定已发布技能、绑定 MCP 工具；
 * - 导入：基于 preview 结果回填名称/说明/提示词；不展示绑定区，也不发送 skill_ids / mcp_tools，
 *   因此“导入不会授予技能权限”，默认私有；
 * - 绑定选项与失效绑定：
 *   · 仅可绑定“已启用且有已发布版本”的技能；草稿技能不出现；
 *   · MCP 仅可绑定“服务启用且已连接”的工具；
 *   · 原绑定已失效时在表单内提示，保存时自动从绑定中移除；
 *   · 若选项加载失败，保存时省略对应字段（后端保持原有绑定不变）。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import Modal from './Modal.vue'
import Icon from './Icon.vue'
import {
  createAgent,
  getErrorMessage,
  listMcpServers,
  listSkills,
  updateAgent,
} from '../api'
import type {
  Agent,
  AgentImportPreview,
  AgentMcpToolInput,
  AgentPayload,
  McpServer,
  Skill,
} from '../types'
import { mcpStatusLabel, mcpStatusTone, skillKindSymbol, skillKindTone } from '../utils'

const props = defineProps<{
  /** 传入表示编辑模式 */
  agent?: Agent | null
  /** 传入表示 Markdown 导入模式（与 agent 互斥） */
  importPreview?: AgentImportPreview | null
}>()

const emit = defineEmits<{
  (e: 'close'): void
  (e: 'saved', agent: Agent): void
}>()

type Mode = 'create' | 'edit' | 'import'
const mode = computed<Mode>(() => (props.agent ? 'edit' : props.importPreview ? 'import' : 'create'))

/** 内置图标符号（与后端默认图标及原型风格保持一致） */
const ICON_OPTIONS = ['✦', '▤', '▧', '▥', '⌕', '◈', '✎', '✉', '⚙', '☁', '⌘', '❖', '◉', '▣', '◫', '✚']
const CATEGORY_SUGGESTIONS = ['我的智能体', '办公效率', '数据分析', '业务工具', '通用', '内容创作', '客户服务']

const form = reactive({
  name: props.agent?.name ?? props.importPreview?.name ?? '',
  description: props.agent?.description ?? props.importPreview?.description ?? '',
  category: props.agent?.category || '我的智能体',
  icon: props.agent?.icon || '✦',
  prompt: props.agent?.prompt ?? props.importPreview?.prompt ?? '',
  isPublic: props.agent?.is_public ?? false,
})

const errors = reactive({ name: '', description: '', category: '', prompt: '', icon: '' })
const submitError = ref('')
const saving = ref(false)

const iconOptions = computed<string[]>(() => {
  const list = [...ICON_OPTIONS]
  if (form.icon && !list.includes(form.icon)) list.unshift(form.icon)
  return list
})
const promptLength = computed(() => form.prompt.length)
const descriptionLength = computed(() => form.description.length)

/* ---------------------------- 绑定选项加载 ---------------------------- */

function toolKey(serverId: number, toolName: string): string {
  return `${serverId}::${toolName}`
}

function canBindSkill(skill: Skill): boolean {
  return skill.is_active !== false && skill.current_version_id != null
}

const skills = ref<Skill[]>([])
const servers = ref<McpServer[]>([])
const skillsLoading = ref(false)
const mcpLoading = ref(false)
const skillsLoaded = ref(false)
const mcpLoaded = ref(false)
const skillsError = ref('')
const mcpError = ref('')

const selectedSkillIds = ref<number[]>(props.agent ? props.agent.skills.map((item) => item.id) : [])
const selectedMcpKeys = ref<string[]>(
  props.agent ? props.agent.mcp_tools.map((item) => toolKey(item.server_id, item.tool_name)) : [],
)

const loadingOptions = computed(() => skillsLoading.value || mcpLoading.value)

const availableSkills = computed<Skill[]>(() => skills.value.filter(canBindSkill))
const availableSkillIds = computed<Set<number>>(() => new Set(availableSkills.value.map((skill) => skill.id)))

/** 原有技能绑定中已不可绑定的项（未发布 / 已停用 / 已删除），保存时移除 */
const unavailableSkills = computed<Array<{ id: number; name: string; reason: string }>>(() => {
  if (!props.agent || !skillsLoaded.value) return []
  return props.agent.skills
    .filter((ref) => !availableSkillIds.value.has(ref.id))
    .map((ref) => {
      const found = skills.value.find((skill) => skill.id === ref.id)
      let reason = '已删除或无权访问'
      if (found) {
        if (found.is_active === false) reason = '技能已停用'
        else if (found.current_version_id == null) reason = '技能尚未发布'
      }
      return { id: ref.id, name: ref.name, reason }
    })
})

interface ToolOption {
  key: string
  serverId: number
  serverName: string
  toolName: string
  description: string
  disabled: boolean
  reason: string
}
interface ServerToolGroup {
  serverId: number
  serverName: string
  status: string
  enabled: boolean
  available: boolean
  tools: ToolOption[]
}

const mcpGroups = computed<ServerToolGroup[]>(() =>
  servers.value
    .filter((server) => Array.isArray(server.tools) && server.tools.length > 0)
    .map((server) => {
      const available = server.enabled && server.status === 'connected'
      const reason = !server.enabled ? '服务已停用' : server.status !== 'connected' ? '服务未连接' : ''
      return {
        serverId: server.id,
        serverName: server.name,
        status: server.status,
        enabled: server.enabled,
        available,
        tools: server.tools.map((tool) => ({
          key: toolKey(server.id, tool.name),
          serverId: server.id,
          serverName: server.name,
          toolName: tool.name,
          description: tool.description || '',
          disabled: !available,
          reason,
        })),
      }
    }),
)

const selectableToolKeys = computed<Set<string>>(
  () => new Set(mcpGroups.value.flatMap((group) => group.tools.filter((tool) => !tool.disabled).map((tool) => tool.key))),
)

/** 原有 MCP 绑定中已不可绑定的项 */
const unavailableMcpBindings = computed<Array<{ serverName: string; toolName: string; reason: string }>>(() => {
  if (!props.agent || !mcpLoaded.value) return []
  return props.agent.mcp_tools
    .filter((item) => !selectableToolKeys.value.has(toolKey(item.server_id, item.tool_name)))
    .map((item) => {
      const server = servers.value.find((srv) => srv.id === item.server_id)
      let reason = '服务已删除'
      if (server) {
        if (!server.enabled) reason = '服务已停用'
        else if (server.status !== 'connected') reason = '服务未连接'
        else if (!server.tools.some((tool) => tool.name === item.tool_name)) reason = '工具不存在'
        else reason = '不可用'
      }
      return { serverName: item.server_name || server?.name || `服务 #${item.server_id}`, toolName: item.tool_name, reason }
    })
})

const selectedMcpTools = computed<AgentMcpToolInput[]>(() => {
  const picked = new Set(selectedMcpKeys.value)
  const result: AgentMcpToolInput[] = []
  for (const group of mcpGroups.value) {
    for (const tool of group.tools) {
      if (!tool.disabled && picked.has(tool.key)) {
        result.push({ server_id: tool.serverId, tool_name: tool.toolName })
      }
    }
  }
  return result
})

function mcpGroupLabel(group: ServerToolGroup): string {
  if (!group.enabled) return '已停用'
  return mcpStatusLabel(group.status)
}
function mcpGroupTone(group: ServerToolGroup): string {
  if (!group.enabled) return 'slate'
  return mcpStatusTone(group.status)
}

async function loadSkillOptions(): Promise<void> {
  if (mode.value === 'import') return
  skillsLoading.value = true
  skillsError.value = ''
  try {
    const data = await listSkills()
    skills.value = data
    skillsLoaded.value = true
    // 失效绑定从选中集合移除（上方会以提示列出），保存时自然不会提交
    const ids = new Set(data.filter(canBindSkill).map((skill) => skill.id))
    selectedSkillIds.value = selectedSkillIds.value.filter((id) => ids.has(id))
  } catch (error) {
    skillsError.value = getErrorMessage(error, '加载技能列表失败，本次保存将保留原有技能绑定')
  } finally {
    skillsLoading.value = false
  }
}

async function loadMcpOptions(): Promise<void> {
  if (mode.value === 'import') return
  mcpLoading.value = true
  mcpError.value = ''
  try {
    const data = await listMcpServers()
    servers.value = data
    mcpLoaded.value = true
    const keys = new Set<string>()
    for (const server of data) {
      if (server.enabled && server.status === 'connected' && Array.isArray(server.tools)) {
        for (const tool of server.tools) keys.add(toolKey(server.id, tool.name))
      }
    }
    selectedMcpKeys.value = selectedMcpKeys.value.filter((key) => keys.has(key))
  } catch (error) {
    mcpError.value = getErrorMessage(error, '加载 MCP 服务失败，本次保存将保留原有 MCP 绑定')
  } finally {
    mcpLoading.value = false
  }
}

/* ---------------------------- 校验与保存 ---------------------------- */

function clearFieldError(field: keyof typeof errors): void {
  errors[field] = ''
  submitError.value = ''
}

function validate(): boolean {
  errors.name = ''
  errors.description = ''
  errors.category = ''
  errors.prompt = ''
  errors.icon = ''
  submitError.value = ''

  const name = form.name.trim()
  if (!name) errors.name = '请输入智能体名称'
  else if (name.length > 80) errors.name = '名称最多 80 个字符'

  if (form.description.trim().length > 500) errors.description = '说明最多 500 个字符'

  if (form.category.trim().length > 30) errors.category = '分类最多 30 个字符'

  const prompt = form.prompt.trim()
  if (!prompt) errors.prompt = '请输入提示词，说明智能体的角色、任务与输出要求'
  else if (prompt.length > 20000) errors.prompt = '提示词最多 20000 个字符'

  if (!form.icon) errors.icon = '请选择一个图标'

  return !errors.name && !errors.description && !errors.category && !errors.prompt && !errors.icon
}

async function handleSave(): Promise<void> {
  if (saving.value || loadingOptions.value) return
  if (!validate()) return
  saving.value = true
  submitError.value = ''
  try {
    const payload: AgentPayload = {
      name: form.name.trim(),
      description: form.description.trim(),
      prompt: form.prompt.trim(),
      category: form.category.trim() || '我的智能体',
      icon: form.icon,
      is_public: form.isPublic,
    }
    // 导入模式绝不提交绑定字段：导入不授予技能权限
    if (mode.value !== 'import') {
      if (skillsLoaded.value) {
        payload.skill_ids = [...new Set(selectedSkillIds.value.filter((id) => availableSkillIds.value.has(id)))]
      }
      if (mcpLoaded.value) {
        payload.mcp_tools = selectedMcpTools.value
      }
    }
    let result: Agent
    if (mode.value === 'edit' && props.agent) {
      result = await updateAgent(props.agent.id, payload)
    } else {
      result = await createAgent(payload)
    }
    emit('saved', result)
  } catch (error) {
    submitError.value = getErrorMessage(error, '保存智能体失败，请稍后重试')
  } finally {
    saving.value = false
  }
}

function handleClose(): void {
  if (saving.value) return
  emit('close')
}

const modalTitle = computed(() => {
  if (mode.value === 'edit') return '编辑智能体'
  if (mode.value === 'import') return '导入 Markdown 智能体'
  return '新建智能体'
})
const modalSubtitle = computed(() => {
  if (mode.value === 'edit') {
    return `正在编辑「${props.agent?.name || ''}」：修改名称、说明或提示词会生成新版本，可在版本历史中回滚。`
  }
  if (mode.value === 'import') {
    return '已解析 Markdown 文件，核对并按需修改后保存。导入不会授予技能权限，也不会绑定 MCP 工具，默认私有。'
  }
  return '填写名称、提示词并选择可用技能；保存后即可在“对话工作台”中使用。带 * 为必填项。'
})
const saveText = computed(() => {
  if (saving.value) return '保存中…'
  if (mode.value === 'edit') return '保存修改'
  if (mode.value === 'import') return '确认导入并保存'
  return '创建智能体'
})

onMounted(() => {
  if (mode.value !== 'import') {
    void loadSkillOptions()
    void loadMcpOptions()
  }
})
</script>

<template>
  <Modal
    :open="true"
    :title="modalTitle"
    :subtitle="modalSubtitle"
    size="lg"
    :closable="!saving"
    @close="handleClose"
  >
    <div class="agent-form">
      <!-- 导入提示：只导入说明，不授予权限 -->
      <div v-if="mode === 'import'" class="alert alert-info import-notice" role="status">
        <span class="alert-icon"><Icon name="info" :size="16" /></span>
        <div class="alert-body">
          <div class="alert-title">导入不会授予技能权限</div>
          Markdown 只被解析为名称、说明与提示词，不会自动绑定任何技能或 MCP 工具，也不会执行文件中的代码。
          保存后默认私有；如需绑定能力或公开到广场，请在保存后编辑智能体。
        </div>
      </div>
      <details v-if="mode === 'import' && importPreview?.raw" class="import-raw">
        <summary>查看解析前的 Markdown 原文（{{ importPreview.raw.length }} 字）</summary>
        <pre class="code-panel">{{ importPreview.raw }}</pre>
      </details>

      <div v-if="submitError" class="alert alert-error" role="alert">
        <span class="alert-icon"><Icon name="alert" :size="16" /></span>
        <span class="alert-body">{{ submitError }}</span>
      </div>

      <!-- 基本信息 -->
      <div class="form-grid form-grid-2">
        <div class="field">
          <div class="form-label-row">
            <label class="form-label" for="agent-name">名称 <span class="req">*</span></label>
            <span class="form-counter">{{ form.name.length }} / 80</span>
          </div>
          <input
            id="agent-name"
            v-model="form.name"
            class="input"
            :class="{ invalid: errors.name }"
            type="text"
            maxlength="80"
            placeholder="例如：月度报告助手"
            autocomplete="off"
            :aria-invalid="!!errors.name"
            @input="clearFieldError('name')"
          />
          <p v-if="errors.name" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.name }}</p>
          <p v-else class="form-hint">简洁明确，将显示在广场卡片与会话顶部。</p>
        </div>

        <div class="field">
          <div class="form-label-row">
            <label class="form-label" for="agent-category">分类</label>
            <span class="form-counter">{{ form.category.length }} / 30</span>
          </div>
          <input
            id="agent-category"
            v-model="form.category"
            class="input"
            :class="{ invalid: errors.category }"
            type="text"
            maxlength="30"
            list="agent-category-suggestions"
            placeholder="例如：办公效率"
            autocomplete="off"
            @input="clearFieldError('category')"
          />
          <datalist id="agent-category-suggestions">
            <option v-for="item in CATEGORY_SUGGESTIONS" :key="item" :value="item"></option>
          </datalist>
          <p v-if="errors.category" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.category }}</p>
          <p v-else class="form-hint">可自定义或选择建议项；留空时默认归入“我的智能体”。</p>
        </div>
      </div>

      <!-- 图标 -->
      <div class="field">
        <div class="form-label-row">
          <span class="form-label">图标 <span class="req">*</span></span>
          <span class="form-counter">当前：{{ form.icon }}</span>
        </div>
        <div class="icon-picker" role="group" aria-label="选择智能体图标">
          <button
            v-for="symbol in iconOptions"
            :key="symbol"
            type="button"
            class="icon-option"
            :class="{ active: form.icon === symbol }"
            :aria-pressed="form.icon === symbol"
            :aria-label="`选择图标 ${symbol}`"
            :title="`图标 ${symbol}`"
            @click="form.icon = symbol; clearFieldError('icon')"
          >
            {{ symbol }}
          </button>
        </div>
        <p v-if="errors.icon" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.icon }}</p>
        <p v-else class="form-hint">从内置符号中选择一个，用作卡片、会话列表与聊天气泡头像。</p>
      </div>

      <!-- 说明 -->
      <div class="field">
        <div class="form-label-row">
          <label class="form-label" for="agent-description">说明</label>
          <span class="form-counter">{{ descriptionLength }} / 500</span>
        </div>
        <textarea
          id="agent-description"
          v-model="form.description"
          class="textarea"
          :class="{ invalid: errors.description }"
          rows="2"
          maxlength="500"
          placeholder="一句话说明这个智能体能帮员工做什么，例如：整理业务数据，生成结构清晰的月度报告。"
          @input="clearFieldError('description')"
        ></textarea>
        <p v-if="errors.description" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.description }}</p>
      </div>

      <!-- 提示词 -->
      <div class="field">
        <div class="form-label-row">
          <label class="form-label" for="agent-prompt">提示词 <span class="req">*</span></label>
          <span class="form-counter" :class="{ 'is-near': promptLength >= 18000 }">
            {{ promptLength.toLocaleString('zh-CN') }} 字 / 上限 20,000
          </span>
        </div>
        <textarea
          id="agent-prompt"
          v-model="form.prompt"
          class="textarea prompt-textarea"
          :class="{ invalid: errors.prompt }"
          rows="9"
          maxlength="20000"
          placeholder="描述智能体的角色、任务、输出要求与边界，可使用 Markdown。&#10;例如：&#10;# 角色&#10;你是一名严谨的企业月度报告助手……&#10;# 输出要求&#10;- 先给结论，再给依据；&#10;- 缺失的数据必须标注“待补充”，不得编造。"
          @input="clearFieldError('prompt')"
        ></textarea>
        <p v-if="errors.prompt" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.prompt }}</p>
        <p v-else class="form-hint">
          提示词会作为系统提示发送给模型；建议写清角色、任务、输出格式与禁止事项。修改提示词会生成新版本。
        </p>
      </div>

      <!-- 是否公开 -->
      <div class="switch-row">
        <div class="switch-text">
          <span class="switch-title">公开到智能体广场</span>
          <span class="switch-desc">
            公开后所有员工都能在广场发现并开启对话；停用状态下即使公开也不会展示。{{ mode === 'import' ? '导入默认私有。' : '默认私有，仅自己可见。' }}
          </span>
        </div>
        <label class="switch">
          <input v-model="form.isPublic" type="checkbox" aria-label="公开到智能体广场" />
          <span class="switch-track"></span>
        </label>
      </div>

      <!-- 绑定技能与 MCP（导入模式不展示） -->
      <template v-if="mode !== 'import'">
        <!-- 技能绑定 -->
        <section class="form-section" aria-labelledby="agent-skills-title">
          <div class="form-section-head">
            <div>
              <h3 id="agent-skills-title" class="form-section-title">
                <span class="form-section-icon"><Icon name="layers" :size="15" /></span>
                绑定已发布技能
                <span class="form-section-count">{{ selectedSkillIds.length }} 已选</span>
                <span v-if="skillsLoading" class="spinner spinner-sm" aria-label="正在加载技能"></span>
              </h3>
              <p class="form-section-hint">
                仅可绑定已发布技能（草稿需先在“技能组件”中发布）；绑定后模型可在对话中按需调用。
                <template v-if="skillsError"> 当前选项加载失败，保存时会保留原有技能绑定。</template>
              </p>
            </div>
          </div>

          <div v-if="skillsError" class="alert alert-warning section-alert" role="alert">
            <span class="alert-icon"><Icon name="alert" :size="15" /></span>
            <span class="alert-body">{{ skillsError }}</span>
            <button type="button" class="btn btn-sm btn-secondary" @click="loadSkillOptions">
              <Icon name="refresh" :size="13" /> 重试
            </button>
          </div>

          <div v-if="skillsLoading && availableSkills.length === 0" class="option-loading">
            <span class="spinner spinner-sm"></span> 正在加载可绑定技能…
          </div>

          <template v-else-if="!skillsError">
            <div v-if="availableSkills.length > 0" class="option-grid">
              <label
                v-for="skill in availableSkills"
                :key="skill.id"
                class="option-card"
                :class="{ checked: selectedSkillIds.includes(skill.id) }"
              >
                <input v-model="selectedSkillIds" type="checkbox" :value="skill.id" />
                <span class="option-symbol" :class="`tone-${skillKindTone(skill.kind)}`">
                  {{ skillKindSymbol(skill.kind) }}
                </span>
                <span class="option-content">
                  <span class="option-title">
                    {{ skill.name }}
                    <span class="badge" :class="skill.kind === 'plugin' ? 'tone-violet' : 'tone-slate'">{{ skill.kind_label }}</span>
                    <span class="badge tone-blue">v{{ skill.kind === 'plugin' ? skill.plugin?.version || skill.version : skill.version }}</span>
                    <span v-if="skill.kind === 'plugin'" class="badge tone-violet">
                      <Icon name="plug" :size="10" /> 脚本插件 · 支持工具调用
                    </span>
                    <span v-if="skill.status === 'draft'" class="badge tone-amber">有新草稿</span>
                  </span>
                  <span class="option-desc">{{ skill.description || '暂无用途说明' }}</span>
                </span>
              </label>
            </div>
            <div v-else class="option-empty">
              <Icon name="layers" :size="18" />
              <span>暂无可绑定的已发布技能。可先到“技能组件”发布技能，或保存后稍再绑定。</span>
            </div>
          </template>

          <div v-if="unavailableSkills.length > 0" class="alert alert-warning section-alert" role="status">
            <span class="alert-icon"><Icon name="alert" :size="15" /></span>
            <div class="alert-body">
              <div class="alert-title">以下原有技能绑定已不可用，保存后将自动移除：</div>
              <span v-for="item in unavailableSkills" :key="item.id" class="alert-chip">
                {{ item.name }}（{{ item.reason }}）
              </span>
            </div>
          </div>
        </section>

        <!-- MCP 工具绑定 -->
        <section class="form-section" aria-labelledby="agent-mcp-title">
          <div class="form-section-head">
            <div>
              <h3 id="agent-mcp-title" class="form-section-title">
                <span class="form-section-icon"><Icon name="plug" :size="15" /></span>
                绑定 MCP 工具
                <span class="form-section-count">{{ selectedMcpTools.length }} 已选</span>
                <span v-if="mcpLoading" class="spinner spinner-sm" aria-label="正在加载 MCP 服务"></span>
              </h3>
              <p class="form-section-hint">
                仅连接正常且已启用的 MCP 服务中的工具可被绑定；绑定后模型可在对话中按需调用。
                <template v-if="mcpError"> 当前选项加载失败，保存时会保留原有 MCP 绑定。</template>
              </p>
            </div>
          </div>

          <div v-if="mcpError" class="alert alert-warning section-alert" role="alert">
            <span class="alert-icon"><Icon name="alert" :size="15" /></span>
            <span class="alert-body">{{ mcpError }}</span>
            <button type="button" class="btn btn-sm btn-secondary" @click="loadMcpOptions">
              <Icon name="refresh" :size="13" /> 重试
            </button>
          </div>

          <div v-if="mcpLoading && mcpGroups.length === 0" class="option-loading">
            <span class="spinner spinner-sm"></span> 正在加载 MCP 服务与工具…
          </div>

          <template v-else-if="!mcpError">
            <div v-if="mcpGroups.length > 0" class="mcp-groups">
              <div v-for="group in mcpGroups" :key="group.serverId" class="mcp-group">
                <div class="mcp-group-head">
                  <span class="mcp-group-name">
                    <Icon name="server" :size="13" /> {{ group.serverName }}
                  </span>
                  <span class="badge" :class="`tone-${mcpGroupTone(group)}`">{{ mcpGroupLabel(group) }}</span>
                  <span v-if="!group.available" class="mcp-group-note">当前不可绑定，恢复后可在编辑页重新勾选</span>
                  <span v-else class="mcp-group-count">{{ group.tools.length }} 个工具</span>
                </div>
                <div class="option-grid">
                  <label
                    v-for="tool in group.tools"
                    :key="tool.key"
                    class="option-card"
                    :class="{ checked: selectedMcpKeys.includes(tool.key), disabled: tool.disabled }"
                  >
                    <input
                      v-model="selectedMcpKeys"
                      type="checkbox"
                      :value="tool.key"
                      :disabled="tool.disabled"
                    />
                    <span class="option-content">
                      <span class="option-title">
                        {{ tool.toolName }}
                        <span v-if="tool.disabled" class="badge tone-slate">{{ tool.reason }}</span>
                      </span>
                      <span class="option-desc">{{ tool.description || '暂无工具说明' }}</span>
                    </span>
                  </label>
                </div>
              </div>
            </div>
            <div v-else class="option-empty">
              <Icon name="plug" :size="18" />
              <span>暂无可绑定的 MCP 工具。管理员可在“模型管理”页登记并刷新 MCP 服务。</span>
            </div>
          </template>

          <div v-if="unavailableMcpBindings.length > 0" class="alert alert-warning section-alert" role="status">
            <span class="alert-icon"><Icon name="alert" :size="15" /></span>
            <div class="alert-body">
              <div class="alert-title">以下原有 MCP 工具绑定已不可用，保存后将自动移除：</div>
              <span
                v-for="item in unavailableMcpBindings"
                :key="`${item.serverName}-${item.toolName}`"
                class="alert-chip"
              >
                {{ item.serverName }} · {{ item.toolName }}（{{ item.reason }}）
              </span>
            </div>
          </div>
        </section>
      </template>
    </div>

    <template #footer>
      <span v-if="loadingOptions" class="foot-note">
        <span class="spinner spinner-sm"></span> 正在加载可选技能与 MCP 工具…
      </span>
      <span v-else-if="mode === 'import'" class="foot-note">
        <Icon name="shield" :size="13" /> 导入不会授予技能权限，默认私有
      </span>
      <button type="button" class="btn btn-secondary" :disabled="saving" @click="handleClose">取消</button>
      <button
        type="button"
        class="btn btn-primary"
        :disabled="saving || loadingOptions"
        @click="handleSave"
      >
        <span v-if="saving" class="spinner spinner-sm spinner-on-primary" aria-hidden="true"></span>
        {{ saveText }}
      </button>
    </template>
  </Modal>
</template>

<style scoped>
.agent-form {
  display: flex;
  flex-direction: column;
  gap: 15px;
}
.import-notice {
  margin-bottom: 2px;
}
.import-raw {
  border: 1px solid var(--line-soft);
  border-radius: 11px;
  background: #fbfdff;
  overflow: hidden;
}
.import-raw summary {
  padding: 7px 11px;
  cursor: pointer;
  font-size: 11.5px;
  font-weight: 550;
  color: #567594;
  list-style: none;
  user-select: none;
}
.import-raw summary::-webkit-details-marker {
  display: none;
}
.import-raw summary::before {
  content: '▸';
  display: inline-block;
  margin-right: 5px;
  color: #7d9bb9;
  transition: transform 0.15s ease;
}
.import-raw[open] summary::before {
  transform: rotate(90deg);
}
.import-raw .code-panel {
  border: 0;
  border-top: 1px solid var(--line-soft);
  border-radius: 0;
  max-height: 180px;
}
.icon-picker {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.icon-option {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  border-radius: 11px;
  border: 1px solid var(--line);
  background: #fbfdff;
  color: #3d5d7d;
  font-family: var(--font-symbol);
  font-size: 18px;
  line-height: 1;
  transition: all 0.15s ease;
}
.icon-option:hover {
  border-color: #b9d8f7;
  background: #f4faff;
  transform: translateY(-1px);
}
.icon-option.active {
  border-color: #7fb2ea;
  background: linear-gradient(145deg, #eef7ff, #dceeff);
  color: #235a99;
  box-shadow: 0 0 0 3px rgba(80, 148, 226, 0.15), 0 4px 10px rgba(48, 92, 146, 0.1);
}
.prompt-textarea {
  min-height: 190px;
  line-height: 1.75;
}
.form-counter.is-near {
  color: #b9781a;
  font-weight: 600;
}

.form-section {
  display: flex;
  flex-direction: column;
  gap: 9px;
  padding-top: 4px;
  border-top: 1px dashed #e5eef8;
  margin-top: 3px;
  padding-top: 14px;
}
.form-section-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}
.form-section-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 13.5px;
  font-weight: 700;
  color: var(--ink-strong);
  line-height: 1.5;
}
.form-section-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 8px;
  background: var(--blue-soft);
  color: #2f6bb7;
}
.form-section-count {
  padding: 1px 7px;
  border-radius: 999px;
  background: #eef5fd;
  color: #5d7b9a;
  font-size: 10px;
  font-weight: 600;
  line-height: 1.7;
}
.form-section-hint {
  margin-top: 4px;
  font-size: 11.5px;
  line-height: 1.65;
  color: #8499b0;
}
.section-alert {
  padding: 8px 10px;
  font-size: 11.5px;
}
.section-alert .btn {
  flex: none;
  align-self: center;
}
.alert-chip {
  display: inline-block;
  margin: 3px 5px 0 0;
  padding: 1px 7px;
  border-radius: 6px;
  background: rgba(255, 255, 255, 0.6);
  border: 1px solid #f0dfc0;
  font-size: 10.5px;
  color: #8a601c;
  line-height: 1.7;
}
.option-loading {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 12px;
  border-radius: 11px;
  background: #f8fbff;
  border: 1px dashed #dbe9f8;
  color: #8198b1;
  font-size: 11.5px;
}
.option-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 7px;
}
.option-card {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 9px 10px;
  border-radius: 12px;
  border: 1px solid var(--line-soft);
  background: #fbfdff;
  cursor: pointer;
  transition: border-color 0.15s ease, background 0.15s ease, box-shadow 0.15s ease;
}
.option-card:hover {
  border-color: #c4ddf5;
  background: #f7fbff;
}
.option-card.checked {
  border-color: #9dc7f0;
  background: linear-gradient(135deg, #f3f9ff, #eaf5ff);
  box-shadow: 0 0 0 2px rgba(80, 148, 226, 0.1);
}
.option-card.disabled {
  cursor: not-allowed;
  background: #f8fafc;
  opacity: 0.82;
}
.option-card.disabled:hover {
  border-color: var(--line-soft);
  background: #f8fafc;
}
.option-card input[type='checkbox'] {
  width: 15px;
  height: 15px;
  margin: 2px 0 0;
  flex: none;
  accent-color: var(--blue);
  cursor: pointer;
}
.option-card input[type='checkbox']:disabled {
  cursor: not-allowed;
}
.option-symbol {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  flex: none;
  border-radius: 8px;
  font-family: var(--font-symbol);
  font-size: 14px;
  background: var(--tone-bg, var(--blue-soft));
  color: var(--tone-fg, var(--blue-700));
  border: 1px solid var(--tone-line, var(--blue-line));
}
.option-content {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.option-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  font-size: 12px;
  font-weight: 600;
  color: #2c4a68;
  line-height: 1.5;
}
.option-title .badge {
  font-size: 9.5px;
  padding: 0 5px;
  line-height: 1.65;
}
.option-desc {
  font-size: 10.5px;
  line-height: 1.55;
  color: #8499b0;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  word-break: break-word;
}
.option-empty {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 11px 12px;
  border-radius: 11px;
  border: 1px dashed #dbe9f8;
  background: #f8fbff;
  color: #8198b1;
  font-size: 11.5px;
  line-height: 1.6;
}
.mcp-groups {
  display: flex;
  flex-direction: column;
  gap: 9px;
}
.mcp-group {
  padding: 9px 10px;
  border-radius: 13px;
  border: 1px solid var(--line-soft);
  background: #fcfdff;
}
.mcp-group-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  margin-bottom: 7px;
  line-height: 1.5;
}
.mcp-group-name {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  font-weight: 650;
  color: #2f4d6b;
}
.mcp-group-note {
  font-size: 10px;
  color: #a1793a;
}
.mcp-group-count {
  margin-left: auto;
  font-size: 10px;
  color: #93a6ba;
}
.mcp-group .option-grid {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

@media (max-width: 600px) {
  .option-grid,
  .mcp-group .option-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .agent-form {
    gap: 13px;
  }
  .form-section {
    padding-top: 12px;
  }
  .icon-option {
    width: 35px;
    height: 35px;
    font-size: 17px;
  }
  .prompt-textarea {
    min-height: 150px;
  }
}
</style>
