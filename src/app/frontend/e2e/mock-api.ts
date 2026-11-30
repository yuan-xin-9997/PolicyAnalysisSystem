import type { Page, Route } from '@playwright/test'

type HttpMethod = 'GET' | 'POST' | 'PATCH'

const jsonHeaders = { 'Content-Type': 'application/json' }

export async function installMockApi(page: Page): Promise<void> {
  let loggedIn = false
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const method = request.method() as HttpMethod

    if (path === '/api/v1/auth/me') {
      return fulfillJson(route, loggedIn ? user() : error('INVALID_SESSION', '登录状态已失效。'), loggedIn ? 200 : 401)
    }
    if (path === '/api/v1/auth/login' && method === 'POST') {
      loggedIn = true
      return fulfillJson(route, { user: user(), csrf_token: 'csrf-e2e-token' })
    }
    if (path === '/api/v1/auth/logout' && method === 'POST') {
      loggedIn = false
      return route.fulfill({ status: 204 })
    }
    if (path === '/api/v1/system/info') return fulfillJson(route, { version: 'v0.e2e', commit_sha: 'e2etest' })
    if (path === '/api/v1/policies/filters') return fulfillJson(route, policyFilterOptions())
    if (path === '/api/v1/policies/timeline') return fulfillJson(route, policyTimeline())
    if (path === '/api/v1/policies/nodes') return fulfillJson(route, policyNodeFeed())
    if (path === '/api/v1/policies') return fulfillJson(route, policyPage())
    if (path === '/api/v1/policies/7') return fulfillJson(route, policyDetail())
    if (path === '/api/v1/tasks' && method === 'GET') return fulfillJson(route, taskPage())
    if (path === '/api/v1/tasks' && method === 'POST') return fulfillJson(route, task(42), 201)
    if (path === '/api/v1/tasks/42') return fulfillJson(route, task(42))
    if (path === '/api/v1/tasks/42/items') return fulfillJson(route, taskItems())
    if (path === '/api/v1/tasks/42/logs') return fulfillJson(route, taskLogs())
    if (path === '/api/v1/collection-rules') return fulfillJson(route, [rule()])
    if (path === '/api/v1/sources') return fulfillJson(route, [source()])
    if (path === '/api/v1/policy-categories') return fulfillJson(route, [category()])
    if (path === '/api/v1/analysis/sentiment-keywords') return fulfillJson(route, analysisSentimentKeywords())
    if (path === '/api/v1/analysis/sentiment') return fulfillJson(route, analysisSentiment())
    if (path === '/api/v1/analysis/meeting-wording') {
      return fulfillJson(route, {
        lexicon_version: 1, comparison: 'year_over_year',
        status: 'no_meetings', meetings: [], current: null, baseline: null, topics: [],
      })
    }
    if (path === '/api/v1/analysis/tasks' && method === 'POST') return fulfillJson(route, { task_id: 51, status: 'pending' })
    if (path === '/api/v1/analysis/tasks' && method === 'GET') return fulfillJson(route, analysisTaskPage())
    if (path === '/api/v1/analysis/tasks/51') return fulfillJson(route, analysisTask(51))
    if (path === '/api/v1/analysis/tasks/51/words') return fulfillJson(route, analysisWords())
    if (path === '/api/v1/analysis/tasks/51/relations') return fulfillJson(route, analysisRelations())
    if (path === '/api/v1/analysis/tasks/51/logs') return fulfillJson(route, analysisLogs())
    return fulfillJson(route, error('NOT_FOUND', `未模拟接口：${path}`), 404)
  })
}

async function fulfillJson(route: Route, body: object, status = 200): Promise<void> {
  await route.fulfill({ status, headers: jsonHeaders, body: JSON.stringify(body) })
}

function error(code: string, message: string): object {
  return { error: { code, message, request_id: 'e2e-request', details: {} } }
}

function user(): object {
  return {
    id: 1,
    username: 'admin',
    role: 'admin',
    page_permissions: ['policies', 'tasks', 'push', 'analysis', 'users', 'settings'],
  }
}

function source(): object {
  return {
    id: 1,
    code: 'xinhua',
    name: '新华网',
    organization: '新华社',
    base_url: 'https://www.news.cn',
    adapter_type: 'xinhua',
    allowed_domains: ['news.cn'],
    is_active: true,
  }
}

