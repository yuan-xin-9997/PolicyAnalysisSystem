<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import { ApiError, apiRequest } from '../../api/client'
import type {
  AnalysisTaskSummary,
  InterpretationDetail,
  NarrativeReading,
  PolitburoMeetingOption,
  PolitburoMeetingOptionList,
  PredictionItem,
  PredictionStats,
  CommuniqueChange,
} from '../../api/types'
import { useAuthStore } from '../../stores/auth'

const auth = useAuthStore()
const isAdmin = computed(() => auth.user?.role === 'admin')

const meetings = ref<PolitburoMeetingOption[]>([])
type SeriesFilter = 'all' | 'politburo' | 'cewc'
const seriesFilter = ref<SeriesFilter>('all')
const seriesOptions: Array<{ value: SeriesFilter; label: string }> = [
  { value: 'all', label: '全部会议' },
  { value: 'politburo', label: '政治局会议' },
  { value: 'cewc', label: '中央经济工作会议' },
]
const selected = ref<number | null>(null)
const detail = ref<InterpretationDetail | null>(null)
const stats = ref<PredictionStats | null>(null)

const loadingMeetings = ref(true)
const loadingDetail = ref(false)
const starting = ref(false)
const scanning = ref(false)
const error = ref('')
const notice = ref('')

let pollTimer: ReturnType<typeof setTimeout> | null = null
let disposed = false

const filteredMeetings = computed(() =>
  seriesFilter.value === 'all'
    ? meetings.value
    : meetings.value.filter((meeting) => meeting.series === seriesFilter.value),
)

const changeById = computed(() => {
  const map = new Map<string, CommuniqueChange>()
  for (const change of detail.value?.diff.changes ?? []) map.set(change.change_id, change)
  return map
})

const sectionByKey = computed(() => detail.value?.narrative?.sections ?? [])

const rotation = computed(() => detail.value?.diff.rotation ?? null)
const mainline = computed(() => detail.value?.narrative?.mainline ?? null)
const rotations = computed(() => detail.value?.narrative?.rotations ?? [])
const rotationCandidates = computed(() => rotation.value?.candidates ?? [])
const rotationQualifiers = computed(
  () => (rotation.value?.qualifiers ?? []).filter((item) => item.direction !== 'flat'),
)
// Script-only fallback: the counts stay useful before (or without) a model.
const scriptCandidates = computed(() =>
  rotations.value.length ? [] : rotationCandidates.value.slice(0, 8),
)
const rotationYears = computed(() => (rotation.value?.years ?? []).map((item) => item.year))
const turnLabels: Record<string, string> = { flip: '翻转', shift: '强化' }

function domainLabel(key: string): string {
  return rotationCandidates.value.find((item) => item.domain === key)?.label
    || rotation.value?.domains.find((item) => item.key === key)?.label
    || key
}

function candidateFor(key: string) {
  return rotationCandidates.value.find((item) => item.domain === key)
}

function yearHits(key: string): number[] {
  const domain = rotation.value?.domains.find((item) => item.key === key)
  if (!domain) return []
  return domain.years.map((item) => item.a_hits - item.b_hits)
}

const llmLabel = computed(() => {
  switch (detail.value?.llm_status) {
    case 'succeeded':
      return `大模型已解读${detail.value.llm_model ? ` · ${detail.value.llm_model}` : ''}`
    case 'failed':
      return '大模型调用失败 · 仅脚本差分（不会自动重试）'
    default:
      return '仅脚本差分 · 未使用大模型'
  }
})

const upgradeableCount = computed(() => meetings.value.filter((meeting) => meeting.upgradeable).length)

const structureRows = computed(() => {
  const paragraphs = detail.value?.diff.structure.paragraphs ?? []
  const grouped = new Map<string, { label: string; current: number; baseline: number | null; delta: number | null }>()
  for (const paragraph of paragraphs) {
    if (grouped.has(paragraph.role)) continue
    grouped.set(paragraph.role, {
      label: paragraph.role_label,
      current: paragraph.role_total_han_chars ?? 0,
      baseline: paragraph.role_baseline_han_chars,
      delta: paragraph.role_delta,
    })
  }
  return [...grouped.values()]
})

async function loadMeetings(): Promise<void> {
  loadingMeetings.value = true
  try {
    const seriesQuery = seriesFilter.value === 'all' ? '' : `?series=${seriesFilter.value}`
    const data = await apiRequest<PolitburoMeetingOptionList>(`/analysis/politburo/meetings${seriesQuery}`)
    meetings.value = data.items
    if (selected.value === null && data.items.length > 0) selected.value = data.items[0].policy_id
  } catch (cause) {
    error.value = cause instanceof ApiError ? cause.message : '会议列表加载失败。'
  } finally {
    loadingMeetings.value = false
  }
}

