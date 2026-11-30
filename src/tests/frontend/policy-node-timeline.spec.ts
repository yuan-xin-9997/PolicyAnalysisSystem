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

async function renderTimeline() {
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
  const wrapper = mount(PolicyNodeTimeline, {
    attachTo: document.body,
    global: { plugins: [router] },
  })
  return { router, wrapper }
}

function chartOption(wrapper: VueWrapper): {
  series: Array<{ name: string; data: Array<{ value: [string, string] }> }>
} {
  return wrapper.findComponent({ name: 'BaseChartStub' }).props('option') as {
    series: Array<{ name: string; data: Array<{ value: [string, string] }> }>
  }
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
    expect(option.series.map((series) => series.name)).toEqual([
      '中央政治局会议',
      '中国共产党中央委员会公报',
    ])
    expect(option.series[0].data.map((point) => point.value[0])).toEqual([
      '2026-07-30',
      '2026-10-23',
    ])
    expect(option.series[1].data.map((point) => point.value[0])).toEqual([
      '2022-10-23',
      '2023-02-28',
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

    const handler = chart.on.mock.calls.find(([name]) => name === 'click')?.[1] as (
      params: unknown,
    ) => void
    const push = vi.spyOn(result.router, 'push')
    handler({ data: { policy: feed().items[0] } })

    await waitFor(() => {
      expect(push).toHaveBeenCalledWith({ name: 'policy-detail', params: { policyId: 11 } })
    })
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
