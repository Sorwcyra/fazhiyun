<template>
  <div class="mx-auto max-w-5xl space-y-4">
    <div class="flex items-center justify-between gap-3">
      <p class="text-[12.5px] text-muted-foreground">
        三类模型源统一走 <b class="font-medium text-foreground">OpenAI 兼容协议</b>，切换即时生效；
        API Key 服务端加密存储。
      </p>
      <div class="flex gap-2">
        <button class="btn btn-outline btn-sm" @click="load"><RefreshCw class="h-3.5 w-3.5" /> 刷新</button>
        <button class="btn btn-primary btn-sm" @click="openCreate"><Plus class="h-3.5 w-3.5" /> 新增模型</button>
      </div>
    </div>

    <div v-if="notice" class="flex items-center gap-2 rounded-md border border-primary/20 bg-primary-soft px-3 py-2 text-[12.5px] text-primary">
      <CheckCircle2 class="h-4 w-4 shrink-0" /> {{ notice }}
    </div>

    <div class="card overflow-hidden">
      <table class="table table-fixed">
        <thead>
          <tr>
            <th class="w-[40%]">模型</th>
            <th class="w-[13%]">模型源</th>
            <th class="w-[25%]">Base URL</th>
            <th class="w-[22%] text-right">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="m in models" :key="m.id">
            <td>
              <div class="flex items-center gap-2">
                <span class="h-1.5 w-1.5 shrink-0 rounded-full" :class="m.status === 'active' ? 'bg-success' : 'bg-destructive'" />
                <span class="truncate font-medium text-foreground">{{ m.name }}</span>
                <span v-if="m.is_default" class="badge badge-success shrink-0"><Check class="h-3 w-3" /> 默认</span>
              </div>
              <p class="mt-1 truncate font-mono text-[11.5px] text-muted-foreground" :title="m.model_name">
                {{ m.model_name }}
              </p>
              <p
                v-if="m.last_check_message"
                class="mt-0.5 truncate text-[11px]"
                :class="m.status === 'active' ? 'text-muted-foreground' : 'text-destructive'"
                :title="m.last_check_message"
              >
                {{ m.last_check_message }}
              </p>
            </td>
            <td>
              <span class="badge badge-primary whitespace-nowrap" :title="providerLabel(m.provider)">
                {{ providerShort(m.provider) }}
              </span>
              <p class="mt-1 truncate text-[11px] text-muted-foreground" :title="m.api_key_masked || '未配置 Key'">
                {{ m.api_key_masked ? 'Key 已配置' : '无 Key' }}
              </p>
            </td>
            <td class="truncate text-[12px] text-muted-foreground" :title="m.base_url">{{ m.base_url }}</td>
            <td>
              <div class="flex items-center justify-end gap-0.5">
                <button
                  class="btn btn-ghost btn-icon !h-7 !w-7"
                  :disabled="checking === m.id"
                  title="检测连通性"
                  @click="check(m)"
                >
                  <Loader2 v-if="checking === m.id" class="h-4 w-4 animate-spin" />
                  <Stethoscope v-else class="h-4 w-4" />
                </button>
                <button class="btn btn-ghost btn-icon !h-7 !w-7" title="编辑" @click="openEdit(m)">
                  <Pencil class="h-4 w-4" />
                </button>
                <button class="btn btn-ghost btn-icon !h-7 !w-7" :disabled="m.is_default" title="设为默认" @click="setDefault(m)">
                  <Star class="h-4 w-4" />
                </button>
                <button
                  class="btn btn-ghost btn-icon !h-7 !w-7 text-destructive hover:bg-destructive-soft"
                  :disabled="deleting === m.id"
                  title="删除"
                  @click="remove(m)"
                >
                  <Loader2 v-if="deleting === m.id" class="h-4 w-4 animate-spin" />
                  <Trash2 v-else class="h-4 w-4" />
                </button>
              </div>
            </td>
          </tr>
          <tr v-if="!models.length">
            <td colspan="4">
              <div class="empty"><Cpu class="h-7 w-7 opacity-40" /><p>暂无模型配置</p></div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 新增 / 编辑模型 -->
    <Modal
      v-model="showCreate"
      :title="editingId ? '编辑模型配置' : '新增模型配置'"
      :description="editingId ? '留空的 API Key 表示不修改；保存后立即生效' : '已按模型源预填默认值，改掉 API Key 即可保存'"
      width="lg"
    >
      <div class="space-y-4">
        <div>
          <label class="label">模型源 <span class="text-destructive">*</span></label>
          <div class="grid grid-cols-3 gap-2">
            <button
              v-for="p in providers"
              :key="p.key"
              type="button"
              class="btn flex-col !items-start gap-1 px-3 py-2.5 text-left"
              :class="form.provider === p.key ? 'btn-primary' : 'btn-outline'"
              @click="selectProvider(p.key)"
            >
              <span class="text-[12.5px] font-medium">{{ p.label }}</span>
            </button>
          </div>
          <p class="mt-2 rounded-md bg-muted px-2.5 py-2 text-[11.5px] leading-relaxed text-muted-foreground">
            {{ currentProvider?.hint }}
          </p>
        </div>

        <div class="grid gap-4 sm:grid-cols-2">
          <div>
            <label class="label">配置名称 <span class="text-destructive">*</span></label>
            <input v-model="form.name" class="input" placeholder="如：Agnes 3.0 Flash" />
          </div>
          <div>
            <label class="label">模型名 <span class="text-destructive">*</span></label>
            <input v-model="form.model_name" class="input font-mono" placeholder="如 agnes-3.0-flash" />
          </div>
        </div>

        <div>
          <label class="label">Base URL <span class="text-destructive">*</span></label>
          <input v-model="form.base_url" class="input font-mono" placeholder="https://apihub.agnes-ai.com/v1" />
        </div>

        <div>
          <label class="label">API Key</label>
          <div class="relative">
            <input
              v-model="form.api_key"
              class="input pr-10 font-mono"
              :type="showKey ? 'text' : 'password'"
              :placeholder="keyPlaceholder"
            />
            <button
              type="button"
              class="absolute right-1 top-1/2 -translate-y-1/2 rounded p-1.5 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
              :title="showKey ? '隐藏密码' : '显示密码'"
              @click="showKey = !showKey"
            >
              <EyeOff v-if="showKey" class="h-4 w-4" />
              <Eye v-else class="h-4 w-4" />
            </button>
          </div>
        </div>

        <label class="flex items-center gap-2 text-[13px]">
          <input v-model="form.is_default" type="checkbox" class="h-4 w-4 rounded border-border accent-primary" />
          设为默认模型
        </label>
      </div>
      <template #footer>
        <button class="btn btn-outline" @click="showCreate = false">取消</button>
        <button class="btn btn-primary" :disabled="!canSubmit || creating" @click="save">
          <Loader2 v-if="creating" class="h-3.5 w-3.5 animate-spin" /> 保存
        </button>
      </template>
    </Modal>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { Check, CheckCircle2, Cpu, Eye, EyeOff, Loader2, Pencil, Plus, RefreshCw, Star, Stethoscope, Trash2 } from 'lucide-vue-next'