async function loadDetail(policyId: number): Promise<void> {
  loadingDetail.value = true
  error.value = ''
  try {
    detail.value = await apiRequest<InterpretationDetail>(`/analysis/politburo/policies/${policyId}/interpretation`)
  } catch (cause) {
    if (cause instanceof ApiError && cause.status === 404) {
      detail.value = null
    } else {
      error.value = cause instanceof ApiError ? cause.message : '解读加载失败。'
    }
  } finally {
    loadingDetail.value = false
  }
}

async function loadStats(): Promise<void> {
  try {
    stats.value = await apiRequest<PredictionStats>('/analysis/politburo/predictions/stats')
  } catch {
    stats.value = null
  }
}

async function onSelect(): Promise<void> {
  stopPolling()
  notice.value = ''
  if (selected.value === null) return
  await loadDetail(selected.value)
}

watch(seriesFilter, async () => {
  // 系列筛选由后端执行（?series=），切换后重新取列表，避免把全部会议拉到前端再筛。
  await loadMeetings()
  if (selected.value !== null && filteredMeetings.value.some((meeting) => meeting.policy_id === selected.value)) {
    return
  }
  selected.value = filteredMeetings.value.length > 0 ? filteredMeetings.value[0].policy_id : null
  await onSelect()
})

async function startInterpretation(): Promise<void> {
  if (selected.value === null) return
  starting.value = true
  error.value = ''
  try {
    const created = await apiRequest<{ task_id: number; status: string }>('/analysis/politburo/interpretations', {
      method: 'POST',
      body: JSON.stringify({ policy_id: selected.value }),
    })
    notice.value = '解读任务已排队，正在生成差分与解读…'
    await waitForTask(created.task_id)
  } catch (cause) {
    error.value = cause instanceof ApiError ? cause.message : '无法创建解读任务。'
  } finally {
    starting.value = false
  }
}

async function waitForTask(taskId: number, attempt = 0): Promise<void> {
  if (disposed) return
  try {
    const task = await apiRequest<AnalysisTaskSummary>(`/analysis/tasks/${taskId}`)
    if (task.status === 'succeeded') {
      notice.value = '解读完成。'
      if (selected.value !== null) await loadDetail(selected.value)
      await Promise.all([loadMeetings(), loadStats()])
      return
    }
    if (task.status === 'failed') {
      error.value = task.error_summary || '解读任务失败。'
      return
    }
  } catch {
    // 任务刚创建时可能还不可见，继续轮询。
  }
  if (attempt >= 60) {
    error.value = '解读仍在执行，请稍后刷新查看结果。'
    return
  }
  pollTimer = setTimeout(() => void waitForTask(taskId, attempt + 1), 1500)
}

async function scanUninterpreted(): Promise<void> {
  scanning.value = true
  error.value = ''
  try {
    const result = await apiRequest<{ task_ids: number[]; skipped: number }>('/analysis/politburo/scan', {
      method: 'POST',
      body: JSON.stringify({ limit: 5 }),
    })
    notice.value = result.task_ids.length
      ? `已排队 ${result.task_ids.length} 场未解读会议。`
      : '没有待解读的会议。'
    await loadMeetings()
  } catch (cause) {
    error.value = cause instanceof ApiError ? cause.message : '批量排队失败。'
  } finally {
    scanning.value = false
  }
}

async function reviewPrediction(prediction: PredictionItem, outcome: 'hit' | 'miss' | 'unclear'): Promise<void> {
  const note = window.prompt('回看说明（可留空）。回看一经提交不可修改：', '')
  if (note === null) return
  try {
    const updated = await apiRequest<PredictionItem>(`/analysis/politburo/predictions/${prediction.id}/review`, {
      method: 'POST',
      body: JSON.stringify({ outcome, note: note.trim() || null }),
    })
    if (detail.value) {
      detail.value.predictions = detail.value.predictions.map((item) => (item.id === updated.id ? updated : item))
    }
    await loadStats()
  } catch (cause) {
    error.value = cause instanceof ApiError ? cause.message : '提交回看失败。'
  }
}

function stopPolling(): void {
  if (pollTimer !== null) {
    clearTimeout(pollTimer)
    pollTimer = null
  }
}

function readingOf(reading: NarrativeReading): CommuniqueChange | undefined {
  return changeById.value.get(reading.change_id)
}

const kindLabels: Record<string, string> = {
  add: '加',
  delete: '删',
  rewrite: '改',
  reorder: '调序',
  punctuation: '虚词',
}

