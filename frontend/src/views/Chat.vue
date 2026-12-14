<template>
  <div class="mx-auto flex h-[calc(100vh-7.5rem)] max-w-6xl gap-4">
    <!-- 会话列表 -->
    <aside class="flex w-[236px] shrink-0 flex-col card overflow-hidden">
      <div class="space-y-2 border-b border-border p-3">
        <select v-model="kbId" class="input">
          <option value="">选择知识库…</option>
          <option v-for="kb in kbs" :key="kb.id" :value="kb.id">{{ kb.name }}</option>
        </select>
        <button class="btn btn-primary w-full" :disabled="!kbId" @click="newSession">
          <Plus class="h-3.5 w-3.5" /> 新建会话
        </button>
      </div>

      <div class="min-h-0 flex-1 overflow-y-auto p-2">
        <p class="px-2 py-1.5 text-[11.5px] font-medium uppercase tracking-wide text-muted-foreground">历史会话</p>
        <button
          v-for="s in sessions"
          :key="s.id"
          class="group flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left text-[13px] transition-colors"
          :class="s.id === sessionId ? 'bg-primary-soft text-primary' : 'text-muted-foreground hover:bg-muted hover:text-foreground'"
          @click="openSession(s)"
        >
          <MessageSquare class="h-3.5 w-3.5 shrink-0" :stroke-width="1.9" />
          <span class="min-w-0 flex-1 truncate">{{ s.title }}</span>
          <Trash2
            class="h-3.5 w-3.5 shrink-0 opacity-0 transition-opacity hover:text-destructive group-hover:opacity-100"
            @click.stop="removeSession(s)"
          />
        </button>
        <p v-if="!sessions.length" class="px-2.5 py-3 text-[12px] text-muted-foreground">暂无会话</p>
      </div>
    </aside>

    <!-- 对话区 -->
    <section class="flex min-w-0 flex-1 flex-col card overflow-hidden">
      <div ref="msgBox" class="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-5">
        <!-- 空态 -->
        <div v-if="!messages.length" class="flex h-full flex-col items-center justify-center gap-3 text-center">
          <div class="flex h-11 w-11 items-center justify-center rounded-xl bg-primary-soft text-primary">
            <Sparkles class="h-5 w-5" />
          </div>
          <div>
            <p class="text-[14px] font-medium text-foreground">基于知识库的智能问答</p>
            <p class="mt-1 text-[12.5px] text-muted-foreground">
              {{ kbId ? '输入法律问题，答案会附带可核验的引用来源' : '请先在左侧选择知识库并新建会话' }}
            </p>
          </div>
        </div>

        <div v-for="(m, i) in messages" :key="i" class="flex gap-3" :class="m.role === 'user' ? 'justify-end' : ''">
          <div
            v-if="m.role === 'assistant'"
            class="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-primary-soft text-primary"
          >
            <Scale class="h-3.5 w-3.5" :stroke-width="2" />
          </div>

          <div class="min-w-0 space-y-2" :class="m.role === 'user' ? 'max-w-[76%]' : 'w-full'">
            <!-- 生成中的阶段进度（首字可能等十几秒，必须给出反馈，否则像卡死） -->
            <div
              v-if="m.role === 'assistant' && m.streaming && !m.content"
              class="rounded-lg border border-border bg-card px-3.5 py-2.5"
            >
              <div v-if="!m.citations?.length" class="flex items-center gap-2 text-[13px] text-muted-foreground">
                <Loader2 class="h-3.5 w-3.5 animate-spin text-primary" />
                <span>正在检索知识库…</span>
              </div>
              <div v-else class="flex items-center gap-2 text-[13px] text-muted-foreground">
                <Loader2 class="h-3.5 w-3.5 animate-spin text-primary" />
                <span>
                  已找到 <b class="font-medium text-foreground">{{ m.citations.length }}</b> 条依据，正在生成回答…
                </span>
              </div>
            </div>

            <!-- 检索过程（IMA 风格）：候选 → 重排 → 通过阈值 -->
            <div v-if="m.retrieval" class="overflow-hidden rounded-lg border border-border bg-subtle/50">
              <button
                class="flex w-full items-center gap-1.5 px-3 py-1.5 text-[11.5px] text-muted-foreground transition-colors hover:bg-muted"
                @click="m.retrievalOpen = !m.retrievalOpen"
              >
                <Search class="h-3 w-3 shrink-0" />
                <span>知识库检索</span>
                <span v-if="m.retrieval.cached" class="rounded bg-primary/10 px-1.5 py-0.5 text-[10px] text-primary">缓存</span>
                <ChevronDown
                  class="ml-auto h-3.5 w-3.5 shrink-0 transition-transform"
                  :class="m.retrievalOpen ? 'rotate-180' : ''"
                />
              </button>
              <div v-if="m.retrievalOpen" class="border-t border-border">
                <div
                  v-for="(it, i) in m.retrieval.items"
                  :key="it.chunk_id || i"
                  class="flex items-center gap-2 border-b border-border px-3 py-1.5 text-[11.5px] last:border-b-0"
                >
                  <span class="cite-num">{{ i + 1 }}</span>
                  <span class="min-w-0 flex-1 truncate text-foreground">
                    {{ (it.heading_path || '').split('｜')[0].trim() || '知识库片段' }}
                  </span>
                  <span v-if="it.article_no" class="shrink-0 text-primary">{{ it.article_no }}</span>
                  <span class="shrink-0 tabular-nums text-muted-foreground">
                    重排 {{ it.rerank_score ?? '—' }} · 向量 {{ it.vector_score }}
                  </span>
                </div>
                <p v-if="!m.retrieval.items?.length" class="px-3 py-2 text-[11.5px] text-muted-foreground">
                  没有候选通过相关度阈值，已按「拒答」处理。
                </p>
              </div>
            </div>

            <!-- 正文（流式；AI 回答按 Markdown 渲染，用户输入按纯文本） -->
            <div
              v-if="m.content"
              class="bubble rounded-lg px-3.5 py-2.5 text-[13.5px] leading-[1.75]"
              :class="
                m.role === 'user'
                  ? 'bg-primary text-primary-foreground'
                  : 'border border-border bg-card text-foreground'
              "
            >
              <div v-if="m.role === 'user'" class="whitespace-pre-wrap">{{ m.content }}</div>
              <div v-else class="md-body" v-html="renderAnswer(m)"></div>
              <span v-if="m.streaming" class="ml-0.5 inline-block h-3.5 w-1.5 animate-pulse bg-primary align-middle" />
            </div>

            <!-- 引用来源（citation 事件先于生成到达，等待时就能看到依据） -->
            <div v-if="m.citations?.length" class="overflow-hidden rounded-lg border border-border bg-subtle/60">
              <button
                class="flex w-full items-center gap-1.5 px-3 py-2 text-[12px] font-medium text-muted-foreground transition-colors hover:bg-muted"
                @click="m.showCites = !m.showCites"
              >
                <Quote class="h-3.5 w-3.5 shrink-0" />
                引用来源（{{ m.citations.length }}）
                <ChevronDown
                  class="ml-auto h-3.5 w-3.5 shrink-0 transition-transform"
                  :class="m.showCites ? 'rotate-180' : ''"
                />
              </button>
              <div v-if="m.showCites" class="border-t border-border">
                <div v-for="(c, i) in orderedCites(m)" :key="c.index" class="border-b border-border last:border-b-0">
                  <button
                    class="flex w-full items-center gap-2 px-3 py-1.5 text-left transition-colors hover:bg-muted/70"
                    @click="c.open = !c.open"
                  >
                    <span class="cite-num">{{ i + 1 }}</span>
                    <span class="min-w-0 flex-1 truncate text-[12.5px] text-foreground">
                      {{ c.doc_title || '知识库片段' }}
                    </span>
                    <span v-if="c.article_no" class="shrink-0 text-[11.5px] text-primary">{{ c.article_no }}</span>
                    <span class="shrink-0 text-[11px] tabular-nums text-muted-foreground">{{ c.score }}</span>
                  </button>
                  <p
                    v-if="c.open"
                    class="whitespace-pre-wrap px-3 pb-2 pl-9 text-[12px] leading-relaxed text-muted-foreground"
                  >
                    {{ c.snippet }}
                  </p>
                </div>
              </div>
            </div>

            <!-- 反馈 -->
            <div v-if="m.role === 'assistant' && m.messageId && !m.streaming" class="flex items-center gap-1.5">
              <button
                class="btn btn-ghost btn-sm"
                :class="m.rating === 1 ? 'text-primary' : ''"
                @click="rate(m, 1)"
              >
                <ThumbsUp class="h-3.5 w-3.5" :fill="m.rating === 1 ? 'currentColor' : 'none'" /> 有用
              </button>
              <button
                class="btn btn-ghost btn-sm"
                :class="m.rating === -1 ? 'text-destructive' : ''"
                @click="rate(m, -1)"
              >
                <ThumbsDown class="h-3.5 w-3.5" :fill="m.rating === -1 ? 'currentColor' : 'none'" /> 不准
              </button>
              <button
                class="btn btn-ghost btn-sm"
                title="用同一个问题重跑一次（跳过缓存）"
                @click="regenerate(m)"
              >
                <RotateCw class="h-3.5 w-3.5" /> 重新生成
              </button>
              <span v-if="m.rating" class="ml-1 text-[11px] text-muted-foreground">已反馈</span>
              <span v-if="m.latency" class="ml-1 text-[11px] tabular-nums text-muted-foreground">{{ m.latency }} ms</span>
              <span v-if="m.cached" class="ml-1 rounded bg-primary/10 px-1.5 py-0.5 text-[10px] text-primary">缓存</span>
            </div>
          </div>
        </div>
      </div>

      <!-- 输入区 -->
      <div class="border-t border-border bg-card px-4 py-3">
        <div v-if="error" class="mb-2 flex items-center gap-2 rounded-md border border-destructive/20 bg-destructive-soft px-3 py-1.5 text-[12px] text-destructive">
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ error }}
        </div>
        <div class="mb-2 flex flex-wrap items-center gap-3 text-xs">
          <button class="text-primary" :disabled="memoryBusy || streaming" @click="openMemory">个人记忆</button>
          <label class="flex items-center gap-1">
            <input v-model="useMemory" type="checkbox" :disabled="streaming" /> 使用记忆
          </label>
          <span role="status" class="text-muted-foreground">{{ memoryStatus }}</span>
        </div>
        <div v-if="editingMemory" class="mb-3 max-h-[40vh] space-y-2 overflow-y-auto text-xs">
          <p>跨会话保存。启用时会随问题发给所选模型，请勿填写证件号等敏感信息。关闭后，当前会话仍保留历史消息。</p>
          <label class="flex items-center gap-2 font-medium">
            <input type="checkbox" :checked="automatic" :disabled="memoryBusy || streaming"
              @change="changeAuto()" /> 自动记忆
          </label>
          <p class="text-muted-foreground">从新提问中识别地区、身份（30 天）和回答偏好（90 天）。关闭后暂停学习和召回，已存条目仍可删除。</p>
          <div v-for="item in learnedItems" :key="item.key" class="flex items-center gap-2 rounded bg-muted p-2">
            <span class="flex-1">{{ item.text }}</span>
            <span>{{ new Date(item.expires * 1000).toLocaleDateString() }} 到期</span>
            <button class="text-destructive" :disabled="memoryBusy || streaming" @click="changeAuto(item.key)">遗忘</button>
          </div>
          <p class="font-medium">手动记忆 · 长期保留</p>
          <textarea v-model="draft" class="input w-full" rows="3" maxlength="800" aria-label="个人记忆"
            placeholder="例如：我在重庆，常以劳动者身份咨询。请先说结论，再列所需材料。" />
          <div class="flex items-center gap-4">
            <button class="text-primary" :disabled="memoryBusy || streaming || !draft.trim()" @click="updateMemory(false)">保存</button>
            <button class="text-destructive" :disabled="memoryBusy || streaming" @click="updateMemory(true)">清空全部</button>
            <button :disabled="memoryBusy" @click="editingMemory = false; draft = ''">关闭</button>
          </div>
        </div>
        <div v-if="chatModels.length" class="mb-2">
          <select v-model="modelId" class="input w-auto max-w-full" aria-label="选择问答模型" :disabled="streaming">
            <option value="">默认模型</option>
            <option v-for="model in chatModels" :key="model.id" :value="model.id">{{ model.name }}</option>
          </select>
        </div>
        <div class="flex items-end gap-2">
          <textarea
            v-model="question"
            class="textarea max-h-32 min-h-[44px] flex-1 resize-none"
            rows="2"
            placeholder="请输入法律问题，例如：向人民法院请求保护民事权利的诉讼时效期间是多长？"
            @keydown.enter.exact.prevent="ask"
          />
          <button class="btn h-11 px-4" :class="streaming ? 'btn-outline' : 'btn-primary'" :disabled="!canAsk" @click="ask">
            <Square v-if="streaming" class="h-3.5 w-3.5" />
            <Send v-else class="h-3.5 w-3.5" />
            {{ streaming ? '停止' : '提问' }}
          </button>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  AlertCircle,
  ChevronDown,
  Loader2,
  MessageSquare,
  Plus,
  Quote,
  RotateCw,
  Scale,
  Search,
  Send,
  Sparkles,
  Square,
  ThumbsDown,
  ThumbsUp,
  Trash2,
} from 'lucide-vue-next'
import { api, streamChat } from '../store'
import { renderMarkdown } from '../utils/markdown'

