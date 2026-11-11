import { marked } from 'marked'
import DOMPurifyMod from 'dompurify'

// dompurify 的默认导出在不同打包器下形态不一致，这里兜一层
const DOMPurify = DOMPurifyMod?.default ?? DOMPurifyMod

marked.setOptions({
  gfm: true, // 表格 / 删除线 / 任务列表
  breaks: true, // 单换行也渲染为 <br>（聊天场景更自然）
})

/**
 * 把模型输出的 Markdown 渲染成**安全**的 HTML。
 *
 * 为什么要净化：答案由 LLM 生成，而 LLM 的上下文来自用户上传的知识库文档，
 * 二者都可能夹带 HTML/脚本。直接 v-html 等于把 XSS 引入了系统，
 * 因此必须先过 DOMPurify 白名单。
 */
export function renderMarkdown(text) {
  if (!text) return ''
  let html
  try {
    html = marked.parse(String(text))
  } catch {
    // 解析异常时退回纯文本，至少不丢内容
    return escapeHtml(String(text))
  }
  return DOMPurify.sanitize(html, { USE_PROFILES: { html: true } })
}

/** 用户自己的输入按纯文本展示即可，不需要 Markdown，但要转义。 */
export function escapeHtml(text) {
  return String(text ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}
