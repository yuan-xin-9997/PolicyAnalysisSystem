import { fireEvent, render, screen, waitFor, within } from '@testing-library/vue'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import AnalysisView from '../../app/frontend/src/views/analysis/AnalysisView.vue'
import { useAuthStore } from '../../app/frontend/src/stores/auth'

function jsonResponse(body: object, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const succeededTask = {
  id: 51,
  task_type: 'word_frequency',
  status: 'succeeded',
  policy_count: 2,
  requested_by: 1,
  started_at: '2026-07-31T04:00:00Z',
  finished_at: '2026-07-31T04:01:00Z',
  error_summary: null,
  created_at: '2026-07-31T04:00:00Z',
}

const words = {
  items: [
    { word: '人工智能', frequency: 12, tfidf: 0.92, doc_count: 2 },
    { word: '产业', frequency: 9, tfidf: 0.45, doc_count: 2 },
  ],
  total: 2,
}

const relations = {
  items: [{ word1: '产业', word2: '人工智能', co_count: 2 }],
  nodes: ['人工智能', '产业'],
}

const sentiment = {
  categories: [
    { id: 1, code: 'politburo_meeting', name: '中央政治局会议', policy_count: 2, keyword_config_version: 0 },
    { id: 2, code: 'state_council_executive_meeting', name: '国务院常务会议', policy_count: 1, keyword_config_version: 0 },
  ],
  category: { id: 1, code: 'politburo_meeting', name: '中央政治局会议', policy_count: 2, keyword_config_version: 0 },
  items: [
    {
      policy_id: 26,
      title: '研究部署防汛抗旱工作',
      occurred_on: '2026-06-30',
      published_at: '2026-06-30T06:00:00Z',
      score: -100,
      label: '安全',
      development_count: 0,
      security_count: 8,
      development_terms: [],
      security_terms: [{ term: '安全', count: 4 }, { term: '防汛', count: 2 }],
      agenda_kind: 'non_economic',
      agenda_label: '非经济议程',
      scored: false,
    },
    {
      policy_id: 9,
      title: '分析研究当前经济形势和经济工作',
      occurred_on: '2024-09-26',
      published_at: '2024-09-26T06:00:00Z',
      score: 75,
      label: '发展',
      development_count: 20,
      security_count: 3,
      development_terms: [{ term: '经济', count: 14 }, { term: '发展', count: 7 }],
      security_terms: [{ term: '风险', count: 1 }],
      agenda_kind: 'economic',
      agenda_label: '经济议程',
      scored: true,
    },
  ],
  total: 2,
}

const sentimentAxes = {
  category: sentiment.category,
  comparison: 'year_over_year',
  axes: [
    { key: 'development_security', name: '发展 ↔ 安全', left_label: '发展', right_label: '安全', description: '' },
    { key: 'demand_supply', name: '需求 ↔ 供给', left_label: '需求侧', right_label: '供给侧', description: '' },
  ],
  subjects: [
    { key: 'housing', name: '房地产', description: '风险与资产' },
    { key: 'technology', name: '科技创新', description: '谁挑大梁' },
  ],
  rejected_axes: [{ key: 'defense_offense', name: '防御 ↔ 博弈', reason: '两极命中过少' }],
  excluded: 1,
  items: [
    {
      policy_id: 9,
      title: '分析研究当前经济形势和经济工作',
      occurred_on: '2024-09-26',
      han_chars: 800,
      baseline_policy_id: 3,
      baseline_occurred_on: '2023-07-24',
      axes: [
        {
          key: 'development_security',
          left_count: 20,
          right_count: 3,
          score: 73.9,
          baseline_score: 60,
          delta: 13.9,
          left_terms: [{ term: '经济', count: 14 }],
          right_terms: [{ term: '风险', count: 3 }],
        },
        {
          key: 'demand_supply',
          left_count: 5,
          right_count: 9,
          score: null,
          baseline_score: null,
          delta: null,
          left_terms: [{ term: '内需', count: 2 }],
          right_terms: [{ term: '产业', count: 3 }],
        },
      ],
      subjects: [
        {
          key: 'housing',
          count: 2,
          per_thousand: 2.5,
          baseline_count: 0,
          baseline_per_thousand: 0,
          delta_per_thousand: 2.5,
          terms: [{ term: '房地产', count: 2 }],
        },
        {
          key: 'technology',
          count: 0,
          per_thousand: 0,
          baseline_count: 0,
          baseline_per_thousand: 0,
          delta_per_thousand: 0,
          terms: [],
        },
      ],
    },
  ],
}

const sentimentDeltas = {
  category: sentiment.category,
  comparison: 'year_over_year',
  model: { name: 'development-security-word', version: 3, score_min: -100, score_max: 100, threshold: 15, description: '' },
  excluded: 1,
  items: [
    {
      policy_id: 9,
      title: '分析研究当前经济形势和经济工作',
      occurred_on: '2024-09-26',
      score: 75,
      label: '发展',
      baseline_policy_id: 3,
      baseline_occurred_on: '2023-07-24',
      baseline_score: 60,
      delta: 15,
      development_delta: 5,
      security_delta: -1,
      disappeared: [{ term: '逆周期', topic: '宏观政策', baseline_count: 1, consecutive_before: 2 }],
      first_use: [{ term: '止跌回稳', topic: '房地产', count: 1 }],
    },
  ],
}

const sentimentKeywords = {
  defaults: {
    development_keywords: ['发展', '经济', '市场'],
    security_keywords: ['安全', '风险', '防汛'],
  },
  categories: [
    {
      id: 1,
      code: 'politburo_meeting',
      name: '中央政治局会议',
      policy_count: 2,
      keyword_config_version: 0,
      is_customized: false,
      development_keywords: ['发展', '经济', '市场'],
      security_keywords: ['安全', '风险', '防汛'],
      updated_at: null,
    },
    {
      id: 2,
      code: 'state_council_executive_meeting',
      name: '国务院常务会议',
      policy_count: 1,
      keyword_config_version: 0,
      is_customized: false,
      development_keywords: ['发展', '经济', '市场'],
      security_keywords: ['安全', '风险', '防汛'],
      updated_at: null,
    },
  ],
}

const currentMeeting = {
  policy_id: 9, title: '分析研究当前经济形势和经济工作', occurred_on: '2026-07-30',
  canonical_url: 'https://www.news.cn/current.htm', slot: 'regular', han_chars: 400,
}
const baselineMeeting = {
  policy_id: 7, title: '中央政治局召开经济会议', occurred_on: '2025-07-30',
  canonical_url: 'https://www.news.cn/baseline.htm', slot: 'regular', han_chars: 500,
}
const meetingWording = {
  meetings: [currentMeeting, baselineMeeting], current: currentMeeting, baseline: baselineMeeting,
  comparison: 'year_over_year', status: 'ready', lexicon_version: 1,
  topics: [{
    key: 'housing', name: '房地产', current: { count: 2, per_thousand: 5 },
    baseline: { count: 1, per_thousand: 2 }, delta_per_thousand: 3,
    terms: [{
      term: '止跌回稳', current: { count: 1, per_thousand: 2.5 }, baseline: { count: 0, per_thousand: 0 },
      delta_per_thousand: 2.5,
    }],
    evidence: {
      subject: '房地产',
      current: [{ text: '加快', changed: true }, { text: '推动房地产市场止跌回稳。', changed: false }],
      baseline: [{ text: '支持房地产市场平稳发展。', changed: false }],
    },
  }],
}

const logs = {
  items: [{ id: 1, level: 'info', message: '词频分析完成。', context: {}, created_at: '2026-07-31T04:01:00Z' }],
  total: 1,
  page: 1,
  page_size: 50,
}

const comparisonReport = {
  task_id: 52,
  summary: '本报告比对 2 篇政策，共同关键词 2 个，两两文本特征平均相似度为 62.5%。',
  common_keywords: ['人工智能', '产业发展'],
  policies: [
    { id: 7, title: '产业发展规划', publisher: '国务院', published_at: '2026-07-30T06:00:00Z', top_keywords: ['人工智能', '科技创新'] },
    { id: 8, title: '安全治理规划', publisher: '网信办', published_at: '2026-07-31T06:00:00Z', top_keywords: ['人工智能', '数据安全'] },
  ],
  pair_differences: [
    { left_policy_id: 7, right_policy_id: 8, similarity: 0.625, shared_keywords: ['人工智能'], left_only_keywords: ['科技创新'], right_only_keywords: ['数据安全'] },
  ],
}

function mockFetch(task: object = succeededTask, list: object[] = [succeededTask]) {
  return vi.fn().mockImplementation((input: string | URL | Request, options?: RequestInit) => {
    const url = String(input)
    if (url.includes('/analysis/meeting-wording')) {
      return Promise.resolve(jsonResponse(url.includes('comparison=previous')
        ? { ...meetingWording, comparison: 'previous', status: 'missing_baseline', baseline: null, topics: [] }
        : meetingWording))
    }
    if (url.includes('/analysis/sentiment-keywords')) {
      if (options?.method === 'PUT' || options?.method === 'DELETE') {
        return Promise.resolve({
          ...sentimentKeywords.categories[0],
          is_customized: options.method === 'PUT',
          updated_at: '2026-11-28T15:00:00Z',
        })
      }
      return Promise.resolve(jsonResponse(sentimentKeywords))
    }
    if (url.includes('/analysis/sentiment-axes')) return Promise.resolve(jsonResponse(sentimentAxes))
    if (url.includes('/analysis/sentiment-deltas')) return Promise.resolve(jsonResponse(sentimentDeltas))
    if (url.includes('/analysis/sentiment')) return Promise.resolve(jsonResponse(sentiment))
    if (url.includes('/comparison-report')) return Promise.resolve(jsonResponse(comparisonReport))
    if (url.includes('/words')) return Promise.resolve(jsonResponse(words))
    if (url.includes('/relations')) return Promise.resolve(jsonResponse(relations))
    if (url.includes('/logs')) return Promise.resolve(jsonResponse(logs))
    if (url.includes('/analysis/tasks/')) return Promise.resolve(jsonResponse(task))
    if (url.includes('/analysis/tasks'))
      return Promise.resolve(jsonResponse({ items: list, total: list.length, page: 1, page_size: 20 }))
    return Promise.resolve(jsonResponse({}))
  })
}

async function renderAnalysis(path = '/analysis?taskId=51') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/analysis', name: 'analysis', component: AnalysisView },
      { path: '/policies/:policyId', component: { template: '<div>政策详情</div>' } },
    ],
  })
  await router.push(path)
  const pinia = createPinia()
  setActivePinia(pinia)
  useAuthStore().user = { id: 1, username: 'admin', role: 'admin', pages: [] }
  return render(AnalysisView, { global: { plugins: [pinia, router] } })
}

