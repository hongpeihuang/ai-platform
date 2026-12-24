<script setup lang="ts">
/**
 * 技能组件表单弹窗：新建文本技能 / 编辑草稿 / 导入预览后保存。
 *
 * - 文本技能（markdown）可编辑：名称、用途说明、技能定义；版本与类型只读；
 * - 新建/导入 → POST /api/skills 创建草稿；编辑 → PUT /api/skills/{id} 保存为新的草稿版本；
 * - 导入只导入说明，不安装或执行任何代码；不提交 manifest / input_schema。
 */
import { computed, reactive, ref } from 'vue'
import Modal from './Modal.vue'
import Icon from './Icon.vue'
import { createSkill, getErrorMessage, updateSkill } from '../api'
import type { Skill, SkillImportPreview, SkillPayload } from '../types'

const props = defineProps<{
  /** 传入表示编辑已有文本技能 */
  skill?: Skill | null
  /** 传入表示导入预览后保存（与 skill 互斥） */
  importPreview?: SkillImportPreview | null
}>()

const emit = defineEmits<{
  (e: 'close'): void
  (e: 'saved', skill: Skill): void
}>()

type Mode = 'create' | 'edit' | 'import'
const mode = computed<Mode>(() => (props.skill ? 'edit' : props.importPreview ? 'import' : 'create'))

const form = reactive({
  name: props.skill?.name ?? props.importPreview?.name ?? '',
  description: props.skill?.description ?? props.importPreview?.description ?? '',
  definition: props.skill?.definition ?? props.importPreview?.definition ?? '',
})

const errors = reactive({ name: '', description: '', definition: '' })
const submitError = ref('')
const saving = ref(false)

const nameLength = computed(() => form.name.length)
const descriptionLength = computed(() => form.description.length)
const definitionLength = computed(() => form.definition.length)

const modalTitle = computed(() => {
  if (mode.value === 'edit') return '编辑技能组件'
  if (mode.value === 'import') return '导入技能组件'
  return '新建技能组件'
})
const modalSubtitle = computed(() => {
  if (mode.value === 'edit') {
    return `正在编辑「${props.skill?.name || ''}」：保存会生成新的草稿版本，不会自动发布；发布后版本号自动递增，再绑定到智能体生效。`
  }
  if (mode.value === 'import') {
    return '已解析文件内容，核对并按需修改后保存为草稿。导入只导入说明，不会安装或执行任何代码。'
  }
  return '创建一个文本技能草稿：填写名称、用途与定义。发布后才能被智能体绑定；导入只导入说明，不执行代码。'
})
const saveText = computed(() => {
  if (saving.value) return '保存中…'
  if (mode.value === 'edit') return '保存为草稿'
  if (mode.value === 'import') return '保存为草稿'
  return '创建草稿'
})

const versionText = computed(() => {
  if (mode.value === 'edit' && props.skill) return props.skill.version || '—'
  return '1.0.0'
})

const importWarning = computed(() => props.importPreview?.warning || '')

function clearFieldError(field: keyof typeof errors): void {
  errors[field] = ''
  submitError.value = ''
}

function validate(): boolean {
  errors.name = ''
  errors.description = ''
  errors.definition = ''
  submitError.value = ''

  const name = form.name.trim()
  if (!name) errors.name = '请输入技能名称'
  else if (name.length > 80) errors.name = '技能名称最多 80 个字符'

  if (form.description.trim().length > 500) errors.description = '用途说明最多 500 个字符'

  const definition = form.definition.trim()
  if (!definition) {
    errors.definition = '请输入技能定义（输入输出约定、执行步骤或 Markdown 说明）'
  } else if (definition.length > 30000) {
    errors.definition = '技能定义最多 30000 个字符'
  }

  return !errors.name && !errors.description && !errors.definition
}

async function handleSave(): Promise<void> {
  if (saving.value) return
  if (!validate()) return
  saving.value = true
  submitError.value = ''
  try {
    const payload: SkillPayload = {
      name: form.name.trim(),
      description: form.description.trim(),
      definition: form.definition.trim(),
    }
    let result: Skill
    if (mode.value === 'edit' && props.skill) {
      // PUT 只提交可编辑字段；不提交 input_schema / manifest，保留服务端原有结构
      result = await updateSkill(props.skill.id, {
        name: payload.name,
        description: payload.description,
        definition: payload.definition,
      })
    } else {
      // 新建与导入都只创建文本技能草稿，不发送任何入口/代码信息
      result = await createSkill({ ...payload, kind: 'markdown' })
    }
    emit('saved', result)
  } catch (error) {
    submitError.value = getErrorMessage(error, '保存技能失败，请稍后重试')
  } finally {
    saving.value = false
  }
}

