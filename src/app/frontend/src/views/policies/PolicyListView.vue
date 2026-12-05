<script setup lang="ts">
import { computed, onActivated, onDeactivated, onMounted, reactive, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import { ApiError, apiRequest } from '../../api/client'
import PageLoading from '../../components/PageLoading.vue'
import type { CreateAnalysisTaskResponse, Page, PolicyFilterOptions, PolicySummary } from '../../api/types'
import { formatBeijingTime } from '../../utils/time'
import {
  defaultPolicyQuery,
  fromRouteQuery,
  toPolicyApiQuery,
  type PolicyQueryForm,
} from './policy-query'

defineOptions({ name: 'PolicyListView' })

const route = useRoute()
const router = useRouter()
const form = reactive<PolicyQueryForm>(fromRouteQuery(route.query))
const loading = ref(true)
const errorMessage = ref('')
const filterErrorMessage = ref('')
const policies = ref<PolicySummary[]>([])
const filterOptions = ref<PolicyFilterOptions>({ publishers: [], categories: [], sources: [] })
const total = ref(0)
const selectedIds = ref<number[]>([])
const submitting = ref(false)
const submitError = ref('')
const jumpPage = ref('')
const jumpError = ref('')
const PAGE_SIZE_OPTIONS = [10, 20, 50, 100] as const
let policyRequestId = 0

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / form.pageSize)))
const pageRangeStart = computed(() =>
  total.value === 0 ? 0 : (form.page - 1) * form.pageSize + 1,
)
const pageRangeEnd = computed(() => Math.min(total.value, form.page * form.pageSize))
const hasPreviousPage = computed(() => form.page > 1)
const hasNextPage = computed(() => form.page < totalPages.value)

interface PageToken {
  key: string
  page: number | null
}

const pageTokens = computed<PageToken[]>(() => {
  const pageCount = totalPages.value
  if (pageCount <= 7) {
    return Array.from({ length: pageCount }, (_, index) => ({
      key: `page-${index + 1}`,
      page: index + 1,
    }))
  }
  const candidates = new Set<number>([1, pageCount, form.page - 1, form.page, form.page + 1])
  if (form.page <= 3) {
    candidates.add(2)
    candidates.add(3)
    candidates.add(4)
  }
  if (form.page >= pageCount - 2) {
    candidates.add(pageCount - 1)
    candidates.add(pageCount - 2)
    candidates.add(pageCount - 3)
  }
  const pages = [...candidates]
    .filter((page) => page >= 1 && page <= pageCount)
    .sort((left, right) => left - right)
  const tokens: PageToken[] = []
  let previous = 0
  for (const page of pages) {
    if (page - previous > 1) {
      tokens.push({ key: `gap-${previous}-${page}`, page: null })
    }
    tokens.push({ key: `page-${page}`, page })
    previous = page
  }
  return tokens
})

const allSelected = computed(
  () =>
    policies.value.length > 0 &&
    policies.value.every((policy) => selectedIds.value.includes(policy.id)),
)

function toggleAll(): void {
  const currentIds = policies.value.map((policy) => policy.id)
  if (currentIds.every((id) => selectedIds.value.includes(id))) {
    selectedIds.value = selectedIds.value.filter((id) => !currentIds.includes(id))
  } else {
    selectedIds.value = [...new Set([...selectedIds.value, ...currentIds])]
  }
}

function toggleOne(id: number): void {
  if (selectedIds.value.includes(id)) {
    selectedIds.value = selectedIds.value.filter((value) => value !== id)
  } else {
    selectedIds.value = [...selectedIds.value, id]
  }
}

async function startAnalysis(): Promise<void> {
  if (selectedIds.value.length === 0) {
    submitError.value = '请至少选择一篇政策。'
    return
  }
  submitError.value = ''
  submitting.value = true
  try {
    const result = await apiRequest<CreateAnalysisTaskResponse>('/analysis/tasks', {
      method: 'POST',
      body: JSON.stringify({ policy_ids: selectedIds.value }),
    })
    selectedIds.value = []
    await router.push({ name: 'analysis', query: { taskId: String(result.task_id) } })
  } catch (error) {
    submitError.value = error instanceof ApiError ? error.message : '创建分析任务失败。'
  } finally {
    submitting.value = false
  }
}

