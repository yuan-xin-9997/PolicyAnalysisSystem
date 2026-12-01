<script setup lang="ts">
import * as echarts from 'echarts'
import type { EChartsOption } from 'echarts'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps<{ option: EChartsOption }>()
const emit = defineEmits<{ ready: [chart: echarts.ECharts] }>()

const container = ref<HTMLDivElement | null>(null)
let chart: echarts.ECharts | null = null
let resizeObserver: ResizeObserver | null = null

function render(): void {
  if (chart) {
    chart.setOption(props.option, { notMerge: true })
  }
}

function handleResize(): void {
  chart?.resize()
}

onMounted(() => {
  if (container.value) {
    chart = echarts.init(container.value)
    render()
    emit('ready', chart)
    window.addEventListener('resize', handleResize)
    // The chart must follow its container, not only the window: sidebars,
    // tabs and responsive grids change the available width in place.
    if (typeof ResizeObserver !== 'undefined') {
      resizeObserver = new ResizeObserver(() => chart?.resize())
      resizeObserver.observe(container.value)
    }
  }
})

watch(
  () => props.option,
  () => render(),
  { deep: true },
)

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  resizeObserver?.disconnect()
  resizeObserver = null
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div ref="container" class="chart-container"></div>
</template>

<style scoped>
.chart-container { width: 100% !important; }
</style>