function category(): object {
  return { id: 1, code: 'politics', name: '政治', description: null, is_active: true }
}

function rule(): object {
  return {
    id: 9,
    name: '中央政策',
    source: source(),
    category: category(),
    include_keywords: ['政治局'],
    exclude_keywords: [],
    history_years: 5,
    discovery: { rss_urls: ['https://www.news.cn/rss.xml'], channel_urls: [] },
    is_active: true,
    trigger_mode: 'manual',
    cron_expression: null,
    schedule_timezone: 'Asia/Shanghai',
    schedule_enabled: false,
    next_run_at: null,
    last_run_at: null,
    created_at: '2026-07-31T04:00:00Z',
    updated_at: '2026-07-31T04:00:00Z',
  }
}

function policyPage(): object {
  return {
    items: [
      {
        id: 7,
        title: '中央政治局召开会议',
        canonical_url: 'https://www.news.cn/politics/7',
        publisher: '新华社',
        category: category(),
        source: source(),
        occurred_on: '2026-07-31',
        published_at: '2026-07-31T01:00:00Z',
        first_crawled_at: '2026-07-31T04:00:00Z',
        last_crawled_at: '2026-07-31T04:00:00Z',
        content_hash: 'hash7',
        latest_task_id: 42,
      },
    ],
    total: 1,
    page: 1,
    page_size: 20,
    sort_by: 'published_at',
    sort_order: 'desc',
  }
}

function policyTimeline(): object {
  return {
    items: [
      {
        id: 7,
        title: '中央政治局召开会议',
        category: category(),
        publisher: '新华社',
        published_at: '2026-07-31T01:00:00Z',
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
  }
}

function policyNodeFeed(): object {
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
      node_count: 3,
      first_occurred_on: '2022-10-23',
      last_occurred_on: '2026-07-31',
      gap_days: { min_days: 31, max_days: 1467, mean_days: 749 },
    },
    categories: [
      { id: 3, code: 'central_committee_plenum', name: '中国共产党中央委员会公报', node_count: 1 },
      { id: 1, code: 'politburo_meeting', name: '中央政治局会议', node_count: 2 },
    ],
    total: 3,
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
        policy_id: 7,
        occurred_on: '2026-06-30',
        title: '中央政治局召开会议研究部署防汛抗旱工作',
        canonical_url: 'https://www.news.cn/2026/0630/flood.html',
        publisher: '新华社',
        published_at: '2026-06-30T02:00:00Z',
        updated_at: '2026-11-01T00:00:00Z',
        days_since_previous: 1346,
        category: { id: 1, code: 'politburo_meeting', name: '中央政治局会议' },
        source: { id: 1, code: 'xinhua', name: '新华网' },
      },
      {
        policy_id: 8,
        occurred_on: '2026-07-31',
        title: '中央政治局召开会议分析研究经济形势',
        canonical_url: 'https://www.news.cn/2026/0731/economy.html',
        publisher: '新华社',
        published_at: '2026-07-31T01:00:00Z',
        updated_at: '2026-11-01T00:00:00Z',
        days_since_previous: 31,
        category: { id: 1, code: 'politburo_meeting', name: '中央政治局会议' },
        source: { id: 1, code: 'xinhua', name: '新华网' },
      },
    ],
  }
}

function policyFilterOptions(): object {
  return {
    publishers: ['新华社'],
    categories: [{ id: 1, code: 'politics', name: '政治' }],
    sources: [{ id: 1, code: 'xinhua', name: '新华网' }],
  }
}

function policyDetail(): object {
  return {
    ...(policyPage() as { items: object[] }).items[0],
    content_text:
      '第一段政策正文。\n\n第二段政策正文，用于验证分段与首行缩进。\n<script>window.e2eLeak=true</script>',
  }
}

function task(id: number): object {
  return {
    id,
    rule_id: 9,
    trigger_type: 'manual',
    status: 'succeeded',
    requested_by: 1,
    scheduled_for: null,
    started_at: '2026-07-31T04:00:00Z',
    finished_at: '2026-07-31T04:01:00Z',
    cancel_requested_at: null,
    error_summary: null,
    progress: { processed: 2, discovered: 2 },
    counts: { success: 1, duplicate: 1, filtered: 0, failed: 0, total_terminal_items: 2 },
  }
}