async function startComparison(): Promise<void> {
  if (selectedIds.value.length < 2) {
    submitError.value = '文本特征比较至少需要选择两篇政策。'
    return
  }
  submitError.value = ''
  submitting.value = true
  try {
    const result = await apiRequest<CreateAnalysisTaskResponse>('/analysis/comparison-tasks', {
      method: 'POST',
      body: JSON.stringify({ policy_ids: selectedIds.value }),
    })
    selectedIds.value = []
    await router.push({ name: 'analysis', query: { taskId: String(result.task_id) } })
  } catch (error) {
    submitError.value = error instanceof ApiError ? error.message : '创建文本特征比较任务失败。'
  } finally {
    submitting.value = false
  }
}

onMounted(() => {
  void Promise.all([loadFilterOptions(), loadPolicies()])
})

const viewActive = ref(true)
let activatedBefore = false
onActivated(() => {
  viewActive.value = true
  if (!activatedBefore) {
    activatedBefore = true
    return
  }
  Object.assign(form, fromRouteQuery(route.query))
  void Promise.all([loadFilterOptions(), loadPolicies()])
})
onDeactivated(() => {
  viewActive.value = false
})

watch(
  () => route.query,
  (query) => {
    if (!viewActive.value) return
    Object.assign(form, fromRouteQuery(query))
    void loadPolicies()
  },
)

async function loadFilterOptions(): Promise<void> {
  filterErrorMessage.value = ''
  try {
    filterOptions.value = await apiRequest<PolicyFilterOptions>('/policies/filters')
  } catch (error) {
    filterErrorMessage.value = error instanceof ApiError ? error.message : '筛选选项加载失败。'
  }
}

async function loadPolicies(): Promise<void> {
  const requestId = ++policyRequestId
  loading.value = true
  errorMessage.value = ''
  try {
    const response = await apiRequest<Page<PolicySummary> & { sort_by: string; sort_order: string }>(
      '/policies',
      { query: toPolicyApiQuery(form) },
    )
    if (requestId !== policyRequestId) return
    policies.value = response.items
    total.value = response.total
  } catch (error) {
    if (requestId !== policyRequestId) return
    errorMessage.value = error instanceof ApiError ? error.message : '政策列表加载失败。'
  } finally {
    if (requestId === policyRequestId) loading.value = false
  }
}

async function submitFilters(): Promise<void> {
  form.page = 1
  await syncRoute()
}

async function clearFilters(): Promise<void> {
  Object.assign(form, defaultPolicyQuery())
  await syncRoute()
}

async function filterByCategory(categoryId: number): Promise<void> {
  form.categoryId = String(categoryId)
  form.page = 1
  await syncRoute()
}

async function changePage(nextPage: number): Promise<void> {
  const target = Math.min(Math.max(nextPage, 1), totalPages.value)
  if (target === form.page) return
  jumpError.value = ''
  jumpPage.value = ''
  form.page = target
  await syncRoute()
}

async function changePageSize(size: number): Promise<void> {
  if (size === form.pageSize) return
  form.pageSize = size
  form.page = 1
  jumpError.value = ''
  jumpPage.value = ''
  await syncRoute()
}

function onPageSizeChange(event: Event): void {
  const value = Number.parseInt((event.target as HTMLSelectElement).value, 10)
  if (Number.isFinite(value) && value > 0) void changePageSize(value)
}

function submitJump(): void {
  const parsed = Number.parseInt(jumpPage.value.trim(), 10)
  if (!Number.isFinite(parsed)) {
    jumpError.value = '请输入页码'
    return
  }
  if (parsed < 1 || parsed > totalPages.value) {
    jumpError.value = `请输入 1–${totalPages.value}`
    return
  }
  jumpError.value = ''
  jumpPage.value = ''
  void changePage(parsed)
}

async function changeSort(sortBy: PolicyQueryForm['sortBy']): Promise<void> {
  if (form.sortBy === sortBy) {
    form.sortOrder = form.sortOrder === 'asc' ? 'desc' : 'asc'
  } else {
    form.sortBy = sortBy
    form.sortOrder = 'desc'
  }
  await syncRoute()
}

async function syncRoute(): Promise<void> {
  const target = { name: 'policies', query: toPolicyApiQuery(form) }
  if (router.resolve(target).fullPath === route.fullPath) {
    await loadPolicies()
    return
  }
  await router.push(target)
}

function sortAria(sortBy: PolicyQueryForm['sortBy']): 'ascending' | 'descending' | 'none' {
  if (form.sortBy !== sortBy) return 'none'
  return form.sortOrder === 'asc' ? 'ascending' : 'descending'
}