describe('政策分析', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('展示已完成任务的词频排行与历史任务', async () => {
    vi.stubGlobal('fetch', mockFetch())
    await renderAnalysis()
    expect(await screen.findByText('任务 #51')).toBeInTheDocument()
    expect(await screen.findByText('人工智能')).toBeInTheDocument()
    for (const table of screen.getAllByRole('table')) {
      expect(table.parentElement).toHaveClass('table-wrap')
    }
    expect(screen.getByText('12')).toBeInTheDocument()
    expect(screen.getByText('0.920')).toBeInTheDocument()
    expect(screen.getAllByText('已完成').length).toBeGreaterThan(0)
    expect(screen.getByRole('button', { name: '#51' })).toBeInTheDocument()
  })

  it('切换词云与关系图 Tab', async () => {
    vi.stubGlobal('fetch', mockFetch())
    await renderAnalysis()
    await screen.findByText('人工智能')
    await fireEvent.click(screen.getByRole('tab', { name: '词云' }))
    expect(screen.getByRole('tab', { name: '词云' })).toHaveAttribute('aria-selected', 'true')
    await fireEvent.click(screen.getByRole('tab', { name: '关键词关系图' }))
    expect(screen.getByRole('tab', { name: '关键词关系图' })).toHaveAttribute('aria-selected', 'true')
  })

  it('按 TF-IDF 排序重新请求词频', async () => {
    const fetchMock = mockFetch()
    vi.stubGlobal('fetch', fetchMock)
    await renderAnalysis()
    await screen.findByText('人工智能')
    await fireEvent.click(screen.getByRole('button', { name: '按 TF-IDF 排序' }))
    await waitFor(() =>
      expect(fetchMock.mock.calls.some((call) => String(call[0]).includes('sort_by=tfidf'))).toBe(true),
    )
  })

  it('展示政策用词情绪图并支持切换政策类别', async () => {
    const fetchMock = mockFetch()
    vi.stubGlobal('fetch', fetchMock)
    await renderAnalysis()

    expect(await screen.findByRole('heading', { name: '政策用词情绪' })).toBeInTheDocument()
    expect(await screen.findByText('发展 1 篇')).toBeInTheDocument()
    // 防汛会没有经济议程，被排除在轴外，因此安全计数为 0
    expect(screen.getByText('安全 0 篇')).toBeInTheDocument()
    expect(screen.getByText('均衡 0 篇')).toBeInTheDocument()
    expect(screen.getByText('另有 1 场非经济议程未计入')).toBeInTheDocument()
    expect(screen.getByLabelText('政策类别')).toHaveValue('1')

    await fireEvent.update(screen.getByLabelText('政策类别'), '2')
    await waitFor(() =>
      expect(fetchMock.mock.calls.some((call) => String(call[0]).includes('category_id=2'))).toBe(true),
    )
  })

  it('刻度区给出两极得分与主体提及，并解释被否决的轴', async () => {
    vi.stubGlobal('fetch', mockFetch())
    await renderAnalysis()

    expect(await screen.findByRole('heading', { name: '会议刻度与主体' })).toBeInTheDocument()
    expect(await screen.findByText('发展 ↔ 安全')).toBeInTheDocument()
    expect(screen.getByText('+73.9')).toBeInTheDocument()
    expect(screen.getByText('证据不足（14 次命中）')).toBeInTheDocument()
    expect(screen.getByText(/另有 1 场会议不含经济议程/)).toBeInTheDocument()
    expect(screen.getByText(/本场未提到的：科技创新/)).toBeInTheDocument()
    expect(screen.getByText(/为什么只有两条刻度/)).toBeInTheDocument()
  })

  it('情绪差分区给出同比变化与消失词，并说明排除口径', async () => {
    const fetchMock = mockFetch()
    vi.stubGlobal('fetch', fetchMock)
    await renderAnalysis()

    expect(await screen.findByRole('heading', { name: '情绪差分' })).toBeInTheDocument()
    expect(await screen.findByText('+15.0')).toBeInTheDocument()
    expect(screen.getByText('逆周期 · 2场')).toBeInTheDocument()
    expect(screen.getByText(/已排除 1 场不含经济议程的会议/)).toBeInTheDocument()

    const deltaRegion = screen.getByRole('region', { name: '情绪差分' })
    await fireEvent.click(within(deltaRegion).getByRole('button', { name: '较上次' }))
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(
          (call) => String(call[0]).includes('sentiment-deltas') && String(call[0]).includes('comparison=previous'),
        ),
      ).toBe(true),
    )
  })

  it('展示会议对照的词频与原句，并可切换基准', async () => {
    vi.stubGlobal('fetch', mockFetch())
    await renderAnalysis('/analysis')

    expect(await screen.findByRole('heading', { name: '会议措辞对照' })).toBeInTheDocument()
    expect(await screen.findByText('本期出现')).toBeInTheDocument()
    expect(screen.getByText('加快').tagName).toBe('MARK')
    expect(screen.getByText('支持房地产市场平稳发展。')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '查看基准通稿' }))
      .toHaveAttribute('href', baselineMeeting.canonical_url)

    await fireEvent.update(screen.getByLabelText('对照基准'), 'previous')
    expect(await screen.findByText('缺少可对照的上一场经济会议。')).toBeInTheDocument()
  })

  it('管理员可配置当前类别的情绪关键词', async () => {
    const fetchMock = mockFetch()
    vi.stubGlobal('fetch', fetchMock)
    await renderAnalysis()

    expect(await screen.findByText('配置「中央政治局会议」的情绪关键词')).toBeInTheDocument()
    const development = screen.getByLabelText('发展关键词') as HTMLTextAreaElement
    const security = screen.getByLabelText('安全关键词') as HTMLTextAreaElement
    expect(development.value).toContain('发展')
    expect(security.value).toContain('安全')

    await fireEvent.update(development, '经济\n科技创新')
    await fireEvent.update(security, '风险')
    await fireEvent.click(screen.getByRole('button', { name: '保存当前类别关键词' }))

    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(
          ([input, options]) =>
            String(input).includes('/analysis/sentiment-keywords/1') &&
            options?.method === 'PUT' &&
            String(options.body).includes('科技创新'),
        ),
      ).toBe(true),
    )
  })

  it('无任务时展示历史空状态', async () => {
    vi.stubGlobal('fetch', mockFetch(succeededTask, []))
    await renderAnalysis('/analysis')
    expect(await screen.findByText('暂无历史任务，前往政策数据库选择政策开始分析。')).toBeInTheDocument()
  })

  it('失败任务展示错误摘要', async () => {
    const failedTask = { ...succeededTask, status: 'failed', finished_at: '2026-07-31T04:01:00Z', error_summary: '分析执行异常。' }
    vi.stubGlobal('fetch', mockFetch(failedTask, [failedTask]))
    await renderAnalysis()
    expect(await screen.findByText('任务 #51')).toBeInTheDocument()
    expect(screen.getAllByText('失败').length).toBeGreaterThan(0)
    expect(screen.getByText('分析执行异常。')).toBeInTheDocument()
  })

  it('展示文本特征比较报告', async () => {
    const comparisonTask = { ...succeededTask, id: 52, task_type: 'policy_comparison' }
    vi.stubGlobal('fetch', mockFetch(comparisonTask, [comparisonTask]))
    await renderAnalysis('/analysis?taskId=52')
    expect(await screen.findByText('文本特征比较报告')).toBeInTheDocument()
    expect(screen.getByText(/不判断法律效力/)).toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: /正文与原文入口/ })).toHaveLength(2)
    expect(screen.getByText('产业发展规划 vs 安全治理规划')).toBeInTheDocument()
    expect(screen.getByText('文本特征相似度：62.5%')).toBeInTheDocument()
    expect(screen.getAllByText(/科技创新/).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/数据安全/).length).toBeGreaterThan(0)
  })
})