function handleClose(): void {
  if (saving.value) return
  emit('close')
}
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
    <div class="skill-form">
      <!-- 导入提示 -->
      <div v-if="mode === 'import'" class="alert alert-info" role="status">
        <span class="alert-icon"><Icon name="info" :size="16" /></span>
        <div class="alert-body">
          <div class="alert-title">只导入说明，不执行代码</div>
          导入内容只会保存为“文本技能”草稿，不会安装依赖、不会加载 entry / handler 指向的 Python 代码，也不会自动发布。
          <template v-if="importWarning"> {{ importWarning }}</template>
        </div>
      </div>

      <div v-if="submitError" class="alert alert-error" role="alert">
        <span class="alert-icon"><Icon name="alert" :size="16" /></span>
        <span class="alert-body">{{ submitError }}</span>
      </div>

      <!-- 类型与版本（只读） -->
      <div class="readonly-row">
        <div class="readonly-item">
          <span class="readonly-label">组件类型</span>
          <span class="readonly-value">
            <span class="readonly-symbol tone-amber">✎</span>
            文本技能（markdown）
          </span>
        </div>
        <div class="readonly-item">
          <span class="readonly-label">版本</span>
          <span class="readonly-value">
            <span class="version-pill">v{{ versionText }}</span>
            <span class="readonly-hint">保存为草稿；发布后生效，后续修改再发布时版本号自动递增</span>
          </span>
        </div>
      </div>

      <div class="field">
        <div class="form-label-row">
          <label class="form-label" for="skill-name">组件名称 <span class="req">*</span></label>
          <span class="form-counter">{{ nameLength }} / 80</span>
        </div>
        <input
          id="skill-name"
          v-model="form.name"
          class="input"
          :class="{ invalid: errors.name }"
          type="text"
          maxlength="80"
          placeholder="例如：周报撰写规范"
          autocomplete="off"
          :aria-invalid="!!errors.name"
          @input="clearFieldError('name')"
        />
        <p v-if="errors.name" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.name }}</p>
        <p v-else class="form-hint">发布后会出现在智能体编辑页的“绑定已发布技能”列表中。</p>
      </div>

      <div class="field">
        <div class="form-label-row">
          <label class="form-label" for="skill-description">用途说明</label>
          <span class="form-counter">{{ descriptionLength }} / 500</span>
        </div>
        <textarea
          id="skill-description"
          v-model="form.description"
          class="textarea"
          :class="{ invalid: errors.description }"
          rows="2"
          maxlength="500"
          placeholder="一句话说明这个组件解决什么问题，例如：规定周报的结构、语气与必填信息。"
          @input="clearFieldError('description')"
        ></textarea>
        <p v-if="errors.description" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.description }}</p>
      </div>

      <div class="field">
        <div class="form-label-row">
          <label class="form-label" for="skill-definition">技能定义 / 说明 <span class="req">*</span></label>
          <span class="form-counter" :class="{ 'is-near': definitionLength >= 27000 }">
            {{ definitionLength.toLocaleString('zh-CN') }} 字 / 上限 30,000
          </span>
        </div>
        <textarea
          id="skill-definition"
          v-model="form.definition"
          class="textarea definition-textarea"
          :class="{ invalid: errors.definition }"
          rows="11"
          maxlength="30000"
          placeholder="描述适用场景、输入要求、执行步骤、输出格式与示例，可使用 Markdown。&#10;例如：&#10;# 周报撰写规范&#10;## 适用场景&#10;……&#10;## 输出格式&#10;……"
          @input="clearFieldError('definition')"
        ></textarea>
        <p v-if="errors.definition" class="form-error" role="alert"><Icon name="alert" :size="12" />{{ errors.definition }}</p>
        <p v-else class="form-hint">
          文本技能仅作为智能体的指导说明，不能直接运行；如需文档生成、数据分析或业务查询，请使用平台内置的可执行技能。
        </p>
      </div>
    </div>

    <template #footer>
      <span class="foot-note">
        <Icon name="shield" :size="13" />
        导入只导入说明，不执行代码；保存后为草稿，需发布后才可被智能体绑定
      </span>
      <button type="button" class="btn btn-secondary" :disabled="saving" @click="handleClose">取消</button>
      <button type="button" class="btn btn-primary" :disabled="saving" @click="handleSave">
        <span v-if="saving" class="spinner spinner-sm spinner-on-primary" aria-hidden="true"></span>
        {{ saveText }}
      </button>
    </template>
  </Modal>
</template>

<style scoped>
.skill-form {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.readonly-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 9px;
  padding: 10px 11px;
  border-radius: 12px;
  background: #f8fbff;
  border: 1px solid #e8f1fa;
}
.readonly-item {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}
.readonly-label {
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: #8a9eb4;
}
.readonly-value {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  font-size: 12px;
  font-weight: 600;
  color: #2f4d6b;
  line-height: 1.5;
}
.readonly-symbol {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 6px;
  font-family: var(--font-symbol);
  font-size: 12px;
  background: var(--tone-bg, var(--amber-soft));
  color: var(--tone-fg, #98620f);
  border: 1px solid var(--tone-line, var(--amber-line));
}
.version-pill {
  display: inline-flex;
  align-items: center;
  padding: 1px 7px;
  border-radius: 6px;
  background: #e7f2ff;
  border: 1px solid #cfe4fa;
  color: #255aa4;
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 700;
  line-height: 1.65;
}
.readonly-hint {
  font-size: 10px;
  font-weight: 400;
  color: #8b9fb5;
  line-height: 1.55;
}
.definition-textarea {
  min-height: 220px;
  line-height: 1.75;
}
.form-counter.is-near {
  color: #b9781a;
  font-weight: 600;
}
@media (max-width: 600px) {
  .readonly-row {
    grid-template-columns: minmax(0, 1fr);
  }
  .definition-textarea {
    min-height: 170px;
  }
}
</style>
