import { fireEvent, render, screen, waitFor } from '@testing-library/vue'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import InterpretationView from '../../app/frontend/src/views/analysis/InterpretationView.vue'
import { useAuthStore } from '../../app/frontend/src/stores/auth'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const meeting = {
  policy_id: 12,
  title: '中共中央政治局召开会议 分析研究2027年经济工作',
  occurred_on: '2026-12-07',
  series: 'politburo',
  series_label: '中共中央政治局会议',
  meeting_type: 'december',
  agenda_kind: 'economic+discipline',
  han_chars: 969,
  canonical_url: 'https://www.gov.cn/yaowen/202612/content_1.htm',
  interpreted: false,
  llm_status: null,
  upgradeable: false,
}

const interpretedMeeting = { ...meeting, interpreted: true, llm_status: 'disabled', upgradeable: true }

const cewcMeeting = {
  policy_id: 88,
  title: '中央经济工作会议在北京举行 习近平发表重要讲话',
  occurred_on: '2026-12-10',
  series: 'cewc',
  series_label: '中央经济工作会议',
  meeting_type: 'annual',
  agenda_kind: 'economic',
  han_chars: 4120,
  canonical_url: 'https://www.news.cn/politics/cewc.htm',
  interpreted: false,
  llm_status: null,
  upgradeable: false,
}

const detail = {
  interpretation_id: 3,
  task_id: 77,
  policy_id: 12,
  baseline_policy_id: 9,
  meeting_type: 'december',
  agenda_kind: 'economic+discipline',
  lexicon_version: 2,
  llm_status: 'succeeded',
  llm_model: 'demo-model',
  created_at: '2026-12-08T03:00:00Z',
  diff: {
    lexicon_version: 2,
    confounders: [
      { key: 'agenda_change', detail: '基准通稿议程为「经济＋全会」，本次为「经济＋纪检」。' },
    ],
    meeting: {
      policy_id: 12,
      title: meeting.title,
      canonical_url: meeting.canonical_url,
      occurred_on: '2026-12-07',
      series: 'politburo',
      series_label: '中共中央政治局会议',
      meeting_type: 'december',
      agenda_kind: 'economic+discipline',
      han_chars: 969,
    },
    meeting_type_label: '12 月会议（定调次年经济工作）',
    agenda_label: '经济＋纪检',
    baseline: {
      policy_id: 9,
      title: '去年十二月会议',
      canonical_url: 'https://www.news.cn/b.htm',
      occurred_on: '2025-12-08',
      series: 'politburo',
      series_label: '中共中央政治局会议',
      meeting_type: 'december',
      agenda_kind: 'economic',
      han_chars: 1014,
    },
    baseline_selection: {
      year_over_year: null,
      same_slot_previous: null,
      immediately_previous: null,
      primary: 'year_over_year',
      history_size: 12,
    },
    structure: {
      current_han: 969,
      baseline_han: 1014,
      paragraphs: [
        {
          index: 1,
          role: 'assessment',
          role_label: '会议认为（形势判断）',
          han_chars: 169,
          role_total_han_chars: 169,
          role_baseline_han_chars: 253,
          role_delta: -84,
        },
      ],
      roles_current: ['assessment'],
      roles_baseline: ['assessment'],
    },
    changes: [
      {
        change_id: 'delete-1',
        kind: 'delete',
        role: 'guidance',
        role_label: '会议强调（指导思想）',
        paragraph_index: 2,
        before: '加大逆周期和跨周期调节力度',
        after: '',
        before_context: '加大逆周期和跨周期调节力度。',
        after_context: '',
        similarity: 0.0,
        scope: 'clause',
      },
      {
        change_id: 'add-2',
        kind: 'add',
        role: 'tasks',
        role_label: '会议指出（任务部署）',
        paragraph_index: 3,
        before: '',
        after: '促进投资止跌回稳',
        before_context: '',
        after_context: '促进投资止跌回稳。',
        similarity: 0.0,
        scope: 'clause',
      },
    ],
    term_matrix: {
      topics: [
        {
          key: 'demand',
          name: '内需与就业',
          current: 7,
          baseline: 2,
          delta: 5,
          terms: [{ term: '就业优先', current: 2, baseline: 0, delta: 2, meetings_in_history: 0 }],
        },
      ],
      vocabulary: 117,
      history_meetings: 12,
    },
    first_use: [{ term: '以进促稳', topic: '基调', current: 1 }],
    disappeared: [{ term: '提质增效', topic: '基调', baseline: 1, consecutive_before: 0 }],
    stats: {
      add: 1,
      delete: 1,
      rewrite: 0,
      punctuation: 0,
      reorder: 0,
      frequency: 1,
      total_changes: 2,
      returned_changes: 2,
    },
  },
  narrative: {
    headline: '进取的话术，收敛的动作',
    one_liner: '基调微调；三处加法；政治坐标切换',
    sections: [
      {
        key: 'positioning',
        title: '总判断',
        text: '对总量保持审慎，对资产价格给出托底承诺。',
        color: 'fact',
        confidence: 'medium',
        quote: '促进投资止跌回稳',
        quote_source: 'current',
      },
      {
        key: 'reading',
        title: '我的推断',
        text: '不搞新增量刺激的可能性较高。',
        color: 'inference',
        confidence: 'medium',
      },
    ],
    readings: [
      {
        change_id: 'delete-1',
        translation: '可能是政策退场，也可能只是篇幅压缩。',
        translations: [
          { hypothesis: '不搞新增量刺激', basis: 'policy', confidence: 'medium' },
          { hypothesis: '篇幅压缩所致', basis: 'rhetoric', confidence: 'medium' },
        ],
        risk: 'medium',
      },
    ],
    institutional: [
      {
        text: '财政考核从规模转向效率',
        winners: '能落地的项目',
        losers: '只报项目不出工程量者',
        color: 'inference',
        confidence: 'medium',
        quote: '实施更加积极有效的财政政策',
      },
    ],
    predictions: [],
    caveats: ['删词也可能是行文取舍'],
  },
  guard: {
    ok: false,
    verified_quotes: 1,
    rejected_quotes: [{ path: 'sections[reading]', quote: '史无前例的刺激' }],
    tone_flags: [],
    over_interpretation: [],
    rejected_predictions: [],
    violations: ['sections[reading]: 事实标签缺少引文，降为推断'],
    confidence_counts: { low: 0, medium: 2, high: 0 },
    repairs: 0,
  },
  predictions: [
    {
      id: 5,
      interpretation_id: 3,
      claim: '2027 年不搞新增量大规模刺激',
      confidence: 'medium',
      verify_indicator: '政府工作报告表述',
      verify_by: '2027-03-31',
      falsified_if: '出现超常规表述',
      outcome: null,
      reviewed_at: null,
      reviewed_by: null,
      review_note: null,
      overdue: false,
    },
  ],
}