function sortDescription(sortBy: PolicyQueryForm['sortBy']): string {
  if (form.sortBy !== sortBy) return ''
  return form.sortOrder === 'asc' ? '升序（最早优先）' : '降序（最新优先）'
}

function sortButtonLabel(label: string, sortBy: PolicyQueryForm['sortBy']): string {
  if (form.sortBy !== sortBy) return `${label}，点击切换为降序（最新优先）`
  const current = sortDescription(sortBy)
  const next = form.sortOrder === 'asc' ? '降序（最新优先）' : '升序（最早优先）'
  return `${label}，当前${current}，点击切换为${next}`
}
</script>

<template>
  <section class="page-panel" aria-labelledby="policies-title">
    <div class="page-heading">
      <div>
        <span class="eyebrow">POLICY DATABASE</span>
        <h1 id="policies-title">政策数据库</h1>
      </div>
    </div>

    <form class="filter-grid" aria-label="政策筛选" @submit.prevent="submitFilters">
      <label>
        标题关键词
        <input v-model="form.keyword" name="keyword" />
      </label>
      <label>
        正文全文检索
        <input v-model="form.fullText" name="full_text" />
      </label>
      <label>
        发布部门
        <select v-model="form.publisher" name="publisher">
          <option value="">全部</option>
          <option
            v-if="form.publisher && !filterOptions.publishers.includes(form.publisher)"
            :value="form.publisher"
          >
            {{ form.publisher }}（当前筛选）
          </option>
          <option v-for="publisher in filterOptions.publishers" :key="publisher" :value="publisher">
            {{ publisher }}
          </option>
        </select>
      </label>
      <label>
        政策类别
        <select v-model="form.categoryId" name="category_id">
          <option value="">全部</option>
          <option
            v-if="form.categoryId && !filterOptions.categories.some((category) => String(category.id) === form.categoryId)"
            :value="form.categoryId"
          >
            当前类别 #{{ form.categoryId }}
          </option>
          <option v-for="category in filterOptions.categories" :key="category.id" :value="String(category.id)">
            {{ category.name }}
          </option>
        </select>
      </label>
      <label>
        政策来源
        <select v-model="form.sourceId" name="source_id">
          <option value="">全部</option>
          <option
            v-if="form.sourceId && !filterOptions.sources.some((source) => String(source.id) === form.sourceId)"
            :value="form.sourceId"
          >
            当前来源 #{{ form.sourceId }}
          </option>
          <option v-for="source in filterOptions.sources" :key="source.id" :value="String(source.id)">
            {{ source.name }}
          </option>
        </select>
      </label>
      <label>
        发布时间起
        <input v-model="form.publishedFrom" name="published_from" type="date" />
      </label>
      <label>
        发布时间止
        <input v-model="form.publishedTo" name="published_to" type="date" />
      </label>
      <div class="filter-actions">
        <button type="submit">筛选</button>
        <button type="button" @click="clearFilters">清空筛选</button>
      </div>
    </form>

    <div class="analysis-bar">
      <button
        type="button"
        :disabled="submitting || selectedIds.length === 0"
        @click="startAnalysis"
      >
        分词分析<template v-if="selectedIds.length > 0">（已选 {{ selectedIds.length }} 篇）</template>
      </button>
      <button
        type="button"
        :disabled="submitting || selectedIds.length < 2"
        @click="startComparison"
      >
        文本特征比较<template v-if="selectedIds.length > 0">（已选 {{ selectedIds.length }} 篇）</template>
      </button>
      <span v-if="submitError" role="alert" class="filter-error">{{ submitError }}</span>
    </div>

    <p v-if="filterErrorMessage" role="alert" class="filter-error">{{ filterErrorMessage }}</p>

    <PageLoading v-if="loading && policies.length === 0" label="正在加载政策" />
    <p v-else-if="errorMessage && policies.length === 0" role="alert" class="state-card error-state">{{ errorMessage }}</p>
    <p v-else-if="policies.length === 0" class="state-card">暂无政策</p>
    <div v-else class="table-wrap" tabindex="0" aria-label="政策列表，可横向滚动">
      <table class="data-table">
      <thead>
        <tr>
          <th class="select-col">
            <input
              type="checkbox"
              :checked="allSelected"
              :aria-label="allSelected ? '取消全选当前页' : '全选当前页'"
              @change="toggleAll"
            />
          </th>
          <th>标题</th>
          <th>发布部门</th>
          <th>类别</th>
          <th>发生时间</th>
          <th :aria-sort="sortAria('published_at')">
            <button
              type="button"
              :aria-label="sortButtonLabel('发布时间', 'published_at')"
              @click="changeSort('published_at')"
            >
              发布时间 <span v-if="form.sortBy === 'published_at'" class="sort-hint">{{ sortDescription('published_at') }}</span>
            </button>
          </th>
          <th :aria-sort="sortAria('last_crawled_at')">
            <button
              type="button"
              :aria-label="sortButtonLabel('最近抓取时间', 'last_crawled_at')"
              @click="changeSort('last_crawled_at')"
            >
              最近抓取时间 <span v-if="form.sortBy === 'last_crawled_at'" class="sort-hint">{{ sortDescription('last_crawled_at') }}</span>
            </button>
          </th>
          <th>来源</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="policy in policies" :key="policy.id">
          <td class="select-col">
            <input
              type="checkbox"
              :checked="selectedIds.includes(policy.id)"
              :aria-label="`选择 ${policy.title}`"
              @change="toggleOne(policy.id)"
            />
          </td>
          <td>
            <RouterLink :to="{ name: 'policy-detail', params: { policyId: policy.id } }">
              {{ policy.title }}
            </RouterLink>
          </td>
          <td>{{ policy.publisher }}</td>
          <td>
            <button
              type="button"
              class="category-filter-button"
              :aria-label="`筛选类别：${policy.category.name}`"
              :title="`筛选同类政策：${policy.category.name}`"
              @click="filterByCategory(policy.category.id)"
            >
              {{ policy.category.name }}
            </button>
          </td>
          <td>{{ policy.occurred_on }}</td>
          <td>{{ formatBeijingTime(policy.published_at) }}</td>
          <td>{{ formatBeijingTime(policy.last_crawled_at) }}</td>
          <td>{{ policy.source.name }}</td>
        </tr>
      </tbody>
      </table>
    </div>

    <nav v-if="total > 0" class="pagination policy-pagination" aria-label="政策分页">
      <p class="pagination-summary">
        第 <strong>{{ pageRangeStart }}–{{ pageRangeEnd }}</strong> 条，共 {{ total }} 条
      </p>
      <div class="pagination-pages" role="group" aria-label="页码跳转">
        <button
          type="button"
          class="pagination-edge"
          :disabled="!hasPreviousPage"
          aria-label="首页"
          title="首页"
          @click="changePage(1)"
        >
          «
        </button>
        <button
          type="button"
          class="pagination-prev"
          :disabled="!hasPreviousPage"
          @click="changePage(form.page - 1)"
        >
          上一页
        </button>
        <template v-for="token in pageTokens" :key="token.key">
          <button
            v-if="token.page !== null"
            type="button"
            class="pagination-page"
            :class="{ active: token.page === form.page }"
            :aria-label="`第 ${token.page} 页`"
            :aria-current="token.page === form.page ? 'page' : undefined"
            @click="changePage(token.page)"
          >
            {{ token.page }}
          </button>
          <span v-else class="pagination-ellipsis" aria-hidden="true">…</span>
        </template>
        <button
          type="button"
          class="pagination-next"
          :disabled="!hasNextPage"
          @click="changePage(form.page + 1)"
        >
          下一页
        </button>
        <button
          type="button"
          class="pagination-edge"
          :disabled="!hasNextPage"
          aria-label="末页"
          title="末页"
          @click="changePage(totalPages)"
        >
          »
        </button>
      </div>
      <div class="pagination-tools">
        <label class="pagination-size">
          <span>每页</span>
          <select :value="String(form.pageSize)" aria-label="每页条数" @change="onPageSizeChange">
            <option v-for="size in PAGE_SIZE_OPTIONS" :key="size" :value="String(size)">
              {{ size }}
            </option>
          </select>
          <span>条</span>
        </label>
        <form class="pagination-jump" @submit.prevent="submitJump">
          <label>
            <span>跳至</span>
            <input
              v-model="jumpPage"
              inputmode="numeric"
              pattern="[0-9]*"
              :aria-label="`跳至页码，共 ${totalPages} 页`"
              :aria-invalid="jumpError ? 'true' : undefined"
              :placeholder="String(totalPages)"
              @input="jumpError = ''"
            />
            <span>页</span>
          </label>
          <button type="submit">跳转</button>
          <span v-if="jumpError" role="alert" class="pagination-jump-error">{{ jumpError }}</span>
        </form>
      </div>
    </nav>
  </section>
</template>
