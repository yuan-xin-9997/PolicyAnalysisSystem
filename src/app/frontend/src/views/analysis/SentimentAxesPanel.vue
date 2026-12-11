<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import { ApiError, apiRequest } from '../../api/client'
import type { AxisValue, MeetingAxes, SentimentAxesResult, SubjectValue } from '../../api/types'

const props = defineProps<{ categoryId: string }>()

const comparison = ref<'year_over_year' | 'previous'>('year_over_year')
const report = ref<SentimentAxesResult | null>(null)
const selectedPolicyId = ref<number | null>(null)
const loading = ref(false)
const error = ref('')
let lastRequest = 0

const items = computed(() => report.value?.items ?? [])
const selected = computed<MeetingAxes | null>(
  () => items.value.find((item) => item.policy_id === selectedPolicyId.value) ?? items.value.at(-1) ?? null,
)

const axisDefinitions = computed(() => new Map((report.value?.axes ?? []).map((axis) => [axis.key, axis])))
const subjectDefinitions = computed(() =>
  new Map((report.value?.subjects ?? []).map((subject) => [subject.key, subject])),
)

const baselineLabel = computed(() => (comparison.value === 'previous' ? '上一场会议' : '上年同月'))

const subjects = computed(() =>
  (selected.value?.subjects ?? [])
    .filter((subject) => subject.count > 0 || (subject.baseline_count ?? 0) > 0)
    .sort((left, right) => {
      const leftDelta = Math.abs(left.delta_per_thousand ?? 0)
      const rightDelta = Math.abs(right.delta_per_thousand ?? 0)
      return rightDelta - leftDelta || right.count - left.count
    }),
)

const silentSubjects = computed(() =>
  (selected.value?.subjects ?? []).filter(
    (subject) => subject.count === 0 && (subject.baseline_count ?? 0) === 0,
  ),
)

async function load(): Promise<void> {
  if (!props.categoryId) return
  const request = ++lastRequest
  loading.value = true
  error.value = ''
  try {
    const result = await apiRequest<SentimentAxesResult>('/analysis/sentiment-axes', {
      query: { category_id: props.categoryId, comparison: comparison.value },
    })
    if (request !== lastRequest) return
    report.value = result
    if (!result.items.some((item) => item.policy_id === selectedPolicyId.value)) {
      selectedPolicyId.value = result.items.at(-1)?.policy_id ?? null
    }
  } catch (cause) {
    if (request === lastRequest) {
      error.value = cause instanceof ApiError ? cause.message : '会议刻度加载失败。'
    }
  } finally {
    if (request === lastRequest) loading.value = false
  }
}

watch(() => props.categoryId, () => void load())
onMounted(() => void load())

function position(score: number | null): number {
  if (score === null) return 50
  return Math.min(100, Math.max(0, (score + 100) / 2))
}

