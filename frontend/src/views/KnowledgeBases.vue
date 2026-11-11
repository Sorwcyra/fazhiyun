<template>
  <div class="mx-auto max-w-5xl space-y-4">
    <!-- 工具栏 -->
    <div class="flex items-center justify-between gap-3">
      <p class="text-[12.5px] text-muted-foreground">
        共 <span class="font-medium text-foreground">{{ kbs.length }}</span> 个知识库
      </p>
      <div class="flex items-center gap-2">
        <button class="btn btn-outline btn-sm" @click="load">
          <RefreshCw class="h-3.5 w-3.5" /> 刷新
        </button>
        <button class="btn btn-primary btn-sm" @click="openCreate">
          <Plus class="h-3.5 w-3.5" /> 新建知识库
        </button>
      </div>
    </div>

    <div v-if="notice" class="flex items-center gap-2 rounded-md border border-primary/20 bg-primary-soft px-3 py-2 text-[12.5px] text-primary">
      <CheckCircle2 class="h-4 w-4 shrink-0" /> {{ notice }}
    </div>

    <!-- 列表 -->
    <div class="card overflow-hidden">
      <table class="table">
        <thead>
          <tr>
            <th class="w-[26%]">名称</th>
            <th>描述</th>
            <th class="w-[10%]">可见性</th>
            <th class="w-[10%]">状态</th>
            <th class="w-[15%] text-right">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="kb in kbs" :key="kb.id">
            <td>
              <div class="flex items-center gap-2">
                <Library class="h-4 w-4 shrink-0 text-muted-foreground" :stroke-width="1.9" />
                <span class="font-medium text-foreground">{{ kb.name }}</span>
              </div>
            </td>
            <td class="text-muted-foreground">{{ kb.description || '—' }}</td>
            <td>
              <span class="badge" :class="kb.visibility === 'shared' ? 'badge-primary' : 'badge-neutral'">
                {{ kb.visibility === 'shared' ? '共享' : '私有' }}
              </span>
            </td>
            <td>
              <span class="badge" :class="kb.status === 'active' ? 'badge-success' : 'badge-warning'">
                {{ kb.status === 'active' ? '可用' : '维护中' }}
              </span>
            </td>
            <td>
              <div class="flex items-center justify-end gap-1">
                <button
                  class="btn btn-ghost btn-sm"
                  title="查看切块结果并编辑"
                  @click="$router.push({ path: '/chunks', query: { kb: kb.id } })"
                >
                  <Blocks class="h-3.5 w-3.5" /> 知识块
                </button>
                <button
                  class="btn btn-ghost btn-sm"
                  title="查看文档"
                  @click="$router.push({ path: '/documents', query: { kb: kb.id } })"
                >
                  <FileText class="h-3.5 w-3.5" /> 文档
                </button>
                <button class="btn btn-ghost btn-icon" title="重建索引" @click="reindex(kb)">
                  <RotateCw class="h-3.5 w-3.5" />
                </button>
              </div>
            </td>
          </tr>
          <tr v-if="!kbs.length">
            <td colspan="5">
              <div class="empty">
                <Library class="h-7 w-7 opacity-40" />
                <p>还没有知识库</p>
                <button class="btn btn-outline btn-sm mt-1" @click="openCreate">
                  <Plus class="h-3.5 w-3.5" /> 创建第一个
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 新建知识库 -->
    <Modal v-model="showCreate" title="新建知识库" description="用于归集同类法律知识文档（如民法典与司法解释）">
      <div class="space-y-4">
        <div>
          <label class="label">名称 <span class="text-destructive">*</span></label>
          <input v-model="form.name" class="input" placeholder="如：民法典与司法解释" @keyup.enter="create" />
        </div>
        <div>
          <label class="label">描述</label>
          <textarea v-model="form.description" class="textarea" rows="2" placeholder="选填，便于团队识别用途" />
        </div>
        <div>
          <label class="label">可见性</label>
          <div class="flex gap-2">
            <button
              v-for="opt in visibilityOptions"
              :key="opt.value"
              type="button"
              class="btn flex-1"
              :class="form.visibility === opt.value ? 'btn-primary' : 'btn-outline'"
              @click="form.visibility = opt.value"
            >
              <component :is="opt.icon" class="h-3.5 w-3.5" /> {{ opt.label }}
            </button>
          </div>
          <p class="mt-1.5 text-[12px] text-muted-foreground">
            {{ form.visibility === 'shared' ? '共享：所有登录用户可检索' : '私有：仅自己与管理员可见' }}
          </p>
        </div>
      </div>
      <template #footer>
        <button class="btn btn-outline" @click="showCreate = false">取消</button>
        <button class="btn btn-primary" :disabled="!form.name.trim() || creating" @click="create">
          <Loader2 v-if="creating" class="h-3.5 w-3.5 animate-spin" /> 创建
        </button>
      </template>
    </Modal>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import {
  Blocks,
  CheckCircle2,
  FileText,
  Library,
  Loader2,
  Lock,
  Plus,
  RefreshCw,
  RotateCw,
  Users,
} from 'lucide-vue-next'
import Modal from '../components/Modal.vue'
import { api } from '../store'

const kbs = ref([])
const showCreate = ref(false)
const creating = ref(false)
const notice = ref('')
const form = reactive({ name: '', description: '', visibility: 'private' })

const visibilityOptions = [
  { value: 'private', label: '私有', icon: Lock },
  { value: 'shared', label: '共享', icon: Users },
]

async function load() {
  kbs.value = await api.listKbs()
}

function openCreate() {
  form.name = ''
  form.description = ''
  form.visibility = 'private'
  showCreate.value = true
}

async function create() {
  if (!form.name.trim()) return
  creating.value = true
  try {
    await api.createKb({ ...form })
    showCreate.value = false
    notice.value = `已创建知识库「${form.name}」`
    await load()
  } finally {
    creating.value = false
  }
}

async function reindex(kb) {
  const res = await api.reindexKb(kb.id)
  notice.value = `已重建索引：${kb.name}（重新投递 ${res.documents} 份文档）`
  await load()
}

onMounted(load)
</script>
