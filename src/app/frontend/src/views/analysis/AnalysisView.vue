<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError, apiRequest } from '../../api/client'
import type {
  AnalysisTaskLogPage,
  AnalysisTaskPage,
  AnalysisTaskSummary,
  PolicyComparisonReport,
  PolicySentimentResult,
  SentimentKeywordCategory,
  SentimentKeywordSettingsResult,
  WordFrequencyResult,
  WordRelationResult,
} from '../../api/types'
import { useAuthStore } from '../../stores/auth'
import { formatBeijingTime } from '../../utils/time'
import WordCloudChart from '../../components/charts/WordCloudChart.vue'
import PolicySentimentChart from '../../components/charts/PolicySentimentChart.vue'
import SentimentAxesPanel from './SentimentAxesPanel.vue'
import SentimentDeltaPanel from './SentimentDeltaPanel.vue'
import RelationGraphChart from '../../components/charts/RelationGraphChart.vue'
import MeetingWordingPanel from './MeetingWordingPanel.vue'

type Tab = 'frequency' | 'cloud' | 'graph'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const isAdmin = computed(() => auth.user?.role === 'admin')

const activeTab = ref<Tab>('frequency')
const task = ref<AnalysisTaskSummary | null>(null)
const words = ref<WordFrequencyResult | null>(null)
const relations = ref<WordRelationResult | null>(null)
const logs = ref<AnalysisTaskLogPage | null>(null)
const comparison = ref<PolicyComparisonReport | null>(null)
const history = ref<AnalysisTaskSummary[]>([])
const sentiment = ref<PolicySentimentResult | null>(null)
const sentimentCategoryId = ref('')
const sentimentLoading = ref(true)
const sentimentError = ref('')
const chartSelection = ref<{ policyId: number } | null>(null)
const keywordSettings = ref<SentimentKeywordSettingsResult | null>(null)
const keywordError = ref('')
const keywordMessage = ref('')
const keywordSaving = ref(false)
const keywordDraft = reactive({ development: '', security: '' })
const loadError = ref('')
let pollTimer: ReturnType<typeof setTimeout> | null = null

const TERMINAL = new Set(['succeeded', 'failed'])

const taskId = computed(() => {
  const value = route.query.taskId
  return typeof value === 'string' && value ? Number(value) : null
})

const isRunning = computed(
  () => task.value?.status === 'pending' || task.value?.status === 'running',
)

const selectedKeywordCategory = computed(
  () =>
    keywordSettings.value?.categories.find(
      (category) => String(category.id) === sentimentCategoryId.value,
    ) ?? null,
)

const scoredSentimentItems = computed(() =>
  (sentiment.value?.items ?? []).filter((item) => item.scored),
)

const unscoredSentimentCount = computed(
  () => (sentiment.value?.items ?? []).filter((item) => !item.scored).length,
)

const selectedSentimentPolicy = computed(() => {
  const id = chartSelection.value?.policyId
  if (id === undefined) return null
  return scoredSentimentItems.value.find((item) => item.policy_id === id) ?? null
})

const sentimentBreakdown = computed(() => {
  const counts = { 发展: 0, 安全: 0, 均衡: 0 }
  for (const item of scoredSentimentItems.value) {
    if (item.label === '发展' || item.label === '安全' || item.label === '均衡') {
      counts[item.label] += 1
    }
  }
  return counts
})

async function loadTask(): Promise<void> {
  if (taskId.value === null) return
  try {
    task.value = await apiRequest<AnalysisTaskSummary>(`/analysis/tasks/${taskId.value}`)
    loadError.value = ''
  } catch (error) {
    loadError.value = error instanceof ApiError ? error.message : '加载任务失败。'
  }
}

async function loadResults(): Promise<void> {
  if (taskId.value === null || task.value?.status !== 'succeeded') return
  try {
    if (task.value.task_type === 'policy_comparison') {
      comparison.value = await apiRequest<PolicyComparisonReport>(
        `/analysis/tasks/${taskId.value}/comparison-report`,
      )
      logs.value = await apiRequest<AnalysisTaskLogPage>(`/analysis/tasks/${taskId.value}/logs`)
      return
    }
    words.value = await apiRequest<WordFrequencyResult>(
      `/analysis/tasks/${taskId.value}/words?top=50`,
    )
    relations.value = await apiRequest<WordRelationResult>(
      `/analysis/tasks/${taskId.value}/relations?top=50`,
    )
    logs.value = await apiRequest<AnalysisTaskLogPage>(
      `/analysis/tasks/${taskId.value}/logs`,
    )
  } catch (error) {
    loadError.value = error instanceof ApiError ? error.message : '加载结果失败。'
  }
}

