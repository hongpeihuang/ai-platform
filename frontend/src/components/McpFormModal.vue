<script setup lang="ts">
/**
 * 新增 HTTP MCP 服务弹窗（仅平台管理员可打开）。
 * 保存后后端会自动尝试 initialize / tools/list 发现工具，返回的 status 可能为 connected 或 error；
 * 认证头（headers）只保存在服务端，任何接口都不会回显，本表单也不回填 headers。
 */
import { computed, reactive, ref } from 'vue'
import Modal from './Modal.vue'
import Icon from './Icon.vue'
import { createMcpServer, getErrorMessage } from '../api'
import type { McpServer, McpServerCreatePayload } from '../types'

const emit = defineEmits<{
  (e: 'close'): void
  (e: 'saved', server: McpServer): void
}>()

const form = reactive({
  name: '',
  description: '',
  url: '',
  headers: '',
})

const errors = reactive({ name: '', description: '', url: '', headers: '' })
const submitError = ref('')
const saving = ref(false)

const headersHint = '按 JSON 对象填写，例如 {"Authorization":"Bearer <token>"}；认证头只保存在服务端，任何接口都不会回显，留空则不发送额外请求头。'

function clearFieldError(field: keyof typeof errors): void {
  errors[field] = ''
  submitError.value = ''
}

function validate(): boolean {
  errors.name = ''
  errors.description = ''
  errors.url = ''
  errors.headers = ''
  submitError.value = ''

  const name = form.name.trim()
  if (!name) errors.name = '请输入服务名称'
  else if (name.length > 120) errors.name = '服务名称最多 120 个字符'

  if (form.description.trim().length > 500) errors.description = '说明最多 500 个字符'

  const url = form.url.trim()
  if (!url) errors.url = '请输入服务地址'
  else if (!/^https?:\/\//i.test(url)) errors.url = '服务地址必须以 http:// 或 https:// 开头'
  else if (url.length > 500) errors.url = '服务地址最多 500 个字符'

  return !errors.name && !errors.description && !errors.url && !errors.headers
}

/** 解析并校验 headers JSON；返回 null 表示无需提交，undefined 表示校验失败 */
function parseHeaders(): Record<string, string> | null | undefined {
  const raw = form.headers.trim()
  if (!raw) return null
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    errors.headers = '请求头不是合法的 JSON，请检查引号、逗号与花括号'
    return undefined
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    errors.headers = '请求头必须是 JSON 对象，例如 {"Authorization":"Bearer xxx"}'
    return undefined
  }
  const entries = Object.entries(parsed as Record<string, unknown>)
  if (entries.length > 20) {
    errors.headers = '请求头数量不能超过 20 个'
    return undefined
  }
  const cleaned: Record<string, string> = {}
  for (const [key, value] of entries) {
    if (typeof value !== 'string') {
      errors.headers = `请求头「${key}」的值必须是字符串`
      return undefined
    }
    const cleanKey = key.trim()
    if (!cleanKey || cleanKey.length > 100) {
      errors.headers = '请求头名称不能为空且最多 100 个字符'
      return undefined
    }
    if (value.length > 4000) {
      errors.headers = `请求头「${cleanKey}」的值最多 4000 个字符`
      return undefined
    }
    cleaned[cleanKey] = value
  }
  return cleaned
}

async function handleSave(): Promise<void> {
  if (saving.value) return
  if (!validate()) return
  const headers = parseHeaders()
  if (headers === undefined) return
  saving.value = true
  submitError.value = ''
  try {
    const payload: McpServerCreatePayload = {
      name: form.name.trim(),
      description: form.description.trim(),
      transport: 'http',
      url: form.url.trim(),
    }
    if (headers && Object.keys(headers).length > 0) payload.headers = headers
    const result = await createMcpServer(payload)
    emit('saved', result)
  } catch (error) {
    submitError.value = getErrorMessage(error, '登记 MCP 服务失败，请稍后重试')
  } finally {
    saving.value = false
  }
}

function handleClose(): void {
  if (saving.value) return
  emit('close')
}

const modalSubtitle = computed(
  () => '登记 Streamable HTTP MCP 服务；保存后自动尝试初始化与工具发现，失败时会在服务卡片展示错误并支持重试刷新。',
)
</script>

