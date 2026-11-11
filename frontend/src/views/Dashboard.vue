<template>
  <div class="mx-auto max-w-5xl space-y-4">
    <!-- 指标卡 -->
    <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <div v-for="card in cards" :key="card.label" class="card card-pad">
        <div class="flex items-center justify-between">
          <p class="text-[12px] font-medium text-muted-foreground">{{ card.label }}</p>
          <component :is="card.icon" class="h-4 w-4 text-muted-foreground" :stroke-width="1.8" />
        </div>
        <p class="mt-2 text-[24px] font-semibold tabular-nums tracking-tight text-foreground">{{ card.value }}</p>
        <p v-if="card.hint" class="mt-0.5 text-[11.5px] text-muted-foreground">{{ card.hint }}</p>
      </div>
    </div>

    <!-- 组件健康 -->
    <div class="card overflow-hidden">
      <div class="card-head">
        <span class="card-title">组件连通性</span>
        <button class="btn btn-ghost btn-sm" @click="loadHealth">
          <RefreshCw class="h-3.5 w-3.5" /> 重新检测
        </button>
      </div>
      <table class="table">
        <thead>
          <tr>
            <th class="w-[22%]">组件</th>
            <th class="w-[14%]">状态</th>
            <th>说明</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(v, k) in health" :key="k">
            <td class="font-medium text-foreground">{{ componentLabel(k) }}</td>
            <td>
              <span class="badge" :class="v.ok ? 'badge-success' : 'badge-danger'">
                <component :is="v.ok ? CheckCircle2 : XCircle" class="h-3 w-3" />
                {{ v.ok ? '正常' : '异常' }}
              </span>
            </td>
            <td class="text-[12.5px] text-muted-foreground">{{ v.message }}</td>
          </tr>
          <tr v-if="!Object.keys(health).length">
            <td colspan="3"><div class="empty"><Activity class="h-7 w-7 opacity-40" /><p>点击「重新检测」查看组件状态</p></div></td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 问答质量 -->
    <div class="card overflow-hidden">
      <div class="card-head">
        <span class="card-title">问答质量</span>
        <div class="flex items-center gap-1">
          <button
            v-for="n in [7, 14, 30]"
            :key="n"
            class="btn btn-sm"
            :class="trendDays === n ? 'btn-primary' : 'btn-ghost'"
            @click="setDays(n)"
          >
            {{ n }}天
          </button>
        </div>
      </div>

      <div class="grid gap-px bg-border sm:grid-cols-3">
        <div class="bg-card px-5 py-4">
          <p class="text-[12px] text-muted-foreground">累计回答</p>
          <p class="mt-1 text-[20px] font-semibold tabular-nums">{{ d.messages_total }}</p>
        </div>
        <div class="bg-card px-5 py-4">
          <p class="text-[12px] text-muted-foreground">拒答率（检索未命中）</p>
          <p class="mt-1 text-[20px] font-semibold tabular-nums">{{ (d.refusal_rate * 100).toFixed(1) }}%</p>
        </div>
        <div class="bg-card px-5 py-4">
          <p class="text-[12px] text-muted-foreground">用户反馈</p>
          <p class="mt-1 flex items-center gap-3 text-[20px] font-semibold tabular-nums">
            <span class="flex items-center gap-1 text-success"><ThumbsUp class="h-4 w-4" />{{ d.feedback_positive }}</span>
            <span class="flex items-center gap-1 text-destructive"><ThumbsDown class="h-4 w-4" />{{ d.feedback_negative }}</span>
          </p>
        </div>
      </div>

      <!-- 明细钻取入口 -->
      <div class="flex flex-wrap items-center gap-2 border-t border-border px-5 py-3">
        <button class="badge badge-danger cursor-pointer hover:opacity-80" @click="openRefusal">
          拒答明细 {{ quality.refusal_total }}
          <ChevronRight class="h-3 w-3" />
        </button>
        <button class="badge cursor-pointer bg-muted hover:opacity-80" @click="openNegative">
          差评明细 {{ quality.negative_total }}
          <ChevronRight class="h-3 w-3" />
        </button>
      </div>

      <!-- 趋势图 -->
      <div class="border-t border-border px-5 py-4">
        <p class="mb-2 text-[12px] text-muted-foreground">近 {{ trendDays }} 天趋势（回答 / 拒答 / 好评 / 差评）</p>
        <div ref="chartRef" class="h-[260px] w-full"></div>
      </div>
    </div>

    <!-- 拒答明细弹窗 -->
    <Modal v-model="showRefusal" title="拒答明细" :description="`检索未命中，共 ${quality.refusals.length} 条（近 ${trendDays} 天）`" width="xl">
      <div v-if="!quality.refusals.length" class="empty py-8">
        <CheckCircle2 class="h-7 w-7 opacity-40 text-success" />
        <p>近 {{ trendDays }} 天没有拒答记录</p>
      </div>
      <div v-else class="space-y-3">
        <div
          v-for="(r, i) in quality.refusals"
          :key="r.message_id"
          class="rounded-lg border border-border bg-subtle/40 p-3"
        >
          <div class="flex items-start gap-2">
            <span class="mt-0.5 shrink-0 rounded bg-destructive/10 px-1.5 py-0.5 text-[10px] font-medium text-destructive">拒答</span>
            <div class="min-w-0 flex-1">
              <p class="text-[13px] font-medium text-foreground">问：{{ r.question || '（无对应提问记录）' }}</p>
              <p class="mt-1 line-clamp-3 text-[12.5px] text-muted-foreground">答：{{ r.answer || '—' }}</p>
              <p class="mt-1.5 text-[11px] text-muted-foreground">
                {{ fmt(r.created_at) }} · 模型 {{ r.model || '未知' }}
              </p>
            </div>
          </div>
        </div>
      </div>
    </Modal>

    <!-- 差评明细弹窗 -->
    <Modal v-model="showNegative" title="差评明细" :description="`用户点踩，共 ${quality.negatives.length} 条（近 ${trendDays} 天）`" width="xl">
      <div v-if="!quality.negatives.length" class="empty py-8">
        <CheckCircle2 class="h-7 w-7 opacity-40 text-success" />
        <p>近 {{ trendDays }} 天没有差评记录</p>
      </div>
      <div v-else class="space-y-3">
        <div
          v-for="(n, i) in quality.negatives"
          :key="n.message_id"
          class="rounded-lg border border-border bg-subtle/40 p-3"
        >
          <div class="flex items-start gap-2">
            <span class="mt-0.5 shrink-0 rounded bg-amber-500/10 px-1.5 py-0.5 text-[10px] font-medium text-amber-600">差评</span>
            <div class="min-w-0 flex-1">
              <p class="text-[13px] font-medium text-foreground">问：{{ n.question || '（无对应提问记录）' }}</p>
              <p class="mt-1 line-clamp-3 text-[12.5px] text-muted-foreground">答：{{ n.answer || '—' }}</p>
              <p v-if="n.comment" class="mt-1 text-[12px] text-amber-700">用户留言：{{ n.comment }}</p>
              <p class="mt-1.5 text-[11px] text-muted-foreground">
                {{ fmt(n.created_at) }} · 模型 {{ n.model || '未知' }}
              </p>
            </div>
          </div>
        </div>
      </div>
    </Modal>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import * as echarts from 'echarts'
