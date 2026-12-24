/**
 * 产物下载组合式函数：带 Authorization 的 fetch -> Blob -> 浏览器保存，
 * 并维护每个产物的下载中状态与统一的成功/失败提示。
 * 对话页工具卡片、技能试运行弹窗、最近任务列表共用。
 */
import { reactive } from 'vue'
import { downloadArtifact, getErrorMessage } from '../api'
import { toast } from '../toast'
import type { Artifact, ToolArtifact } from '../types'

export type DownloadableArtifact = Pick<Artifact, 'id' | 'filename' | 'url'> | ToolArtifact

export function useArtifactDownload() {
  /** 正在下载的产物 key 集合（用 reactive Set 以触发按钮状态更新） */
  const downloading = reactive(new Set<string>())

  function artifactKey(artifact: DownloadableArtifact): string {
    if (artifact.url) return artifact.url
    if (artifact.id !== undefined && artifact.id !== null) return `artifact-${artifact.id}`
    return `artifact-${artifact.filename ?? 'unknown'}`
  }

  async function download(artifact: DownloadableArtifact): Promise<void> {
    const key = artifactKey(artifact)
    if (downloading.has(key)) return
    if (!artifact.url && (artifact.id === undefined || artifact.id === null)) {
      toast.error('产物链接缺失，无法下载')
      return
    }
    downloading.add(key)
    try {
      const filename = await downloadArtifact({
        id: artifact.id ?? 0,
        filename: artifact.filename ?? '产物',
        url: artifact.url,
      })
      toast.success(`已开始下载：${filename}`)
    } catch (error) {
      toast.error(getErrorMessage(error, '下载产物失败，请稍后重试'))
    } finally {
      downloading.delete(key)
    }
  }

  return { downloading, artifactKey, download }
}
