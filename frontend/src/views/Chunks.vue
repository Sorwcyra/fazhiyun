<template>
  <div class="mx-auto max-w-5xl space-y-4">
    <!-- 工具栏 -->
    <div class="card card-pad">
      <div class="grid gap-3 sm:grid-cols-[1fr_1fr_1.2fr_auto]">
        <select v-model="kbId" class="input">
          <option value="">请选择知识库…</option>
          <option v-for="kb in kbs" :key="kb.id" :value="kb.id">{{ kb.name }}</option>
        </select>
        <div>
          <input v-model.trim="docFilter" class="input mb-1" placeholder="按法规名称筛选，回车确认" maxlength="256"
            @keyup.enter="docId = ''; loadDocs()" />
          <select v-model="docId" class="input">
          <option value="">全部文档</option>
          <option v-for="d in docs" :key="d.id" :value="d.id">{{ d.title }}</option>
          </select>
          <small v-if="docs.length === 100">显示前 100 份，请按名称缩小范围</small>
        </div>
        <div class="relative">
          <Search class="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input v-model="keyword" class="input pl-8" placeholder="按内容关键词过滤，回车搜索" @keyup.enter="load" />
        </div>
        <button class="btn btn-outline" :disabled="!kbId" @click="load">
          <RefreshCw class="h-3.5 w-3.5" /> 刷新
        </button>
      </div>
      <p class="mt-3 flex items-center gap-1.5 text-[12px] text-muted-foreground">
        <Info class="h-3.5 w-3.5 shrink-0" />
        切块以条款为基本单元；编辑正文保存后系统会<b class="font-medium text-foreground">立即重新向量化</b>，检索结果同步生效。
      </p>
    </div>

    <div v-if="notice" class="flex items-center gap-2 rounded-md border border-primary/20 bg-primary-soft px-3 py-2 text-[12.5px] text-primary">
      <CheckCircle2 class="h-4 w-4 shrink-0" /> {{ notice }}
    </div>
    <div v-if="error" class="flex items-center gap-2 rounded-md border border-destructive/20 bg-destructive-soft px-3 py-2 text-[12.5px] text-destructive">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ error }}
    </div>

    <div v-if="!kbId" class="card">
      <div class="empty"><Blocks class="h-7 w-7 opacity-40" /><p>请先选择知识库</p></div>
    </div>
    <div v-else-if="!chunks.length" class="card">
      <div class="empty"><Blocks class="h-7 w-7 opacity-40" /><p>暂无知识块（文档可能还在处理中）</p></div>
    </div>

    <template v-else>
      <p class="text-[12.5px] text-muted-foreground">
        共 <span class="font-medium text-foreground">{{ chunks.length }}</span> 个知识块
      </p>

      <div v-for="c in chunks" :key="c.id" class="card overflow-hidden">
        <!-- 块头 -->
        <div class="flex flex-wrap items-center gap-2 border-b border-border bg-subtle px-4 py-2.5">
          <span class="badge badge-primary">#{{ c.seq + 1 }}</span>
          <span v-if="c.article_no" class="badge badge-neutral">{{ c.article_no }}</span>
          <span class="badge" :class="c.quality === 'ok' ? 'badge-neutral' : 'badge-warning'">
            {{ c.quality === 'ok' ? '结构正常' : '降级切块' }}
          </span>
          <span v-if="c.edited" class="badge badge-warning"><Pencil class="h-3 w-3" /> 已编辑</span>
          <span class="ml-auto truncate text-[12px] text-muted-foreground">
            {{ c.doc_title }}<template v-if="c.heading_path"> · {{ c.heading_path }}</template
            ><template v-if="c.page_no"> · 第{{ c.page_no }}页</template>
          </span>
        </div>

        <!-- 块体 -->
        <div class="space-y-3 p-4">
          <div class="grid gap-3 sm:grid-cols-[220px_1fr]">
            <div>
              <label class="label">条款编号</label>
              <input v-model="c.article_no" class="input" placeholder="如 第一百八十八条" />
            </div>
            <div>
              <label class="label">标题层级路径</label>
              <input v-model="c.heading_path" class="input" placeholder="如 第一编 总则 / 第九章 诉讼时效" />
            </div>
          </div>
          <div>
            <label class="label">正文</label>
            <textarea
              v-model="c.content"
              class="textarea"
              style="font-family: 'SimSun', '宋体', serif; line-height: 1.8"
              rows="5"
            />
          </div>
        </div>

        <!-- 块操作 -->
        <div class="flex items-center gap-2 border-t border-border bg-subtle px-4 py-2.5">
          <button class="btn btn-primary btn-sm" :disabled="saving === c.id" @click="save(c)">
            <Loader2 v-if="saving === c.id" class="h-3.5 w-3.5 animate-spin" />
            <Save v-else class="h-3.5 w-3.5" />
            {{ saving === c.id ? '保存中…' : '保存并重新向量化' }}
          </button>
          <button class="btn btn-outline btn-sm" @click="reset(c)">
            <Undo2 class="h-3.5 w-3.5" /> 撤销
          </button>
          <span class="ml-auto text-[12px] tabular-nums text-muted-foreground">{{ c.content.length }} 字</span>
          <button class="btn btn-danger btn-sm" @click="remove(c)">
            <Trash2 class="h-3.5 w-3.5" /> 删除
          </button>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import {
  AlertCircle,
  Blocks,
  CheckCircle2,
  Info,
  Loader2,
  Pencil,
  RefreshCw,
  Save,
  Search,
  Trash2,
  Undo2,
} from 'lucide-vue-next'
import { api } from '../store'

