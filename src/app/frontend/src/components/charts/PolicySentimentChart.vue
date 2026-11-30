<script setup lang="ts">
import type { ECharts, EChartsOption } from 'echarts'
import { computed, onBeforeUnmount } from 'vue'

import type { PolicySentimentPoint } from '../../api/types'
import { formatBeijingDate } from '../../utils/time'
import BaseChart from './BaseChart.vue'

const props = defineProps<{ items: PolicySentimentPoint[] }>()
const emit = defineEmits<{
  openPolicy: [policyId: number]
  selectPolicy: [policyId: number]
}>()
let chartInstance: ECharts | null = null

function bindChart(chart: ECharts): void {
  chartInstance = chart
  chart.on('click', onClick)
  chart.on('dblclick', onDoubleClick)
}

function onClick(params: unknown): void {
  const data = (params as { data?: ScatterData }).data
  if (data?.policy) emit('selectPolicy', data.policy.policy_id)
}

function onDoubleClick(params: unknown): void {
  const data = (params as { data?: ScatterData }).data
  if (data?.policy) emit('openPolicy', data.policy.policy_id)
}

onBeforeUnmount(() => {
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
  const timestamps = props.items
    .map((item) => Date.parse(item.occurred_on))
    .filter((value) => Number.isFinite(value))
  const first = timestamps.length ? Math.min(...timestamps) : Date.now() - 30 * 86_400_000
  const last = timestamps.length ? Math.max(...timestamps) : Date.now() + 30 * 86_400_000
  const padding = Math.max((last - first) * 0.03, 30 * 86_400_000)
  const ordered = [...props.items].sort(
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
    data: props.items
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
    grid: { left: 66, right: 28, top: 48, bottom: 64 },
    legend: { top: 0, right: 10, data: ['发展', '安全', '均衡'] },
    tooltip: {
      trigger: 'item',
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
        formatter: (value: number) => formatBeijingDate(value).slice(0, 7),
      },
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
      { type: 'slider', xAxisIndex: 0, height: 16, bottom: 8 },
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
  <BaseChart :option="option" @ready="bindChart" />
</template>
