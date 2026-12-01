<script setup lang="ts">
import type { ECharts, EChartsOption } from 'echarts'
import { computed, nextTick, onActivated, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'

import { ApiError, apiRequest } from '../../api/client'
import BaseChart from '../../components/charts/BaseChart.vue'
import type { PolicyNodeCategory, PolicyNodeFeed, PolicyNodeItem } from '../../api/types'
import { formatBeijingDate } from '../../utils/time'

const DAY_MS = 86_400_000
const PAGE_SIZE = 500
const MAX_PAGES = 20
const COLORS = [
  '#1f6f5c',
  '#b45f06',
  '#2f5597',
  '#8e3b46',
  '#6a4c93',
  '#0f766e',
  '#9a6700',
  '#a23e48',
  '#3a6ea5',
  '#5b6c2f',
  '#8a4f7d',
  '#4d6b8a',
] as const

interface ScatterPoint {
  value: [number, string]
  policies: PolicyNodeItem[]
}

const router = useRouter()
const loading = ref(true)
const errorMessage = ref('')
const items = ref<PolicyNodeItem[]>([])
const categories = ref<PolicyNodeCategory[]>([])
const statement = ref('')
const selectedIds = ref<number[]>([])
const focusedNode = ref<PolicyNodeItem | null>(null)
const daySelectionTitle = ref<HTMLElement | null>(null)
const chartCard = ref<HTMLElement | null>(null)
const chartWidth = ref(0)
let chartInstance: ECharts | null = null
let cardObserver: ResizeObserver | null = null
let fetching = false
let loaded = false

const colorById = computed(() => {
  const map = new Map<number, string>()
  categories.value.forEach((category, index) => {
    map.set(category.id, COLORS[index % COLORS.length])
  })
  return map
})
const selectedSet = computed(() => new Set(selectedIds.value))
const selectedCategories = computed(() =>
  categories.value.filter((category) => selectedSet.value.has(category.id)),
)
const selectedItems = computed(() =>
  items.value.filter((item) => selectedSet.value.has(item.category.id)),
)
const categoryDays = computed(() => {
  const groups = new Map<number, Map<string, PolicyNodeItem[]>>()
  for (const item of items.value) {
    let days = groups.get(item.category.id)
    if (!days) {
      days = new Map()
      groups.set(item.category.id, days)
    }
    const policies = days.get(item.occurred_on)
    if (policies) policies.push(item)
    else days.set(item.occurred_on, [item])
  }
  return groups
})
const focusedPolicies = computed(() => {
  const node = focusedNode.value
  if (!node || !selectedSet.value.has(node.category.id)) return []
  return categoryDays.value.get(node.category.id)?.get(node.occurred_on) ?? []
})
const allSelected = computed(
  () => categories.value.length > 0 && selectedIds.value.length === categories.value.length,
)
const nodeCount = computed(() => selectedItems.value.length)
const categoryCount = computed(() => selectedCategories.value.length)
const rangeLabel = computed(() => {
  const dates = selectedItems.value.map((item) => item.occurred_on).sort()
  if (dates.length === 0) return '暂无节点'
  const first = dates[0]
  const last = dates[dates.length - 1]
  return first === last ? first : `${first} → ${last}`
})
const gapSummary = computed(() => {
  if (selectedCategories.value.length !== 1 || selectedItems.value.length === 0) return ''
  const dates = selectedItems.value.map((item) => item.occurred_on).sort()
  if (dates.length < 2) return '仅一个节点，暂无间隔统计'
  const gaps = dates
    .slice(1)
    .map((current, index) => (dateIndex(current) - dateIndex(dates[index])) / DAY_MS)
  const mean = gaps.reduce((sum, value) => sum + value, 0) / gaps.length
  return `同类事件间隔 ${Math.min(...gaps)}–${Math.max(...gaps)} 天（平均 ${mean.toFixed(1)} 天）`
})
const chartLabel = computed(
  () =>
    `政策节点时间轴，${categoryCount.value} 个类别，${nodeCount.value} 个节点；${rangeLabel.value}`,
)
const compact = computed(() => chartWidth.value > 0 && chartWidth.value < 560)
const chartHeight = computed(() =>
  compact.value
    ? Math.max(210, selectedCategories.value.length * 44 + 92)
    : Math.max(300, selectedCategories.value.length * 54 + 124),
)

// The API has already resolved the Beijing calendar date. Map civil days to
// UTC midnight so chart positions and tick boundaries use the same day index.
function dateIndex(day: string): number {
  return Date.parse(`${day}T00:00:00Z`)
}

watch(chartCard, (element) => {
  cardObserver?.disconnect()
  cardObserver = null
  if (!element) {
    chartWidth.value = 0
    return
  }
  chartWidth.value = Math.floor(element.clientWidth)
  if (typeof ResizeObserver === 'undefined') return
  cardObserver = new ResizeObserver((entries) => {
    const width = entries[0]?.contentRect.width
    if (typeof width === 'number') chartWidth.value = Math.floor(width)
  })
  cardObserver.observe(element)
})
const option = computed<EChartsOption>(() => {
  const laneNames = selectedCategories.value.map((category) => category.name)
  const timestamps = selectedItems.value
    .map((item) => dateIndex(item.occurred_on))
    .filter((value) => Number.isFinite(value))
  const first = timestamps.length ? Math.min(...timestamps) : null
  const last = timestamps.length ? Math.max(...timestamps) : null
  const padding = first !== null && last !== null ? Math.max((last - first) * 0.02, 15 * DAY_MS) : 0
  const span = first !== null && last !== null ? last - first : 0
  // On a narrow axis a month label per tick collides; long ranges fall back
  // to years and ECharts drops any label that still cannot fit.
  const yearOnly = span > 2 * 365 * DAY_MS
  const axisFormatter = (value: number) =>
    formatBeijingDate(value).slice(0, yearOnly ? 4 : 7)
  const series = selectedCategories.value.map((category) => ({
    name: category.name,
    type: 'scatter' as const,
    symbolSize: 10,
    cursor: 'pointer',
    itemStyle: { color: colorById.value.get(category.id) ?? COLORS[0], opacity: 0.9 },
    emphasis: { scale: 1.7 },
    data: Array.from(categoryDays.value.get(category.id) ?? [], ([day, policies]) => ({
      value: [dateIndex(day), category.name] satisfies ScatterPoint['value'],
      policies,
      ...(policies.length > 1
        ? {
            symbolSize: 22,
            label: { show: true, formatter: String(policies.length), color: '#fff', fontSize: 10 },
          }
        : {}),
    })),
  }))
  return {
    animation: false,
    useUTC: true,
    grid: compact.value
      ? { left: 92, right: 12, top: 16, bottom: 62 }
      : { left: 156, right: 28, top: 22, bottom: 86 },
    tooltip: {
      trigger: 'item',
      formatter: (params: unknown) => {
        const policies = (params as { data?: ScatterPoint | null }).data?.policies
        const policy = policies?.[0]
        if (!policy) return ''
        if (policies && policies.length > 1) {
          return [
            `<strong>${policies.length} 篇政策</strong>`,
            `${policy.occurred_on} · ${escapeHtml(policy.category.name)}`,
            '点击选择政策',
          ].join('<br/>')
        }
        const gap =
          policy.days_since_previous === null
            ? '该类别首个节点'
            : `距上一节点 ${policy.days_since_previous} 天`
        return [
          `<strong>${escapeHtml(policy.title)}</strong>`,
          `${policy.occurred_on} · ${escapeHtml(policy.category.name)}`,
          `${escapeHtml(policy.publisher)} · ${gap}`,
          '点击打开政策详情',
        ].join('<br/>')
      },
    },
    xAxis: {
      type: 'time',
      min: first === null ? undefined : first - padding,
      max: last === null ? undefined : last + padding,
      axisLabel: {
        formatter: axisFormatter,
        hideOverlap: true,
        fontSize: compact.value ? 10 : 12,
      },
      splitNumber: compact.value ? 4 : 6,
      splitLine: { show: true, lineStyle: { color: '#e5ece7', type: 'dashed' } },
    },
    yAxis: {
      type: 'category',
      data: laneNames,
      inverse: true,
      axisLabel: {
        width: compact.value ? 78 : 140,
        overflow: 'truncate',
        fontSize: compact.value ? 11 : 12,
      },
      splitLine: { show: true, lineStyle: { color: '#f0f4f1' } },
    },
    dataZoom: [
      { type: 'inside' },
      {
        type: 'slider',
        height: compact.value ? 14 : 16,
        bottom: compact.value ? 6 : 10,
        borderColor: '#dce5de',
        fillerColor: 'rgba(31,111,92,0.12)',
      },
    ],
    series,
  }
})

function escapeHtml(value: string): string {
  return value
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;')
}

function bindChart(chart: ECharts): void {
  chartInstance?.off('click', onPointClick)
  chartInstance = chart
  chart.on('click', onPointClick)
}

function onPointClick(params: unknown): void {
  const policies = (params as { data?: ScatterPoint }).data?.policies ?? []
  if (policies.length === 1) {
    void router.push({ name: 'policy-detail', params: { policyId: policies[0].policy_id } })
  } else if (policies.length > 1) {
    focusedNode.value = policies[0]
    void nextTick(() => daySelectionTitle.value?.focus())
  }
}

function toggleCategory(categoryId: number): void {
  selectedIds.value = selectedSet.value.has(categoryId)
    ? selectedIds.value.filter((id) => id !== categoryId)
    : [...selectedIds.value, categoryId]
}

function selectAll(): void {
  selectedIds.value = categories.value.map((category) => category.id)
}

function clearAll(): void {
  selectedIds.value = []
}

async function loadNodes(background = false): Promise<void> {
  if (fetching) return
  fetching = true
  if (!background) {
    loading.value = true
    errorMessage.value = ''
  }
  try {
    const collected: PolicyNodeItem[] = []
    let page = 1
    let feed = await apiRequest<PolicyNodeFeed>('/policies/nodes', {
      query: { page, page_size: PAGE_SIZE, order: 'asc' },
    })
    collected.push(...feed.items)
    while ((feed.next_cursor || (feed.next_cursor === undefined && feed.has_more)) && page < MAX_PAGES) {
      page += 1
      const pagination = feed.next_cursor ? { cursor: feed.next_cursor } : { page }
      feed = await apiRequest<PolicyNodeFeed>('/policies/nodes', {
        query: { ...pagination, page_size: PAGE_SIZE, order: 'asc' },
      })
      collected.push(...feed.items)
    }
    const selectNewCategories = !loaded || categories.value.length === 0 || allSelected.value
    loaded = true
    items.value = collected
    categories.value = feed.categories
    statement.value = feed.series.statement
    const validIds = new Set(categories.value.map((category) => category.id))
    selectedIds.value = selectNewCategories
      ? categories.value.map((category) => category.id)
      : selectedIds.value.filter((id) => validIds.has(id))
  } catch (error) {
    if (!background) {
      errorMessage.value = error instanceof ApiError ? error.message : '政策时间轴加载失败。'
    }
  } finally {
    loading.value = false
    fetching = false
  }
}

onMounted(() => void loadNodes())
onActivated(() => {
  if (!loading.value) void loadNodes(loaded)
})
onBeforeUnmount(() => {
  cardObserver?.disconnect()
  cardObserver = null
  chartInstance?.off('click', onPointClick)
  chartInstance = null
})
</script>

<template>
  <section class="node-timeline" aria-labelledby="node-timeline-title">
    <header class="node-timeline-header">
      <div>
        <h2 id="node-timeline-title">政策时间轴</h2>
        <p>以发生时间为横轴，把政策事件作为离散节点；勾选多个类别即可在同一坐标轴上叠加查看。</p>
      </div>
      <span v-if="!loading && !errorMessage" class="count-chip">{{ nodeCount }} 个节点</span>
    </header>

    <p v-if="loading" class="state-card" role="status">正在加载政策节点…</p>
    <template v-else-if="errorMessage">
      <p role="alert" class="state-card error-state">{{ errorMessage }}</p>
      <div class="node-actions"><button type="button" @click="loadNodes()">重试</button></div>
    </template>
    <template v-else-if="items.length === 0">
      <p class="state-card">政策库暂无可展示的政策节点。</p>
    </template>
    <template v-else>
      <div class="node-toolbar">
        <fieldset class="node-categories">
          <legend>叠加类别</legend>
          <div class="node-category-list">
            <label v-for="category in categories" :key="category.id" class="node-category">
              <input
                type="checkbox"
                :checked="selectedSet.has(category.id)"
                @change="toggleCategory(category.id)"
              />
              <span
                class="category-dot"
                :style="{ backgroundColor: colorById.get(category.id) }"
                aria-hidden="true"
              ></span>
              <span>{{ category.name }}</span>
              <small>{{ category.node_count }} 个节点</small>
            </label>
          </div>
        </fieldset>
        <div class="node-actions">
          <button type="button" :disabled="allSelected" @click="selectAll">全选</button>
          <button type="button" :disabled="selectedIds.length === 0" @click="clearAll">清空</button>
        </div>
      </div>

      <section class="node-summary" aria-live="polite">
        <div>
          <span class="node-summary-label">当前视图</span>
          <strong>{{ categoryCount }} 个类别 · {{ nodeCount }} 个节点 · {{ rangeLabel }}</strong>
        </div>
        <span v-if="gapSummary" class="node-gap">{{ gapSummary }}</span>
      </section>

      <p v-if="nodeCount === 0" class="state-card">请至少选择一个类别。</p>
      <div v-else ref="chartCard" class="node-chart-card">
        <BaseChart
          :option="option"
          role="img"
          :aria-label="chartLabel"
          :style="{ height: `${chartHeight}px` }"
          @ready="bindChart"
        />
      </div>

      <section v-if="focusedPolicies.length > 1" class="node-day-selection" aria-labelledby="node-day-title">
        <header>
          <h3 id="node-day-title" ref="daySelectionTitle" tabindex="-1">
            {{ focusedPolicies[0].occurred_on }} · {{ focusedPolicies[0].category.name }}
          </h3>
          <button type="button" @click="focusedNode = null">关闭</button>
        </header>
        <ul>
          <li v-for="policy in focusedPolicies" :key="policy.policy_id">
            <RouterLink :to="{ name: 'policy-detail', params: { policyId: policy.policy_id } }">
              {{ policy.title }}
            </RouterLink>
          </li>
        </ul>
      </section>

      <p class="node-discrete-note" :title="statement">
        离散标的：仅在政策事件发生时标出一个节点，节点之间没有观测值，不做每日或每周补值；拖动下方滑块可缩放时间范围。
      </p>
      <p class="node-source-note">发生时间按北京时间。点击节点查看政策，标记内的数字表示同类同日的政策篇数。</p>
    </template>
  </section>
</template>

<style scoped>
.node-timeline { display: grid; gap: 0.85rem; grid-template-columns: minmax(0, 1fr); min-width: 0; }
.node-timeline-header { display: flex; align-items: start; justify-content: space-between; gap: 0.75rem; }
.node-timeline-header > div { flex: 1 1 auto; min-width: 0; }
.node-timeline-header h2 { margin: 0; font-size: 1.15rem; }
.node-timeline-header p { margin: 0.35rem 0 0; color: #4d645a; font-size: 0.9rem; }
.node-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  justify-content: space-between;
  gap: 0.75rem;
  padding: 0.75rem;
  border: 1px solid #dce5de;
  border-radius: 10px;
  background: #f8fbf9;
}
.node-categories { margin: 0; border: 0; padding: 0; min-width: 0; }
.node-categories legend { padding: 0; font-size: 0.85rem; color: #4d645a; }
.node-category-list { display: flex; flex-wrap: wrap; gap: 0.45rem 0.9rem; margin-top: 0.4rem; }
.node-category {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  font-size: 0.9rem;
  white-space: nowrap;
}
.node-category input[type='checkbox'] {
  width: 16px;
  min-height: 16px;
  padding: 0;
  flex: none;
  accent-color: #1f6f5c;
}
.node-category small { color: #6b7c73; white-space: nowrap; }
.category-dot { width: 10px; height: 10px; border-radius: 50%; flex: none; }
.node-actions { display: flex; gap: 0.45rem; }
.node-summary {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 0.5rem 1rem;
  padding: 0.55rem 0.75rem;
  border-radius: 8px;
  background: #eef5f0;
  font-size: 0.9rem;
}
.node-summary-label { margin-right: 0.5rem; color: #4d645a; }
.node-gap { color: #245384; }
.node-chart-card {
  min-width: 0;
  overflow: hidden;
  border: 1px solid #dce5de;
  border-radius: 10px;
  padding: 0.35rem;
  background: #fff;
}
.node-day-selection {
  min-width: 0;
  padding: 0.65rem 0.75rem;
  border: 1px solid #dce5de;
  border-radius: 8px;
  background: #f8fbf9;
}
.node-day-selection header { display: flex; justify-content: space-between; align-items: baseline; gap: 0.55rem; }
.node-day-selection h3 { margin: 0; font-size: 0.95rem; overflow-wrap: anywhere; }
.node-day-selection ul { margin: 0.5rem 0 0; padding-inline-start: 1.2rem; }
.node-day-selection li + li { margin-top: 0.35rem; }
.node-day-selection a { overflow-wrap: anywhere; }
.node-discrete-note, .node-source-note { margin: 0; color: #4d645a; font-size: 0.82rem; }
.node-discrete-note { color: #774207; }
@media (max-width: 640px) {
  .node-category input[type='checkbox'] { width: 18px; min-height: 18px; margin-top: 3px; }
  .node-category { min-height: 30px; align-items: flex-start; white-space: normal; }
  .node-category > span:not(.category-dot) { min-width: 0; overflow-wrap: anywhere; }
  .category-dot { margin-top: 5px; }
  .node-category-list { gap: 0.3rem 0.8rem; }
}
</style>