const kbs = ref([])
const chatModels = ref([])
const useMemory = ref(true)
const memoryBusy = ref(false)
const editingMemory = ref(false)
const automatic = ref(false)
const learnedItems = ref([])

async function changeAuto(key) {
  memoryBusy.value = true
  try {
    if (key) {
      await api.forgetMemory(key)
      learnedItems.value = learnedItems.value.filter(item => item.key !== key)
      memoryStatus.value = '已遗忘，已有对话记录保留'
    } else {
      await api.setAutomatic(!automatic.value)
      automatic.value = !automatic.value
      memoryStatus.value = automatic.value ? '已开启自动记忆' : '已暂停自动记忆'
    }
  } catch {
    memoryStatus.value = '未能确认更新结果，请重新打开个人记忆'
  } finally {
    memoryBusy.value = false
  }
}

const draft = ref('')
const memoryStatus = ref('')

async function openMemory() {
  memoryBusy.value = true
  try {
    const data = await api.readMemory()
    if (!data.enabled) {
      memoryStatus.value = '尚未配置 OpenViking'
      return
    }
    automatic.value = data.automatic
    learnedItems.value = data.items || []
    draft.value = data.content
    editingMemory.value = true
    memoryStatus.value = ''
  } catch {
    memoryStatus.value = '暂时无法读取记忆'
  } finally {
    memoryBusy.value = false
  }
}