const stats = { total: 1, reviewed: 0, pending: 1, overdue: 0, by_confidence: {} }

function mockFetch(options: {
  interpreted: boolean
  llmStatus?: 'disabled' | 'succeeded' | 'failed'
  meetings?: unknown[]
}) {
  let posted = false
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method || 'GET').toUpperCase()
    if (url.includes('/analysis/politburo/meetings')) {
      const all = options.meetings ?? [options.interpreted ? interpretedMeeting : meeting]
      const series = new URL(url, 'http://testserver').searchParams.get('series')
      return jsonResponse({
        items: series ? all.filter((item) => (item as { series: string }).series === series) : all,
      })
    }
    if (url.includes('/predictions/stats')) return jsonResponse(stats)
    if (method === 'POST' && url.includes('/analysis/politburo/interpretations')) {
      posted = true
      return jsonResponse({ task_id: 77, status: 'pending' })
    }
    if (url.includes('/analysis/tasks/77')) {
      return jsonResponse({
        id: 77,
        task_type: 'politburo_interpretation',
        status: 'succeeded',
        policy_count: 1,
        requested_by: 1,
        started_at: null,
        finished_at: null,
        error_summary: null,
        created_at: '2026-12-08T03:00:00Z',
      })
    }
    if (url.includes('/analysis/politburo/policies/12/interpretation')) {
      if (!options.interpreted && !posted) {
        return jsonResponse({ error: { code: 'INTERPRETATION_NOT_FOUND', message: '尚未解读' } }, 404)
      }
      return jsonResponse({ ...detail, llm_status: options.llmStatus ?? 'succeeded' })
    }
    return jsonResponse({ error: { code: 'NOT_FOUND', message: 'no route' } }, 404)
  })
}

