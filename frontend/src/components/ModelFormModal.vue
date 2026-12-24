<script setup lang="ts">
/**
 * 模型配置表单弹窗（仅平台管理员可打开）。
 *
 * - 新增 POST /api/models；编辑 PUT /api/models/{id}；
 * - 界面不出现密钥输入：只填写“密钥环境变量名”（api_key_env），明文由服务端 .env 提供；
 * - 编辑时 api_key_env 留空表示“保持原值”（不提交该字段）；
 * - 编辑时不提交 is_default（默认切换只用卡片上的“设为默认” PATCH）；
 * - 默认模型必须启用：编辑默认模型时禁用“启用”开关，避免触发后端保护规则。
 */
import { computed, reactive, ref, watch } from 'vue'
import Modal from './Modal.vue'
import Icon from './Icon.vue'
import { createModel, getErrorMessage, updateModel } from '../api'
import type { Model, ModelPayload } from '../types'

const props = defineProps<{ model?: Model | null }>()
const emit = defineEmits<{
  (e: 'close'): void
  (e: 'saved', model: Model): void
}>()

const isEdit = computed(() => !!props.model)

const PROVIDER_OPTIONS = [
  { value: 'deepseek', label: 'DeepSeek', hint: 'DeepSeek 官方 API；base_url 留空默认 https://api.deepseek.com；密钥环境变量留空默认 DEEPSEEK_API_KEY。当前最新模型：deepseek-flash、deepseek-v4-pro。' },
  { value: 'ollama', label: 'Ollama（本地/内网）', hint: '连接 Ollama 服务；base_url 留空默认 http://127.0.0.1:11434/v1；无需密钥环境变量。' },
  { value: 'mock', label: 'Mock 模拟（演示）', hint: '演示模型，不访问外部网络，永远可用；无需 base_url 与密钥。' },
  { value: 'openai_compatible', label: 'OpenAI 兼容接口', hint: '必须填写以 http(s):// 开头的 base_url；如需鉴权请填写密钥环境变量名。' },
]

const form = reactive({
  displayName: props.model?.display_name ?? '',
  provider: props.model?.provider ?? 'deepseek',
  modelName: props.model?.model_name ?? '',
  baseUrl: props.model?.base_url ?? '',
  apiKeyEnv: props.model?.api_key_env ?? '',
  supportsTools: props.model?.supports_tools ?? false,
  supportsVision: props.model?.supports_vision ?? false,
  scope: props.model?.scope || 'chat',
  isActive: props.model?.is_active ?? true,
  isDefault: false,
})

const errors = reactive({ displayName: '', modelName: '', baseUrl: '', apiKeyEnv: '', scope: '' })
const submitError = ref('')
const saving = ref(false)

const isDefaultModel = computed(() => !!props.model?.is_default)
const needsKey = computed(() => form.provider === 'deepseek' || form.provider === 'openai_compatible')
const providerHint = computed(
  () => PROVIDER_OPTIONS.find((item) => item.value === form.provider)?.hint || '',
)

// 切换供应商时清理不适用的字段，避免提交无意义的值
watch(
  () => form.provider,
  (provider) => {
    if (provider === 'mock' || provider === 'ollama') form.apiKeyEnv = ''
    if (provider === 'mock') form.baseUrl = ''
    errors.baseUrl = ''
    errors.apiKeyEnv = ''
  },
)

// 新增时“设为默认”必须与“启用”同时成立；停用后自动取消默认勾选
watch(
  () => form.isActive,
  (active) => {
    if (!active) form.isDefault = false
  },
)

function clearFieldError(field: keyof typeof errors): void {
  errors[field] = ''
  submitError.value = ''
}