async function updateMemory(clear) {
  if (clear && !window.confirm('清空全部手动和自动记忆并关闭自动记忆？已有聊天记录会保留。')) return
  memoryBusy.value = true
  try {
    await api.saveMemory(clear ? '' : draft.value.trim())
    editingMemory.value = false
    draft.value = ''
    memoryStatus.value = clear ? '记忆已清空' : '记忆已保存'
  } catch {
    memoryStatus.value = '未能确认保存结果，请重新读取'
  } finally {
    memoryBusy.value = false
  }
}

const modelId = ref('')
const sessions = ref([])
const messages = ref([])
const kbId = ref('')
const sessionId = ref('')
// 当前会话所属的知识库：用于判断「切换知识库后不能再往旧会话发」
const sessionKbId = ref('')
const question = ref('')
const streaming = ref(false)
const error = ref('')
const msgBox = ref(null)
let controller = null
// ---------------- 匀速播放（打字机效果） ----------------
// 关键：模型出字速率（可达 140+ 字/秒）远快于播放速率，若流一结束就把缓冲 flush，
// 积压部分会「唰」一下全出来。因此流结束时只标记 finished，让剩余内容按节奏播完。
const TICK_MS = 30
const drainers = new Map()  // message -> intervalId
let activeDrain = null      // 当前正在播放的消息（用于释放输入态）