<template>
  <Modal
    :open="true"
    title="新增 HTTP MCP 服务"
    :subtitle="modalSubtitle"
    size="md"
    :closable="!saving"
    @close="handleClose"
  >
    <div class="mcp-form">
      <div class="alert alert-info" role="note">
        <span class="alert-icon"><Icon name="info" :size="16" /></span>
        <span class="alert-body">
          平台将通过 initialize / tools/list 发现工具。远程服务的访问范围与网络策略应由 IT 审核；
          headers 中的认证信息仅保存于服务端，接口不会返回。
        </span>
      </div>

      <div v-if="submitError" class="alert alert-error" role="alert">
        <span class="alert-icon"><Icon name="alert" :size="16" /></span>
        <span class="alert-body">{{ submitError }}</span>
      </div>

      <div class="field">
        <div class="form-label-row">
          <label class="form-label" for="mcp-name">服务名称 <span class="req">*</span></label>
          <span class="form-counter">{{ form.name.length }} / 120</span>
        </div>
        <input
          id="mcp-name"
          v-model="form.name"
          class="input"
          :class="{ invalid: errors.name }"
          type="text"
          maxlength="120"
          placeholder="例如：合同管理系统（MCP）"
          autocomplete="off"
          @input="clearFieldError('name')"
        />
        <p v-if="errors.name" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.name }}</p>
        <p v-else class="form-hint">名称不可与已有服务重复；将展示在服务卡片与智能体绑定工具列表中。</p>
      </div>

      <div class="field">
        <div class="form-label-row">
          <label class="form-label" for="mcp-description">说明 <span class="optional">选填</span></label>
          <span class="form-counter">{{ form.description.length }} / 500</span>
        </div>
        <textarea
          id="mcp-description"
          v-model="form.description"
          class="textarea"
          :class="{ invalid: errors.description }"
          rows="2"
          maxlength="500"
          placeholder="说明这个 MCP 服务提供哪些业务能力、数据范围与使用注意事项。"
          @input="clearFieldError('description')"
        ></textarea>
        <p v-if="errors.description" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.description }}</p>
      </div>

      <div class="field">
        <div class="form-label-row">
          <label class="form-label" for="mcp-url">服务地址（Streamable HTTP） <span class="req">*</span></label>
          <span class="form-counter">{{ form.url.length }} / 500</span>
        </div>
        <input
          id="mcp-url"
          v-model="form.url"
          class="input mono"
          :class="{ invalid: errors.url }"
          type="text"
          maxlength="500"
          placeholder="例如：https://mcp.example.com/mcp"
          autocomplete="off"
          spellcheck="false"
          @input="clearFieldError('url')"
        />
        <p v-if="errors.url" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.url }}</p>
        <p v-else class="form-hint">必须以 http:// 或 https:// 开头；请确认平台服务器可访问该地址。</p>
      </div>

      <div class="field">
        <div class="form-label-row">
          <label class="form-label" for="mcp-headers">请求头 headers <span class="optional">选填</span></label>
          <span class="form-counter">{{ form.headers.length }} 字符</span>
        </div>
        <textarea
          id="mcp-headers"
          v-model="form.headers"
          class="textarea code-textarea"
          :class="{ invalid: errors.headers }"
          rows="4"
          spellcheck="false"
          placeholder='例如：&#10;{&#10;  "Authorization": "Bearer your-token"&#10;}'
          @input="clearFieldError('headers')"
        ></textarea>
        <p v-if="errors.headers" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.headers }}</p>
        <p v-else class="form-hint">{{ headersHint }}</p>
      </div>
    </div>

    <template #footer>
      <span class="foot-note">
        <Icon name="shield" :size="13" /> 保存后自动发现工具；认证头不会回显
      </span>
      <button type="button" class="btn btn-secondary" :disabled="saving" @click="handleClose">取消</button>
      <button type="button" class="btn btn-primary" :disabled="saving" @click="handleSave">
        <span v-if="saving" class="spinner spinner-sm spinner-on-primary" aria-hidden="true"></span>
        {{ saving ? '登记并发现中…' : '登记并发现工具' }}
      </button>
    </template>
  </Modal>
</template>

<style scoped>
.mcp-form {
  display: flex;
  flex-direction: column;
  gap: 13px;
}
.code-textarea {
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 1.65;
  min-height: 96px;
}
@media (max-width: 600px) {
  .mcp-form {
    gap: 12px;
  }
}
</style>