import Modal from '../components/Modal.vue'
import { api } from '../store'

const models = ref([])
const providers = ref([])
const showCreate = ref(false)
const creating = ref(false)
const checking = ref('')
const deleting = ref('')
const editingId = ref('')     // 非空表示编辑模式
const notice = ref('')
const showKey = ref(false)   // API Key 明文/密文切换
const form = reactive({
  name: '',
  provider: 'ollama',
  base_url: '',
  model_name: '',
  api_key: '',
  temperature: 0.2,
  is_default: false,
})

const currentProvider = computed(() => providers.value.find((p) => p.key === form.provider))
const providerLabel = (key) => providers.value.find((p) => p.key === key)?.label || key
// 表格里空间有限，徽标用短名（全称放 title 悬浮提示）
const PROVIDER_SHORT = { ollama: '本地', cloud: '云端', modelscope: '魔搭' }
const providerShort = (key) => PROVIDER_SHORT[key] || key
const canSubmit = computed(() => form.name.trim() && form.base_url.trim() && form.model_name.trim())

// API Key 提示语按模型源区分：只有本地 Ollama 才能留空
const KEY_PLACEHOLDER = {
  ollama: '本地模型可留空',
  modelscope: '填入魔搭 API Key（必填）',
  cloud: '填入云端厂商 API Key（必填）',
}
const keyPlaceholder = computed(() =>
  editingId.value ? '留空则不修改（当前已加密保存）' : KEY_PLACEHOLDER[form.provider] || '填入 API Key',
)