async function renderView() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/interpretation', name: 'interpretation', component: InterpretationView },
      { path: '/analysis', name: 'analysis', component: { template: '<div>政策分析</div>' } },
    ],
  })
  await router.push('/interpretation')
  const pinia = createPinia()
  setActivePinia(pinia)
  useAuthStore().user = { id: 1, username: 'admin', role: 'admin', pages: [] }
  return render(InterpretationView, { global: { plugins: [pinia, router] } })
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('会议解读页', () => {
  it('未解读时给出提示与解读入口', async () => {
    vi.stubGlobal('fetch', mockFetch({ interpreted: false }))
    await renderView()
    expect(await screen.findByRole('heading', { name: '会议解读' })).toBeInTheDocument()
    expect(await screen.findByText('这篇会议还没有解读结果。点击「解读这篇」生成。')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '解读这篇' })).toBeInTheDocument()
  })

  it('展示干扰因素、逐字差异与首次/消失', async () => {
    vi.stubGlobal('fetch', mockFetch({ interpreted: true }))
    await renderView()
    expect(await screen.findByRole('heading', { name: '进取的话术，收敛的动作' })).toBeInTheDocument()
    expect(screen.getByText('先排除，再解释', { exact: false })).toBeInTheDocument()
    expect(screen.getAllByText('加大逆周期和跨周期调节力度').length).toBeGreaterThan(0)
    expect(screen.getAllByText('促进投资止跌回稳').length).toBeGreaterThan(0)
    expect(screen.getByText('以进促稳')).toBeInTheDocument()
    expect(screen.getByText('提质增效')).toBeInTheDocument()
  })

  it('把两种竞争解释都展示出来并标注依据', async () => {
    vi.stubGlobal('fetch', mockFetch({ interpreted: true }))
    await renderView()
    expect(await screen.findByText('不搞新增量刺激')).toBeInTheDocument()
    expect(screen.getByText('篇幅压缩所致')).toBeInTheDocument()
    expect(screen.getByText('行文取舍')).toBeInTheDocument()
    expect(screen.getByText('政策含义')).toBeInTheDocument()
  })

  it('质量护栏折叠区列出被退回的引文', async () => {
    vi.stubGlobal('fetch', mockFetch({ interpreted: true }))
    await renderView()
    expect(await screen.findByText('质量护栏', { exact: false })).toBeInTheDocument()
    expect(screen.getByText('引文无法在原文定位，已退回：史无前例的刺激')).toBeInTheDocument()
  })

  it('只有脚本差分时标注清楚并提示可用大模型补做', async () => {
    vi.stubGlobal('fetch', mockFetch({ interpreted: true, llmStatus: 'disabled' }))
    await renderView()
    expect(await screen.findByText(/有 1 场目前只有脚本差分结果/)).toBeInTheDocument()
    expect(screen.getByRole('option', { name: /仅脚本差分/ })).toBeInTheDocument()
    expect(await screen.findByText('仅脚本差分 · 未使用大模型')).toBeInTheDocument()
  })

  it('可按会议系列筛选，系列交给后端过滤', async () => {
    const fetchMock = mockFetch({ interpreted: false, meetings: [meeting, cewcMeeting] })
    vi.stubGlobal('fetch', fetchMock)
    await renderView()

    const select = (await screen.findByLabelText('选择会议', { exact: false })) as HTMLSelectElement
    await waitFor(() => expect(select.options.length).toBe(2))

    await fireEvent.click(screen.getByRole('button', { name: '中央经济工作会议' }))

    await waitFor(() => expect(select.options.length).toBe(1))
    expect(select.options[0].text).toContain('中央经济工作会议在北京举行')
    expect(select.options[0].text).not.toContain('中共中央政治局')
    // 切换系列必须重新请求并带上 series 参数，而不是在前端筛全部会议。
    expect(
      fetchMock.mock.calls.some(([input]) => String(input).includes('/meetings?series=cewc')),
    ).toBe(true)
  })

  it('点击解读会创建任务并在完成后刷新结果', async () => {
    const fetchMock = mockFetch({ interpreted: false })
    vi.stubGlobal('fetch', fetchMock)
    await renderView()
    await screen.findByText('这篇会议还没有解读结果。点击「解读这篇」生成。')
    await fireEvent.click(screen.getByRole('button', { name: '解读这篇' }))
    await waitFor(() =>
      expect(fetchMock.mock.calls.some((call) => String(call[0]).includes('/analysis/politburo/interpretations'))).toBe(
        true,
      ),
    )
    await waitFor(
      () => expect(screen.getByRole('heading', { name: '进取的话术，收敛的动作' })).toBeInTheDocument(),
      { timeout: 5000 },
    )
  })
})
