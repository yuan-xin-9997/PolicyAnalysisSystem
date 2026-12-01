<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import { ApiError, apiRequest } from '../../api/client'
import type { MeetingBaseline, MeetingWordingResult, WordingFrequency } from '../../api/types'

const props = defineProps<{ chartSelection: { policyId: number } | null }>()
const report = ref<MeetingWordingResult | null>(null)
const selected = ref<number | null>(null)
const comparison = ref<MeetingBaseline>('year_over_year')
const loading = ref(true)
const error = ref('')
let lastRequest = 0

const baselineLabel = computed(() => comparison.value === 'previous' ? '上一场经济会议' : '上年同期经济会议')
const sources = computed(() => [
  { key: 'current' as const, label: '本期', link: '查看本期通稿', meeting: report.value?.current },
  { key: 'baseline' as const, label: baselineLabel.value, link: '查看基准通稿', meeting: report.value?.baseline },
])

async function load(): Promise<void> {
  const request = ++lastRequest
  const query: Record<string, string | number> = { comparison: comparison.value }
  if (selected.value !== null) query.policy_id = selected.value
  error.value = ''
  loading.value = true
  try {
    const next = await apiRequest<MeetingWordingResult>('/analysis/meeting-wording', { query })
    if (request === lastRequest) {
      report.value = next
      selected.value = next.current?.policy_id ?? null
    }
  } catch (cause) {
    if (request === lastRequest) error.value = cause instanceof ApiError ? cause.message : '会议措辞对照加载失败。'
  } finally {
    if (request === lastRequest) loading.value = false
  }
}

watch(() => props.chartSelection, (selection) => {
  if (selection && report.value?.meetings.some((item) => item.policy_id === selection.policyId)) {
    selected.value = selection.policyId
    void load()
    // Do not auto-scroll: the page jump moved the chart away between the
    // two clicks of a double-click/double-tap and made it impossible to open
    // the policy on touch screens.
  }
})
onMounted(() => void load())

function frequency(value: WordingFrequency): string {
  return `${value.count} 次 / ${value.per_thousand.toFixed(2)}`
}

function signed(delta: number): string {
  return `${delta > 0 ? '+' : ''}${delta.toFixed(2)}`
}
</script>

