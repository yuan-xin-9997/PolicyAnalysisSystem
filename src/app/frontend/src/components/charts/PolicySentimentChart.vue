<script setup lang="ts">
import type { ECharts, EChartsOption } from 'echarts'
import { computed, onBeforeUnmount, ref, watch } from 'vue'

import type { PolicySentimentPoint } from '../../api/types'
import { formatBeijingDate } from '../../utils/time'
import BaseChart from './BaseChart.vue'

const props = defineProps<{ items: PolicySentimentPoint[] }>()
// Meetings without an economic agenda are not on this axis at all; filtering here
// as well keeps any future caller from plotting a meaningless zero.
const scored = computed(() => props.items.filter((item) => item.scored))
const emit = defineEmits<{
  openPolicy: [policyId: number]
  selectPolicy: [policyId: number]
}>()
let chartInstance: ECharts | null = null
let cardObserver: ResizeObserver | null = null
const chartCard = ref<HTMLElement | null>(null)
const chartWidth = ref(0)
const compact = computed(() => chartWidth.value > 0 && chartWidth.value < 560)
const DOUBLE_TAP_MS = 400
let lastTap: { policyId: number; at: number } | null = null
let lastOpen: { policyId: number; at: number } | null = null

function openPolicy(policyId: number): void {
  const now = Date.now()
  // Desktop fires click twice and dblclick; emit once for the same gesture.
  if (lastOpen && lastOpen.policyId === policyId && now - lastOpen.at < 600) return
  lastOpen = { policyId, at: now }
  emit('openPolicy', policyId)
}

function bindChart(chart: ECharts): void {
  chartInstance = chart
  chart.on('click', onClick)
  chart.on('dblclick', onDoubleClick)
}

function onClick(params: unknown): void {
  const data = (params as { data?: ScatterData }).data
  if (!data?.policy) return
  const policyId = data.policy.policy_id
  emit('selectPolicy', policyId)
  // Touch screens deliver taps as click events, not a dblclick event.
  const now = Date.now()
  if (lastTap && lastTap.policyId === policyId && now - lastTap.at <= DOUBLE_TAP_MS) {
    lastTap = null
    openPolicy(policyId)
    return
  }
  lastTap = { policyId, at: now }
}

function onDoubleClick(params: unknown): void {
  const data = (params as { data?: ScatterData }).data
  if (data?.policy) openPolicy(data.policy.policy_id)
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

onBeforeUnmount(() => {
  cardObserver?.disconnect()
  cardObserver = null
  chartInstance?.off('click', onClick)
  chartInstance?.off('dblclick', onDoubleClick)
  chartInstance = null
})

const COLORS: Record<string, string> = {
  发展: '#b45f06',
  安全: '#2f5597',
  均衡: '#7b8881',
}

interface ScatterData {
  value: [string, number]
  policy: PolicySentimentPoint
}

interface TooltipParams {
  data?: ScatterData
}

const option = computed<EChartsOption>(() => {
  const timestamps = scored.value
    .map((item) => Date.parse(item.occurred_on))
    .filter((value) => Number.isFinite(value))
  const first = timestamps.length ? Math.min(...timestamps) : Date.now() - 30 * 86_400_000
  const last = timestamps.length ? Math.max(...timestamps) : Date.now() + 30 * 86_400_000
  const padding = Math.max((last - first) * 0.03, 30 * 86_400_000)
  const span = last - first
  const yearOnly = span > 2 * 365 * 86_400_000
  const axisFormatter = (value: number) =>
    formatBeijingDate(value).slice(0, yearOnly ? 4 : 7)
  const ordered = [...scored.value].sort(
    (left, right) =>
      left.occurred_on.localeCompare(right.occurred_on) || left.policy_id - right.policy_id,
  )
  const series = ['发展', '安全', '均衡'].map((label) => ({
    name: label,
    type: 'scatter' as const,
    symbolSize: 11,
    cursor: 'pointer',
    itemStyle: { color: COLORS[label], opacity: 0.82 },
    emphasis: { scale: 1.5 },
    data: scored.value
      .filter((item) => item.label === label)
      .map(
        (item): ScatterData => ({
          value: [item.occurred_on, item.score],
          policy: item,
        }),
      ),
  }))
  return {
    animation: false,
    grid: compact.value
      ? { left: 46, right: 12, top: 44, bottom: 58 }
      : { left: 66, right: 28, top: 48, bottom: 64 },
    legend: {
      top: 0,
      ...(compact.value
        ? { left: 0, right: 0, itemWidth: 10, itemGap: 10, textStyle: { fontSize: 11 } }
        : { right: 10 }),
      data: ['发展', '安全', '均衡'],
    },
    tooltip: {
      trigger: 'item',
      confine: true,
      extraCssText: 'max-width: min(280px, 78vw); white-space: normal;',
      formatter: (params: TooltipParams) => {
        const policy = params.data?.policy
        if (!policy) return ''
        const dev = policy.development_terms
          .map((item) => `${escapeHtml(item.term)} ${item.count}`)
          .join('、')
        const sec = policy.security_terms
          .map((item) => `${escapeHtml(item.term)} ${item.count}`)
          .join('、')
        return [
          `<strong>${escapeHtml(policy.title)}</strong>`,
          `${policy.occurred_on} · ${escapeHtml(policy.label)}（${policy.score > 0 ? '+' : ''}${policy.score}）`,
          `发展词 ${policy.development_count} · 安全词 ${policy.security_count}`,
          dev ? `发展：${dev}` : '发展：无',
          sec ? `安全：${sec}` : '安全：无',
        ].join('<br/>')
      },
    },
    xAxis: {
      type: 'time',
      min: first - padding,
      max: last + padding,
      axisLabel: {
        formatter: axisFormatter,
        hideOverlap: true,
        fontSize: compact.value ? 10 : 12,
      },
      splitNumber: compact.value ? 4 : 6,
      splitLine: { show: false },
    },
    yAxis: {
      type: 'value',
      min: -100,
      max: 100,
      interval: 25,
      axisLabel: {
        formatter: (value: number) => {
          if (value === 100) return '发展'
          if (value === 0) return '均衡'
          if (value === -100) return '安全'
          return String(value)
        },
      },
      splitLine: { lineStyle: { color: '#edf1ee' } },
    },
    dataZoom: [
      { type: 'inside', xAxisIndex: 0 },
      {
        type: 'slider',
        xAxisIndex: 0,
        height: compact.value ? 14 : 16,
        bottom: compact.value ? 4 : 8,
      },
    ],
    series: [
      {
        name: '情绪走势',
        type: 'line',
        data: ordered.map((item) => [item.occurred_on, item.score]),
        showSymbol: false,
        connectNulls: true,
        silent: true,
        z: 1,
        lineStyle: { color: '#8a938e', width: 1.5, opacity: 0.85 },
        markLine: {
          silent: true,
          symbol: 'none',
          lineStyle: { color: '#aebbb4', type: 'dashed' },
          label: { show: false },
          data: [{ yAxis: 0 }],
        },
      },
      ...series.map((item) => ({ ...item, z: 2 })),
    ],
  } as unknown as EChartsOption
})

function escapeHtml(value: string): string {
  return value
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;')
}
</script>

<template>
  <div ref="chartCard" class="sentiment-chart">
    <BaseChart :option="option" @ready="bindChart" />
  </div>
</template>

<style scoped>
.sentiment-chart { min-width: 0; width: 100%; }
</style>
