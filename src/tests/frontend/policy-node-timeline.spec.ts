import { fireEvent, screen, waitFor } from '@testing-library/vue'
import { mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { PolicyNodeFeed } from '../../app/frontend/src/api/types'

const chart = vi.hoisted(() => ({ on: vi.fn(), off: vi.fn() }))

vi.mock('../../app/frontend/src/components/charts/BaseChart.vue', () => ({
  default: {
    name: 'BaseChartStub',
    props: ['option'],
    emits: ['ready'],
    mounted(this: { $emit: (event: string, payload: unknown) => void }) {
      this.$emit('ready', chart)
    },
    template: '<div data-testid="node-chart" />',
  },
}))

import PolicyNodeTimeline from '../../app/frontend/src/views/policies/PolicyNodeTimeline.vue'

function jsonResponse(body: object, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const politburo = { id: 1, code: 'politburo_meeting', name: '中央政治局会议', node_count: 2 }
const plenum = {
  id: 2,
  code: 'central_committee_plenum',
  name: '中国共产党中央委员会公报',
  node_count: 2,
}

function nodeItem(
  policyId: number,
  occurredOn: string,
  title: string,
  category: { id: number; code: string; name: string },
  daysSincePrevious: number | null,
) {
  return {
    policy_id: policyId,
    occurred_on: occurredOn,
    title,
    canonical_url: `https://www.news.cn/${policyId}.html`,
    publisher: '新华社',
    published_at: `${occurredOn}T02:00:00Z`,
    updated_at: '2026-11-01T00:00:00Z',
    days_since_previous: daysSincePrevious,
    category: { id: category.id, code: category.code, name: category.name },
    source: { id: 3, code: 'xinhua', name: '新华网' },
  }
}

function feed(): PolicyNodeFeed {
  return {
    generated_at: '2026-11-30T00:00:00Z',
    series: {
      kind: 'discrete_event',
      regular: false,
      frequency: 'irregular',
      observation_unit: 'policy_event',
      observation_schedule: 'event_driven',
      statement: '政策节点是离散标的：仅在政策事件发生时产生一个观测点。',
      category: null,
      node_count: 4,
      first_occurred_on: '2022-10-23',
      last_occurred_on: '2026-10-29',
      gap_days: { min_days: 11, max_days: 128, mean_days: 69.5 },
    },
    categories: [politburo, plenum],
    total: 4,
    page: 1,
    page_size: 500,
    has_more: false,
    items: [
      nodeItem(11, '2022-10-23', '二十届一中全会公报', plenum, null),
      nodeItem(12, '2023-02-28', '二十届二中全会公报', plenum, 128),
      nodeItem(21, '2026-07-30', '中央政治局召开会议', politburo, null),
      nodeItem(22, '2026-10-23', '中央政治局召开会议部署经济工作', politburo, 85),
    ],
  }
}

async function renderTimeline(cached = false) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/graph', name: 'policy-graph', component: PolicyNodeTimeline },
      {
        path: '/policies/:policyId',
        name: 'policy-detail',
        component: { template: '<div>政策详情</div>' },
      },
    ],
  })
  await router.push('/graph')
  await router.isReady()
  const component = cached
    ? {
        components: { PolicyNodeTimeline },
        data: () => ({ showTimeline: true }),
        template: '<KeepAlive><PolicyNodeTimeline v-if="showTimeline" /></KeepAlive>',
      }
    : PolicyNodeTimeline
  const wrapper = mount(component, {
    attachTo: document.body,
    global: { plugins: [router] },
  })
  return { router, wrapper }
}

interface ChartOption {
  useUTC: boolean
  series: Array<{ name: string; data: Array<{ value: [number, string] }> }>
}

function chartOption(wrapper: VueWrapper): ChartOption {
  return wrapper.findComponent({ name: 'BaseChartStub' }).props('option') as ChartOption
}

function clickPoint(point: ChartOption['series'][number]['data'][number]): void {
  const handler = chart.on.mock.calls.filter(([name]) => name === 'click').at(-1)?.[1] as (
    params: unknown,
  ) => void
  handler({ data: point })
}