async function load() {
  models.value = await api.listModels()
}

function openCreate() {
  editingId.value = ''
  showKey.value = false
  Object.assign(form, {
    name: '',
    provider: providers.value[0]?.key || 'ollama',
    base_url: '',
    model_name: '',
    api_key: '',
    temperature: 0.2,
    is_default: models.value.length === 0,
  })
  // 打开就带出当前模型源的一套默认值（切换模型源时会跟着换）
  applyProviderDefaults(form.provider)
  showCreate.value = true
}

function openEdit(m) {
  editingId.value = m.id
  showKey.value = false
  Object.assign(form, {
    name: m.name,
    provider: m.provider,
    base_url: m.base_url,
    model_name: m.model_name,
    api_key: '',              // 留空 = 不修改（后端 exclude_unset 会跳过该字段）
    temperature: m.temperature ?? 0.2,
    is_default: !!m.is_default,
  })
  showCreate.value = true
}

// 三类模型源的默认填充模板：选中即带出一套可直接跑的值，用户只需改 Key
const PROVIDER_DEFAULTS = {
  ollama: {
    name: '本地 Ollama',
    base_url: 'http://localhost:11434/v1',
    model_name: 'qwen2.5:7b',
    api_key: '',   // 留空：Ollama 不校验 Key，提示语会显示「本地模型可留空」
  },
  modelscope: {
    name: '魔搭模型',
    base_url: 'https://api-inference.modelscope.cn/v1',
    // 预填一个魔搭上真实存在的模型 ID，方便先测通；微调模型训练好后替换成自己的 ID
    model_name: 'Qwen/Qwen2.5-7B-Instruct',
    api_key: '',
  },
  cloud: {
    name: '云端模型',
    base_url: 'https://api.siliconflow.cn/v1',
    model_name: 'deepseek-ai/DeepSeek-V4.1-Flash',
    api_key: '',
  },
}

function applyProviderDefaults(key, prevKey) {
  const next = PROVIDER_DEFAULTS[key]
  if (!next) return
  const prev = prevKey ? PROVIDER_DEFAULTS[prevKey] : null
  // 只覆盖「空值」或「上一套默认值」——用户手输的内容不覆盖
  for (const field of ['name', 'base_url', 'model_name', 'api_key']) {
    const untouched = !form[field] || (prev && form[field] === prev[field])
    if (untouched) form[field] = next[field]
  }
}

function selectProvider(key) {
  const prevKey = form.provider
  form.provider = key
  applyProviderDefaults(key, prevKey)
}

async function save() {
  creating.value = true
  try {
    if (editingId.value) {
      const payload = { ...form }
      if (!payload.api_key) delete payload.api_key   // 留空不覆盖已有 Key
      await api.updateModel(editingId.value, payload)
      notice.value = `已保存模型「${form.name}」的修改`
    } else {
      await api.createModel({ ...form })
      notice.value = `已新增模型「${form.name}」，可点「检测」验证连通性`
    }
    showCreate.value = false
    await load()
  } catch (e) {
    notice.value = `保存失败：${e.message || e}`
  } finally {
    creating.value = false
  }
}

async function check(m) {
  checking.value = m.id
  try {
    const res = await api.healthCheck(m.id)
    notice.value = `${m.name}：${res.message}`
    await load()
  } finally {
    checking.value = ''
  }
}

async function setDefault(m) {
  await api.updateModel(m.id, { is_default: true })
  notice.value = `已将「${m.name}」设为默认模型`
  await load()
}

async function remove(m) {
  deleting.value = m.id
  try {
    const res = await api.deleteModel(m.id)
    notice.value = res?.new_default
      ? `已删除「${m.name}」，默认模型已自动切换为「${res.new_default}」`
      : `已删除「${m.name}」`
    await load()
  } catch (e) {
    notice.value = `删除失败：${e.message || e}`
  } finally {
    deleting.value = ''
  }
}

onMounted(async () => {
  const meta = await api.providersMeta()
  providers.value = meta.providers
  form.provider = meta.default_provider
  await load()
})
</script>
