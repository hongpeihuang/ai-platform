<script setup lang="ts">
/**
 * Markdown 渲染组件：marked 解析 + DOMPurify 白名单清洗，防止 XSS。
 *
 * 安全策略：
 * - 禁止 img/video/iframe/form/style 等标签与 style 属性，避免远程资源加载与注入；
 * - 链接统一 target="_blank" + rel="noopener noreferrer nofollow"；
 * - marked 使用同步模式（async: false）；解析异常时回退为纯文本展示，不让消息区崩溃；
 * - 对话消息与技能定义共用本组件。
 */
import { computed } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'

const props = withDefaults(
  defineProps<{
    content: string
    /** 渲染风格：compact 用于弹窗正文 */
    variant?: 'default' | 'compact'
  }>(),
  { variant: 'default' },
)

const FORBID_TAGS = [
  'img',
  'picture',
  'video',
  'audio',
  'source',
  'iframe',
  'object',
  'embed',
  'form',
  'input',
  'button',
  'textarea',
  'select',
  'option',
  'style',
  'link',
  'meta',
  'base',
]
const FORBID_ATTR = ['style', 'srcset', 'action', 'formaction', 'ping', 'background']

// 模块加载时注册一次；仅影响 DOMPurify 的输出属性
let hookRegistered = false
function ensureHook(): void {
  if (hookRegistered) return
  hookRegistered = true
  DOMPurify.addHook('afterSanitizeAttributes', (node) => {
    if (node.tagName === 'A') {
      const href = node.getAttribute('href') ?? ''
      const safe = /^(https?:|mailto:)/i.test(href) || href.startsWith('/') || href.startsWith('#')
      if (safe) {
        node.setAttribute('target', '_blank')
        node.setAttribute('rel', 'noopener noreferrer nofollow')
      } else {
        node.removeAttribute('href')
      }
    }
  })
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

const html = computed<string>(() => {
  const source = props.content ?? ''
  if (!source.trim()) return ''
  try {
    ensureHook()
    // 异步模式关闭后 marked 直接返回字符串
    const raw = marked.parse(source, { async: false, gfm: true, breaks: true }) as string
    return DOMPurify.sanitize(raw, {
      FORBID_TAGS,
      FORBID_ATTR,
    })
  } catch {
    // 渲染失败时退化为纯文本（保留换行），并再次转义
    return `<p>${escapeHtml(source).replace(/\n/g, '<br />')}</p>`
  }
})
</script>

<template>
  <div class="markdown-body" :class="{ 'markdown-compact': variant === 'compact' }" v-html="html"></div>
</template>
