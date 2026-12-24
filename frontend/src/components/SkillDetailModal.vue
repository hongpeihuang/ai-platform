<script setup lang="ts">
/**
 * 技能详情（只读）弹窗：
 * 内置/不可编辑技能不提供编辑或保存按钮，只展示输入 Schema、示例与定义说明。
 * 查看详情入口仅在 can_edit=false 或非文本技能时出现，因此这里不包含任何保存操作。
 */
import { computed } from 'vue'
import Modal from './Modal.vue'
import Icon from './Icon.vue'
import Markdown from './Markdown.vue'
import { authState } from '../auth'
import type { Skill } from '../types'
import {
  formatDateTime,
  isBuiltinSkillKind,
  skillKindSymbol,
  skillKindTone,
} from '../utils'

const props = defineProps<{ skill: Skill }>()
const emit = defineEmits<{ (e: 'close'): void }>()

const isBuiltin = computed(() => isBuiltinSkillKind(props.skill.kind))
const isPlugin = computed(() => props.skill.kind === 'plugin')
const sourceLabel = computed(() => {
  if (isPlugin.value) return '插件'
  if (isBuiltin.value) return '内置'
  if (props.skill.owner_id != null && props.skill.owner_id === authState.user?.id) return '我的'
  return '其他用户'
})
const sourceTone = computed(() =>
  isBuiltin.value || isPlugin.value ? 'violet' : sourceLabel.value === '我的' ? 'teal' : 'amber',
)

const schemaText = computed(() => {
  const schema = props.skill.input_schema
  if (!schema || typeof schema !== 'object' || Object.keys(schema).length === 0) return ''
  try {
    return JSON.stringify(schema, null, 2)
  } catch {
    return String(schema)
  }
})
const exampleText = computed(() => {
  if (props.skill.example === undefined || props.skill.example === null) return ''
  try {
    return JSON.stringify(props.skill.example, null, 2)
  } catch {
    return String(props.skill.example)
  }
})

const readonlyReason = computed(() => {
  if (isPlugin.value) {
    return '技能插件由管理员上传 ZIP 安装，定义与入口由插件安装包管理，不支持在线编辑；这里只读展示输入 Schema、示例与说明。如需升级或卸载，请由平台管理员在“技能组件”页操作。'
  }
  if (isBuiltin.value) {
    return '内置技能由平台代码实现，不支持在线修改定义或保存；这里只读展示输入 Schema 与当前定义。如需调整，请由平台管理员通过版本发布流程处理。'
  }
  return '当前技能为只读状态（非本人创建或管理员已限制编辑），仅展示输入 Schema 与定义。'
})
</script>