function taskPage(): object {
  return { items: [task(42)], total: 1, page: 1, page_size: 20 }
}

function taskItems(): object {
  return {
    items: [
      {
        id: 1,
        candidate_url: 'https://www.news.cn/politics/7',
        normalized_url: 'https://www.news.cn/politics/7',
        status: 'stored',
        policy_id: 7,
        attempt_count: 1,
        reason_code: null,
        reason_message: null,
        started_at: '2026-07-31T04:00:00Z',
        finished_at: '2026-07-31T04:01:00Z',
      },
    ],
    total: 1,
    page: 1,
    page_size: 50,
  }
}

function taskLogs(): object {
  return {
    items: [{ id: 1, level: 'info', message: '采集完成', context: {}, created_at: '2026-07-31T04:01:00Z' }],
    total: 1,
    page: 1,
    page_size: 50,
  }
}

function analysisSentimentKeywords(): object {
  return {
    defaults: {
      development_keywords: ['发展', '经济', '市场', '资本'],
      security_keywords: ['安全', '风险', '防汛'],
    },
    categories: [
      {
        id: 1,
        code: 'politburo_meeting',
        name: '中央政治局会议',
        policy_count: 3,
        keyword_config_version: 0,
        is_customized: false,
        development_keywords: ['发展', '经济', '市场', '资本'],
        security_keywords: ['安全', '风险', '防汛'],
        updated_at: null,
      },
      {
        id: 4,
        code: 'state_council_executive_meeting',
        name: '国务院常务会议',
        policy_count: 2,
        keyword_config_version: 0,
        is_customized: false,
        development_keywords: ['发展', '经济', '市场', '资本'],
        security_keywords: ['安全', '风险', '防汛'],
        updated_at: null,
      },
    ],
  }
}

function analysisSentiment(): object {
  return {
    categories: [
      { id: 1, code: 'politburo_meeting', name: '中央政治局会议', policy_count: 3, keyword_config_version: 0 },
      { id: 4, code: 'state_council_executive_meeting', name: '国务院常务会议', policy_count: 2, keyword_config_version: 0 },
    ],
    category: { id: 1, code: 'politburo_meeting', name: '中央政治局会议', policy_count: 3, keyword_config_version: 0 },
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
      },
      {
        policy_id: 7,
        title: '中共中央政治局召开会议',
        occurred_on: '2026-07-30',
        published_at: '2026-07-30T06:00:00Z',
        score: 10,
        label: '均衡',
        development_count: 6,
        security_count: 5,
        development_terms: [{ term: '发展', count: 3 }],
        security_terms: [{ term: '安全', count: 2 }],
      },
    ],
    total: 3,
  }
}

function analysisTask(id: number): object {
  return {
    id,
    task_type: 'word_frequency',
    status: 'succeeded',
    policy_count: 2,
    requested_by: 1,
    started_at: '2026-07-31T04:00:00Z',
    finished_at: '2026-07-31T04:01:00Z',
    error_summary: null,
    created_at: '2026-07-31T04:00:00Z',
  }
}

function analysisTaskPage(): object {
  return { items: [analysisTask(51)], total: 1, page: 1, page_size: 20 }
}

function analysisWords(): object {
  return {
    items: [
      { word: '人工智能', frequency: 12, tfidf: 0.92, doc_count: 2 },
      { word: '产业', frequency: 9, tfidf: 0.45, doc_count: 2 },
      { word: '数字经济', frequency: 6, tfidf: 0.7, doc_count: 1 },
    ],
    total: 3,
  }
}

function analysisRelations(): object {
  return {
    items: [{ word1: '产业', word2: '人工智能', co_count: 2 }],
    nodes: ['人工智能', '产业', '数字经济'],
  }
}

function analysisLogs(): object {
  return {
    items: [{ id: 1, level: 'info', message: '词频分析完成。', context: {}, created_at: '2026-07-31T04:01:00Z' }],
    total: 1,
    page: 1,
    page_size: 50,
  }
}