import {
  Activity,
  CheckCircle2,
  ChevronRight,
  Database,
  FileText,
  Layers,
  MessageSquare,
  MessagesSquare,
  RefreshCw,
  ThumbsDown,
  ThumbsUp,
  XCircle,
} from 'lucide-vue-next'
import { api } from '../store'
import Modal from '../components/Modal.vue'

const d = ref({
  documents_total: 0,
  documents_indexed: 0,
  documents_failed: 0,
  chunks_total: 0,
  sessions_total: 0,
  messages_total: 0,
  refusal_rate: 0,
  feedback_positive: 0,
  feedback_negative: 0,
})
const health = ref({})

const quality = ref({
  refusals: [],
  negatives: [],
  trend: [],
  refusal_total: 0,
  negative_total: 0,
})
const trendDays = ref(7)
const showRefusal = ref(false)
const showNegative = ref(false)

const chartRef = ref(null)
let chart = null

const cards = computed(() => [
  {
    label: '文档',
    value: `${d.value.documents_indexed}/${d.value.documents_total}`,
    hint: d.value.documents_failed ? `${d.value.documents_failed} 份处理失败` : '已入库 / 总数',
    icon: FileText,
  },
  { label: '知识块', value: d.value.chunks_total, hint: '可检索片段', icon: Layers },
  { label: '会话', value: d.value.sessions_total, hint: '累计问答会话', icon: MessagesSquare },
  { label: '回答', value: d.value.messages_total, hint: '模型生成次数', icon: MessageSquare },
])