describe('政策节点时间轴', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    document.body.innerHTML = ''
  })

  it('按类别叠加节点，展示数量、范围与离散说明', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(feed())))

    const result = await renderTimeline()

    expect(await screen.findByRole('heading', { name: '政策时间轴' })).toBeInTheDocument()
    expect(await screen.findByText('4 个节点', { selector: '.count-chip' })).toBeInTheDocument()
    expect(await screen.findByText('2 个类别 · 4 个节点 · 2022-10-23 → 2026-10-23')).toBeInTheDocument()
    expect(screen.getByText(/离散标的/)).toBeInTheDocument()

    const option = chartOption(result.wrapper)
    expect(option.useUTC).toBe(true)
    expect(option.series.map((series) => series.name)).toEqual([
      '中央政治局会议',
      '中国共产党中央委员会公报',
    ])
    expect(option.series[0].data.map((point) => point.value[0])).toEqual([
      Date.parse('2026-07-30T00:00:00Z'),
      Date.parse('2026-10-23T00:00:00Z'),
    ])
    expect(option.series[1].data.map((point) => point.value[0])).toEqual([
      Date.parse('2022-10-23T00:00:00Z'),
      Date.parse('2023-02-28T00:00:00Z'),
    ])
  })

  it('取消类别后只保留剩余类别，单类别时给出间隔统计', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(feed())))

    const result = await renderTimeline()
    await screen.findByText('2 个类别 · 4 个节点 · 2022-10-23 → 2026-10-23')

    await fireEvent.click(screen.getByRole('checkbox', { name: /中央政治局会议/ }))

    await waitFor(() => {
      expect(chartOption(result.wrapper).series.map((series) => series.name)).toEqual([
        '中国共产党中央委员会公报',
      ])
    })
    expect(screen.getByText('1 个类别 · 2 个节点 · 2022-10-23 → 2023-02-28')).toBeInTheDocument()
    expect(screen.getByText('同类事件间隔 128–128 天（平均 128.0 天）')).toBeInTheDocument()

    await fireEvent.click(screen.getByRole('button', { name: '清空' }))
    expect(await screen.findByText('请至少选择一个类别。')).toBeInTheDocument()
  })

  it('点击图表节点打开政策详情', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(feed())))

    const result = await renderTimeline()
    await screen.findByText('2 个类别 · 4 个节点 · 2022-10-23 → 2026-10-23')

    const push = vi.spyOn(result.router, 'push')
    clickPoint(chartOption(result.wrapper).series[1].data[0])

    await waitFor(() => {
      expect(push).toHaveBeenCalledWith({ name: 'policy-detail', params: { policyId: 11 } })
    })
  })

  it('同类别同日的节点保留零天间隔，点击标记可选择每篇政策', async () => {
    const data = feed()
    data.categories = [plenum]
    data.items = [
      nodeItem(11, '2022-10-23', '第一份政策公报', plenum, null),
      nodeItem(12, '2022-10-23', '第二份政策公报', plenum, 0),
    ]
    data.total = data.items.length
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(data)))
    const { router, wrapper } = await renderTimeline()

    expect(await screen.findByText('同类事件间隔 0–0 天（平均 0.0 天）')).toBeInTheDocument()
    const points = chartOption(wrapper).series[0].data
    expect(points).toHaveLength(1)
    clickPoint(points[0])

    expect(await screen.findByRole('link', { name: '第一份政策公报' })).toHaveAttribute('href', '/policies/11')
    const second = screen.getByRole('link', { name: '第二份政策公报' })
    expect(second).toHaveAttribute('href', '/policies/12')
    await fireEvent.click(second)
    await waitFor(() => expect(router.currentRoute.value.path).toBe('/policies/12'))
  })

  it('接口返回游标时，使用同一分页窗口读取后续节点', async () => {
    const data = feed()
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({
        ...data, items: data.items.slice(0, 2), has_more: true, next_cursor: 'fixed-window',
      }))
      .mockResolvedValueOnce(jsonResponse({
        ...data, items: data.items.slice(2), page: 2, next_cursor: null,
      }))
    vi.stubGlobal('fetch', fetchMock)
    await renderTimeline()

    expect(await screen.findByText('4 个节点', { selector: '.count-chip' })).toBeInTheDocument()
    const second = new URL(String(fetchMock.mock.calls[1][0]), location.origin)
    expect(second.searchParams.get('cursor')).toBe('fixed-window')
    expect(second.searchParams.has('page')).toBe(false)
  })

  it('未升级的节点接口仍可用页码读取后续节点', async () => {
    const data = feed()
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ ...data, items: data.items.slice(0, 2), has_more: true }))
      .mockResolvedValueOnce(jsonResponse({ ...data, items: data.items.slice(2), page: 2 }))
    vi.stubGlobal('fetch', fetchMock)
    await renderTimeline()

    expect(await screen.findByText('4 个节点', { selector: '.count-chip' })).toBeInTheDocument()
    const second = new URL(String(fetchMock.mock.calls[1][0]), location.origin)
    expect(second.searchParams.get('page')).toBe('2')
  })

  it('重新激活缓存时间轴后刷新节点，并保留已选类别', async () => {
    const latest = feed()
    latest.items.push(nodeItem(23, '2026-12-01', '新收录的政治局会议通稿', politburo, 39))
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(jsonResponse(feed()))
      .mockResolvedValueOnce(jsonResponse(latest)))
    const { wrapper } = await renderTimeline(true)
    await screen.findByText('4 个节点', { selector: '.count-chip' })
    await fireEvent.click(screen.getByRole('checkbox', { name: /中国共产党中央委员会公报/ }))

    await wrapper.setData({ showTimeline: false })
    await wrapper.setData({ showTimeline: true })

    expect(await screen.findByText('1 个类别 · 3 个节点 · 2026-07-30 → 2026-12-01')).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: /中国共产党中央委员会公报/ })).not.toBeChecked()
  })

  it('加载失败时显示错误并可重试', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ error: { code: 'INTERNAL', message: '节点加载失败' } }, 500))
      .mockResolvedValueOnce(jsonResponse(feed()))
    vi.stubGlobal('fetch', fetchMock)

    await renderTimeline()

    expect(await screen.findByRole('alert')).toHaveTextContent('节点加载失败')
    await fireEvent.click(screen.getByRole('button', { name: '重试' }))
    expect(await screen.findByText('4 个节点', { selector: '.count-chip' })).toBeInTheDocument()
  })
})