// 正文里的（第X条）替换成 IMA 风格的上标角标，序号 = 引用在列表中的位置
// 两种引用写法都要能识别：
//   ① 括号式：（第二十条）  → 整体替换为角标
//   ② 带法律名：《刑法》第二十条 → 保留法律名，后面追加角标
const ARTICLE_IN_TEXT =
  /([（(]\s*(第[一二三四五六七八九十百千零〇两\d]+条)\s*[）)])|(《[^》]{2,40}》\s*(第[一二三四五六七八九十百千零〇两\d]+条))/g

// 引用列表按「正文首次出现位置」排序：citation 事件来自检索结果，顺序与答案无关，
// 不重排的话角标会出现 4 在 3 前面这种读起来很别扭的编号
function orderedCites(m) {
  const cites = m.citations || []
  if (cites.length < 2) return cites
  // 排序依据取「已播放 + 待播放」的完整正文：done 到达时正文可能还在打字机播放中，
  // 只看 m.content 会找不到尚未播出的条号（pos 退化成 MAX_SAFE_INTEGER），角标编号会来回跳。
  const text = (m.content || '') + (m.buffer || '')
  const pos = (art) => {
    const i = text.indexOf(art || '')
    return i < 0 ? Number.MAX_SAFE_INTEGER : i
  }
  return cites
    .map((c, i) => ({ c, i }))
    .sort((a, b) => pos(a.c.article_no) - pos(b.c.article_no) || a.i - b.i)
    .map((x) => x.c)
}

