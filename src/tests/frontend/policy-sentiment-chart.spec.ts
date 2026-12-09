import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { describe, expect, it, vi } from 'vitest'

import type { PolicySentimentPoint } from '../../app/frontend/src/api/types'

const chart = vi.hoisted(() => ({ on: vi.fn(), off: vi.fn() }))

vi.mock('../../app/frontend/src/components/charts/BaseChart.vue', () => ({
  default: {
    name: 'BaseChartStub',
    props: ['option'],
    emits: ['ready'],
    mounted(this: { $emit: (event: string, payload: unknown) => void }) {
      this.$emit('ready', chart)
    },
    template: '<div />',
  },
}))

import PolicySentimentChart from '../../app/frontend/src/components/charts/PolicySentimentChart.vue'

const points: PolicySentimentPoint[] = [
  {
    policy_id: 9,
    title: '经济形势会议',
    occurred_on: '2024-09-26',
    published_at: '2024-09-26T06:00:00Z',
    score: 75,
    label: '发展',
    development_count: 20,
    security_count: 3,
    development_terms: [{ term: '经济', count: 14 }],
    security_terms: [],
    agenda_kind: 'economic',
    agenda_label: '经济议程',
    scored: true,
  },
  {
    policy_id: 26,
    title: '防汛抗旱会议',
    occurred_on: '2026-06-30',
    published_at: '2026-06-30T06:00:00Z',
    score: -100,
    label: '安全',
    development_count: 0,
    security_count: 8,
    development_terms: [],
    security_terms: [{ term: '安全', count: 4 }],
    agenda_kind: 'non_economic',
    agenda_label: '非经济议程',
    scored: false,
  },
]

describe('政策情绪图', () => {
  it('按发生时间连线，并在双击数据点时输出政策 ID', async () => {
    const wrapper = mount(PolicySentimentChart, { props: { items: [...points].reverse() } })
    await nextTick()

    const option = wrapper.findComponent({ name: 'BaseChartStub' }).props('option') as {
      series: Array<{ name: string; data: unknown[] }>
    }
    const trend = option.series.find((series) => series.name === '情绪走势')
    // 防汛会没有经济议程，不进坐标轴
    expect(trend?.data).toEqual([['2024-09-26', 75]])

    const handler = chart.on.mock.calls.find(([name]) => name === 'dblclick')?.[1] as (
      params: unknown,
    ) => void
    handler({ data: { policy: points[0] } })

    expect(wrapper.emitted('openPolicy')).toEqual([[9]])
  })
})

describe('政策情绪图触屏交互', () => {
  function handlers(wrapper: ReturnType<typeof mount>) {
    void wrapper
    const find = (name: string) =>
      chart.on.mock.calls.find(([event]) => event === name)?.[1] as
        | ((params: unknown) => void)
        | undefined
    return { click: find('click'), dblclick: find('dblclick') }
  }

  it('触屏两次点击同一圆点打开政策，单次点击只选中', async () => {
    const wrapper = mount(PolicySentimentChart, { props: { items: [...points] } })
    await nextTick()
    const { click } = handlers(wrapper)
    expect(click).toBeTypeOf('function')

    click?.({ data: { policy: points[0] } })
    expect(wrapper.emitted('selectPolicy')).toEqual([[9]])
    expect(wrapper.emitted('openPolicy')).toBeUndefined()

    click?.({ data: { policy: points[0] } })
    expect(wrapper.emitted('openPolicy')).toEqual([[9]])
  })

  it('双击不同圆点不会误判为触屏双击', async () => {
    const wrapper = mount(PolicySentimentChart, { props: { items: [...points] } })
    await nextTick()
    const { click } = handlers(wrapper)

    click?.({ data: { policy: points[0] } })
    click?.({ data: { policy: points[1] } })

    expect(wrapper.emitted('openPolicy')).toBeUndefined()
    expect(wrapper.emitted('selectPolicy')).toEqual([[9], [26]])
  })
})