async function loadHistory(): Promise<void> {
  try {
    const page = await apiRequest<AnalysisTaskPage>('/analysis/tasks?page=1&page_size=20')
    history.value = page.items
  } catch {
    history.value = []
  }
}

function stopPoll(): void {
  if (pollTimer !== null) {
    clearTimeout(pollTimer)
    pollTimer = null
  }
}

function schedulePoll(): void {
  stopPoll()
  if (task.value && !TERMINAL.has(task.value.status)) {
    pollTimer = setTimeout(() => void pollTick(), 2000)
  }
}

async function pollTick(): Promise<void> {
  await loadTask()
  if (task.value && TERMINAL.has(task.value.status)) {
    if (task.value.status === 'succeeded') {
      await loadResults()
    }
    return
  }
  schedulePoll()
}

async function loadKeywordSettings(): Promise<void> {
  if (!isAdmin.value) return
  try {
    keywordSettings.value = await apiRequest<SentimentKeywordSettingsResult>(
      '/analysis/sentiment-keywords',
    )
    syncKeywordDraft()
  } catch (error) {
    keywordError.value =
      error instanceof ApiError ? error.message : '情绪关键词配置加载失败。'
  }
}

function syncKeywordDraft(): void {
  const category = selectedKeywordCategory.value
  keywordDraft.development = category?.development_keywords.join('\n') ?? ''
  keywordDraft.security = category?.security_keywords.join('\n') ?? ''
}

function parseKeywords(value: string): string[] {
  return [
    ...new Set(
      value
        .split(/[\s,，、;；]+/)
        .map((item) => item.trim())
        .filter(Boolean),
    ),
  ]
}

async function saveKeywordSettings(): Promise<void> {
  const category = selectedKeywordCategory.value
  if (!category) return
  const development = parseKeywords(keywordDraft.development)
  const security = parseKeywords(keywordDraft.security)
  if (development.length === 0 && security.length === 0) {
    keywordError.value = '发展关键词和安全关键词不能同时为空。'
    return
  }
  keywordSaving.value = true
  keywordError.value = ''
  keywordMessage.value = ''
  try {
    const updated = await apiRequest<SentimentKeywordCategory>(
      `/analysis/sentiment-keywords/${category.id}`,
      {
        method: 'PUT',
        body: JSON.stringify({
          development_keywords: development,
          security_keywords: security,
        }),
      },
    )
    replaceKeywordCategory(updated)
    keywordMessage.value = '已保存，情绪结果已按新关键词重新计算。'
    await loadSentiment(String(category.id))
  } catch (error) {
    keywordError.value = error instanceof ApiError ? error.message : '情绪关键词保存失败。'
  } finally {
    keywordSaving.value = false
  }
}

async function resetKeywordSettings(): Promise<void> {
  const category = selectedKeywordCategory.value
  if (!category) return
  keywordSaving.value = true
  keywordError.value = ''
  keywordMessage.value = ''
  try {
    const updated = await apiRequest<SentimentKeywordCategory>(
      `/analysis/sentiment-keywords/${category.id}`,
      { method: 'DELETE' },
    )
    replaceKeywordCategory(updated)
    keywordMessage.value = '已恢复系统默认关键词。'
    await loadSentiment(String(category.id))
  } catch (error) {
    keywordError.value = error instanceof ApiError ? error.message : '恢复默认关键词失败。'
  } finally {
    keywordSaving.value = false
  }
}

function replaceKeywordCategory(updated: SentimentKeywordCategory): void {
  if (!keywordSettings.value) return
  keywordSettings.value = {
    ...keywordSettings.value,
    categories: keywordSettings.value.categories.map((category) =>
      category.id === updated.id ? updated : category,
    ),
  }
  syncKeywordDraft()
}

async function loadSentiment(categoryId = sentimentCategoryId.value): Promise<void> {
  sentimentLoading.value = true
  sentimentError.value = ''
  try {
    const query: Record<string, string | number> = {}
    if (categoryId) query.category_id = categoryId
    const result = await apiRequest<PolicySentimentResult>('/analysis/sentiment', { query })
    sentiment.value = result
    if (!sentimentCategoryId.value && result.category) {
      sentimentCategoryId.value = String(result.category.id)
    }
  } catch (error) {
    sentimentError.value =
      error instanceof ApiError ? error.message : '政策用词情绪加载失败。'
  } finally {
    sentimentLoading.value = false
  }
}

