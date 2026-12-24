/**
 * SSE（Server-Sent Events）解析器。
 *
 * 后端 /api/chat/stream 返回 `text/event-stream`，事件格式为：
 *   event: token
 *   data: {"text":"你"}
 *   <空行>
 *
 * 这里按行增量解析，正确处理：
 * - 一个 TCP 分片里包含多个事件、或一个事件被拆到多个分片；
 * - 空行作为事件分隔符；`:` 开头的注释行忽略；
 * - 同一事件的多行 data 用换行符拼接；
 * - CRLF 与 LF 两种换行（按 `\n` 切行后去掉行尾 `\r`，不会把跨分片的 CRLF 误判为空行）；
 * - 流结束时没有以空行收尾的最后一个事件。
 *
 * 注意：本函数不解析 JSON，data 原样交给调用方（ChatView）按事件类型解析。
 */

export interface SseEvent {
  /** 事件名，缺省为 `message` */
  event: string
  /** data 行拼接后的原始文本 */
  data: string
}

/**
 * 把 fetch 返回的 ReadableStream 解析为 SSE 事件异步迭代器。
 * 当调用方 `break`、`AbortController.abort()` 中止请求或流正常结束时，都会释放 reader。
 */
export async function* readSseStream(
  body: ReadableStream<Uint8Array>,
): AsyncGenerator<SseEvent, void, unknown> {
  const reader = body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  let eventName = ''
  let dataLines: string[] = []

  /** 取出并重置当前累积的事件 */
  function takeEvent(): SseEvent | null {
    if (dataLines.length === 0 && !eventName) return null
    const event: SseEvent = {
      event: eventName || 'message',
      data: dataLines.join('\n'),
    }
    eventName = ''
    dataLines = []
    return event
  }

  /** 处理一行 SSE 文本；遇到空行时返回一个完整事件 */
  function handleLine(rawLine: string): SseEvent | null {
    const line = rawLine.endsWith('\r') ? rawLine.slice(0, -1) : rawLine
    if (line === '') return takeEvent()
    if (line.startsWith(':')) return null // 注释/心跳行
    const colon = line.indexOf(':')
    const field = colon === -1 ? line : line.slice(0, colon)
    let value = colon === -1 ? '' : line.slice(colon + 1)
    if (value.startsWith(' ')) value = value.slice(1) // 规范：冒号后的单个空格可省略
    if (field === 'event') {
      eventName = value
    } else if (field === 'data') {
      dataLines.push(value)
    }
    // id / retry 等其他字段与本项目无关，忽略
    return null
  }

  try {
    let doneReading = false
    while (!doneReading) {
      const { value, done } = await reader.read()
      if (done) {
        // 冲刷 TextDecoder 内部残留的多字节字符
        buffer += decoder.decode()
        doneReading = true
      } else {
        buffer += decoder.decode(value, { stream: true })
      }
      // 逐行处理所有已经完整的行；最后一段不完整的行留在 buffer 等待下一个分片
      let newlineIndex = buffer.indexOf('\n')
      while (newlineIndex !== -1) {
        const line = buffer.slice(0, newlineIndex)
        buffer = buffer.slice(newlineIndex + 1)
        const event = handleLine(line)
        if (event) yield event
        newlineIndex = buffer.indexOf('\n')
      }
    }

    // 流结束时残留的最后一行（服务端未以换行结尾的情况）
    if (buffer.length > 0) {
      const event = handleLine(buffer)
      buffer = ''
      if (event) yield event
    }
    // 若最后一个事件没有以空行收尾，也需要派发
    const tail = takeEvent()
    if (tail) yield tail
  } finally {
    // 提前 break / 中止时取消底层流并释放锁，避免连接悬挂与锁泄漏
    try {
      await reader.cancel()
    } catch {
      /* 流已结束或被中止，忽略 */
    }
    try {
      reader.releaseLock()
    } catch {
      /* 忽略 */
    }
  }
}