<template>
  <Modal
    :open="true"
    :title="`技能详情 · ${skill.name}`"
    :subtitle="`${skill.kind_label || '技能'} · v${skill.plugin?.version || skill.version || '—'}${skill.plugin?.author ? ` · 作者 ${skill.plugin.author}` : ''} · 只读查看`"
    size="lg"
    @close="emit('close')"
  >
    <div class="detail-body">
      <div class="alert alert-info" role="note">
        <span class="alert-icon"><Icon name="lock" :size="16" /></span>
        <span class="alert-body">{{ readonlyReason }}</span>
      </div>

      <div class="detail-head">
        <span class="detail-avatar" :class="`tone-${skillKindTone(skill.kind)}`" aria-hidden="true">
          {{ skillKindSymbol(skill.kind) }}
        </span>
        <div class="detail-title-wrap">
          <div class="detail-title-row">
            <h3 class="detail-name">{{ skill.name }}</h3>
            <span class="badge" :class="skill.status === 'published' ? 'tone-green' : 'tone-amber'">
              <Icon :name="skill.status === 'published' ? 'check' : 'edit'" :size="11" />
              {{ skill.status === 'published' ? '已发布' : '草稿' }}
            </span>
            <span v-if="skill.can_run" class="badge tone-green"><Icon name="play" :size="10" /> 可试运行</span>
          </div>
          <div class="detail-badges">
            <span class="badge" :class="`tone-${skillKindTone(skill.kind)}`">{{ skill.kind_label }}</span>
            <span class="badge tone-blue">v{{ skill.plugin?.version || skill.version || '1.0.0' }}</span>
            <span v-if="isPlugin && skill.plugin?.slug" class="badge tone-violet mono">
              <Icon name="plug" :size="10" /> {{ skill.plugin.slug }}
            </span>
            <span class="badge" :class="`tone-${sourceTone}`">
              <Icon :name="isBuiltin ? 'shield' : isPlugin ? 'plug' : 'user'" :size="10" /> {{ sourceLabel }}
            </span>
          </div>
        </div>
      </div>

      <p class="detail-desc">{{ skill.description || '暂无用途说明' }}</p>

      <section class="detail-section">
        <div class="detail-section-head">
          <h4><Icon name="grid" :size="14" /> 输入 Schema</h4>
          <span v-if="schemaText" class="detail-note">JSON Schema；用于约束试运行或工具调用参数</span>
        </div>
        <pre v-if="schemaText" class="code-panel schema-panel">{{ schemaText }}</pre>
        <div v-else class="detail-empty">该技能未定义输入 Schema（文本技能仅作为说明，不支持直接运行）。</div>
      </section>

      <section v-if="exampleText" class="detail-section">
        <div class="detail-section-head">
          <h4><Icon name="file" :size="14" /> 示例输入</h4>
          <span class="detail-note">来自技能定义的 x-example</span>
        </div>
        <pre class="code-panel">{{ exampleText }}</pre>
      </section>

      <section class="detail-section">
        <div class="detail-section-head">
          <h4><Icon name="book" :size="14" /> 技能定义</h4>
          <span v-if="!isBuiltin && !skill.can_run" class="detail-note">文本指导 · 不可直接运行</span>
        </div>
        <div v-if="skill.definition" class="definition-card">
          <Markdown :content="skill.definition" variant="compact" />
        </div>
        <div v-else class="detail-empty">暂无定义说明。</div>
      </section>

      <div class="detail-meta">
        <span><Icon name="clock" :size="12" /> 最近更新：{{ formatDateTime(skill.updated_at) }}</span>
        <span v-if="skill.created_at"><Icon name="history" :size="12" /> 创建于：{{ formatDateTime(skill.created_at) }}</span>
      </div>
    </div>

    <template #footer>
      <span class="foot-note">
        <Icon name="shield" :size="13" /> 只读视图 · 不提供编辑与保存按钮
      </span>
      <button type="button" class="btn btn-secondary" @click="emit('close')">关闭</button>
    </template>
  </Modal>
</template>

<style scoped>
.detail-body {
  display: flex;
  flex-direction: column;
  gap: 13px;
}
.detail-head {
  display: flex;
  align-items: flex-start;
  gap: 11px;
}
.detail-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 48px;
  height: 48px;
  flex: none;
  border-radius: 14px;
  font-family: var(--font-symbol);
  font-size: 23px;
  line-height: 1;
  color: var(--tone-fg, var(--blue-700));
  background: linear-gradient(145deg, #ffffff, var(--tone-bg, var(--blue-soft)));
  border: 1px solid var(--tone-line, var(--blue-line));
  box-shadow: 0 6px 14px rgba(48, 92, 146, 0.08);
}
.detail-title-wrap {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.detail-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
}
.detail-name {
  font-size: 17px;
  font-weight: 700;
  color: var(--ink-strong);
  letter-spacing: -0.01em;
  line-height: 1.4;
}
.detail-badges {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}
.detail-desc {
  padding: 10px 12px;
  border-radius: 12px;
  background: #f8fbff;
  border: 1px solid #e9f2fa;
  font-size: 12.5px;
  line-height: 1.7;
  color: #48647f;
}
.detail-section {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.detail-section-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.detail-section-head h4 {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 13px;
  font-weight: 700;
  color: #2c4a68;
  line-height: 1.5;
}
.detail-note {
  font-size: 10px;
  color: #93a6ba;
}
.schema-panel {
  max-height: 220px;
}
.detail-empty {
  padding: 12px;
  border-radius: 11px;
  border: 1px dashed #dbe9f8;
  background: #fafcff;
  color: #8b9fb5;
  font-size: 12px;
  line-height: 1.65;
}
.definition-card {
  padding: 12px 14px;
  border-radius: 13px;
  background: #fbfdff;
  border: 1px solid #e8f1fa;
  max-height: 320px;
  overflow-y: auto;
}
.detail-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 16px;
  padding-top: 3px;
  font-size: 10.5px;
  color: #93a6ba;
}
.detail-meta span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
</style>