function renderAnswer(m) {
  const html = renderMarkdown(m.content)
  const cites = orderedCites(m)
  if (!cites.length) return html
  const byArticle = new Map()
  cites.forEach((c, i) => {
    if (c.article_no) byArticle.set(String(c.article_no).replace(/\s/g, ''), i + 1)
  })
  return html.replace(ARTICLE_IN_TEXT, (full, paren, artParen, named, artNamed) => {
    const art = artParen || artNamed
    const n = byArticle.get(String(art).replace(/\s/g, ''))
    if (!n) return full
    // 括号式：整体换成角标；带法律名式：保留「《刑法》第二十条」再追加角标
    return artParen ? `<sup class="cite-ref">${n}</sup>` : `${full}<sup class="cite-ref">${n}</sup>`
  })
}

// 有会话、或至少选了知识库（可在发送时自动建会话）就能提问
const canAsk = computed(() => !!(sessionId.value || kbId.value) && !!question.value.trim())

function startDrain(m) {
  stopDrain(m, true)
  m.finished = false
  activeDrain = m
  const id = setInterval(() => {
    if (m.buffer) {
      // 自适应步长：短答案细粒度播放（看得出流式），长答案快速追上不拖沓
      const step = m.buffer.length > 160 ? 10 : m.buffer.length > 80 ? 4 : m.buffer.length > 40 ? 2 : 1
      m.content += m.buffer.slice(0, step)
      m.buffer = m.buffer.slice(step)
    } else if (m.finished) {
      clearInterval(id)
      if (drainers.get(m) === id) drainers.delete(m)
      m.streaming = false
      if (activeDrain === m) {
        activeDrain = null
        streaming.value = false
      }
      return
    }
    scrollBottom()
  }, TICK_MS)
  drainers.set(m, id)
}

/** 结束播放。flush=true 立即吐出剩余（打断/出错/卸载用）；false 表示流已结束，按节奏播完。 */
function stopDrain(m, flush = true) {
  const id = drainers.get(m)
  if (id) {
    clearInterval(id)
    drainers.delete(m)
  }
  if (flush && m.buffer) {
    m.content += m.buffer
    m.buffer = ''
  }
}