const colorLabels: Record<string, string> = {
  fact: '原文事实',
  inference: '推断',
  prediction: '预测',
}

const basisLabels: Record<string, string> = {
  policy: '政策含义',
  rhetoric: '行文取舍',
  agenda: '议程结构',
  convention: '表述惯例',
}

function signed(value: number | null): string {
  if (value === null) return '—'
  return `${value > 0 ? '+' : ''}${value}`
}

onMounted(async () => {
  await loadMeetings()
  await loadStats()
  if (selected.value !== null) await loadDetail(selected.value)
})

onBeforeUnmount(() => {
  disposed = true
  stopPolling()
})
</script>

<template>
  <section class="page-panel interpretation">
    <header class="page-heading">
      <div>
        <span class="eyebrow">政策分析</span>
        <h1>会议解读</h1>
        <p>
          对已采集的政治局会议与中央经济工作会议通稿做逐字差分：先由脚本产出可核对的加减改调序与首次/消失清单，再由大模型在受约束的条件下解读。两次会议各自只在同一系列内选基线，不会互相串用。
          每条引文都回原文逐字核对，每条判断都必须带验证指标与期限。
        </p>
      </div>
      <div class="heading-actions">
        <button v-if="isAdmin" class="ghost-button" :disabled="scanning" @click="scanUninterpreted">
          {{ scanning ? '排队中…' : '批量解读未解读会议' }}
        </button>
        <button class="ghost-button" :disabled="loadingMeetings" @click="loadMeetings">刷新列表</button>
      </div>
    </header>

    <p v-if="upgradeableCount > 0" class="upgrade-note">
      有 {{ upgradeableCount }} 场目前只有脚本差分结果（未使用大模型）。配置
      <code>llm.base_url</code> 与 <code>llm.model</code> 后，每日扫描会自动逐批补做大模型解读，
      也可以随时手动点「重新解读这篇」。
    </p>

    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-else-if="notice" class="notice" aria-live="polite">{{ notice }}</p>

    <div class="series-filter" role="group" aria-label="会议系列">
      <button
        v-for="option in seriesOptions"
        :key="option.value"
        type="button"
        :class="{ active: seriesFilter === option.value }"
        @click="seriesFilter = option.value"
      >
        {{ option.label }}
      </button>
    </div>

    <div class="picker form-card">
      <label class="picker-label">
        选择会议
        <select v-model="selected" :disabled="loadingMeetings" @change="onSelect">
          <option v-if="filteredMeetings.length === 0" :value="null">暂无可解读的会议</option>
          <option v-for="meeting in filteredMeetings" :key="meeting.policy_id" :value="meeting.policy_id">
            {{ meeting.occurred_on }} · {{ meeting.title }}
            {{ meeting.llm_status === null ? '' : meeting.llm_status === 'succeeded' ? '（已解读）' : meeting.llm_status === 'disabled' ? '（仅脚本差分）' : '（模型调用失败）' }}
          </option>
        </select>
      </label>
      <button class="primary-button" :disabled="selected === null || starting" @click="startInterpretation">
        {{ starting ? '解读中…' : detail ? '重新解读这篇' : '解读这篇' }}
      </button>
    </div>

    <p v-if="loadingMeetings" class="state-card">正在加载会议列表…</p>
    <p v-else-if="filteredMeetings.length === 0" class="state-card">
      该系列还没有采集到会议通稿。请先在任务中心运行「中央政治局会议」或「中央经济工作会议」采集规则。
    </p>
    <p v-else-if="loadingDetail" class="state-card">正在加载解读结果…</p>

    <p v-else-if="!detail" class="state-card">
      这篇会议还没有解读结果。点击「解读这篇」生成。
    </p>

    <template v-else>
      <section class="summary-card" aria-labelledby="summary-title">
        <div class="summary-head">
          <h2 id="summary-title">{{ detail.narrative?.headline || '脚本差分结果' }}</h2>
          <span class="status-pill" :class="detail.llm_status === 'succeeded' ? '' : 'muted'">{{ llmLabel }}</span>
        </div>
        <p v-if="detail.narrative?.one_liner" class="one-liner">{{ detail.narrative.one_liner }}</p>
        <dl class="meta-grid">
          <div><dt>会议类型</dt><dd>{{ detail.diff.meeting_type_label }}</dd></div>
          <div><dt>议程</dt><dd>{{ detail.diff.agenda_label }}</dd></div>
          <div>
            <dt>对照基准</dt>
            <dd>{{ detail.diff.baseline?.occurred_on || '无可用基线' }}</dd>
          </div>
          <div><dt>历史参与比对</dt><dd>{{ detail.diff.term_matrix.history_meetings }} 场</dd></div>
        </dl>
      </section>

      <section class="block" aria-labelledby="confounder-title">
        <h3 id="confounder-title">
          干扰因素：先排除，再解释
          <span class="hint">这一栏由数据算出，不依赖模型</span>
        </h3>
        <ul class="confounder-list">
          <li v-for="item in detail.diff.confounders" :key="item.key">
            <strong>{{ item.key }}</strong>
            <span>{{ item.detail }}</span>
          </li>
        </ul>
      </section>

      <section class="block">
        <h3>差分概览</h3>
        <div class="stat-row">
          <span v-for="(label, key) in { add: '加', delete: '删', rewrite: '改', punctuation: '虚词', reorder: '调序' }" :key="key" class="stat-chip">
            {{ label }} <strong>{{ detail.diff.stats[key as keyof typeof detail.diff.stats] }}</strong>
          </span>
          <span class="stat-chip">主题词频变化 <strong>{{ detail.diff.stats.frequency }}</strong></span>
          <span class="stat-chip">原文汉字 <strong>{{ detail.diff.structure.current_han }}</strong></span>
          <span v-if="detail.diff.baseline" class="stat-chip">
            基准汉字 <strong>{{ detail.diff.structure.baseline_han }}</strong>
          </span>
        </div>
      </section>

      <section v-if="sectionByKey.length" class="block">
        <h3>大模型解读 <span class="hint">按事实 / 推断 / 预测三色标注</span></h3>
        <article
          v-for="section in sectionByKey"
          :key="section.key"
          class="narrative-section"
          :class="`tri-${section.color}`"
        >
          <header>
            <h4>{{ section.title }}</h4>
            <span class="tag" :class="`tag-${section.color}`">{{ colorLabels[section.color] }}</span>
            <span class="tag tag-conf">{{ section.confidence }}</span>
          </header>
          <p>{{ section.text }}</p>
          <blockquote v-if="section.quote">「{{ section.quote }}」<small>{{ section.quote_source === 'baseline' ? '去年通稿' : '本次通稿' }}</small></blockquote>
        </article>
      </section>

      <section v-if="detail.narrative?.readings.length" class="block">
        <h3>
          差异解读：每条都要求两种以上竞争解释
          <span class="hint">只给一种解释的条目会被标成高危</span>
        </h3>
        <article v-for="reading in detail.narrative.readings" :key="reading.change_id" class="reading">
          <header>
            <span class="tag" :class="`tag-${readingOf(reading)?.kind || 'rewrite'}`">
              {{ kindLabels[readingOf(reading)?.kind || 'rewrite'] || readingOf(reading)?.kind }}
            </span>
            <span v-if="reading.risk === 'high'" class="tag tag-warn">过度解读风险</span>
          </header>
          <p v-if="reading.translation" class="reading-translation">{{ reading.translation }}</p>
          <p v-if="readingOf(reading)" class="reading-quote">
            <del v-if="readingOf(reading)?.before">{{ readingOf(reading)?.before }}</del>
            <span v-if="readingOf(reading)?.after">{{ readingOf(reading)?.after }}</span>
          </p>
          <ul class="hypotheses">
            <li v-for="(item, index) in reading.translations" :key="index">
              <span class="basis" :class="`basis-${item.basis}`">{{ basisLabels[item.basis] || item.basis }}</span>
              {{ item.hypothesis }}
              <em>{{ item.confidence }}</em>
            </li>
          </ul>
        </article>
      </section>

      <section v-if="detail.narrative?.institutional.length" class="block">
        <h3>制度翻译：谁收权、谁放权、谁出钱、谁让利</h3>
        <div class="table-wrap" tabindex="0" aria-label="制度翻译，可横向滚动">
          <table class="data-table">
            <thead>
              <tr><th>判断</th><th>受益</th><th>受损</th><th>依据</th></tr>
            </thead>
            <tbody>
              <tr v-for="(item, index) in detail.narrative.institutional" :key="index">
                <td>{{ item.text }}</td>
                <td>{{ item.winners || '—' }}</td>
                <td>{{ item.losers || '—' }}</td>
                <td class="quote-cell">{{ item.quote || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section v-if="mainline || scriptCandidates.length" class="block" aria-labelledby="rotation-title">
        <h3 id="rotation-title">
          政策取向迁移：{{ rotationYears.length ? rotationYears[0] + '–' + rotationYears[rotationYears.length - 1] + ' 三年对照' : '多年对照' }}
          <span class="hint">先由脚本数出「旧取向 / 新取向」的年度命中，再由大模型解释；没有模型时只展示计数</span>
        </h3>

        <div v-if="mainline" class="mainline-card">
          <p class="mainline-thesis">{{ mainline.thesis }}</p>
          <ul v-if="mainline.series.length" class="mainline-series">
            <li v-for="item in mainline.series" :key="item.year">
              <strong>{{ item.year }}</strong>{{ item.one_line }}
            </li>
          </ul>
          <p v-if="mainline.conditional_on" class="mainline-condition">成立条件：{{ mainline.conditional_on }}</p>
        </div>

        <div v-if="rotations.length" class="table-wrap" tabindex="0" aria-label="取向迁移，可横向滚动">
          <table class="data-table rotation-table">
            <thead>
              <tr><th>领域</th><th>从 → 到</th><th>机制</th><th>受益</th><th>受损</th><th>可观察信号</th><th>置信度</th></tr>
            </thead>
            <tbody>
              <tr v-for="item in rotations" :key="item.domain">
                <td>
                  {{ domainLabel(item.domain) }}
                  <span v-if="candidateFor(item.domain)" class="tag tag-strength">
                    {{ turnLabels[candidateFor(item.domain)?.kind || ''] || candidateFor(item.domain)?.kind }}
                    {{ candidateFor(item.domain)?.strength }}
                  </span>
                  <span v-if="item.risk" class="tag tag-warn">证据不足</span>
                </td>
                <td>{{ item.from }} → {{ item.to }}</td>
                <td>{{ item.mechanism }}</td>
                <td>{{ item.winners || '—' }}</td>
                <td>{{ item.losers || '—' }}</td>
                <td>{{ item.signal || '—' }}</td>
                <td><span class="tag tag-conf">{{ item.confidence }}</span></td>
              </tr>
            </tbody>
          </table>
        </div>
        <ul v-if="rotations.length" class="rotation-quotes">
          <li v-for="item in rotations" :key="`q-${item.domain}`">
            <strong>{{ domainLabel(item.domain) }}</strong>
            <blockquote v-for="(evidence, index) in item.evidence" :key="index">
              {{ evidence.year }}｜「{{ evidence.quote }}」
            </blockquote>
          </li>
        </ul>

        <div v-if="scriptCandidates.length" class="table-wrap" tabindex="0" aria-label="脚本层候选转向，可横向滚动">
          <table class="data-table rotation-table">
            <thead>
              <tr><th>领域</th><th>旧取向</th><th>新取向</th><th>年度净差</th><th>判定</th><th>该问的问题</th></tr>
            </thead>
            <tbody>
              <tr v-for="item in scriptCandidates" :key="item.domain">
                <td>{{ item.label }}</td>
                <td>{{ item.from }}</td>
                <td>{{ item.to }}</td>
                <td>{{ yearHits(item.domain).join(' / ') }}</td>
                <td>{{ turnLabels[item.kind] || item.kind }}（{{ item.strength }}）</td>
                <td>{{ item.question }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="rotationQualifiers.length" class="rotation-sub">
          <h4>措辞档位变化 <span class="hint">同一个目标换了强度，不是换了词</span></h4>
          <ul class="qualifier-list">
            <li v-for="item in rotationQualifiers" :key="item.key">
              <strong>{{ item.label }}</strong>
              <span>{{ item.years.map((value) => `${value.year} ${value.phrase}`).join(' → ') }}</span>
              <span class="tag" :class="item.direction === 'downgrade' ? 'tag-warn' : 'tag-strength'">
                {{ item.direction === 'downgrade' ? '降格' : '升格' }}
              </span>
            </li>
          </ul>
        </div>

        <div v-if="rotation?.cuts.length" class="rotation-sub">
          <h4>今年被删掉的整句 <span class="hint">去年有、今年没有的政策句</span></h4>
          <ul class="cut-list">
            <li v-for="(item, index) in rotation.cuts" :key="index">{{ item.year }}｜{{ item.text }}</li>
          </ul>
        </div>
      </section>

      <section class="block two-col">
        <div>
          <h3>首次出现 <span class="hint">历次通稿都没出现过的词</span></h3>
          <ul class="term-list" v-if="detail.diff.first_use.length">
            <li v-for="item in detail.diff.first_use" :key="item.term">
              <strong>{{ item.term }}</strong><small>{{ item.topic }}</small>
            </li>
          </ul>
          <p v-else class="muted">没有检测到首次出现的词。</p>
        </div>
        <div>
          <h3>消失 <span class="hint">上次有、本次没有</span></h3>
          <ul class="term-list" v-if="detail.diff.disappeared.length">
            <li v-for="item in detail.diff.disappeared" :key="item.term">
              <strong>{{ item.term }}</strong>
              <small>基准 {{ item.baseline }} 次 · 连续 {{ item.consecutive_before }} 场</small>
            </li>
          </ul>
          <p v-else class="muted">没有检测到消失的词。</p>
        </div>
      </section>

      <section class="block">
        <h3>逐字差异 <span class="hint">共 {{ detail.diff.stats.total_changes }} 处，展示前 {{ detail.diff.changes.length }} 处</span></h3>
        <div class="table-wrap" tabindex="0" aria-label="逐字差异，可横向滚动">
          <table class="data-table">
            <thead>
              <tr><th>类型</th><th>位置</th><th>基准表述</th><th>本次表述</th></tr>
            </thead>
            <tbody>
              <tr v-for="change in detail.diff.changes" :key="change.change_id">
                <td><span class="tag" :class="`tag-${change.kind}`">{{ kindLabels[change.kind] || change.kind }}</span></td>
                <td>{{ change.role_label }}</td>
                <td class="quote-cell">{{ change.before || '—' }}</td>
                <td class="quote-cell">{{ change.after || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="block">
        <h3>主题词频矩阵</h3>
        <div class="table-wrap" tabindex="0" aria-label="主题词频矩阵，可横向滚动">
          <table class="data-table">
            <thead>
              <tr><th>主题</th><th>本次</th><th>基准</th><th>变化</th><th>主要词</th></tr>
            </thead>
            <tbody>
              <tr v-for="row in detail.diff.term_matrix.topics" :key="row.key">
                <td>{{ row.name }}</td>
                <td>{{ row.current }}</td>
                <td>{{ row.baseline }}</td>
                <td :class="row.delta > 0 ? 'up' : row.delta < 0 ? 'down' : ''">{{ signed(row.delta) }}</td>
                <td class="quote-cell">
                  <span v-for="term in row.terms.slice(0, 5)" :key="term.term" class="term-chip">
                    {{ term.term }} {{ term.current }}/{{ term.baseline }}
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="block">
        <h3>段落结构对比</h3>
        <div class="table-wrap" tabindex="0" aria-label="段落结构对比，可横向滚动">
          <table class="data-table">
            <thead>
              <tr><th>段落</th><th>本次字数</th><th>基准字数</th><th>变化</th></tr>
            </thead>
            <tbody>
              <tr v-for="row in structureRows" :key="row.label">
                <td>{{ row.label }}</td>
                <td>{{ row.current }}</td>
                <td>{{ row.baseline ?? '—' }}</td>
                <td :class="(row.delta ?? 0) > 0 ? 'up' : (row.delta ?? 0) < 0 ? 'down' : ''">{{ signed(row.delta) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section v-if="detail.predictions.length" class="block">
        <h3>
          判断台账
          <span class="hint">写入后不可修改，只能记录回看结果</span>
        </h3>
        <p v-if="stats" class="stats-line">
          共 {{ stats.total }} 条 · 已回看 {{ stats.reviewed }} · 待回看 {{ stats.pending }} · 逾期 {{ stats.overdue }}
        </p>
        <div class="table-wrap" tabindex="0" aria-label="判断台账，可横向滚动">
          <table class="data-table">
            <thead>
              <tr><th>判断</th><th>置信度</th><th>验证指标</th><th>期限</th><th>证伪条件</th><th>结论</th></tr>
            </thead>
            <tbody>
              <tr v-for="prediction in detail.predictions" :key="prediction.id">
                <td>{{ prediction.claim }}</td>
                <td>{{ prediction.confidence }}</td>
                <td>{{ prediction.verify_indicator }}</td>
                <td :class="prediction.overdue ? 'down' : ''">{{ prediction.verify_by }}</td>
                <td class="quote-cell">{{ prediction.falsified_if }}</td>
                <td>
                  <template v-if="prediction.outcome">
                    <span class="tag" :class="`tag-${prediction.outcome}`">{{ prediction.outcome }}</span>
                  </template>
                  <template v-else-if="isAdmin">
                    <button class="mini-button" @click="reviewPrediction(prediction, 'hit')">命中</button>
                    <button class="mini-button" @click="reviewPrediction(prediction, 'miss')">未中</button>
                    <button class="mini-button" @click="reviewPrediction(prediction, 'unclear')">待定</button>
                  </template>
                  <span v-else class="muted">待回看</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="block">
        <details class="guard">
          <summary>
            质量护栏
            <span v-if="detail.guard.ok" class="tag tag-ok">通过</span>
            <span v-else class="tag tag-warn">{{ detail.guard.rejected_quotes.length + detail.guard.violations.length }} 项待注意</span>
          </summary>
          <ul class="guard-list">
            <li>引文逐字核验通过 {{ detail.guard.verified_quotes }} 条</li>
            <li v-for="(item, index) in detail.guard.rejected_quotes" :key="`q${index}`" class="warn-item">
              引文无法在原文定位，已退回：{{ item.quote }}
            </li>
            <li v-for="(item, index) in detail.guard.tone_flags" :key="`t${index}`" class="warn-item">
              绝对化用语已降级：{{ item.terms.join('、') }}（{{ item.path }}）
            </li>
            <li v-for="(item, index) in detail.guard.over_interpretation" :key="`o${index}`" class="warn-item">
              过度解读风险：{{ item.change_id }} — {{ item.reason }}
            </li>
            <li v-for="(item, index) in detail.guard.rejected_predictions" :key="`p${index}`" class="warn-item">
              不可验证判断被剔除：{{ item.reason }}
            </li>
            <li v-for="(item, index) in detail.guard.violations" :key="`v${index}`" class="warn-item">{{ item }}</li>
          </ul>
          <p class="guard-note">
            这份解读的可靠部分是可逐字核对的部分（差分、首次、消失）；不可靠部分是「没说什么意味着什么」，
            需要外部文件和时间来验证。原始通稿见
            <a :href="detail.diff.meeting.canonical_url" target="_blank" rel="noopener noreferrer">新华社原文</a>。
          </p>
        </details>
      </section>
    </template>
  </section>
</template>

<style scoped>
.interpretation { display: grid; gap: 18px; }
.heading-actions { display: flex; gap: 10px; flex-wrap: wrap; }
.form-card { grid-template-columns: minmax(240px, 1fr) auto; align-items: end; }
.primary-button, .ghost-button, .mini-button {
  min-height: 40px; padding: 0 16px; border-radius: 10px; font-weight: 700; cursor: pointer;
}
.primary-button { border: 0; color: #f7f3e8; background: #1f5a4b; }
.primary-button:disabled, .ghost-button:disabled { opacity: .55; cursor: not-allowed; }
.ghost-button { border: 1px solid #cbd4cf; color: #27614f; background: #fff; }
.mini-button { min-height: 28px; padding: 0 9px; margin: 2px 4px 2px 0; border: 1px solid #cbd4cf; border-radius: 8px; background: #fff; font-size: 12px; }
.summary-card { padding: 20px; border: 1px solid #dce3dc; border-radius: 16px; background: #f8faf8; }
.summary-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; }
.summary-head h2 { margin: 0; color: #153c32; font: 700 24px/1.2 ui-serif, Georgia, "Songti SC", serif; }
.one-liner { margin: 10px 0 0; color: #34473f; line-height: 1.7; }
.meta-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; margin: 18px 0 0; }
.meta-grid dt { color: #7a8a83; font-size: 12px; }
.meta-grid dd { margin: 4px 0 0; color: #153c32; font-weight: 600; }
.block { padding: 18px; border: 1px solid #e5eae6; border-radius: 16px; }
.block h3 { margin: 0 0 14px; color: #153c32; font: 700 18px/1.3 ui-serif, Georgia, "Songti SC", serif; }
.hint { margin-left: 8px; color: #8b978f; font-size: 12px; font-weight: 400; }
.confounder-list { margin: 0; padding-left: 18px; display: grid; gap: 8px; color: #4a5a52; }
.confounder-list strong { margin-right: 8px; color: #a86820; font-family: ui-monospace, Menlo, monospace; font-size: 12px; }
.stat-row { display: flex; flex-wrap: wrap; gap: 8px; }
.stat-chip { padding: 6px 12px; border-radius: 999px; background: #eef3ef; color: #3c4f46; font-size: 13px; }
.mainline-card { border: 1px solid #cfe0d3; border-radius: 12px; padding: 14px 16px; background: #f6faf7; margin-bottom: 14px; }
.mainline-thesis { margin: 0; font-size: 16px; font-weight: 600; color: #153c32; }
.mainline-series { list-style: none; margin: 10px 0 0; padding: 0; display: flex; gap: 16px; flex-wrap: wrap; color: #34473f; font-size: 13px; }
.mainline-series strong { margin-right: 6px; color: #27614f; }
.mainline-condition { margin: 10px 0 0; color: #6b7d73; font-size: 12px; }
.rotation-table td { vertical-align: top; font-size: 13px; line-height: 1.6; }
.rotation-quotes { list-style: none; margin: 12px 0 0; padding: 0; }
.rotation-quotes li { margin-bottom: 8px; }
.rotation-quotes blockquote { margin: 4px 0 0; padding: 8px 10px; border-radius: 8px; background: #f2f6f3; color: #27614f; font-size: 12px; }
.rotation-sub { margin-top: 16px; }
.rotation-sub h4 { margin: 0 0 8px; color: #153c32; font-size: 14px; }
.qualifier-list, .cut-list { list-style: none; margin: 0; padding: 0; }
.qualifier-list li, .cut-list li { padding: 6px 0; border-bottom: 1px dashed #e3ebe5; font-size: 13px; color: #34473f; }
.qualifier-list li strong { margin-right: 10px; color: #153c32; }
.qualifier-list li span { margin-right: 10px; }
.tag-strength { background: #e8f3ec; color: #27614f; }
.narrative-section { padding: 14px 16px; border-left: 4px solid #99a8a0; border-radius: 10px; background: #fbfcfb; margin-bottom: 12px; }
.narrative-section header { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.narrative-section h4 { margin: 0; color: #153c32; font-size: 15px; }
.narrative-section p { margin: 10px 0 0; color: #34473f; line-height: 1.75; }
.narrative-section blockquote { margin: 12px 0 0; padding: 10px 12px; border-radius: 8px; background: #f2f6f3; color: #27614f; font-size: 13px; }
.tri-fact { border-left-color: #2f7d5f; }
.tri-inference { border-left-color: #c08a2e; }
.tri-prediction { border-left-color: #3f6fa8; }
.tag { display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 700; background: #eef3ef; color: #3c4f46; }
.tag-fact, .tag-ok, .tag-hit { background: #e3f2ea; color: #27614f; }
.tag-inference, .tag-rewrite, .tag-punctuation { background: #fdf1dc; color: #8a5c14; }
.tag-prediction, .tag-add { background: #e5eefb; color: #2f5687; }
.tag-delete, .tag-warn, .tag-miss { background: #fbe9e6; color: #a2392f; }
.tag-reorder, .tag-unclear { background: #efeaf7; color: #5b4a86; }
.tag-conf { background: transparent; border: 1px solid #d6ded8; }
.reading { padding: 14px 0; border-bottom: 1px solid #eef1ee; }
.reading:last-child { border-bottom: 0; }
.reading header { display: flex; gap: 8px; align-items: center; }
.reading-translation { margin: 10px 0 6px; color: #34473f; }
.reading-quote { margin: 0 0 10px; font-size: 13px; color: #5c6b64; display: grid; gap: 4px; }
.reading-quote del { color: #a2392f; text-decoration: line-through; }
.hypotheses { margin: 0; padding-left: 18px; display: grid; gap: 6px; font-size: 13px; color: #3c4f46; }
.hypotheses em { color: #8b978f; font-style: normal; font-size: 11px; margin-left: 6px; }
.basis { display: inline-block; margin-right: 8px; padding: 1px 7px; border-radius: 6px; font-size: 11px; background: #eef3ef; }
.basis-policy { background: #e5eefb; color: #2f5687; }
.basis-rhetoric, .basis-agenda, .basis-convention { background: #f4f1e8; color: #7a6a3f; }
.two-col { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 24px; }
.term-list { margin: 0; padding: 0; list-style: none; display: grid; gap: 8px; }
.term-list li { display: flex; justify-content: space-between; gap: 12px; padding: 8px 10px; border-radius: 8px; background: #f7f9f7; font-size: 13px; }
.term-list small { color: #8b978f; }
.term-chip { display: inline-block; margin: 2px 6px 2px 0; padding: 1px 7px; border-radius: 6px; background: #f2f6f3; font-size: 12px; }
.quote-cell { max-width: 460px; overflow-wrap: anywhere; color: #4a5a52; }
.up { color: #27614f; font-weight: 700; }
.down { color: #a2392f; font-weight: 700; }
.stats-line { margin: 0 0 12px; color: #5c6b64; font-size: 13px; }
.guard summary { cursor: pointer; color: #153c32; font-weight: 700; display: flex; align-items: center; gap: 10px; }
.guard-list { margin: 14px 0 0; padding-left: 18px; display: grid; gap: 6px; color: #4a5a52; font-size: 13px; }
.warn-item { color: #a2392f; }
.guard-note { margin: 14px 0 0; color: #7a8a83; font-size: 12px; line-height: 1.7; }
.muted { color: #8b978f; }
.notice { margin: 0; padding: 10px 14px; border-radius: 10px; background: #e3f2ea; color: #27614f; font-size: 13px; }
.upgrade-note { margin: 0; padding: 10px 14px; border: 1px dashed #d9c9a4; border-radius: 10px; background: #fdf8ec; color: #7a6234; font-size: 13px; line-height: 1.7; }
@media (max-width: 720px) {
  .form-card { grid-template-columns: 1fr; }
  .quote-cell { max-width: 220px; }
}
</style>
