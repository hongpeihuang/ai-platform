<script setup lang="ts">
/**
 * 消息图片附件展示组件。
 *
 * - 附件内容接口需要 Authorization，不能直接用 <img src="/api/attachments/...">；
 *   这里统一用 fetchAttachmentBlob() 拉取 Blob，再创建 object URL 显示缩略图；
 * - 组件卸载、消息附件变化时 revoke 旧 object URL，避免内存泄漏；
 * - 点击缩略图用已有 Modal 放大预览；加载中/失败有占位提示。
 */
import { onBeforeUnmount, ref, watch } from 'vue'
import Icon from './Icon.vue'
import Modal from './Modal.vue'
import { fetchAttachmentBlob, getErrorMessage } from '../api'
import { formatFileSize } from '../utils'
import type { Attachment } from '../types'

const props = withDefaults(defineProps<{ attachments?: Attachment[] }>(), {
  attachments: () => [],
})

interface AttachmentItem {
  id: number
  filename: string
  size: number
  url: string
  loading: boolean
  error: string
}

const items = ref<AttachmentItem[]>([])
const previewItem = ref<AttachmentItem | null>(null)

let loadSeq = 0
let disposed = false
let objectUrls: string[] = []

function revokeObjectUrls(): void {
  for (const url of objectUrls) {
    try {
      URL.revokeObjectURL(url)
    } catch {
      /* 忽略已失效的 URL */
    }
  }
  objectUrls = []
}

function closePreview(): void {
  previewItem.value = null
}

async function loadAttachments(): Promise<void> {
  const seq = ++loadSeq
  closePreview()
  revokeObjectUrls()
  const list = Array.isArray(props.attachments) ? props.attachments : []
  items.value = list.map((attachment) => ({
    id: attachment.id,
    filename: attachment.filename || `图片 ${attachment.id}`,
    size: attachment.size ?? 0,
    url: '',
    loading: true,
    error: '',
  }))
  if (list.length === 0) return

  await Promise.all(
    list.map(async (attachment) => {
      try {
        const blob = await fetchAttachmentBlob(attachment.id)
        if (disposed || seq !== loadSeq) return
        const url = URL.createObjectURL(blob)
        objectUrls.push(url)
        const item = items.value.find((entry) => entry.id === attachment.id)
        if (item) {
          item.url = url
          item.loading = false
        } else {
          URL.revokeObjectURL(url)
        }
      } catch (error) {
        if (disposed || seq !== loadSeq) return
        const item = items.value.find((entry) => entry.id === attachment.id)
        if (item) {
          item.loading = false
          item.error = getErrorMessage(error, '图片加载失败')
        }
      }
    }),
  )
}

watch(
  () => (props.attachments ?? []).map((item) => `${item.id}:${item.filename}`).join('|'),
  () => {
    void loadAttachments()
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  disposed = true
  loadSeq += 1
  closePreview()
  revokeObjectUrls()
})
</script>

<template>
  <div v-if="items.length > 0" class="msg-attachments" data-testid="message-attachments">
    <div v-for="item in items" :key="item.id" class="msg-attachment" data-testid="message-attachment">
      <button
        v-if="item.url"
        type="button"
        class="msg-attachment-thumb"
        :title="`点击查看大图：${item.filename}`"
        :aria-label="`查看图片：${item.filename}`"
        data-testid="message-attachment-thumb"
        @click="previewItem = item"
      >
        <img :src="item.url" :alt="item.filename" loading="lazy" />
      </button>
      <div v-else class="msg-attachment-placeholder" :class="{ 'is-error': !!item.error }">
        <template v-if="item.error">
          <Icon name="alert" :size="15" />
          <span>图片加载失败</span>
        </template>
        <template v-else>
          <span class="spinner spinner-sm" aria-hidden="true"></span>
          <span>图片加载中…</span>
        </template>
      </div>
      <span class="msg-attachment-name" :title="item.filename">{{ item.filename }}</span>
    </div>

    <Modal
      v-if="previewItem"
      :open="true"
      :title="previewItem.filename"
      :subtitle="`${formatFileSize(previewItem.size)} · 图片预览`"
      size="xl"
      @close="closePreview"
    >
      <div class="attachment-preview">
        <img :src="previewItem.url" :alt="previewItem.filename" />
      </div>
      <template #footer>
        <button type="button" class="btn btn-secondary" @click="closePreview">关闭</button>
      </template>
    </Modal>
  </div>
</template>

<style scoped>
.msg-attachments {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
}
.msg-attachments:last-child {
  margin-bottom: 0;
}
.msg-attachment {
  display: flex;
  flex-direction: column;
  gap: 3px;
  width: 118px;
  max-width: 100%;
  min-width: 0;
}
.msg-attachment-thumb {
  display: block;
  width: 118px;
  height: 88px;
  padding: 0;
  border: 0;
  border-radius: 10px;
  overflow: hidden;
  cursor: zoom-in;
  background: rgba(127, 150, 175, 0.14);
  box-shadow: 0 2px 8px rgba(20, 50, 90, 0.12);
  transition: transform 0.16s ease, box-shadow 0.16s ease;
}
.msg-attachment-thumb:hover,
.msg-attachment-thumb:focus-visible {
  transform: translateY(-1px);
  box-shadow: 0 5px 14px rgba(20, 50, 90, 0.2);
  outline: 2px solid rgba(255, 255, 255, 0.7);
  outline-offset: 1px;
}
.msg-attachment-thumb img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.msg-attachment-placeholder {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  gap: 4px;
  width: 118px;
  height: 88px;
  padding: 6px;
  border-radius: 10px;
  background: rgba(127, 150, 175, 0.14);
  color: inherit;
  font-size: 10px;
  line-height: 1.4;
  opacity: 0.85;
  text-align: center;
}
.msg-attachment-placeholder.is-error {
  color: #b85442;
  opacity: 1;
}
.msg-attachment-name {
  display: block;
  overflow: hidden;
  color: inherit;
  font-size: 10px;
  line-height: 1.4;
  opacity: 0.82;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.attachment-preview {
  display: flex;
  align-items: center;
  justify-content: center;
  max-height: 68vh;
  padding: 10px;
  overflow: auto;
  border-radius: 12px;
  background: #f5f8fc;
}
.attachment-preview img {
  display: block;
  max-width: 100%;
  max-height: 66vh;
  object-fit: contain;
  border-radius: 8px;
}
</style>
