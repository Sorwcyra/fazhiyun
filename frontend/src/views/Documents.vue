<template>
  <div class="mx-auto max-w-5xl space-y-4">
    <!-- 导入区 -->
    <div class="card card-pad">
      <div class="mb-4 grid gap-4 sm:grid-cols-2">
        <div>
          <label class="label">目标知识库</label>
          <select v-model="kbId" class="input">
            <option value="">请选择知识库…</option>
            <option v-for="kb in kbs" :key="kb.id" :value="kb.id">{{ kb.name }}</option>
          </select>
        </div>
        <div>
          <label class="label">文档标题（可选）</label>
          <input v-model="title" class="input" placeholder="默认取文件名或网页标题" />
        </div>
      </div>

      <div class="grid gap-4 sm:grid-cols-2">
        <!-- 文件上传 -->
        <div
          class="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border bg-subtle px-4 py-7 transition-colors hover:border-primary/40 hover:bg-primary-soft/40"
          :class="{ 'opacity-50 pointer-events-none': !kbId }"
          @click="pickFile"
          @dragover.prevent
          @drop.prevent="onDrop"
        >
          <UploadCloud class="h-7 w-7 text-muted-foreground" :stroke-width="1.7" />
          <div class="text-center">
            <p class="text-[13px] font-medium text-foreground">
              {{ file ? file.name : '点击或拖拽文件到此处' }}
            </p>
            <p class="mt-0.5 text-[12px] text-muted-foreground">PDF / HTML / Markdown / TXT，单文件 ≤ 50MB</p>
          </div>
          <input ref="fileInput" type="file" class="hidden" accept=".pdf,.html,.htm,.md,.markdown,.txt" @change="onFile" />
        </div>

        <!-- 网页导入 -->
        <div class="flex flex-col justify-between rounded-lg border border-border bg-subtle px-4 py-4">
          <div>
            <div class="mb-2 flex items-center gap-2 text-[13px] font-medium text-foreground">
              <Link2 class="h-4 w-4 text-muted-foreground" :stroke-width="1.9" /> 从网页导入
            </div>
            <input v-model="url" class="input" placeholder="https://…（法规条文页面等）" />
          </div>
          <button class="btn btn-outline mt-3 w-full" :disabled="!kbId || !url.trim()" @click="importUrl">
            <Globe class="h-3.5 w-3.5" /> 抓取并入库
          </button>
        </div>
      </div>

      <div class="mt-4 flex items-center justify-between">
        <p class="text-[12px] text-muted-foreground">
          上传后异步执行：解析 → 法律语义切块 → BGE 向量化 → Qdrant 入库
        </p>
        <button class="btn btn-primary" :disabled="!kbId || !file || uploading" @click="upload">
          <Loader2 v-if="uploading" class="h-3.5 w-3.5 animate-spin" />
          <Upload v-else class="h-3.5 w-3.5" />
          {{ uploading ? '上传中…' : '上传并处理' }}
        </button>
      </div>
    </div>

    <div v-if="notice" class="flex items-center gap-2 rounded-md border border-primary/20 bg-primary-soft px-3 py-2 text-[12.5px] text-primary">
      <CheckCircle2 class="h-4 w-4 shrink-0" /> {{ notice }}
    </div>

    <!-- 文档列表 -->
    <div class="card overflow-hidden">
      <div class="card-head">
        <span class="card-title">文档列表</span>
        <input v-model.trim="search" class="input max-w-xs" maxlength="256" placeholder="按法规名称搜索，回车确认"
          @keyup.enter="changePage(0)" />
        <button class="btn btn-ghost btn-sm" :disabled="!page" @click="changePage(page - 1)">上一页</button>
        <span class="text-xs">第 {{ page + 1 }} 页</span>
        <button class="btn btn-ghost btn-sm" :disabled="!hasNext" @click="changePage(page + 1)">下一页</button>
        <button class="btn btn-ghost btn-sm" @click="load">
          <RefreshCw class="h-3.5 w-3.5" /> 刷新
        </button>
      </div>
      <table class="table table-fixed">
        <thead>
          <tr>
            <th>标题</th>
            <th class="w-[9%]">来源</th>
            <th class="w-[13%]">状态</th>
            <th class="w-[8%]">知识块</th>
            <th class="w-[11%]">解析质量</th>
            <th class="w-[16%] text-right">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="doc in docs" :key="doc.id">
            <td>
              <div class="flex items-start gap-2">
                <FileText class="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" :stroke-width="1.8" />
                <div class="min-w-0">
                  <div class="truncate font-medium text-foreground">{{ doc.title }}</div>
                  <div v-if="doc.error" class="mt-0.5 text-[12px] text-destructive">{{ doc.error }}</div>
                </div>
              </div>
            </td>
            <td class="text-muted-foreground">{{ doc.source_type === 'url' ? '网页' : '文件' }}</td>
            <td>
              <span class="badge" :class="statusMeta(doc.status).cls">
                <Loader2 v-if="statusMeta(doc.status).spin" class="h-3 w-3 animate-spin" />
                <component v-else :is="statusMeta(doc.status).icon" class="h-3 w-3" />
                {{ statusMeta(doc.status).label }}
              </span>
            </td>
            <td class="tabular-nums">{{ doc.chunk_count }}</td>
            <td>
              <span class="badge" :class="doc.quality === 'ok' ? 'badge-neutral' : 'badge-warning'">
                {{ doc.quality === 'ok' ? '结构正常' : '降级切块' }}
              </span>
            </td>
            <td>
              <div class="flex items-center justify-end gap-1">
                <button
                  class="btn btn-ghost btn-sm"
                  title="查看该文档的知识块"
                  @click="$router.push({ path: '/chunks', query: { kb: doc.kb_id, doc: doc.id } })"
                >
                  <Blocks class="h-3.5 w-3.5" /> 知识块
                </button>
                <button class="btn btn-ghost btn-icon" title="重新处理" @click="reprocess(doc)">
                  <RotateCw class="h-3.5 w-3.5" />
                </button>
                <button class="btn btn-ghost btn-icon text-destructive hover:bg-destructive-soft" title="删除" @click="remove(doc)">
                  <Trash2 class="h-3.5 w-3.5" />
                </button>
              </div>
            </td>
          </tr>
          <tr v-if="!docs.length">
            <td colspan="6">
              <div class="empty">
                <FileUp class="h-7 w-7 opacity-40" />
                <p>{{ kbId ? '该知识库还没有文档' : '请先选择知识库' }}</p>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import {
  Blocks,
  CheckCircle2,
  CircleDashed,
  FileText,
  FileUp,
  Globe,
  Link2,
  Loader2,
  RefreshCw,
  RotateCw,
  Trash2,
  TriangleAlert,
  Upload,
  UploadCloud,
} from 'lucide-vue-next'
import { api } from '../store'

