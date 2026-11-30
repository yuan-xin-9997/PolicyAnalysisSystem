import { fireEvent, render, screen, waitFor, within } from '@testing-library/vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import PolicyGraphView from '../../app/frontend/src/views/policies/PolicyGraphView.vue'

function jsonResponse(body: object, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function timelineResponse(overrides: object = {}) {
  return {
    items: [
      {
        id: 7,
        title: '中共中央政治局召开会议',
        category: { id: 1, code: 'politburo_meeting', name: '中央政治局会议' },
        publisher: '新华社',
        published_at: '2026-07-30T06:00:00Z',
      },
      {
        id: 8,
        title: '国务院常务会议部署经济工作',
        category: { id: 2, code: 'state_council_executive_meeting', name: '国务院常务会议' },
        publisher: '新华社',
        published_at: '2026-08-02T02:00:00Z',
      },
      {
        id: 9,
        title: '经济形势座谈会',
        category: { id: 3, code: 'economy', name: '经济工作' },
        publisher: '中国政府网',
        published_at: '2026-08-15T02:00:00Z',
      },
    ],
    total: 3,
    truncated: false,
    ...overrides,
  }
}

function nodeFeedResponse() {
  return {
    generated_at: '2026-11-30T00:00:00Z',
    series: {
      kind: 'discrete_event',
      regular: false,
      frequency: 'irregular',
      observation_unit: 'policy_event',
      observation_schedule: 'event_driven',
      statement: '政策节点是离散标的。',
      category: null,
      node_count: 2,
      first_occurred_on: '2022-10-23',
      last_occurred_on: '2026-10-29',
      gap_days: { min_days: 1450, max_days: 1450, mean_days: 1450 },
    },
    categories: [
      {
        id: 3,
        code: 'central_committee_plenum',
        name: '中国共产党中央委员会公报',
        node_count: 2,
      },
    ],
    total: 2,
    page: 1,
    page_size: 500,
    has_more: false,
    items: [
      {
        policy_id: 71,
        occurred_on: '2022-10-23',
        title: '中国共产党第二十届中央委员会第一次全体会议公报',
        canonical_url: 'https://cpc.people.com.cn/plenum/1.html',
        publisher: '新华社',
        published_at: '2022-10-22T16:00:00Z',
        updated_at: '2026-11-01T00:00:00Z',
        days_since_previous: null,
        category: { id: 3, code: 'central_committee_plenum', name: '中国共产党中央委员会公报' },
        source: { id: 2, code: 'people', name: '人民网' },
      },
      {
        policy_id: 75,
        occurred_on: '2026-10-29',
        title: '中国共产党第二十届中央委员会第五次全体会议公报',
        canonical_url: 'https://www.news.cn/plenum/5.html',
        publisher: '新华社',
        published_at: '2026-10-29T02:00:00Z',
        updated_at: '2026-11-01T00:00:00Z',
        days_since_previous: 1467,
        category: { id: 3, code: 'central_committee_plenum', name: '中国共产党中央委员会公报' },
        source: { id: 1, code: 'xinhua', name: '新华网' },
      },
    ],
  }
}

async function renderGraph() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/graph', name: 'policy-graph', component: PolicyGraphView },
      {
        path: '/policies/:policyId',
        name: 'policy-detail',
        component: { template: '<div>政策详情</div>' },
      },
    ],
  })
  await router.push('/graph')
  await router.isReady()
  return {
    router,
    ...render(PolicyGraphView, { global: { plugins: [router] } }),
  }
}