<template>
  <section class="wording" aria-labelledby="meeting-wording-title">
    <header class="wording-header">
      <div>
        <h3 id="meeting-wording-title">会议措辞对照</h3>
        <p>中央政治局经济议程</p>
      </div>
      <div v-if="report?.meetings.length" class="wording-filters">
        <label>
          本期会议
          <select v-model="selected" @change="load">
            <option v-for="meeting in report.meetings" :key="meeting.policy_id" :value="meeting.policy_id">
              {{ meeting.occurred_on }}{{ meeting.slot === 'extra' ? ' · 临时经济会议' : '' }} · {{ meeting.title }}
            </option>
          </select>
        </label>
        <label>
          对照基准
          <select v-model="comparison" @change="load">
            <option value="year_over_year">同比 · 上年同期</option>
            <option value="previous">较上次 · 上一场经济会议</option>
          </select>
        </label>
      </div>
    </header>

    <p v-if="loading" role="status">正在加载会议措辞对照…</p>
    <p v-else-if="error" role="alert">{{ error }} <button type="button" @click="load">重试</button></p>
    <p v-else-if="report?.status === 'no_meetings'">暂无已入库的中央政治局经济会议通稿。</p>
    <template v-else-if="report">
      <div class="wording-sources">
        <article v-for="source in sources" :key="source.key">
          <h4>{{ source.label }}</h4>
          <template v-if="source.meeting">
            <p><time :datetime="source.meeting.occurred_on">{{ source.meeting.occurred_on }}</time></p>
            <p>{{ source.meeting.title }}</p>
            <a :href="source.meeting.canonical_url" target="_blank" rel="noopener noreferrer">{{ source.link }}</a>
          </template>
          <p v-else>资料不足</p>
        </article>
      </div>
      <p v-if="report.status === 'missing_baseline'" role="status">缺少可对照的{{ baselineLabel }}。</p>
      <p v-else-if="report.status === 'insufficient_text'" role="status">本期或基准通稿缺少可识别的经济议程正文。</p>
      <template v-else>
        <p class="wording-method">频次显示为「出现次数 / 每千汉字次数」，差值按每千汉字计算。词表 v{{ report.lexicon_version }}</p>
        <p v-if="!report.topics.length">两期经济议程均未命中核心词。</p>
        <details v-for="(topic, index) in report.topics" :key="topic.key" :open="index === 0">
          <summary>
            <strong>{{ topic.name }}</strong>
            <span>本期 {{ frequency(topic.current) }} · 基准 {{ frequency(topic.baseline) }}</span>
            <span :class="{ positive: topic.delta_per_thousand > 0, negative: topic.delta_per_thousand < 0 }">
              {{ signed(topic.delta_per_thousand) }}
            </span>
          </summary>
          <div v-if="topic.evidence" class="wording-evidence">
            <h4>「{{ topic.evidence.subject }}」原句 · 措辞变化待复核</h4>
            <div class="wording-quotes">
              <div v-for="source in sources" :key="source.key">
                <p>{{ source.label }}</p>
                <blockquote><template
                  v-for="(part, partIndex) in topic.evidence[source.key]"
                  :key="partIndex"
                ><mark v-if="part.changed">{{ part.text }}</mark><span v-else>{{ part.text }}</span></template></blockquote>
              </div>
            </div>
          </div>
          <div class="table-wrap">
            <table :aria-label="`${topic.name}核心词频`">
              <thead>
                <tr><th>核心词</th><th>本期</th><th>基准</th><th>每千字差值</th></tr>
              </thead>
              <tbody>
                <tr v-for="term in topic.terms" :key="term.term">
                  <th scope="row">
                    {{ term.term }}
                    <small v-if="!term.baseline.count && term.current.count">本期出现</small>
                  </th>
                  <td>{{ frequency(term.current) }}</td>
                  <td>{{ frequency(term.baseline) }}</td>
                  <td>{{ signed(term.delta_per_thousand) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-if="!topic.evidence" class="wording-method">暂无可成对展示的措辞变化。</p>
        </details>
      </template>
    </template>
  </section>
</template>

<style scoped>
.wording {
  margin: 1rem 0;
  padding: clamp(0.875rem, 2vw, 1.25rem);
  border: 1px solid #dce5de;
  border-radius: 12px;
  background: #fff;
  color: #193b31;
  overflow-wrap: anywhere;
}
.wording h3, .wording h4, .wording p { margin: 0; }
.wording-header, .wording-filters {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 0.75rem 1rem;
}
.wording-header { justify-content: space-between; margin-bottom: 1rem; }
.wording-header p, .wording-method { font-size: 0.875rem; color: #4d645a; }
.wording-filters { flex: 1 1 31rem; justify-content: end; }
.wording-filters label { display: grid; gap: 0.25rem; font-size: 0.875rem; min-width: 0; }
.wording-filters label:first-child { flex: 1 1 18rem; }
.wording-filters select {
  width: 100%;
  min-height: 2.45rem;
  padding: 0.35rem 0.55rem;
  border: 1px solid #becdc3;
  border-radius: 6px;
  color: inherit;
  background: #fff;
}
.wording-sources, .wording-quotes {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.75rem;
}
.wording-sources { margin-bottom: 0.85rem; }
.wording-sources article, .wording-quotes div { background: #f3f7f4; border-radius: 8px; padding: 0.75rem; }
.wording-sources h4, .wording-quotes p { font-size: 0.875rem; color: #4d645a; }
.wording-sources time { font-variant-numeric: tabular-nums; }
.wording-sources a { display: inline-block; margin-top: 0.4rem; }
.wording details { margin-top: 0.55rem; border: 1px solid #dce5de; border-radius: 8px; }
.wording details[open] { padding-bottom: 0.65rem; }
.wording summary { cursor: pointer; padding: 0.65rem 0.75rem; }
.wording summary span { display: inline-block; margin-left: 0.65rem; font-size: 0.875rem; }
.wording summary span:last-child { font-variant-numeric: tabular-nums; font-weight: 600; }
.positive { color: #8b4310; }
.negative { color: #245384; }
.wording-evidence, .wording .table-wrap, .wording details > p { margin: 0.5rem 0.75rem 0; }
.wording-evidence h4 { margin-bottom: 0.4rem; }
.wording blockquote { margin: 0.3rem 0 0; }
.wording mark { background: #fbe3a9; color: #432903; }
.wording small { margin-left: 0.35rem; color: #774207; white-space: nowrap; }
.wording table { font-size: 0.9rem; }
.wording td { white-space: nowrap; }
@media (max-width: 630px) {
  .wording-sources, .wording-quotes { grid-template-columns: 1fr; }
  .wording-filters { justify-content: start; }
}
</style>