const route = useRoute()
const kbs = ref([])
const docs = ref([])
const docFilter = ref('')
const chunks = ref([])
const kbId = ref(route.query.kb || '')
const docId = ref(route.query.doc || '')
const keyword = ref('')
const notice = ref('')
const error = ref('')
const saving = ref('')
const original = new Map()

async function load() {
  if (!kbId.value) return
  error.value = ''
  const rows = await api.listChunks(kbId.value, docId.value || undefined, keyword.value || undefined)
  chunks.value = rows
  original.clear()
  rows.forEach((c) =>
    original.set(c.id, { content: c.content, heading_path: c.heading_path, article_no: c.article_no }),
  )
}

async function loadDocs() {
  const id = kbId.value
  const title = docFilter.value
  const result = id ? await api.listDocuments(id, null, { title, limit: 100 }) : []
  if (id !== kbId.value || title !== docFilter.value) return
  if (docId.value && !result.some(doc => doc.id === docId.value)) {
    const selected = await api.getDocument(docId.value)
    if (id === kbId.value && selected.kb_id === id) result.unshift(selected)
  }
  if (id === kbId.value) docs.value = result
}

async function save(c) {
  saving.value = c.id
  notice.value = ''
  error.value = ''
  try {
    const res = await api.updateChunk(c.id, {
      content: c.content,
      heading_path: c.heading_path,
      article_no: c.article_no,
    })
    notice.value = `#${c.seq + 1} ${res.message}`
    original.set(c.id, { content: c.content, heading_path: c.heading_path, article_no: c.article_no })
    c.edited = true
  } catch (e) {
    error.value = `保存失败：${e.message}`
  } finally {
    saving.value = ''
  }
}

function reset(c) {
  const o = original.get(c.id)
  if (!o) return
  c.content = o.content
  c.heading_path = o.heading_path
  c.article_no = o.article_no
}

async function remove(c) {
  try {
    await api.deleteChunk(c.id)
    notice.value = `已删除 #${c.seq + 1}`
    await load()
  } catch (e) {
    notice.value = `删除失败：${e.message || e}`
  }
}

watch(kbId, async () => {
  docFilter.value = ''
  docId.value = ''
  await loadDocs()
  await load()
})
watch(docId, load)

onMounted(async () => {
  kbs.value = await api.listKbs()
  if (kbId.value) {
    await loadDocs()
    await load()
  }
})
</script>
