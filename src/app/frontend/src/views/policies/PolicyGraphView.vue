<script setup lang="ts">
import { computed, onActivated, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'

import { ApiError, apiRequest } from '../../api/client'
import PageLoading from '../../components/PageLoading.vue'
import type { PolicyReference, PolicyTimeline, PolicyTimelinePoint } from '../../api/types'
import PolicyNodeTimeline from './PolicyNodeTimeline.vue'
import { formatBeijingDate, formatBeijingTime } from '../../utils/time'

const DAY_MS = 86_400_000
const BEIJING_OFFSET_MS = 8 * 60 * 60 * 1000
const AXIS_HEIGHT = 46
const LANE_TOP = 20
const SUBLANE_GAP = 22
const MAX_SUBLANES = 10
const MIN_POINT_GAP = 26
const SIDE_PADDING = 44
const MIN_CHART_WIDTH = 760
const MIN_RANGE_MS = 3 * DAY_MS
interface RangePreset {
  key: string
  label: string
  ariaLabel: string
  months: number
}
const RANGE_PRESETS: readonly RangePreset[] = [
  { key: '1m', label: '近1月', ariaLabel: '最近1个月', months: 1 },
  { key: '3m', label: '近3月', ariaLabel: '最近3个月', months: 3 },
  { key: '1y', label: '近1年', ariaLabel: '最近1年', months: 12 },
  { key: '3y', label: '近3年', ariaLabel: '最近3年', months: 36 },
]
const PALETTE = [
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
const SHAPES = ['circle', 'square', 'diamond', 'triangle', 'hexagon'] as const

type MarkerShape = (typeof SHAPES)[number]

interface CategoryMeta {
  id: number
  code: string
  name: string
  count: number
  color: string
  shape: MarkerShape
}

interface PositionedPoint extends PolicyTimelinePoint {
  x: number
  y: number
}

interface TimelineLane {
  category: CategoryMeta
  points: PositionedPoint[]
  height: number
}

interface AxisTick {
  x: number
  label: string
  major: boolean
}

type DragMode = 'start' | 'end' | 'move'

interface DragState {
  mode: DragMode
  originX: number
  originStart: number
  originEnd: number
  trackWidth: number
}

defineOptions({ name: 'PolicyGraphView' })

const loading = ref(true)
const errorMessage = ref('')
const points = ref<PolicyTimelinePoint[]>([])
const total = ref(0)
const truncated = ref(false)
const selectedCategoryIds = ref<number[]>([])
const selectedStart = ref<number | null>(null)
const selectedEnd = ref<number | null>(null)
const focusedPolicy = ref<PolicyTimelinePoint | null>(null)
const rangeTrack = ref<HTMLElement | null>(null)
const timelineViewport = ref<HTMLElement | null>(null)
const viewportWidth = ref(0)
let resizeObserver: ResizeObserver | null = null
let dragState: DragState | null = null

type TabKey = 'graph' | 'nodes'
const activeTab = ref<TabKey>('graph')

function switchTab(tab: TabKey): void {
  activeTab.value = tab
  requestAnimationFrame(() => document.getElementById(`${tab}-tab`)?.focus())
}

function onTabKeydown(event: KeyboardEvent, tab: TabKey): void {
  if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
  event.preventDefault()
  switchTab(tab === 'graph' ? 'nodes' : 'graph')
}

const categories = computed<CategoryMeta[]>(() => {
  const grouped = new Map<number, { reference: PolicyReference; count: number }>()
  for (const point of points.value) {
    const entry = grouped.get(point.category.id)
    if (entry) entry.count += 1
    else grouped.set(point.category.id, { reference: point.category, count: 1 })
  }
  return [...grouped.values()]
    .sort((left, right) => left.reference.id - right.reference.id)
    .map((entry, index) => ({
      id: entry.reference.id,
      code: entry.reference.code,
      name: entry.reference.name,
      count: entry.count,
      color: PALETTE[index % PALETTE.length],
      shape: SHAPES[index % SHAPES.length],
    }))
})

const categoryById = computed(
  () => new Map(categories.value.map((category) => [category.id, category])),
)
const selectedCategorySet = computed(() => new Set(selectedCategoryIds.value))
const allSelected = computed(
  () =>
    categories.value.length > 0 &&
    selectedCategoryIds.value.length === categories.value.length,
)

const fullRange = computed(() => {
  const times = points.value
    .map((point) => Date.parse(point.published_at))
    .filter((time) => Number.isFinite(time))
  if (times.length === 0) return null
  return { start: Math.min(...times), end: Math.max(...times) }
})

const selectedRange = computed(() => {
  const full = fullRange.value
  if (!full) return null
  const start = selectedStart.value ?? full.start
  const end = selectedEnd.value ?? full.end
  return { start: Math.min(start, end), end: Math.max(start, end) }
})

const categoryPoints = computed(() =>
  points.value.filter((point) => selectedCategorySet.value.has(point.category.id)),
)

const rangePoints = computed(() => {
  const range = selectedRange.value
  if (!range) return []
  return points.value.filter((point) => {
    const time = Date.parse(point.published_at)
    return Number.isFinite(time) && time >= range.start && time <= range.end
  })
})
const visiblePoints = computed(() => {
  const range = selectedRange.value
  if (!range) return []
  return categoryPoints.value.filter((point) => {
    const time = Date.parse(point.published_at)
    return Number.isFinite(time) && time >= range.start && time <= range.end
  })
})
const visibleCount = computed(() => visiblePoints.value.length)

const rangeCounts = computed(() => {
  const counts = new Map<number, number>()
  for (const point of rangePoints.value) {
    counts.set(point.category.id, (counts.get(point.category.id) ?? 0) + 1)
  }
  return counts
})

const isFullRange = computed(() => {
  const full = fullRange.value
  const range = selectedRange.value
  return !!full && !!range && range.start === full.start && range.end === full.end
})
const rangeSummaryLabel = computed(() =>
  selectedRange.value
    ? `${formatBeijingDate(selectedRange.value.start)} → ${formatBeijingDate(selectedRange.value.end)}`
    : '',
)
const visibleCategoryCount = computed(
  () => new Set(visiblePoints.value.map((point) => point.category.id)).size,
)
const activePresetKey = computed(() => {
  const full = fullRange.value
  const range = selectedRange.value
  if (!full || !range) return ''
  if (isFullRange.value) return 'all'
  if (range.end !== full.end) return ''
  for (const preset of RANGE_PRESETS) {
    const expectedStart = subtractBeijingMonths(full.end, preset.months)
    if (expectedStart <= full.start) continue
    if (Math.abs(range.start - expectedStart) < 1000) return preset.key
  }
  return ''
})
const fullStartLabel = computed(() =>
  fullRange.value ? formatBeijingDate(fullRange.value.start) : '—',
)
const fullEndLabel = computed(() =>
  fullRange.value ? formatBeijingDate(fullRange.value.end) : '—',
)

const domain = computed(() => {
  const range = selectedRange.value
  if (!range) {
    const now = Date.now()
    return { start: now - DAY_MS, end: now + DAY_MS }
  }
  const span = Math.max(range.end - range.start, DAY_MS)
  const padding = Math.max(span * 0.02, 6 * 60 * 60 * 1000)
  return { start: range.start - padding, end: range.end + padding }
})

const chartWidth = computed(() => Math.max(viewportWidth.value, MIN_CHART_WIDTH))

const brushMarks = computed(() =>
  categoryPoints.value.map((point) => ({
    id: point.id,
    left: `${percentFor(Date.parse(point.published_at))}%`,
    color: pointColor(point),
    title: point.title,
  })),
)

const selectionStyle = computed(() => {
  const range = selectedRange.value
  if (!range) return { left: '0%', width: '100%' }
  const left = percentFor(range.start)
  const right = percentFor(range.end)
  return { left: `${left}%`, width: `${Math.max(right - left, 0.5)}%` }
})

const chartEmptyMessage = computed(() => {
  if (selectedCategoryIds.value.length === 0) return '请至少选择一个类别。'
  if (visiblePoints.value.length === 0) {
    return '当前时间范围内没有政策，可拖动时间范围或点击「全部」。'
  }
  return ''
})

const ticks = computed<AxisTick[]>(() => {
  const result: AxisTick[] = []
  const range = selectedRange.value
  if (!range) return result
  const rawStart = range.start
  const rawEnd = range.end
  const spanDays = (rawEnd - rawStart) / DAY_MS
  if (spanDays < 120) {
    for (let timestamp = rawStart; timestamp <= rawEnd; timestamp += 7 * DAY_MS) {
      result.push({
        x: xFor(timestamp),
        label: formatBeijingMonthDay(timestamp),
        major: true,
      })
    }
  } else if (spanDays < 300) {
    const first = beijingParts(rawStart)
    let year = first.year
    let month = first.month
    for (let guard = 0; guard < 240; guard += 1) {
      const timestamp = beijingTimestamp(year, month)
      if (timestamp > rawEnd) break
      if (timestamp >= rawStart) {
        result.push({
          x: xFor(timestamp),
          label: `${year}-${twoDigits(month)}`,
          major: true,
        })
      }
      month += 1
      if (month > 12) {
        month = 1
        year += 1
      }
    }
  } else {
    const startYear = beijingParts(rawStart).year
    const endYear = beijingParts(rawEnd).year
    // Long ranges (for example 2002→2026) would overlap one label per year;
    // keep a label roughly every 64px and always annotate the final year.
    const usableWidth = Math.max(chartWidth.value - SIDE_PADDING * 2, 1)
    const maxYearLabels = Math.max(2, Math.floor(usableWidth / 64))
    const yearStep = Math.max(1, Math.ceil((endYear - startYear + 1) / maxYearLabels))
    for (let year = startYear; year <= endYear; year += 1) {
      const showLabel = (year - startYear) % yearStep === 0 || year === endYear
      if (showLabel) {
        const yearLabel = beijingTimestamp(year, 1)
        const firstVisible = year === startYear ? rawStart : yearLabel
        if (yearLabel <= rawEnd && (year === endYear || yearLabel >= firstVisible)) {
          result.push({ x: xFor(yearLabel), label: String(year), major: true })
        }
      }
      for (const month of [1, 4, 10]) {
        const minorStart = beijingTimestamp(year, month)
        if (minorStart >= rawStart && minorStart <= rawEnd) {
          result.push({ x: xFor(minorStart), label: '', major: false })
        }
      }
    }
  }
  if (spanDays < 300) {
    addEdgeTicks(result, rawStart, rawEnd, true)
  } else if (!result.some((tick) => tick.major)) {
    addEdgeTicks(result, rawStart, rawEnd, false)
  }
  return result.sort((left, right) => left.x - right.x)
})

const lanes = computed<TimelineLane[]>(() => {
  const selected = selectedCategorySet.value
  return categories.value
    .filter((category) => selected.has(category.id))
    .map((category) => {
      const lanePoints = visiblePoints.value
        .filter((point) => point.category.id === category.id)
        .slice()
        .sort(
          (left, right) =>
            Date.parse(left.published_at) - Date.parse(right.published_at) ||
            left.id - right.id,
        )
      const lastXBySublane: number[] = []
      const positioned = lanePoints.map((point) => {
        const x = xFor(Date.parse(point.published_at))
        let sublane = lastXBySublane.findIndex((lastX) => x - lastX >= MIN_POINT_GAP)
        if (sublane === -1) {
          if (lastXBySublane.length < MAX_SUBLANES) {
            sublane = lastXBySublane.length
          } else {
            sublane = lastXBySublane.reduce(
              (best, lastX, index) => (lastX < lastXBySublane[best] ? index : best),
              0,
            )
          }
        }
        lastXBySublane[sublane] = x
        return { ...point, x, y: LANE_TOP + sublane * SUBLANE_GAP }
      })
      const height = Math.max(
        58,
        LANE_TOP + Math.max(lastXBySublane.length - 1, 0) * SUBLANE_GAP + 32,
      )
      return { category, points: positioned, height }
    })
    .filter((lane) => lane.points.length > 0)
})

const chartHeight = computed(
  () =>
    AXIS_HEIGHT +
    lanes.value.reduce((totalHeight, lane) => totalHeight + lane.height, 0) +
    12,
)
const focusedCategory = computed(() => {
  if (!focusedPolicy.value) return null
  return categoryById.value.get(focusedPolicy.value.category.id) ?? null
})

watch(
  [selectedCategoryIds, selectedStart, selectedEnd],
  () => {
    const point = focusedPolicy.value
    const range = selectedRange.value
    if (!point || !range) return
    const time = Date.parse(point.published_at)
    if (
      !selectedCategorySet.value.has(point.category.id) ||
      !Number.isFinite(time) ||
      time < range.start ||
      time > range.end
    ) {
      focusedPolicy.value = null
    }
  },
  { deep: true },
)

function xFor(timestamp: number): number {
  const { start, end } = domain.value
  const usable = chartWidth.value - SIDE_PADDING * 2
  return SIDE_PADDING + ((timestamp - start) / (end - start)) * usable
}

function clamp(value: number, minimum: number, maximum: number): number {
  return Math.min(Math.max(value, minimum), maximum)
}

function percentFor(timestamp: number): number {
  const full = fullRange.value
  if (!full || full.end <= full.start) return 0
  return clamp(((timestamp - full.start) / (full.end - full.start)) * 100, 0, 100)
}

function rangeCount(categoryId: number): number {
  return rangeCounts.value.get(categoryId) ?? 0
}

function beijingParts(timestamp: number): { year: number; month: number; day: number } {
  const date = new Date(timestamp + BEIJING_OFFSET_MS)
  return {
    year: date.getUTCFullYear(),
    month: date.getUTCMonth() + 1,
    day: date.getUTCDate(),
  }
}

function beijingTimestamp(year: number, month: number, day = 1): number {
  return Date.UTC(year, month - 1, day) - BEIJING_OFFSET_MS
}

function twoDigits(value: number): string {
  return String(value).padStart(2, '0')
}

function formatBeijingMonthDay(timestamp: number): string {
  const parts = beijingParts(timestamp)
  return `${twoDigits(parts.month)}-${twoDigits(parts.day)}`
}

function formatBeijingEdge(timestamp: number, includeDay: boolean): string {
  const parts = beijingParts(timestamp)
  const month = `${parts.year}-${twoDigits(parts.month)}`
  return includeDay ? `${month}-${twoDigits(parts.day)}` : month
}

function addEdgeTicks(
  result: AxisTick[],
  start: number,
  end: number,
  includeDay: boolean,
): void {
  for (const timestamp of [start, end]) {
    const x = xFor(timestamp)
    if (!result.some((tick) => tick.major && Math.abs(tick.x - x) < 56)) {
      result.push({ x, label: formatBeijingEdge(timestamp, includeDay), major: true })
    }
  }
}

function subtractBeijingMonths(timestamp: number, months: number): number {
  const shifted = new Date(timestamp + BEIJING_OFFSET_MS)
  const target = new Date(
    Date.UTC(
      shifted.getUTCFullYear(),
      shifted.getUTCMonth() - months,
      1,
      shifted.getUTCHours(),
      shifted.getUTCMinutes(),
      shifted.getUTCSeconds(),
      shifted.getUTCMilliseconds(),
    ),
  )
  const lastDay = new Date(Date.UTC(target.getUTCFullYear(), target.getUTCMonth() + 1, 0)).getUTCDate()
  target.setUTCDate(Math.min(shifted.getUTCDate(), lastDay))
  return target.getTime() - BEIJING_OFFSET_MS
}

function applyRangePreset(preset: RangePreset): void {
  const full = fullRange.value
  if (!full) return
  selectedStart.value = Math.max(full.start, subtractBeijingMonths(full.end, preset.months))
  selectedEnd.value = full.end
}

function resetRange(): void {
  const full = fullRange.value
  if (!full) return
  selectedStart.value = full.start
  selectedEnd.value = full.end
}

function onTrackPointerDown(event: PointerEvent): void {
  if (event.target !== rangeTrack.value || !Number.isFinite(event.clientX)) return
  const full = fullRange.value
  const range = selectedRange.value
  const track = rangeTrack.value
  if (!full || !range || !track) return
  const rect = track.getBoundingClientRect()
  if (rect.width <= 0) return
  const ratio = clamp((event.clientX - rect.left) / rect.width, 0, 1)
  const span = range.end - range.start
  const start = clamp(
    full.start + ratio * (full.end - full.start) - span / 2,
    full.start,
    full.end - span,
  )
  selectedStart.value = start
  selectedEnd.value = start + span
  event.preventDefault()
}

function beginDrag(mode: DragMode, event: PointerEvent): void {
  if (!Number.isFinite(event.clientX)) return
  const full = fullRange.value
  const range = selectedRange.value
  const track = rangeTrack.value
  if (!full || !range || !track) return
  const rect = track.getBoundingClientRect()
  if (rect.width <= 0) return
  endDrag()
  dragState = {
    mode,
    originX: event.clientX,
    originStart: range.start,
    originEnd: range.end,
    trackWidth: rect.width,
  }
  window.addEventListener('pointermove', onDragMove)
  window.addEventListener('pointerup', endDrag)
  window.addEventListener('pointercancel', endDrag)
  event.preventDefault()
}

function onDragMove(event: PointerEvent): void {
  const state = dragState
  const full = fullRange.value
  if (!state || !full || !Number.isFinite(event.clientX)) return
  const fullSpan = full.end - full.start
  if (!Number.isFinite(state.trackWidth) || state.trackWidth <= 0) return
  const delta = ((event.clientX - state.originX) / state.trackWidth) * fullSpan
  if (!Number.isFinite(delta)) return
  const minimumSpan = Math.min(MIN_RANGE_MS, fullSpan)
  if (state.mode === 'start') {
    selectedStart.value = clamp(
      state.originStart + delta,
      full.start,
      state.originEnd - minimumSpan,
    )
    selectedEnd.value = state.originEnd
    return
  }
  if (state.mode === 'end') {
    selectedStart.value = state.originStart
    selectedEnd.value = clamp(
      state.originEnd + delta,
      state.originStart + minimumSpan,
      full.end,
    )
    return
  }
  const span = state.originEnd - state.originStart
  const start = clamp(state.originStart + delta, full.start, full.end - span)
  selectedStart.value = start
  selectedEnd.value = start + span
}

function endDrag(): void {
  dragState = null
  window.removeEventListener('pointermove', onDragMove)
  window.removeEventListener('pointerup', endDrag)
  window.removeEventListener('pointercancel', endDrag)
}

function nudgeRange(mode: DragMode, direction: number, shift: boolean): void {
  const full = fullRange.value
  const range = selectedRange.value
  if (!full || !range) return
  const fullSpan = full.end - full.start
  const step = Math.max(DAY_MS, fullSpan * (shift ? 0.1 : 0.02)) * direction
  const minimumSpan = Math.min(MIN_RANGE_MS, fullSpan)
  if (mode === 'start') {
    selectedStart.value = clamp(range.start + step, full.start, range.end - minimumSpan)
    selectedEnd.value = range.end
    return
  }
  if (mode === 'end') {
    selectedStart.value = range.start
    selectedEnd.value = clamp(range.end + step, range.start + minimumSpan, full.end)
    return
  }
  const span = range.end - range.start
  const start = clamp(range.start + step, full.start, full.end - span)
  selectedStart.value = start
  selectedEnd.value = start + span
}

function selectAllCategories(): void {
  selectedCategoryIds.value = categories.value.map((category) => category.id)
}

function clearCategories(): void {
  selectedCategoryIds.value = []
}

function pointColor(point: PolicyTimelinePoint): string {
  return categoryById.value.get(point.category.id)?.color ?? PALETTE[0]
}

function pointShape(point: PolicyTimelinePoint): MarkerShape {
  return categoryById.value.get(point.category.id)?.shape ?? 'circle'
}

function focusPoint(point: PolicyTimelinePoint): void {
  focusedPolicy.value = point
}

function pointAriaLabel(point: PolicyTimelinePoint): string {
  const category = categoryById.value.get(point.category.id)?.name ?? point.category.name
  return `${point.title}，${category}，${formatBeijingTime(point.published_at)}`
}

function tickLabelClass(tick: AxisTick): string {
  if (tick.x < 70) return 'at-start'
  if (tick.x > chartWidth.value - 70) return 'at-end'
  return ''
}

async function loadTimeline(): Promise<void> {
  loading.value = true
  errorMessage.value = ''
  try {
    const response = await apiRequest<PolicyTimeline>('/policies/timeline')
    points.value = response.items
    total.value = response.total
    truncated.value = response.truncated
    selectedCategoryIds.value = categories.value.map((category) => category.id)
    const range = fullRange.value
    selectedStart.value = range?.start ?? null
    selectedEnd.value = range?.end ?? null
    focusedPolicy.value = null
  } catch (error) {
    errorMessage.value = error instanceof ApiError ? error.message : '政策图谱加载失败。'
  } finally {
    loading.value = false
  }
}

watch(timelineViewport, (element) => {
  resizeObserver?.disconnect()
  resizeObserver = null
  if (!element) {
    viewportWidth.value = 0
    return
  }
  viewportWidth.value = element.clientWidth
  if (typeof ResizeObserver === 'undefined') return
  resizeObserver = new ResizeObserver((entries) => {
    const width = entries[0]?.contentRect.width
    if (typeof width === 'number' && width > 0) viewportWidth.value = Math.floor(width)
  })
  resizeObserver.observe(element)
})

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  endDrag()
})