/** 流正常结束：标记完成，由播放器把剩余内容匀速播完（不要立即 flush）。 */
function finishDrain(m) {
  m.finished = true
}

async function loadKbs() {
  kbs.value = await api.listKbs()
  if (!kbId.value && kbs.value.length) kbId.value = kbs.value[0].id
}

async function loadSessions() {
  sessions.value = await api.listSessions()
}

async function newSession() {
  if (!kbId.value) return
  const s = await api.createSession(kbId.value, '新会话')
  sessions.value.unshift(s)
  sessionId.value = s.id
  sessionKbId.value = s.kb_id || kbId.value
  messages.value = []
}

async function openSession(s) {
  sessionId.value = s.id
  sessionKbId.value = s.kb_id
  kbId.value = s.kb_id
  const rows = await api.listMessages(s.id)
  messages.value = rows.map((m) => ({
    role: m.role,
    content: m.content,
    citations: (m.citations || []).map((c) => ({ ...c, open: false })),
    showCites: false,
    messageId: m.id,
    rating: m.rating ?? null,   // 回显已提交的反馈，避免重复投票
    latency: m.latency_ms,
  }))
  scrollBottom()
}

async function removeSession(s) {
  await api.deleteSession(s.id)
  if (sessionId.value === s.id) {
    sessionId.value = ''
    sessionKbId.value = ''
    messages.value = []
  }
  await loadSessions()
}

async function ask() {
  if (streaming.value) {
    controller?.abort()
    stopDrain(activeDrain, true)   // 用户主动停止：立即吐出，不再逐字播
    activeDrain = null
    streaming.value = false
    return
  }
  const q = question.value.trim()
  if (!q) return
  // 首屏没有会话（或切换了知识库）时自动开一个：用户不该被迫先点「新建会话」才能提问
  if (!sessionId.value || sessionKbId.value !== kbId.value) {
    if (!kbId.value) {
      error.value = '请先选择知识库'
      return
    }
    try {
      await newSession()
    } catch (e) {
      error.value = e.message || '创建会话失败'
      return
    }
    if (!sessionId.value) return
  }
  error.value = ''
  question.value = ''
  messages.value.push({ role: 'user', content: q })
  await runAsk(q)
}

/**
 * 发起一次问答，把结果流式填进一条新的 assistant 消息。
 * 从 send() 抽出：重新生成复用同一条链路，只是带 bypass_cache 跳过缓存。
 */