async function initialize(): Promise<void> {
  await Promise.all([
    loadHistory(),
    loadSentiment(),
    loadKeywordSettings(),
    (async () => {
      await loadTask()
      if (task.value && task.value.status === 'succeeded') {
        await loadResults()
      } else if (task.value && !TERMINAL.has(task.value.status)) {
        schedulePoll()
      }
    })(),
  ])
}

watch(taskId, () => {
  stopPoll()
  task.value = null
  words.value = null
  relations.value = null
  comparison.value = null
  logs.value = null
  loadError.value = ''
  void initialize()
})

watch([sentimentCategoryId, keywordSettings], () => syncKeywordDraft())

onMounted(() => void initialize())
onBeforeUnmount(stopPoll)

function selectHistory(id: number): void {
  void router.push({ name: 'analysis', query: { taskId: String(id) } })
}

function openPolicy(policyId: number): void {
  void router.push({ name: 'policy-detail', params: { policyId } })
}

function statusText(status: string): string {
  const map: Record<string, string> = {
    pending: '排队中',
    running: '分析中',
    succeeded: '已完成',
    failed: '失败',
  }
  return map[status] ?? status
}

function taskTypeText(taskType: string): string {
  return taskType === 'policy_comparison' ? '文本特征比较' : '分词分析'
}

function policyTitle(id: number): string {
  return comparison.value?.policies.find((item) => item.id === id)?.title ?? `政策 #${id}`
}

async function sortWords(by: 'frequency' | 'tfidf'): Promise<void> {
  if (taskId.value === null) return
  words.value = await apiRequest<WordFrequencyResult>(
    `/analysis/tasks/${taskId.value}/words?top=50&sort_by=${by}`,
  )
}
</script>