describe('政策图谱', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('按类别展示时间轴、数量并支持隐藏类别', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(timelineResponse())))

    await renderGraph()

    expect(await screen.findByRole('heading', { name: '政策图谱' })).toBeInTheDocument()
    expect(await screen.findByText('3 / 3 篇')).toBeInTheDocument()
    expect(screen.getAllByTestId('timeline-point')).toHaveLength(3)
    expect(screen.getByText('2026-07-30 → 2026-08-15')).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: /中央政治局会议/ })).toBeChecked()
    expect(screen.getByRole('checkbox', { name: /国务院常务会议/ })).toBeChecked()

    const council = screen.getByRole('checkbox', { name: /国务院常务会议/ })
    await fireEvent.click(council)

    expect(screen.getAllByTestId('timeline-point')).toHaveLength(2)
    expect(screen.getByText('2 / 3 篇')).toBeInTheDocument()
    expect(screen.queryByText('国务院常务会议', { selector: '.timeline-lane-name' })).toBeNull()
    expect(within(council.closest('label') as HTMLElement).getByText('1 篇')).toBeInTheDocument()
  })

  it('清空类别后提示选择，并可通过全选恢复', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(timelineResponse())))

    await renderGraph()
    await screen.findByText('3 / 3 篇')

    await fireEvent.click(screen.getByRole('button', { name: '清空' }))

    expect(screen.getByText('请至少选择一个类别。')).toBeInTheDocument()
    expect(screen.queryAllByTestId('timeline-point')).toHaveLength(0)
    expect(screen.getByText('0 / 3 篇')).toBeInTheDocument()

    await fireEvent.click(screen.getByRole('button', { name: '全选' }))

    expect(screen.getAllByTestId('timeline-point')).toHaveLength(3)
  })

  it('可在政策图谱与政策时间轴两个标签间切换', async () => {
    const fetchMock = vi.fn().mockImplementation((input: string | URL | Request) => {
      const url = String(input)
      if (url.includes('/policies/nodes')) {
        return Promise.resolve(jsonResponse(nodeFeedResponse()))
      }
      return Promise.resolve(jsonResponse(timelineResponse()))
    })
    vi.stubGlobal('fetch', fetchMock)

    await renderGraph()
    await screen.findByText('3 / 3 篇')
    expect(screen.getByRole('tab', { name: '政策图谱' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tab', { name: '政策时间轴' })).toHaveAttribute('aria-selected', 'false')

    await fireEvent.keyDown(screen.getByRole('tab', { name: '政策图谱' }), { key: 'ArrowRight' })

    expect(await screen.findByRole('heading', { name: '政策时间轴' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: '政策时间轴' })).toHaveAttribute('aria-selected', 'true')
    expect(await screen.findByText('2 个节点', { selector: '.count-chip' })).toBeInTheDocument()
    expect(screen.queryByTestId('range-track')).toBeNull()

    await fireEvent.click(screen.getByRole('tab', { name: '政策图谱' }))

    expect(await screen.findByText('3 / 3 篇')).toBeInTheDocument()
    expect(screen.getByTestId('range-track')).toBeInTheDocument()
  })

  it('拖动时间范围后只显示范围内政策，并可恢复全部', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(timelineResponse())))

    await renderGraph()
    await screen.findByText('3 / 3 篇')

    const track = screen.getByTestId('range-track')
    vi.spyOn(track, 'getBoundingClientRect').mockReturnValue({
      width: 1000,
      height: 36,
      top: 0,
      left: 0,
      right: 1000,
      bottom: 36,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    } as DOMRect)

    await fireEvent(
      screen.getByRole('button', { name: '调整起始时间' }),
      new MouseEvent('pointerdown', { clientX: 0, bubbles: true }),
    )
    await fireEvent(window, new MouseEvent('pointermove', { clientX: 150, bubbles: true }))
    await fireEvent(window, new MouseEvent('pointerup', { clientX: 150, bubbles: true }))

    expect(await screen.findByText('2 / 3 篇')).toBeInTheDocument()
    expect(screen.getAllByTestId('timeline-point')).toHaveLength(2)

    await fireEvent.click(screen.getByRole('button', { name: '全部' }))
    expect(await screen.findByText('3 / 3 篇')).toBeInTheDocument()
    expect(screen.getAllByTestId('timeline-point')).toHaveLength(3)
  })

  it('聚焦时间点显示政策摘要，点击后进入详情', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(timelineResponse())))

    const { router } = await renderGraph()
    await screen.findByText('3 / 3 篇')

    const point = screen.getByRole('link', { name: /中共中央政治局召开会议/ })
    await fireEvent.mouseEnter(point)

    expect(screen.getByText('中共中央政治局召开会议')).toBeInTheDocument()
    expect(screen.getByText(/2026-07-30 14:00:00.*中央政治局会议.*新华社/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '查看详情' })).toBeInTheDocument()

    await fireEvent.click(point)
    await waitFor(() => expect(router.currentRoute.value.path).toBe('/policies/7'))
  })

  it('最近3年/1年/3个月/1个月快捷时间筛选可切换并可恢复全部', async () => {
    const items = [
      {
        id: 1,
        title: '2021 年会议',
        category: { id: 1, code: 'politburo_meeting', name: '中央政治局会议' },
        publisher: '新华社',
        published_at: '2021-01-01T02:00:00Z',
      },
      {
        id: 2,
        title: '2024 年会议',
        category: { id: 1, code: 'politburo_meeting', name: '中央政治局会议' },
        publisher: '新华社',
        published_at: '2024-01-01T02:00:00Z',
      },
      {
        id: 3,
        title: '2026 年 6 月会议',
        category: { id: 1, code: 'politburo_meeting', name: '中央政治局会议' },
        publisher: '新华社',
        published_at: '2026-06-01T02:00:00Z',
      },
      {
        id: 4,
        title: '2026 年 8 月会议',
        category: { id: 1, code: 'politburo_meeting', name: '中央政治局会议' },
        publisher: '新华社',
        published_at: '2026-08-15T02:00:00Z',
      },
    ]
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(jsonResponse(timelineResponse({ items, total: 4 }))),
    )

    await renderGraph()
    await screen.findByText('4 / 4 篇')

    await fireEvent.click(screen.getByRole('button', { name: '最近3年' }))
    expect(await screen.findByText('3 / 4 篇')).toBeInTheDocument()
    expect(screen.getByText('2023-08-15 → 2026-08-15')).toBeInTheDocument()
    expect(screen.getAllByTestId('timeline-point')).toHaveLength(3)

    await fireEvent.click(screen.getByRole('button', { name: '最近1年' }))
    expect(await screen.findByText('2 / 4 篇')).toBeInTheDocument()
    expect(screen.getByText('2025-08-15 → 2026-08-15')).toBeInTheDocument()

    await fireEvent.click(screen.getByRole('button', { name: '最近3个月' }))
    expect(await screen.findByText('2 / 4 篇')).toBeInTheDocument()
    expect(screen.getByText('2026-05-15 → 2026-08-15')).toBeInTheDocument()

    await fireEvent.click(screen.getByRole('button', { name: '最近1个月' }))
    expect(await screen.findByText('1 / 4 篇')).toBeInTheDocument()
    expect(screen.getByText('2026-07-15 → 2026-08-15')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '最近1个月' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )

    await fireEvent.click(screen.getByRole('button', { name: '清除选择' }))
    expect(await screen.findByText('4 / 4 篇')).toBeInTheDocument()
    expect(screen.getAllByTestId('timeline-point')).toHaveLength(4)
    expect(screen.getByRole('button', { name: '清除选择' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '全部' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('展示空库、超限提示和失败重试', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(timelineResponse({ items: [], total: 0 })))
    vi.stubGlobal('fetch', fetchMock)

    const first = await renderGraph()
    expect(await screen.findByText('政策库暂无政策。')).toBeInTheDocument()
    first.unmount()

    fetchMock.mockResolvedValueOnce(
      jsonResponse(timelineResponse({ total: 12, truncated: true })),
    )
    await renderGraph()
    expect(await screen.findByText('政策库共 12 篇，时间轴仅展示最早的 3 篇。')).toBeInTheDocument()

    fetchMock.mockResolvedValueOnce(
      jsonResponse({ error: { code: 'INTERNAL_ERROR', message: '图谱暂时不可用。' } }, 500),
    )
    await renderGraph()
    expect(await screen.findByRole('alert')).toHaveTextContent('图谱暂时不可用。')
    expect(screen.getByRole('button', { name: '重试' })).toBeInTheDocument()
  })
})