async function runAsk(q, { bypassCache = false, replaceIndex = -1 } = {}) {
  const assistant = {
    role: 'assistant',
    content: '',   // 已播放（界面显示）的文本
    buffer: '',    // 已收到但还没播放的增量
    citations: [],
    showCites: false,   // IMA 风格：引用列表默认折叠
    retrieval: null,    // 检索过程（候选/重排/通过阈值）
    retrievalOpen: false,
    streaming: true,
    question: q,        // 重新生成要用回原问题
  }
  // replaceIndex >= 0 表示就地替换旧答案（重新生成），否则追加新消息
  if (replaceIndex >= 0) messages.value.splice(replaceIndex, 1, assistant)
  else messages.value.push(assistant)
  streaming.value = true
  controller = new AbortController()
  startDrain(assistant)

  try {
    memoryStatus.value = useMemory.value ? '' : '本次不读取记忆'
    await streamChat(
      {
        session_id: sessionId.value,
        question: q,
        bypass_cache: bypassCache,
        use_memory: useMemory.value,
        model_config_id: modelId.value || null,
      },
      (event, data) => {
        if (event === 'memory') {
          memoryStatus.value = { partial: '仅载入手动记忆', loaded: '已读取记忆', empty: '暂无记忆', unavailable: '记忆暂不可用，本次仅使用常规问答' }[data.status]
          if (data.learned && editingMemory.value) {
            api.readMemory().then(result => { learnedItems.value = result.items || [] })
              .catch(() => { memoryStatus.value = '请重新打开个人记忆查看最新条目' })
          }
          if (data.learned) memoryStatus.value += ' · 更新 ' + data.learned + ' 条'
          if (data.matched) memoryStatus.value += ' · 召回 ' + data.matched + ' 条'
          if (data.degraded) memoryStatus.value += ' · 语义服务暂不可用'
        } else if (event === 'retrieval') {
          assistant.retrieval = {
            candidates: data.candidates ?? 0,
            reranked: data.reranked ?? 0,
            passed: data.passed ?? 0,
            cached: !!data.cached,
            items: data.items || [],
          }
        } else if (event === 'message') {
          // 只进缓冲区，由 startDrain 匀速播放 —— 短答案（<1s 生成完）也能看出流式效果
          assistant.buffer += data.delta || ''
        } else if (event === 'citation') {
          assistant.citations = (data.citations || []).map((c) => ({ ...c, open: false }))
        } else if (event === 'done') {
          assistant.latency = data.latency_ms
          assistant.cached = !!data.cached   // 命中问答缓存（毫秒级返回）
          // 后端在 done 前已落库，把 message_id 交给前端，反馈按钮才有得提交
          if (data.message_id) assistant.messageId = data.message_id
          if (data.refused) assistant.buffer = assistant.buffer || '（未检索到相关内容）'
          // 收敛引用列表：citation 事件发的是「检索到的候选」，done 里才是「正文实际引用的条文」。
          // 模型通常只复述部分条号，不收敛就会出现「正文 2 个角标、列表 8 条」的矛盾。
          // 一条都没匹配上时保留候选——此时没有「实际引用」可言，保留来源供人工核验（后端会附提示语）。
          if (Array.isArray(data.citations) && data.citations.length) {
            assistant.citations = data.citations.map((c) => ({ ...c, open: false }))
          }
        } else if (event === 'error') {
          error.value = data.message || '生成失败'
        }
        scrollBottom()
      },
      controller.signal,
    )
  } catch (e) {
    if (e.name !== 'AbortError') error.value = e.message
  } finally {
    // 流已结束：不立即 flush，让剩余内容按打字机节奏播完（streaming 由播放器自行释放）
    finishDrain(assistant)
    await loadSessions()
  }
}

/** 取这条答案对应的问题：新消息自带 question；历史消息（从库加载）往前找最近的用户提问。 */
function questionOf(m) {
  if (m.question) return m.question
  const i = messages.value.indexOf(m)
  for (let j = i - 1; j >= 0; j--) {
    if (messages.value[j].role === 'user') return messages.value[j].content
  }
  return ''
}

/**
 * 重新生成：用同一个问题重跑一次，跳过问答缓存。
 * 缓存键包含问题原文，不 bypass 的话同一问题必然命中同一答案、重问也没用。
 * 就地替换当前答案，不在对话里留下两遍同样的问题。
 */
async function regenerate(m) {
  if (streaming.value) return
  const idx = messages.value.indexOf(m)
  const q = questionOf(m)
  if (idx < 0 || !q) return
  error.value = ''
  await runAsk(q, { bypassCache: true, replaceIndex: idx })
}

async function rate(m, rating) {
  if (!m.messageId) return
  try {
    await api.feedback(m.messageId, { rating, comment: '' })
    m.rating = rating          // 标记已反馈，按钮高亮（否则用户点了看不到任何变化）
    error.value = ''
  } catch (e) {
    error.value = e.message || '反馈提交失败'
  }
}

function scrollBottom() {
  nextTick(() => {
    if (msgBox.value) msgBox.value.scrollTop = msgBox.value.scrollHeight
  })
}

onMounted(async () => {
  await Promise.all([
    loadKbs(),
    loadSessions(),
    api.listChatModels()
      .then((models) => { chatModels.value = models })
      .catch(() => { error.value = '模型列表加载失败，可继续使用默认模型。' }),
  ])
})

onBeforeUnmount(() => {
  controller?.abort()
  drainers.forEach((id) => clearInterval(id))
  drainers.clear()
})</script>
