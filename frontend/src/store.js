import axios from 'axios'
import { reactive } from 'vue'

const TOKEN_KEY = 'fzy_token'
const USER_KEY = 'fzy_user'

export const auth = reactive({
  token: localStorage.getItem(TOKEN_KEY) || '',
  user: JSON.parse(localStorage.getItem(USER_KEY) || 'null'),
  setSession(token, user) {
    this.token = token
    this.user = user
    localStorage.setItem(TOKEN_KEY, token)
    localStorage.setItem(USER_KEY, JSON.stringify(user))
  },
  clear() {
    this.token = ''
    this.user = null
    localStorage.removeItem(TOKEN_KEY)
    localStorage.removeItem(USER_KEY)
  },
})

export const http = axios.create({ baseURL: '/api/v1', timeout: 60000 })

http.interceptors.request.use((config) => {
  if (auth.token) config.headers.Authorization = `Bearer ${auth.token}`
  return config
})

http.interceptors.response.use(
  (resp) => resp,
  (err) => {
    const body = err.response?.data
    if (err.response?.status === 401) {
      auth.clear()
      if (!['/login', '/register'].includes(location.pathname)) location.replace('/login')
    }
    const message = body?.message || err.message || '请求失败'
    return Promise.reject(Object.assign(new Error(message), { code: body?.code, details: body?.details }))
  },
)

// ---------------- API ----------------
export const api = {
  register: data => http.post('/auth/register', data).then(r => r.data),
  login: (username, password) => http.post('/auth/login', { username, password }).then((r) => r.data),
  changePassword: data => http.put('/auth/me/password', data).then(r => r.data),
  users: params => http.get('/auth/users', { params }).then(r => r.data),
  addUser: data => http.post('/auth/users', data).then(r => r.data),
  changeUser: (id, data) => http.patch('/auth/users/' + id, data).then(r => r.data),
  me: () => http.get('/auth/me').then((r) => r.data),

  listKbs: () => http.get('/knowledge-bases').then((r) => r.data),
  createKb: (payload) => http.post('/knowledge-bases', payload).then((r) => r.data),
  listChunks: (kbId, docId, keyword) =>
    http
      .get('/chunks', { params: { kb_id: kbId, ...(docId ? { doc_id: docId } : {}), ...(keyword ? { keyword } : {}) } })
      .then((r) => r.data),
  updateChunk: (chunkId, payload) => http.put(`/chunks/${chunkId}`, payload).then((r) => r.data),
  deleteChunk: (chunkId) => http.delete(`/chunks/${chunkId}`).then((r) => r.data),
  reindexKb: (kbId) => http.post(`/knowledge-bases/${kbId}/reindex`).then((r) => r.data),

  listDocuments: (kbId, status, page = {}) =>
    http.get('/documents', { params: { kb_id: kbId, ...page, ...(status ? { status } : {}) } }).then((r) => r.data),
  uploadDocument: (kbId, file, title) => {
    const form = new FormData()
    form.append('kb_id', kbId)
    if (title) form.append('title', title)
    form.append('file', file)
    return http.post('/documents/upload', form, { headers: { 'Content-Type': 'multipart/form-data' } }).then((r) => r.data)
  },
  importFromUrl: (kbId, url, title) =>
    http.post('/documents/from-url', { kb_id: kbId, url, title }).then((r) => r.data),
  getDocument: (docId) => http.get(`/documents/${docId}`).then(r => r.data),
  reprocess: (docId) => http.post(`/documents/${docId}/reprocess`).then((r) => r.data),
  deleteDocument: (docId) => http.delete(`/documents/${docId}`).then((r) => r.data),

  readMemory: () => http.get('/chat/memory').then(r => r.data),
  setAutomatic: enabled => http.put('/chat/memory/automatic', { enabled }),
  forgetMemory: key => http.delete('/chat/memory/automatic/' + encodeURIComponent(key)),
  saveMemory: content => http.put('/chat/memory', { content }),
  listSessions: () => http.get('/chat/sessions').then((r) => r.data),
  createSession: (kbId, title) => http.post('/chat/sessions', { kb_id: kbId, title }).then((r) => r.data),
  deleteSession: (id) => http.delete(`/chat/sessions/${id}`).then((r) => r.data),
  listMessages: (sessionId) => http.get(`/chat/sessions/${sessionId}/messages`).then((r) => r.data),
  feedback: (messageId, payload) => http.post(`/chat/messages/${messageId}/feedback`, payload).then((r) => r.data),

  listChatModels: () => http.get('/chat/models').then((r) => r.data),
  listModels: () => http.get('/model-configs').then((r) => r.data),
  createModel: (payload) => http.post('/model-configs', payload).then((r) => r.data),
  updateModel: (id, payload) => http.put(`/model-configs/${id}`, payload).then((r) => r.data),
  deleteModel: (id) => http.delete(`/model-configs/${id}`).then((r) => r.data),
  healthCheck: (id) => http.post(`/model-configs/${id}/health-check`).then((r) => r.data),
  providersMeta: () => http.get('/model-configs/providers/meta').then((r) => r.data),

  dashboard: () => http.get('/stats/dashboard').then((r) => r.data),
  systemHealth: () => http.get('/stats/health').then((r) => r.data),
  quality: (days = 7) => http.get('/stats/quality', { params: { days } }).then((r) => r.data),
}

/**
 * SSE 流式问答（POST + fetch 流式读取）。
 * onEvent(eventName, data) 会被依次调用：retrieval / citation / message / done / error
 */
export async function streamChat(payload, onEvent, signal) {
  const resp = await fetch('/api/v1/chat/completions', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(auth.token ? { Authorization: `Bearer ${auth.token}` } : {}),
    },
    body: JSON.stringify(payload),
    signal,
  })
  if (!resp.ok || !resp.body) {
    throw new Error(`问答请求失败：HTTP ${resp.status}`)
  }
  const reader = resp.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const blocks = buffer.split('\n\n')
    buffer = blocks.pop() || ''
    for (const block of blocks) {
      if (!block.trim()) continue
      let eventName = 'message'
      const dataLines = []
      for (const line of block.split('\n')) {
        if (line.startsWith('event:')) eventName = line.slice(6).trim()
        else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim())
      }
      if (!dataLines.length) continue
      try {
        onEvent(eventName, JSON.parse(dataLines.join('\n')))
      } catch {
        onEvent(eventName, { raw: dataLines.join('\n') })
      }
    }
  }
}