function validate(): boolean {
  errors.displayName = ''
  errors.modelName = ''
  errors.baseUrl = ''
  errors.apiKeyEnv = ''
  errors.scope = ''
  submitError.value = ''

  const displayName = form.displayName.trim()
  if (!displayName) errors.displayName = '请输入显示名称'
  else if (displayName.length > 80) errors.displayName = '显示名称最多 80 个字符'

  const modelName = form.modelName.trim()
  if (!modelName) errors.modelName = '请输入模型名'
  else if (modelName.length > 160) errors.modelName = '模型名最多 160 个字符'

  const baseUrl = form.baseUrl.trim().replace(/\/+$/, '')
  if (form.provider !== 'mock') {
    if (form.provider === 'openai_compatible' && !baseUrl) {
      errors.baseUrl = 'OpenAI 兼容接口必须填写 base_url'
    } else if (baseUrl && !/^https?:\/\//i.test(baseUrl)) {
      errors.baseUrl = 'base_url 必须以 http:// 或 https:// 开头'
    } else if (baseUrl.length > 500) {
      errors.baseUrl = 'base_url 过长（最多 500 个字符）'
    }
  }

  const envName = form.apiKeyEnv.trim()
  if (needsKey.value && envName) {
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(envName)) {
      errors.apiKeyEnv = '只能填写环境变量名（字母、数字、下划线，且不以数字开头）'
    } else if (envName.length > 100) {
      errors.apiKeyEnv = '环境变量名最多 100 个字符'
    }
  }

  const scope = form.scope.trim()
  if (scope.length > 100) errors.scope = '适用范围最多 100 个字符'

  return !errors.displayName && !errors.modelName && !errors.baseUrl && !errors.apiKeyEnv && !errors.scope
}

async function handleSave(): Promise<void> {
  if (saving.value) return
  if (!validate()) return
  saving.value = true
  submitError.value = ''
  try {
    const payload: ModelPayload = {
      display_name: form.displayName.trim(),
      provider: form.provider,
      model_name: form.modelName.trim(),
      base_url: form.provider === 'mock' ? '' : form.baseUrl.trim().replace(/\/+$/, ''),
      supports_tools: form.supportsTools,
      supports_vision: form.supportsVision,
      scope: form.scope.trim() || 'chat',
      is_active: form.isActive,
    }
    // 密钥环境变量：留空不传（新增时后端按供应商给默认值；编辑时表示保持原值）
    if (needsKey.value && form.apiKeyEnv.trim()) payload.api_key_env = form.apiKeyEnv.trim()
    if (isEdit.value && props.model) {
      // 编辑：不提交 is_default，默认切换只通过卡片“设为默认”完成
      const result = await updateModel(props.model.id, payload)
      emit('saved', result)
    } else {
      payload.is_default = form.isDefault && form.isActive
      const result = await createModel(payload)
      emit('saved', result)
    }
  } catch (error) {
    submitError.value = getErrorMessage(error, '保存模型配置失败，请稍后重试')
  } finally {
    saving.value = false
  }
}

function handleClose(): void {
  if (saving.value) return
  emit('close')
}

