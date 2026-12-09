<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import { ApiError, apiRequest } from '../../api/client'
import type { SentimentDeltaPoint, SentimentDeltaResult } from '../../api/types'

const props = defineProps<{ categoryId: string }>()

const comparison = ref<'year_over_year' | 'previous'>('year_over_year')
const report = ref<SentimentDeltaResult | null>(null)
const loading = ref(false)
const error = ref('')
let lastRequest = 0

const baselineLabel = computed(() =>
  comparison.value === 'previous' ? '较上次会议' : '较上年同月',
)

const rows = computed(() => report.value?.items ?? [])

async function load(): Promise<void> {
  if (!props.categoryId) return
  const request = ++lastRequest
  loading.value = true
  error.value = ''
  try {
    const result = await apiRequest<SentimentDeltaResult>('/analysis/sentiment-deltas', {
      query: { category_id: props.categoryId, comparison: comparison.value },
    })
    if (request === lastRequest) report.value = result
  } catch (cause) {
    if (request === lastRequest) {
      error.value = cause instanceof ApiError ? cause.message : '情绪差分加载失败。'
    }
  } finally {
    if (request === lastRequest) loading.value = false
  }
}

watch(() => props.categoryId, () => void load())
onMounted(() => void load())

function signed(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(1)}`
}

function deltaClass(item: SentimentDeltaPoint): string {
  if (item.delta === null) return ''
  if (item.delta >= 5) return 'up'
  if (item.delta <= -5) return 'down'
  return ''
}
</script>

<template>
  <section class="delta" aria-labelledby="sentiment-delta-title">
    <header class="delta-head">
      <div>
        <h3 id="sentiment-delta-title">情绪差分</h3>
        <p>
          单篇的绝对得分没有可比性：同一场会议如果多带了纪检或法治议程，安全词会凭空变多。
          这里只对经济议程计分，并给出相对基准的变化与「消失的词」。
        </p>
      </div>
      <div class="delta-toggle" role="group" aria-label="情绪差分基准">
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
    </header>

    <p v-if="error" class="state-card error-state" role="alert">{{ error }}</p>
    <p v-else-if="loading" class="state-card">正在计算情绪差分…</p>
    <template v-else-if="report">
      <p v-if="report.excluded > 0" class="delta-note">
        已排除 {{ report.excluded }} 场不含经济议程的会议（如防汛抗旱、人事、审议条例），
        它们不计入「发展 ↔ 安全」轴。
      </p>
      <div v-if="rows.length" class="table-wrap" tabindex="0" aria-label="情绪差分，可横向滚动">
        <table class="data-table">
          <thead>
            <tr>
              <th>会议</th>
              <th>得分</th>
              <th>{{ baselineLabel }}</th>
              <th>变化</th>
              <th>消失的词</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in rows" :key="item.policy_id">
              <td>{{ item.occurred_on }}</td>
              <td>{{ item.score > 0 ? '+' : '' }}{{ item.score }}</td>
              <td>
                <template v-if="item.baseline_score === null">—</template>
                <template v-else>
                  {{ item.baseline_occurred_on }} · {{ item.baseline_score > 0 ? '+' : '' }}{{ item.baseline_score }}
                </template>
              </td>
              <td :class="deltaClass(item)">{{ signed(item.delta) }}</td>
              <td class="term-cell">
                <template v-if="(item.disappeared ?? []).length">
                  <span
                    v-for="term in (item.disappeared ?? []).slice(0, 8)"
                    :key="term.term"
                    class="term-chip"
                    :title="`基准 ${term.baseline_count} 次 · 此前连续 ${term.consecutive_before} 场`"
                  >
                    {{ term.term }}<template v-if="term.consecutive_before >= 2"> · {{ term.consecutive_before }}场</template>
                  </span>
                </template>
                <span v-else class="muted">—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="state-card">该类别还没有可对比的会议。</p>
      <p class="delta-method">
        「消失的词」= 本次没有、但基准通稿里有，或此前连续两场以上出现过的词表词汇；
        括号内数字是它在此前连续多少场会议中出现。词表与会议解读共用同一份，版本
        v{{ report.model.version }}。
      </p>
    </template>
  </section>
</template>

<style scoped>
.delta { margin-top: 26px; padding-top: 22px; border-top: 1px solid #e5eae6; display: grid; gap: 14px; }
.delta-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 18px; flex-wrap: wrap; }
.delta-head h3 { margin: 0 0 6px; color: #153c32; font: 700 18px/1.3 ui-serif, Georgia, "Songti SC", serif; }
.delta-head p { max-width: 620px; margin: 0; color: #65736d; font-size: 13px; line-height: 1.7; }
.delta-toggle { display: inline-flex; border: 1px solid #cbd4cf; border-radius: 10px; overflow: hidden; }
.delta-toggle button {
  min-height: 34px; padding: 0 14px; border: 0; background: #fff; color: #3c4f46; font-size: 13px; cursor: pointer;
}
.delta-toggle button.active { background: #1f5a4b; color: #f7f3e8; font-weight: 700; }
.delta-note {
  margin: 0; padding: 9px 12px; border: 1px dashed #d9c9a4; border-radius: 10px;
  background: #fdf8ec; color: #7a6234; font-size: 12px; line-height: 1.6;
}
.delta-method { margin: 0; color: #8b978f; font-size: 12px; line-height: 1.7; }
.term-cell { max-width: 420px; }
.term-chip {
  display: inline-block; margin: 2px 6px 2px 0; padding: 1px 7px; border-radius: 6px;
  background: #f2f6f3; color: #3c4f46; font-size: 12px;
}
.up { color: #27614f; font-weight: 700; }
.down { color: #a2392f; font-weight: 700; }
.muted { color: #8b978f; }
</style>