onMounted(loadTimeline)

let activatedBefore = false
onActivated(() => {
  if (!activatedBefore) {
    activatedBefore = true
    return
  }
  void refreshTimeline()
})

async function refreshTimeline(): Promise<void> {
  if (loading.value) return
  const previousCategories = selectedCategoryIds.value.slice()
  const previousRange = selectedRange.value
  try {
    const response = await apiRequest<PolicyTimeline>('/policies/timeline')
    points.value = response.items
    total.value = response.total
    truncated.value = response.truncated
    const validIds = new Set(categories.value.map((category) => category.id))
    selectedCategoryIds.value =
      previousCategories.length === 0
        ? []
        : previousCategories.filter((categoryId) => validIds.has(categoryId))
    const full = fullRange.value
    if (full) {
      const start = previousRange
        ? clamp(previousRange.start, full.start, full.end)
        : full.start
      const end = previousRange ? clamp(previousRange.end, start, full.end) : full.end
      selectedStart.value = start
      selectedEnd.value = end
    }
    if (focusedPolicy.value && !visiblePoints.value.some((point) => point.id === focusedPolicy.value?.id)) {
      focusedPolicy.value = null
    }
  } catch {
    // Keep the cached chart visible when a background refresh fails.
  }
}
</script>

<template>
  <section class="page-panel policy-graph" aria-labelledby="policy-graph-title">
    <header class="page-heading policy-heading">
      <div class="policy-heading-copy">
        <span class="eyebrow">POLICY TIMELINE</span>
        <h1 id="policy-graph-title">政策图谱</h1>
        <p class="policy-heading-lede">
          按发布时间浏览已入库政策。两种视图共用同一批数据：图谱按类别分轨，便于横向比较；时间轴把各类节点叠加到同一坐标，便于观察长期节奏。
        </p>
      </div>
      <div v-if="!loading && activeTab === 'graph'" class="policy-heading-meta">
        <span class="count-chip" :title="`当前视图 ${visibleCount} 篇，政策库共 ${total} 篇`">
          {{ visibleCount }} / {{ total }} 篇
        </span>
        <span class="policy-heading-meta-caption">当前视图 / 库内总量</span>
      </div>
    </header>

    <div class="view-switch">
      <div class="view-tabs" role="tablist" aria-label="政策时间视图">
        <button
          id="graph-tab"
          type="button"
          role="tab"
          aria-controls="graph-panel"
          :aria-selected="activeTab === 'graph'"
          :tabindex="activeTab === 'graph' ? 0 : -1"
          @click="switchTab('graph')"
          @keydown="onTabKeydown($event, 'graph')"
        >
          <span class="view-tab-label">政策图谱</span>
          <span class="view-tab-description" aria-hidden="true">类别分轨</span>
        </button>
        <button
          id="nodes-tab"
          type="button"
          role="tab"
          aria-controls="nodes-panel"
          :aria-selected="activeTab === 'nodes'"
          :tabindex="activeTab === 'nodes' ? 0 : -1"
          @click="switchTab('nodes')"
          @keydown="onTabKeydown($event, 'nodes')"
        >
          <span class="view-tab-label">政策时间轴</span>
          <span class="view-tab-description" aria-hidden="true">节点叠加</span>
        </button>
      </div>
      <p class="view-switch-hint" aria-hidden="true">
        {{ activeTab === 'graph' ? '当前：按类别分轨对照' : '当前：全部类别叠加在一条时间轴上' }}
      </p>
    </div>

    <div
      v-if="activeTab === 'graph'"
      id="graph-panel"
      class="view-panel"
      role="tabpanel"
      aria-labelledby="graph-tab"
    >
      <PageLoading v-if="loading && points.length === 0" label="正在加载政策图谱…" />
      <template v-else-if="errorMessage && points.length === 0">
        <p role="alert" class="state-card error-state">{{ errorMessage }}</p>
        <div class="graph-actions">
          <button type="button" @click="loadTimeline">重试</button>
        </div>
      </template>
      <p v-else-if="points.length === 0" class="state-card">政策库暂无政策。</p>
      <template v-else>
        <p v-if="truncated" role="status" class="graph-notice">
          政策库共 {{ total }} 篇，时间轴仅展示最早的 {{ points.length }} 篇。
        </p>

        <section class="graph-controls" aria-labelledby="graph-categories-title">
          <fieldset class="graph-category-fieldset">
            <legend id="graph-categories-title">显示类别</legend>
            <div class="graph-category-list">
              <label v-for="category in categories" :key="category.id" class="graph-category">
                <input v-model="selectedCategoryIds" type="checkbox" :value="category.id" />
                <span
                  class="category-marker"
                  :class="`shape-${category.shape}`"
                  :style="{ backgroundColor: category.color }"
                  aria-hidden="true"
                ></span>
                <span>{{ category.name }}</span>
                <small :title="`库内共 ${category.count} 篇`">{{ rangeCount(category.id) }} 篇</small>
              </label>
            </div>
          </fieldset>
          <div class="graph-actions">
            <button type="button" :disabled="allSelected" @click="selectAllCategories">
              全选
            </button>
            <button type="button" :disabled="selectedCategoryIds.length === 0" @click="clearCategories">
              清空
            </button>
          </div>
        </section>

        <section
          v-if="fullRange && selectedRange"
          class="range-control"
          aria-labelledby="range-control-title"
        >
          <div class="range-heading">
            <strong id="range-control-title">时间范围</strong>
            <span class="range-help">拖动两端调整起止，拖动中间平移；也可用方向键微调。</span>
            <div class="range-presets" role="group" aria-label="快捷时间范围">
              <button
                v-for="preset in RANGE_PRESETS"
                :key="preset.key"
                type="button"
                :aria-label="preset.ariaLabel"
                :class="{ active: activePresetKey === preset.key }"
                :aria-pressed="activePresetKey === preset.key"
                @click="applyRangePreset(preset)"
              >
                {{ preset.label }}
              </button>
              <button
                type="button"
                :class="{ active: isFullRange }"
                :aria-pressed="isFullRange"
                @click="resetRange"
              >
                全部
              </button>
            </div>
          </div>
          <div
            ref="rangeTrack"
            class="range-track"
            data-testid="range-track"
            @pointerdown="onTrackPointerDown"
          >
            <span
              v-for="mark in brushMarks"
              :key="mark.id"
              class="brush-mark"
              :style="{ left: mark.left, backgroundColor: mark.color }"
              :title="mark.title"
            ></span>
            <div
              class="range-window"
              :style="selectionStyle"
              @pointerdown.stop="beginDrag('move', $event)"
            >
              <button
                class="range-handle"
                type="button"
                aria-label="调整起始时间"
                @pointerdown.stop="beginDrag('start', $event)"
                @keydown.left.prevent="nudgeRange('start', -1, $event.shiftKey)"
                @keydown.right.prevent="nudgeRange('start', 1, $event.shiftKey)"
              ></button>
              <button
                class="range-grip"
                type="button"
                aria-label="左右移动时间范围"
                @pointerdown.stop="beginDrag('move', $event)"
                @keydown.left.prevent="nudgeRange('move', -1, $event.shiftKey)"
                @keydown.right.prevent="nudgeRange('move', 1, $event.shiftKey)"
              ></button>
              <button
                class="range-handle"
                type="button"
                aria-label="调整结束时间"
                @pointerdown.stop="beginDrag('end', $event)"
                @keydown.left.prevent="nudgeRange('end', -1, $event.shiftKey)"
                @keydown.right.prevent="nudgeRange('end', 1, $event.shiftKey)"
              ></button>
            </div>
          </div>
          <div class="range-ends">
            <span>{{ fullStartLabel }}</span>
            <span>{{ fullEndLabel }}</span>
          </div>
        </section>

        <section v-if="selectedRange" class="range-summary" aria-label="区间统计">
          <div class="range-summary-main" aria-live="polite">
            <span class="range-summary-label">区间统计</span>
            <strong>{{ rangeSummaryLabel }}</strong>
            <span>{{ visibleCount }} 篇 · {{ visibleCategoryCount }} 个类别</span>
          </div>
          <button type="button" :disabled="isFullRange" @click="resetRange">清除选择</button>
        </section>

        <div class="timeline-focus" :class="{ muted: !focusedPolicy }">
          <template v-if="focusedPolicy && focusedCategory">
            <span
              class="category-marker"
              :class="`shape-${focusedCategory.shape}`"
              :style="{ backgroundColor: focusedCategory.color }"
              aria-hidden="true"
            ></span>
            <div class="timeline-focus-copy">
              <strong>{{ focusedPolicy.title }}</strong>
              <span>
                {{ formatBeijingTime(focusedPolicy.published_at) }} ·
                {{ focusedCategory.name }} · {{ focusedPolicy.publisher }}
              </span>
            </div>
            <RouterLink
              :to="{ name: 'policy-detail', params: { policyId: focusedPolicy.id } }"
            >
              查看详情
            </RouterLink>
          </template>
          <span v-else>将鼠标移到时间点或使用 Tab 键聚焦，查看政策信息；点击进入详情。</span>
        </div>

        <p v-if="chartEmptyMessage" class="state-card">{{ chartEmptyMessage }}</p>
        <div
          v-else
          class="timeline-shell"
          :style="{ '--axis-height': `${AXIS_HEIGHT}px` }"
        >
          <div class="timeline-label-column">
            <div class="timeline-label-spacer">类别</div>
            <div
              v-for="lane in lanes"
              :key="lane.category.id"
              class="timeline-lane-label"
              :title="lane.category.name"
              :style="{ height: `${lane.height}px` }"
            >
              <span
                class="category-marker"
                :class="`shape-${lane.category.shape}`"
                :style="{ backgroundColor: lane.category.color }"
                aria-hidden="true"
              ></span>
              <span class="timeline-lane-name">{{ lane.category.name }}</span>
            </div>
          </div>
          <div
            ref="timelineViewport"
            class="timeline-scroll"
            tabindex="0"
            aria-label="政策时间轴"
          >
            <div
              class="timeline-canvas"
              :style="{ width: `${chartWidth}px`, height: `${chartHeight}px` }"
              role="group"
              aria-label="政策时间轴"
            >
              <div class="timeline-axis" aria-hidden="true">
                <span
                  v-for="tick in ticks"
                  :key="`axis-${tick.major}-${tick.x}-${tick.label}`"
                  class="timeline-tick"
                  :style="{ left: `${tick.x}px` }"
                >
                  <span
                    v-if="tick.label"
                    class="timeline-tick-label"
                    :class="tickLabelClass(tick)"
                  >
                    {{ tick.label }}
                  </span>
                </span>
              </div>
              <span
                v-for="tick in ticks"
                :key="`grid-${tick.major}-${tick.x}-${tick.label}`"
                class="timeline-grid-line"
                :class="{ minor: !tick.major }"
                :style="{ left: `${tick.x}px` }"
                aria-hidden="true"
              ></span>
              <div class="timeline-lanes" :style="{ top: `${AXIS_HEIGHT}px` }">
                <div
                  v-for="lane in lanes"
                  :key="`lane-${lane.category.id}`"
                  class="timeline-lane"
                  :style="{ height: `${lane.height}px` }"
                >
                  <RouterLink
                    v-for="point in lane.points"
                    :key="point.id"
                    class="timeline-point"
                    :class="{ 'is-focused': focusedPolicy?.id === point.id }"
                    :style="{ left: `${point.x}px`, top: `${point.y}px` }"
                    :to="{ name: 'policy-detail', params: { policyId: point.id } }"
                    :aria-label="pointAriaLabel(point)"
                    :title="pointAriaLabel(point)"
                    data-testid="timeline-point"
                    @mouseenter="focusPoint(point)"
                    @focus="focusPoint(point)"
                  >
                    <span
                      class="category-marker"
                      :class="`shape-${pointShape(point)}`"
                      :style="{ backgroundColor: pointColor(point) }"
                      aria-hidden="true"
                    ></span>
                  </RouterLink>
                </div>
              </div>
            </div>
          </div>
        </div>
        <p class="timeline-hint">
          时间轴按北京时间显示；拖动上方时间范围调整起止，拖动中间平移；也可用方向键微调。
        </p>
      </template>
    </div>
    <div
      v-else
      id="nodes-panel"
      class="view-panel"
      role="tabpanel"
      aria-labelledby="nodes-tab"
    >
      <PolicyNodeTimeline />
    </div>
  </section>
</template>