function signed(value: number | null | undefined, digits = 1): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(digits)}`
}

function deltaClass(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return ''
  if (value >= 5) return 'up'
  if (value <= -5) return 'down'
  return ''
}

function axisName(key: string): string {
  return axisDefinitions.value.get(key)?.name ?? key
}

function axisLeft(key: string): string {
  return axisDefinitions.value.get(key)?.left_label ?? '左'
}

function axisRight(key: string): string {
  return axisDefinitions.value.get(key)?.right_label ?? '右'
}

function subjectName(key: string): string {
  return subjectDefinitions.value.get(key)?.name ?? key
}

function subjectDescription(key: string): string {
  return subjectDefinitions.value.get(key)?.description ?? ''
}

function termSummary(axis: AxisValue, side: 'left' | 'right'): string {
  const terms = side === 'left' ? axis.left_terms : axis.right_terms
  return terms.map((term) => `${term.term}×${term.count}`).join('、')
}

function subjectTerms(subject: SubjectValue): string {
  return subject.terms.map((term) => `${term.term}×${term.count}`).join('、')
}
</script>

<template>
  <section class="axes" aria-labelledby="sentiment-axes-title">
    <header class="axes-head">
      <div>
        <h3 id="sentiment-axes-title">会议刻度与主体</h3>
        <p>
          刻度是成对的两极：一是「发展 ↔ 安全」，二是「需求 ↔ 供给」。得分落在 -100 到 100 之间，
          0 表示两极用词相当；命中词不足 3 次时不给刻度，只显示「证据不足」。
          主体一栏记录的是被点名的次数（每千字），0 表示这场会议没有提到它。
        </p>
      </div>
      <div class="axes-controls">
        <div class="segmented" role="group" aria-label="刻度对照基准">
          <button
            type="button"
            :class="{ active: comparison === 'year_over_year' }"
            @click="comparison = 'year_over_year'; load()"
          >
            同比
          </button>
          <button
            type="button"
            :class="{ active: comparison === 'previous' }"
            @click="comparison = 'previous'; load()"
          >
            较上次
          </button>
        </div>
        <label class="meeting-select">
          会议
          <select v-model="selectedPolicyId" :disabled="!items.length">
            <option v-for="item in items" :key="item.policy_id" :value="item.policy_id">
              {{ item.occurred_on }}
            </option>
          </select>
        </label>
      </div>
    </header>

    <p v-if="error" class="state-card error-state" role="alert">{{ error }}</p>
    <p v-else-if="loading" class="state-card">正在计算刻度…</p>
    <template v-else-if="selected">
      <p v-if="report && report.excluded > 0" class="axes-note">
        另有 {{ report.excluded }} 场会议不含经济议程，未参与刻度计算。
      </p>

      <div class="axis-list">
        <article v-for="axis in selected.axes" :key="axis.key" class="axis-row">
          <header>
            <strong>{{ axisName(axis.key) }}</strong>
            <span class="axis-value">
              <template v-if="axis.score === null">证据不足（{{ axis.left_count + axis.right_count }} 次命中）</template>
              <template v-else>
                {{ axis.score > 0 ? '+' : '' }}{{ axis.score }}
                <em v-if="axis.delta !== null" :class="deltaClass(axis.delta)">
                  （较{{ baselineLabel }}{{ signed(axis.delta) }}）
                </em>
              </template>
            </span>
          </header>
          <div class="axis-track" :title="`${axisLeft(axis.key)} ${axis.left_count} 次 / ${axisRight(axis.key)} ${axis.right_count} 次`">
            <span class="pole left">{{ axisLeft(axis.key) }}</span>
            <div class="rail">
              <span class="mid" />
              <span
                v-if="axis.baseline_score !== null"
                class="marker baseline"
                :style="{ left: `${position(axis.baseline_score)}%` }"
                :title="`${baselineLabel} ${axis.baseline_score}`"
              />
              <span
                v-if="axis.score !== null"
                class="marker current"
                :style="{ left: `${position(axis.score)}%` }"
              />
            </div>
            <span class="pole right">{{ axisRight(axis.key) }}</span>
          </div>
          <p class="axis-terms">
            <span>{{ axisLeft(axis.key) }} {{ axis.left_count }} 次</span>
            <small v-if="termSummary(axis, 'left')">{{ termSummary(axis, 'left') }}</small>
            <span class="divider">|</span>
            <span>{{ axisRight(axis.key) }} {{ axis.right_count }} 次</span>
            <small v-if="termSummary(axis, 'right')">{{ termSummary(axis, 'right') }}</small>
          </p>
        </article>
      </div>

      <div class="table-wrap" tabindex="0" aria-label="主体提及，可横向滚动">
        <table class="data-table">
          <thead>
            <tr>
              <th>主体</th>
              <th>本期（次/千字）</th>
              <th>{{ baselineLabel }}</th>
              <th>变化</th>
              <th>命中词</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="subject in subjects" :key="subject.key">
              <td>
                {{ subjectName(subject.key) }}
                <small class="subject-hint">{{ subjectDescription(subject.key) }}</small>
              </td>
              <td>{{ subject.count }} · {{ subject.per_thousand.toFixed(2) }}</td>
              <td>
                <template v-if="subject.baseline_per_thousand === null">—</template>
                <template v-else>
                  {{ subject.baseline_count }} · {{ subject.baseline_per_thousand.toFixed(2) }}
                </template>
              </td>
              <td :class="deltaClass(subject.delta_per_thousand)">
                {{ signed(subject.delta_per_thousand, 2) }}
              </td>
              <td class="quote-cell">{{ subjectTerms(subject) || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <p v-if="silentSubjects.length" class="axes-muted">
        本场未提到的：{{ silentSubjects.map((item) => subjectName(item.key)).join('、') }}
      </p>

      <details v-if="report?.rejected_axes.length" class="axes-notes">
        <summary>为什么只有两条刻度</summary>
        <ul>
          <li v-for="axis in report.rejected_axes" :key="axis.key">
            <strong>{{ axis.name }}</strong>：{{ axis.reason }}
          </li>
        </ul>
        <p>
          刻度得分是「左极词频 − 右极词频」除以两者之和，与篇幅无关；主体计数按每千字归一，
          所以长短通稿可比。样本只有几场时，主体计数的波动很大，宜看趋势不宜看单点。
        </p>
      </details>
    </template>
    <p v-else class="state-card">该类别还没有可计算的会议。</p>
  </section>
</template>

<style scoped>
.axes { margin-top: 26px; padding-top: 22px; border-top: 1px solid #e5eae6; display: grid; gap: 16px; }
.axes-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 18px; flex-wrap: wrap; }
.axes-head h3 { margin: 0 0 6px; color: #153c32; font: 700 18px/1.3 ui-serif, Georgia, "Songti SC", serif; }
.axes-head p { max-width: 620px; margin: 0; color: #65736d; font-size: 13px; line-height: 1.7; }
.axes-controls { display: flex; align-items: flex-end; gap: 12px; flex-wrap: wrap; }
.segmented { display: inline-flex; border: 1px solid #cbd4cf; border-radius: 10px; overflow: hidden; }
.segmented button { min-height: 34px; padding: 0 14px; border: 0; background: #fff; color: #3c4f46; font-size: 13px; cursor: pointer; }
.segmented button.active { background: #1f5a4b; color: #f7f3e8; font-weight: 700; }
.meeting-select { font-size: 12px; }
.axes-note { margin: 0; color: #7a8a83; font-size: 12px; }
.axis-list { display: grid; gap: 14px; }
.axis-row { padding: 14px; border: 1px solid #eef1ee; border-radius: 12px; background: #fbfcfb; }
.axis-row header { display: flex; justify-content: space-between; align-items: baseline; gap: 10px; }
.axis-row strong { color: #153c32; font-size: 14px; }
.axis-value { color: #34473f; font-size: 14px; font-weight: 700; }
.axis-value em { font-style: normal; font-size: 12px; font-weight: 600; }
.axis-track { display: flex; align-items: center; gap: 10px; margin-top: 10px; }
.pole { flex: 0 0 auto; color: #7a8a83; font-size: 12px; }
.rail { position: relative; flex: 1 1 auto; height: 8px; border-radius: 999px; background: linear-gradient(90deg, #dfeae4, #f0ece1); }
.mid { position: absolute; left: 50%; top: -3px; width: 1px; height: 14px; background: #c3cec8; }
.marker { position: absolute; top: 50%; width: 11px; height: 11px; border-radius: 50%; transform: translate(-50%, -50%); }
.marker.baseline { border: 2px solid #b7a170; background: #fff; }
.marker.current { background: #1f5a4b; box-shadow: 0 0 0 2px #fff; }
.axis-terms { margin: 10px 0 0; display: flex; flex-wrap: wrap; gap: 6px; align-items: baseline; color: #4a5a52; font-size: 12px; }
.axis-terms small { color: #8b978f; }
.divider { color: #cbd4cf; }
.subject-hint { display: block; color: #8b978f; font-size: 11px; margin-top: 2px; }
.quote-cell { max-width: 320px; overflow-wrap: anywhere; color: #4a5a52; }
.up { color: #27614f; font-weight: 700; }
.down { color: #a2392f; font-weight: 700; }
.axes-muted { margin: 0; color: #8b978f; font-size: 12px; }
.axes-notes summary { cursor: pointer; color: #153c32; font-weight: 700; font-size: 13px; }
.axes-notes ul { margin: 12px 0 0; padding-left: 18px; display: grid; gap: 6px; color: #4a5a52; font-size: 12px; line-height: 1.7; }
.axes-notes p { margin: 12px 0 0; color: #7a8a83; font-size: 12px; line-height: 1.7; }
</style>
