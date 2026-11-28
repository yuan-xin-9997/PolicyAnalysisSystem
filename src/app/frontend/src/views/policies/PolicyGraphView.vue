<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'

import { ApiError, apiRequest } from '../../api/client'
import type { PolicyReference, PolicyTimeline, PolicyTimelinePoint } from '../../api/types'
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
const MAX_CHART_WIDTH = 6_000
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

const loading = ref(true)
const errorMessage = ref('')
const points = ref<PolicyTimelinePoint[]>([])
const total = ref(0)
const truncated = ref(false)
const selectedCategoryIds = ref<number[]>([])
const focusedPolicy = ref<PolicyTimelinePoint | null>(null)
const timelineScroll = ref<HTMLElement | null>(null)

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
const visiblePoints = computed(() =>
  points.value.filter((point) => selectedCategorySet.value.has(point.category.id)),
)
const visibleCount = computed(() => visiblePoints.value.length)
const allSelected = computed(
  () =>
    categories.value.length > 0 &&
    selectedCategoryIds.value.length === categories.value.length,
)

const timeRange = computed(() => {
  const times = points.value
    .map((point) => Date.parse(point.published_at))
    .filter((time) => Number.isFinite(time))
  if (times.length === 0) return null
  return { start: Math.min(...times), end: Math.max(...times) }
})
const rangeLabel = computed(() =>
  timeRange.value
    ? `${formatBeijingDate(timeRange.value.start)} 至 ${formatBeijingDate(timeRange.value.end)}`
    : '',
)

const domain = computed(() => {
  const range = timeRange.value
  if (!range) {
    const now = Date.now()
    return { start: now - DAY_MS, end: now + DAY_MS }
  }
  const span = Math.max(range.end - range.start, DAY_MS)
  const padding = Math.max(span * 0.035, 3 * DAY_MS)
  return { start: range.start - padding, end: range.end + padding }
})

const chartWidth = computed(() => {
  const years = (domain.value.end - domain.value.start) / (365.25 * DAY_MS)
  return Math.round(
    Math.min(MAX_CHART_WIDTH, Math.max(MIN_CHART_WIDTH, years * 130 + 160)),
  )
})

const ticks = computed<AxisTick[]>(() => {
  const result: AxisTick[] = []
  const { start, end } = domain.value
  const rawStart = timeRange.value?.start ?? start
  const rawEnd = timeRange.value?.end ?? end
  const spanDays = (end - start) / DAY_MS
  if (spanDays < 120) {
    for (let timestamp = rawStart; timestamp <= rawEnd; timestamp += 7 * DAY_MS) {
      result.push({
        x: xFor(timestamp),
        label: formatBeijingMonthDay(timestamp),
        major: true,
      })
    }
  } else if (spanDays < 300) {
    const first = beijingParts(start)
    let year = first.year
    let month = first.month
    for (let guard = 0; guard < 240; guard += 1) {
      const timestamp = beijingTimestamp(year, month)
      if (timestamp > end) break
      if (timestamp >= start) {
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
    for (let year = startYear; year <= endYear; year += 1) {
      const yearLabel = beijingTimestamp(year, 7)
      if (yearLabel >= rawStart && yearLabel <= rawEnd) {
        result.push({ x: xFor(yearLabel), label: String(year), major: true })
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
  selectedCategoryIds,
  () => {
    if (
      focusedPolicy.value &&
      !selectedCategorySet.value.has(focusedPolicy.value.category.id)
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
    focusedPolicy.value = null
  } catch (error) {
    errorMessage.value = error instanceof ApiError ? error.message : '政策图谱加载失败。'
  } finally {
    loading.value = false
  }
  await nextTick()
  if (timelineScroll.value) {
    timelineScroll.value.scrollLeft = timelineScroll.value.scrollWidth
  }
}

onMounted(loadTimeline)
</script>

<template>
  <section class="page-panel policy-graph" aria-labelledby="policy-graph-title">
    <header class="page-heading">
      <div>
        <span class="eyebrow">POLICY TIMELINE</span>
        <h1 id="policy-graph-title">政策图谱</h1>
        <p>按具体发布时间把政策放到时间轴上；不同类别使用不同颜色和图标，可复选要显示的类别。</p>
      </div>
      <span v-if="!loading" class="count-chip">{{ visibleCount }} / {{ total }} 篇</span>
    </header>

    <p v-if="loading" role="status" class="state-card">正在加载政策图谱…</p>
    <template v-else-if="errorMessage">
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
              <small>{{ category.count }} 篇</small>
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
          <span class="graph-range">{{ rangeLabel }}</span>
        </div>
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

      <p v-if="lanes.length === 0" class="state-card">请至少选择一个类别。</p>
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
            <small>{{ lane.points.length }}</small>
          </div>
        </div>
        <div
          ref="timelineScroll"
          class="timeline-scroll"
          tabindex="0"
          aria-label="政策时间轴，可横向滚动"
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
      <p class="timeline-hint">时间轴按北京时间显示；左右拖动可查看更早或更晚的政策。</p>
    </template>
  </section>
</template>