const route = useRoute()
const kbs = ref([])
const docs = ref([])
const page = ref(0)
const search = ref('')
const hasNext = ref(false)
let requestId = 0
function changePage(n) {
  page.value = n
  return load()
}
const kbId = ref(route.query.kb || '')
const title = ref('')
const url = ref('')
const file = ref(null)
const fileInput = ref(null)
const uploading = ref(false)
const notice = ref('')
let timer = null

const STATUS_META = {
  indexed: { label: '已入库', cls: 'badge-success', icon: CheckCircle2 },
  failed: { label: '失败', cls: 'badge-danger', icon: TriangleAlert },
  uploaded: { label: '已上传', cls: 'badge-neutral', icon: CircleDashed },
  parsing: { label: '解析中', cls: 'badge-primary', spin: true },
  parsed: { label: '已解析', cls: 'badge-primary', spin: true },
  chunking: { label: '切块中', cls: 'badge-primary', spin: true },
  embedding: { label: '向量化中', cls: 'badge-primary', spin: true },
}
function statusMeta(s) {
  return STATUS_META[s] || { label: s, cls: 'badge-neutral', icon: CircleDashed }
}

function pickFile() {
  fileInput.value?.click()
}
function onFile(e) {
  file.value = e.target.files?.[0] || null
}
function onDrop(e) {
  if (!kbId.value) return
  file.value = e.dataTransfer.files?.[0] || null
}

async function load() {
  const id = ++requestId
  if (!kbId.value) {
    docs.value = []
    hasNext.value = false
    return
  }
  const rows = await api.listDocuments(kbId.value, null, { title: search.value, offset: page.value * 50, limit: 51 })
  if (id !== requestId) return
  hasNext.value = rows.length > 50
  docs.value = rows.slice(0, 50)
}

async function upload() {
  uploading.value = true
  notice.value = ''
  try {
    await api.uploadDocument(kbId.value, file.value, title.value)
    file.value = null
    if (fileInput.value) fileInput.value.value = ''
    notice.value = '已受理上传，正在异步处理…'
    await load()
  } finally {
    uploading.value = false
  }
}

async function importUrl() {
  notice.value = ''
  await api.importFromUrl(kbId.value, url.value, title.value)
  url.value = ''
  notice.value = '已受理网页导入，正在抓取并处理…'
  await load()
}

async function reprocess(doc) {
  await api.reprocess(doc.id)
  notice.value = `已重新投递：${doc.title}`
  await load()
}

async function remove(doc) {
  try {
    await api.deleteDocument(doc.id)
    notice.value = '已删除（含级联清理）'
    await load()
  } catch (e) {
    notice.value = `删除失败：${e.message || e}`
  }
}

watch(kbId, () => {
  search.value = ''
  changePage(0)
})

onMounted(async () => {
  kbs.value = await api.listKbs()
  await load()
  timer = setInterval(() => {
    if (docs.value.some(doc => !['indexed', 'failed'].includes(doc.status))) load()
  }, 5000)
})
onBeforeUnmount(() => clearInterval(timer))
</script>