const COMPONENTS = {
  embedding: '向量化（BGE Embedding）',
  reranker: '重排（BGE Reranker）',
  qdrant: '向量库（Qdrant）',
  minio: '对象存储（MinIO）',
}
const componentLabel = (k) => COMPONENTS[k] || k

function fmt(iso) {
  if (!iso) return '—'
  return String(iso).replace('T', ' ').slice(0, 16)
}

async function loadHealth() {
  const res = await api.systemHealth()
  health.value = res.components || {}
}

async function loadQuality(days) {
  const res = await api.quality(days)
  quality.value = {
    refusals: res.refusals || [],
    negatives: res.negatives || [],
    trend: res.trend || [],
    refusal_total: res.refusal_total || 0,
    negative_total: res.negative_total || 0,
  }
  await nextTick()
  renderChart()
}

function setDays(n) {
  trendDays.value = n
  loadQuality(n)
}

function openRefusal() {
  showRefusal.value = true
}

function openNegative() {
  showNegative.value = true
}

function renderChart() {
  if (!chartRef.value) return
  if (!chart) chart = echarts.init(chartRef.value)

  const root = getComputedStyle(document.documentElement)
  const muted = root.getPropertyValue('--muted-foreground').trim() || '#6b7280'
  const border = root.getPropertyValue('--border').trim() || '#e5e7eb'

  const trend = quality.value.trend || []
  const x = trend.map((t) => t.date)
  const mk = (name, key, color) => ({
    name,
    type: 'line',
    smooth: true,
    showSymbol: false,
    lineStyle: { width: 2, color },
    itemStyle: { color },
    data: trend.map((t) => t[key]),
  })

  chart.setOption(
    {
      tooltip: { trigger: 'axis' },
      legend: { data: ['回答数', '拒答数', '好评', '差评'], bottom: 0, textStyle: { color: muted } },
      grid: { left: 44, right: 16, top: 16, bottom: 44 },
      xAxis: {
        type: 'category',
        boundaryGap: false,
        data: x,
        axisLabel: {
          color: muted,
          formatter: (val, idx) => {
            // val = "2026-09-19"；首项 + 跨月/跨年显示完整日期，避免只看到 MM-DD 误以为是其它年份
            const mmdd = val.slice(5)
            if (idx === 0) return val
            if (x[idx - 1].slice(0, 7) !== val.slice(0, 7)) return val
            return mmdd
          },
        },
        axisLine: { lineStyle: { color: border } },
      },
      yAxis: {
        type: 'value',
        minInterval: 1,
        axisLabel: { color: muted },
        splitLine: { lineStyle: { color: border, opacity: 0.5 } },
      },
      series: [
        { ...mk('回答数', 'answers', '#6366f1'), areaStyle: { color: '#6366f1', opacity: 0.08 } },
        mk('拒答数', 'refused', '#ef4444'),
        mk('好评', 'positive', '#22c55e'),
        mk('差评', 'negative', '#f59e0b'),
      ],
    },
    true,
  )
  chart.resize()
}

function onResize() {
  chart?.resize()
}

onMounted(async () => {
  window.addEventListener('resize', onResize)
  d.value = await api.dashboard()
  await loadHealth()
  await loadQuality(trendDays.value)
})

onUnmounted(() => {
  window.removeEventListener('resize', onResize)
  chart?.dispose()
  chart = null
})
</script>