const modalTitle = computed(() =>
  isEdit.value ? `编辑模型${props.model ? ` · ${props.model.display_name}` : ''}` : '新增模型',
)
const modalSubtitle = computed(() =>
  isEdit.value
    ? '修改模型配置后保存立即生效；密钥明文不会在界面出现，api_key_env 留空表示保持原值。'
    : '登记一个模型配置供对话页使用；密钥请通过服务端环境变量提供，此处只填写环境变量名。',
)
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
    <div class="model-form">
      <div class="alert alert-info" role="note">
        <span class="alert-icon"><Icon name="lock" :size="16" /></span>
        <span class="alert-body">
          密钥只通过服务端环境变量提供：这里只填写环境变量名（如 <code>DEEPSEEK_API_KEY</code>），
          平台不会读取、提交或展示密钥明文。请在服务端 <code>.env</code> 中设置对应变量并重启服务。
        </span>
      </div>

      <div v-if="submitError" class="alert alert-error" role="alert">
        <span class="alert-icon"><Icon name="alert" :size="16" /></span>
        <span class="alert-body">{{ submitError }}</span>
      </div>

      <div class="form-grid form-grid-2">
        <div class="field">
          <div class="form-label-row">
            <label class="form-label" for="model-display-name">显示名称 <span class="req">*</span></label>
            <span class="form-counter">{{ form.displayName.length }} / 80</span>
          </div>
          <input
            id="model-display-name"
            v-model="form.displayName"
            class="input"
            :class="{ invalid: errors.displayName }"
            type="text"
            maxlength="80"
            placeholder="例如：DeepSeek V4.1 Flash"
            autocomplete="off"
            @input="clearFieldError('displayName')"
          />
          <p v-if="errors.displayName" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.displayName }}</p>
          <p v-else class="form-hint">展示在对话页模型下拉与模型卡片中的名称。</p>
        </div>

        <div class="field">
          <label class="form-label" for="model-provider">供应商 <span class="req">*</span></label>
          <select
            id="model-provider"
            v-model="form.provider"
            class="select"
            :disabled="saving"
            @change="clearFieldError('baseUrl')"
          >
            <option v-for="option in PROVIDER_OPTIONS" :key="option.value" :value="option.value">
              {{ option.label }}
            </option>
          </select>
          <p class="form-hint">{{ providerHint }}</p>
        </div>
      </div>

      <div class="form-grid form-grid-2">
        <div class="field">
          <div class="form-label-row">
            <label class="form-label" for="model-name">模型名 <span class="req">*</span></label>
            <span class="form-counter">{{ form.modelName.length }} / 160</span>
          </div>
          <input
            id="model-name"
            v-model="form.modelName"
            class="input mono"
            :class="{ invalid: errors.modelName }"
            type="text"
            maxlength="160"
            placeholder="例如：deepseek-flash"
            autocomplete="off"
            spellcheck="false"
            @input="clearFieldError('modelName')"
          />
          <p v-if="errors.modelName" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.modelName }}</p>
          <p v-else class="form-hint">调用模型接口时使用的 model 参数。</p>
        </div>

        <div class="field">
          <div class="form-label-row">
            <label class="form-label" for="model-base-url">服务地址 base_url</label>
            <span class="form-counter">{{ form.baseUrl.length }} / 500</span>
          </div>
          <input
            id="model-base-url"
            v-model="form.baseUrl"
            class="input mono"
            :class="{ invalid: errors.baseUrl }"
            type="text"
            maxlength="500"
            :disabled="form.provider === 'mock'"
            :placeholder="form.provider === 'mock' ? 'Mock 模型无需地址' : form.provider === 'openai_compatible' ? '必须填写，例如：https://api.example.com/v1' : '留空使用供应商默认地址'"
            autocomplete="off"
            spellcheck="false"
            @input="clearFieldError('baseUrl')"
          />
          <p v-if="errors.baseUrl" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.baseUrl }}</p>
          <p v-else class="form-hint">
            <template v-if="form.provider === 'mock'">演示模型不访问网络，保存时 base_url 会自动置空。</template>
            <template v-else-if="form.provider === 'openai_compatible'">必须以 http:// 或 https:// 开头，通常以 /v1 结尾。</template>
            <template v-else>需以 http:// 或 https:// 开头；留空时使用该供应商默认地址。</template>
          </p>
        </div>
      </div>

      <div class="form-grid form-grid-2">
        <div class="field">
          <label class="form-label" for="model-api-key-env">
            密钥环境变量名 api_key_env
            <span class="optional">{{ isEdit ? '留空保持原值' : '选填' }}</span>
          </label>
          <input
            id="model-api-key-env"
            v-model="form.apiKeyEnv"
            class="input mono"
            :class="{ invalid: errors.apiKeyEnv }"
            type="text"
            maxlength="100"
            :disabled="!needsKey"
            :placeholder="
              form.provider === 'mock' || form.provider === 'ollama'
                ? '当前供应商无需密钥'
                : form.provider === 'deepseek'
                  ? '留空默认 DEEPSEEK_API_KEY'
                  : '例如：OPENAI_API_KEY'
            "
            autocomplete="off"
            spellcheck="false"
            @input="clearFieldError('apiKeyEnv')"
          />
          <p v-if="errors.apiKeyEnv" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.apiKeyEnv }}</p>
          <p v-else class="form-hint">
            <template v-if="form.provider === 'mock' || form.provider === 'ollama'">Mock / Ollama 不使用密钥，保存时会自动清空该字段。</template>
            <template v-else-if="isEdit">留空不会提交该字段，后端保持原有环境变量名不变；如需清空请输入受支持的空值场景（mock/ollama）。</template>
            <template v-else>只填写环境变量名（字母/数字/下划线），不要填写密钥本身；DeepSeek 留空默认 DEEPSEEK_API_KEY。</template>
          </p>
        </div>

        <div class="field">
          <label class="form-label" for="model-scope">适用范围 scope</label>
          <input
            id="model-scope"
            v-model="form.scope"
            class="input mono"
            :class="{ invalid: errors.scope }"
            type="text"
            maxlength="100"
            list="model-scope-suggestions"
            placeholder="默认 chat；支持工具可填 chat,tools"
            autocomplete="off"
            spellcheck="false"
            @input="clearFieldError('scope')"
          />
          <datalist id="model-scope-suggestions">
            <option value="chat"></option>
            <option value="chat,tools"></option>
            <option value="chat,tools,analysis"></option>
          </datalist>
          <p v-if="errors.scope" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.scope }}</p>
          <p v-else class="form-hint">自由文本，用于标识模型适用范围；留空默认 <code>chat</code>，支持工具的模型建议填 <code>chat,tools</code>。</p>
        </div>
      </div>

      <div class="switch-row">
        <div class="switch-text">
          <span class="switch-title">支持工具调用（supports_tools）</span>
          <span class="switch-desc">
            仅当模型支持 function calling 且智能体绑定了可执行技能或 MCP 工具时，对话才会启用工具调用。请按模型实际能力开启。
          </span>
        </div>
        <label class="switch">
          <input v-model="form.supportsTools" type="checkbox" aria-label="支持工具调用" />
          <span class="switch-track"></span>
        </label>
      </div>

      <div class="switch-row">
        <div class="switch-text">
          <span class="switch-title">支持图片理解（多模态）</span>
          <span class="switch-desc">
            仅当模型真实支持图片输入时开启。开启后对话页可上传 PNG / JPEG / WebP / GIF（单张 ≤10MB，最多 4 张）；
            未开启的模型在对话页不能添加或发送图片。
            <template v-if="form.provider === 'mock'"> 演示模型仅验证图片链路，不理解图片内容。</template>
          </span>
        </div>
        <label class="switch">
          <input
            id="model-supports-vision"
            v-model="form.supportsVision"
            data-testid="model-supports-vision"
            type="checkbox"
            aria-label="支持图片理解（多模态）"
          />
          <span class="switch-track"></span>
        </label>
      </div>

      <div class="switch-row">
        <div class="switch-text">
          <span class="switch-title">启用该模型</span>
          <span class="switch-desc">
            <template v-if="isDefaultModel">
              当前为默认模型，必须保持启用；如需停用，请先在模型卡片上把其他模型设为默认。
            </template>
            <template v-else>停用后模型不会出现在对话页的模型下拉中，也不能被设为默认；至少需保留一个启用模型。</template>
          </span>
        </div>
        <label class="switch">
          <input
            v-model="form.isActive"
            type="checkbox"
            :disabled="isDefaultModel"
            aria-label="启用该模型"
          />
          <span class="switch-track"></span>
        </label>
      </div>

      <!-- 默认状态：只读展示；新增时允许设置 -->
      <div v-if="!isEdit" class="switch-row">
        <div class="switch-text">
          <span class="switch-title">设为默认模型</span>
          <span class="switch-desc">
            默认模型用于未指定模型的会话与新建会话；若当前没有默认模型，后端会自动将首个模型设为默认。停用的模型不能设为默认。
          </span>
        </div>
        <label class="switch">
          <input
            v-model="form.isDefault"
            type="checkbox"
            :disabled="!form.isActive"
            aria-label="设为默认模型"
          />
          <span class="switch-track"></span>
        </label>
      </div>
      <div v-else class="form-hint default-readonly">
        <Icon :name="isDefaultModel ? 'star' : 'info'" :size="13" />
        <template v-if="isDefaultModel">当前为默认模型；默认切换请使用模型卡片上的“设为默认”，编辑表单不会修改默认标记。</template>
        <template v-else>当前不是默认模型；如需设为默认，请在模型卡片上操作（需先启用该模型）。</template>
      </div>
    </div>

    <template #footer>
      <span class="foot-note">
        <Icon name="lock" :size="13" /> 不读取、不提交、不展示密钥明文
      </span>
      <button type="button" class="btn btn-secondary" :disabled="saving" @click="handleClose">取消</button>
      <button type="button" class="btn btn-primary" :disabled="saving" @click="handleSave">
        <span v-if="saving" class="spinner spinner-sm spinner-on-primary" aria-hidden="true"></span>
        {{ saving ? '保存中…' : isEdit ? '保存修改' : '新增模型' }}
      </button>
    </template>
  </Modal>
</template>

<style scoped>
.model-form {
  display: flex;
  flex-direction: column;
  gap: 13px;
}
.model-form code {
  padding: 0 4px;
  border-radius: 4px;
  background: rgba(48, 96, 160, 0.08);
  font-family: var(--font-mono);
  font-size: 0.92em;
}
.default-readonly {
  display: flex;
  align-items: flex-start;
  gap: 5px;
  padding: 9px 11px;
  border-radius: 10px;
  background: #f8fbff;
  border: 1px solid #e9f2fa;
  line-height: 1.65;
}
.default-readonly .icon {
  margin-top: 2px;
  flex: none;
}
@media (max-width: 600px) {
  .model-form {
    gap: 12px;
  }
}
</style>