<template>
  <section class="page-panel" aria-labelledby="analysis-title">
    <div class="page-heading">
      <div>
        <span class="eyebrow">POLICY ANALYSIS</span>
        <h1 id="analysis-title">政策分析</h1>
      </div>
    </div>

    <p v-if="loadError" role="alert" class="state-card error-state">{{ loadError }}</p>

    <section class="sentiment-section" aria-labelledby="sentiment-title">
      <div class="sentiment-heading">
        <div>
          <span class="eyebrow">WORD SENTIMENT</span>
          <h2 id="sentiment-title">政策用词情绪</h2>
          <p>
            按政策标题与正文中的发展类与安全类词频，把每篇政策放在“安全 ←→ 发展”的轴上；
            选择类别查看该类别的政策分布。
          </p>
        </div>
        <label class="sentiment-filter">
          政策类别
          <select
            v-model="sentimentCategoryId"
            :disabled="sentimentLoading || !sentiment?.categories.length"
            @change="loadSentiment(sentimentCategoryId)"
          >
            <option
              v-for="category in sentiment?.categories ?? []"
              :key="category.id"
              :value="String(category.id)"
            >
              {{ category.name }}（{{ category.policy_count }} 篇）
            </option>
          </select>
        </label>
      </div>

      <p v-if="sentimentError" role="alert" class="state-card error-state">{{ sentimentError }}</p>
      <p v-else-if="sentimentLoading" class="state-card">正在计算政策用词情绪…</p>
      <template v-else-if="sentiment && scoredSentimentItems.length > 0">
        <div class="sentiment-chart-card">
          <PolicySentimentChart
            :items="scoredSentimentItems"
            @open-policy="openPolicy"
            @select-policy="chartSelection = { policyId: $event }"
          />
        </div>
        <p class="sentiment-hint">
          点击圆点选中政策并联动下方措辞对照；选中后可点「查看政策详情」打开原文。移动端双击圆点也会直接打开，桌面端同样支持双击。
        </p>
        <div class="sentiment-focus" :class="{ muted: !selectedSentimentPolicy }">
          <template v-if="selectedSentimentPolicy">
            <span class="sentiment-focus-copy">
              <strong>{{ selectedSentimentPolicy.title }}</strong>
              <span>
                {{ selectedSentimentPolicy.occurred_on }} · {{ selectedSentimentPolicy.label }}（{{
                  selectedSentimentPolicy.score > 0 ? '+' : ''
                }}{{ selectedSentimentPolicy.score }}）
              </span>
            </span>
            <RouterLink
              class="sentiment-focus-link"
              :to="{
                name: 'policy-detail',
                params: { policyId: selectedSentimentPolicy.policy_id },
              }"
            >
              查看政策详情
            </RouterLink>
          </template>
          <span v-else>点击圆点选中一个政策后，可在这里打开详情。</span>
        </div>
        <div class="sentiment-summary" aria-live="polite">
          <span class="sentiment-count development">发展 {{ sentimentBreakdown.发展 }} 篇</span>
          <span class="sentiment-count security">安全 {{ sentimentBreakdown.安全 }} 篇</span>
          <span class="sentiment-count balanced">均衡 {{ sentimentBreakdown.均衡 }} 篇</span>
          <span class="sentiment-total">共 {{ scoredSentimentItems.length }} 篇</span>
          <span v-if="unscoredSentimentCount > 0" class="sentiment-total">
            另有 {{ unscoredSentimentCount }} 场非经济议程未计入
          </span>
        </div>
      </template>
      <p v-else-if="unscoredSentimentCount > 0" class="state-card">
        该类别共 {{ unscoredSentimentCount }} 场会议，均不含经济议程，因此不计入发展↔安全轴。
      </p>
      <p v-else class="state-card">该类别暂无可分析政策。</p>

      <p class="sentiment-method">
        评分方法：发展词与安全词按出现次数计分，
        <code>(发展词 - 安全词) / (发展词 + 安全词) × 100</code>；
        ±15 以内记为均衡。政治局会议通稿只对<b>经济议程段落</b>计分——纪检、法治、防汛等议程的词汇不计入，
        否则同一篇通稿会因为多带一个议程而显得"更偏安全"；不含经济议程的会议整场不进入该轴。
        悬停数据点可查看具体词频依据。该模型只反映用词侧重，不代表政策价值判断。
      </p>

      <SentimentAxesPanel :category-id="sentimentCategoryId" />

      <SentimentDeltaPanel :category-id="sentimentCategoryId" />

      <MeetingWordingPanel :chart-selection="chartSelection" />

      <details
        v-if="isAdmin && selectedKeywordCategory"
        class="sentiment-keyword-config"
      >
        <summary>配置「{{ selectedKeywordCategory.name }}」的情绪关键词</summary>
        <p class="keyword-source">
          当前使用：{{ selectedKeywordCategory.is_customized ? '类别自定义关键词' : '系统默认关键词' }}；
          配置版本：v{{ selectedKeywordCategory.keyword_config_version }}。多个关键词用换行、空格或逗号分隔。
        </p>
        <div class="keyword-grid">
          <label>
            发展关键词
            <textarea v-model="keywordDraft.development" rows="5" spellcheck="false"></textarea>
          </label>
          <label>
            安全关键词
            <textarea v-model="keywordDraft.security" rows="5" spellcheck="false"></textarea>
          </label>
        </div>
        <div class="keyword-actions">
          <button type="button" :disabled="keywordSaving" @click="saveKeywordSettings">
            {{ keywordSaving ? '保存中…' : '保存当前类别关键词' }}
          </button>
          <button
            type="button"
            :disabled="keywordSaving || !selectedKeywordCategory.is_customized"
            @click="resetKeywordSettings"
          >
            恢复系统默认
          </button>
        </div>
        <p v-if="keywordError" role="alert" class="filter-error">{{ keywordError }}</p>
        <p v-if="keywordMessage" role="status" class="keyword-success">{{ keywordMessage }}</p>
      </details>
    </section>

    <div v-if="task" class="analysis-task">
      <h2>任务 #{{ task.id }}</h2>
      <dl class="task-meta">
        <dt>分析类型</dt>
        <dd>{{ taskTypeText(task.task_type) }}</dd>
        <dt>状态</dt>
        <dd>{{ statusText(task.status) }}</dd>
        <dt>政策数</dt>
        <dd>{{ task.policy_count }}</dd>
        <dt>创建时间</dt>
        <dd>{{ formatBeijingTime(task.created_at) }}</dd>
        <template v-if="task.finished_at">
          <dt>完成时间</dt>
          <dd>{{ formatBeijingTime(task.finished_at) }}</dd>
        </template>
      </dl>
      <p v-if="task.status === 'failed' && task.error_summary" class="state-card error-state">
        {{ task.error_summary }}
      </p>
      <p v-if="isRunning" class="state-card">分析进行中，请稍候…</p>

      <div v-if="task.status === 'succeeded' && words" class="analysis-tabs">
        <div class="tab-bar" role="tablist">
          <button
            role="tab"
            :aria-selected="activeTab === 'frequency'"
            :class="{ active: activeTab === 'frequency' }"
            @click="activeTab = 'frequency'"
          >
            词频排行
          </button>
          <button
            role="tab"
            :aria-selected="activeTab === 'cloud'"
            :class="{ active: activeTab === 'cloud' }"
            @click="activeTab = 'cloud'"
          >
            词云
          </button>
          <button
            role="tab"
            :aria-selected="activeTab === 'graph'"
            :class="{ active: activeTab === 'graph' }"
            @click="activeTab = 'graph'"
          >
            关键词关系图
          </button>
        </div>

        <div v-if="activeTab === 'frequency'" class="tab-panel">
          <div class="sort-actions">
            <button type="button" @click="sortWords('frequency')">按频次排序</button>
            <button type="button" @click="sortWords('tfidf')">按 TF-IDF 排序</button>
          </div>
          <div class="table-wrap" tabindex="0" aria-label="词频排行，可横向滚动">
            <table class="data-table">
            <thead>
              <tr>
                <th>关键词</th>
                <th>出现次数</th>
                <th>TF-IDF</th>
                <th>出现篇数</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in words.items" :key="item.word">
                <td>{{ item.word }}</td>
                <td>{{ item.frequency }}</td>
                <td>{{ item.tfidf.toFixed(3) }}</td>
                <td>{{ item.doc_count }}</td>
              </tr>
            </tbody>
            </table>
          </div>
        </div>

        <div v-if="activeTab === 'cloud'" class="tab-panel">
          <WordCloudChart :items="words.items" />
        </div>

        <div v-if="activeTab === 'graph'" class="tab-panel">
          <RelationGraphChart v-if="relations" :result="relations" />
          <p v-else class="state-card">无关系数据</p>
        </div>
      </div>

      <article v-if="task.status === 'succeeded' && comparison" class="comparison-report">
        <h2>文本特征比较报告</h2>
        <p class="state-card">输入为所选政策的已入库正文；输出为分词词频、关键词集合及余弦相似度。结果用于辅助阅读，不判断法律效力、条款冲突或版本替代关系；请打开政策详情核实正文和原文链接。</p>
        <p class="state-card">{{ comparison.summary }}</p>

        <section>
          <h3>政策概览</h3>
          <div class="table-wrap" tabindex="0" aria-label="政策概览，可横向滚动">
            <table class="data-table">
            <thead><tr><th>政策</th><th>发布部门</th><th>发布时间</th><th>核心关键词</th></tr></thead>
            <tbody>
              <tr v-for="policy in comparison.policies" :key="policy.id">
                <td><RouterLink :to="`/policies/${policy.id}`">{{ policy.title }}（正文与原文入口）</RouterLink></td>
                <td>{{ policy.publisher }}</td>
                <td>{{ formatBeijingTime(policy.published_at) }}</td>
                <td>{{ policy.top_keywords.join('、') || '无' }}</td>
              </tr>
            </tbody>
            </table>
          </div>
        </section>

        <section>
          <h3>共同关键词</h3>
          <p>{{ comparison.common_keywords.join('、') || '未发现全部政策共同出现的显著关键词。' }}</p>
        </section>

        <section>
          <h3>两两文本特征</h3>
          <div v-for="pair in comparison.pair_differences" :key="`${pair.left_policy_id}-${pair.right_policy_id}`" class="state-card">
            <h4>{{ policyTitle(pair.left_policy_id) }} vs {{ policyTitle(pair.right_policy_id) }}</h4>
            <p>文本特征相似度：{{ (pair.similarity * 100).toFixed(1) }}%</p>
            <p><strong>共同关键词：</strong>{{ pair.shared_keywords.join('、') || '无' }}</p>
            <p><strong>前者独有关键词：</strong>{{ pair.left_only_keywords.join('、') || '无' }}</p>
            <p><strong>后者独有关键词：</strong>{{ pair.right_only_keywords.join('、') || '无' }}</p>
          </div>
        </section>
      </article>
    </div>

    <div class="analysis-history">
      <h2>历史分析任务</h2>
      <div v-if="history.length > 0" class="table-wrap" tabindex="0" aria-label="历史分析任务，可横向滚动">
        <table class="data-table">
          <thead>
            <tr>
              <th>任务</th>
              <th>类型</th>
              <th>状态</th>
              <th>政策数</th>
              <th>创建时间</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in history" :key="item.id">
              <td>
                <button class="link-button" @click="selectHistory(item.id)">#{{ item.id }}</button>
              </td>
              <td>{{ taskTypeText(item.task_type) }}</td>
              <td>{{ statusText(item.status) }}</td>
              <td>{{ item.policy_count }}</td>
              <td>{{ formatBeijingTime(item.created_at) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="state-card">暂无历史任务，前往政策数据库选择政策开始分析。</p>
    </div>
  </section>
</template>
