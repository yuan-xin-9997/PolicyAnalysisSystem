import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../app/frontend/src/components/charts/PolicySentimentChart.vue', () => ({
  default: {
    name: 'PolicySentimentChartStub',
    emits: ['openPolicy'],
    template: '<button data-testid="open-policy" @click="$emit(\'openPolicy\', 9)">open</button>',
  },
}))

import AnalysisView from '../../app/frontend/src/views/analysis/AnalysisView.vue'
import { useAuthStore } from '../../app/frontend/src/stores/auth'

function jsonResponse(body: object): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('政策情绪图交互', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('图表双击政策点时跳转到政策详情', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation((input: string | URL | Request) => {
        if (String(input).includes('/analysis/meeting-wording')) {
          return Promise.resolve(jsonResponse({
            status: 'no_meetings', meetings: [], current: null, baseline: null, topics: [],
          }))
        }
        if (String(input).includes('/analysis/sentiment-keywords')) {
          return Promise.resolve(jsonResponse({ defaults: { development_keywords: ['发展'], security_keywords: ['安全'] }, categories: [] }))
        }
        if (String(input).includes('/analysis/sentiment-axes')) {
          return Promise.resolve(
            jsonResponse({
              category: null,
              comparison: 'year_over_year',
              axes: [],
              subjects: [],
              rejected_axes: [],
              excluded: 0,
              items: [],
            }),
          )
        }
        if (String(input).includes('/analysis/sentiment-deltas')) {
          return Promise.resolve(
            jsonResponse({
              category: null,
              comparison: 'year_over_year',
              model: {
                name: 'development-security-word',
                version: 3,
                score_min: -100,
                score_max: 100,
                threshold: 15,
                description: '',
              },
              excluded: 0,
              items: [],
            }),
          )
        }
        if (String(input).includes('/analysis/sentiment')) {
          return Promise.resolve(
            jsonResponse({
              categories: [{ id: 1, code: 'politburo_meeting', name: '中央政治局会议', policy_count: 1 }],
              category: { id: 1, code: 'politburo_meeting', name: '中央政治局会议', policy_count: 1 },
              items: [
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
              ],
              total: 1,
            }),
          )
        }
        return Promise.resolve(jsonResponse({ items: [], total: 0, page: 1, page_size: 20 }))
      }),
    )
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/analysis', name: 'analysis', component: AnalysisView },
        {
          path: '/policies/:policyId',
          name: 'policy-detail',
          component: { template: '<div>政策详情</div>' },
        },
      ],
    })
    await router.push('/analysis')

    const pinia = createPinia()
    setActivePinia(pinia)
    useAuthStore().user = { id: 1, username: 'admin', role: 'admin', pages: [] }
    const wrapper = mount(AnalysisView, { global: { plugins: [pinia, router] } })
    await flushPromises()
    await wrapper.get('[data-testid="open-policy"]').trigger('click')
    await flushPromises()

    expect(router.currentRoute.value.fullPath).toBe('/policies/9')
  })
})
