export interface ApiErrorBody {
  code: string
  message: string
  request_id: string
  details: Record<string, unknown>
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export type UserRole = 'admin' | 'user'
export type PageCode = 'policies' | 'tasks' | 'push' | 'analysis' | 'users' | 'settings'

export interface CurrentUser {
  id: number
  username: string
  role: UserRole
  page_permissions: PageCode[]
}

export interface PolicySummary {
  id: number
  title: string
  canonical_url: string
  publisher: string
  occurred_on: string
  category: PolicyReference
  source: PolicyReference
  published_at: string
  first_crawled_at: string
  last_crawled_at: string
  content_hash: string
  latest_task_id: number | null
}

export interface PolicyDetail extends PolicySummary {
  content_text: string
}

export interface PolicyReference {
  id: number
  code: string
  name: string
}

export interface PolicyFilterOptions {
  publishers: string[]
  categories: PolicyReference[]
  sources: PolicyReference[]
}

export interface PolicyTimelinePoint {
  id: number
  title: string
  category: PolicyReference
  publisher: string
  published_at: string
}

export interface PolicyTimeline {
  items: PolicyTimelinePoint[]
  total: number
  truncated: boolean
}

export interface PolicyNodeCategory {
  id: number
  code: string
  name: string
  node_count: number
}

export interface PolicyNodeSource {
  id: number
  code: string
  name: string
}

export interface PolicyNodeGapSummary {
  min_days: number | null
  max_days: number | null
  mean_days: number | null
}

export interface PolicyNodeSeries {
  kind: 'discrete_event'
  regular: boolean
  frequency: 'irregular'
  observation_unit: 'policy_event'
  observation_schedule: 'event_driven'
  statement: string
  category: PolicyNodeCategory | null
  node_count: number
  first_occurred_on: string | null
  last_occurred_on: string | null
  gap_days: PolicyNodeGapSummary
}

export interface PolicyNodeItem {
  policy_id: number
  occurred_on: string
  title: string
  canonical_url: string
  publisher: string
  published_at: string
  updated_at: string
  days_since_previous: number | null
  category: PolicyReference
  source: PolicyNodeSource
}

export interface PolicyNodeFeed {
  generated_at: string
  series: PolicyNodeSeries
  categories: PolicyNodeCategory[]
  total: number
  page: number
  page_size: number
  has_more: boolean
  next_cursor?: string | null
  items: PolicyNodeItem[]
}

export type TaskStatus =
  | 'pending'
  | 'running'
  | 'succeeded'
  | 'partially_succeeded'
  | 'failed'
  | 'cancelled'

export interface CrawlTask {
  id: number
  rule_id: number
  trigger_type: 'manual' | 'schedule'
  status: TaskStatus
  requested_by: number | null
  scheduled_for: string | null
  started_at: string | null
  finished_at: string | null
  cancel_requested_at: string | null
  error_summary: string | null
  progress: { processed: number; discovered: number }
  counts: {
    success: number
    duplicate: number
    filtered: number
    failed: number
    total_terminal_items: number
  }
}

export type TaskItemStatus = 'stored' | 'updated' | 'duplicate' | 'filtered' | 'failed'

export interface CrawlTaskItem {
  id: number
  candidate_url: string
  normalized_url: string | null
  status: TaskItemStatus
  policy_id: number | null
  attempt_count: number
  reason_code: string | null
  reason_message: string | null
  started_at: string | null
  finished_at: string | null
}

export interface TaskLog {
  id: number
  level: 'debug' | 'info' | 'warning' | 'error'
  message: string
  context: Record<string, unknown>
  created_at: string
}

export interface SourceSummary {
  id: number
  code: string
  name: string
  organization: string
  base_url: string
  adapter_type: string
  allowed_domains: string[]
  is_active: boolean
}

export interface PolicyCategory {
  id: number
  code: string
  name: string
  description: string | null
  is_active: boolean
}

export interface CollectionRule {
  id: number
  name: string
  source: SourceSummary
  category: PolicyCategory
  include_keywords: string[]
  exclude_keywords: string[]
  history_years: number
  discovery: {
    rss_urls: string[]
    channel_urls: string[]
    channel_fetch_mode?: 'auto' | 'http' | 'browser'
    seed_only?: boolean
  }
  is_active: boolean
  trigger_mode: 'manual' | 'schedule'
  cron_expression: string | null
  schedule_timezone: 'Asia/Shanghai'
  schedule_enabled: boolean
  next_run_at: string | null
  last_run_at: string | null
  created_at: string
  updated_at: string
}

export interface EffectiveSettings {
  values: Record<string, unknown>
  sources: Record<string, string>
  webfetch: { status: 'ready' | 'unavailable' | 'configured' | 'not_configured'; checked: boolean }
}

export type AnalysisTaskStatus = 'pending' | 'running' | 'succeeded' | 'failed'

export interface AnalysisTaskSummary {
  id: number
  task_type: string
  status: AnalysisTaskStatus
  policy_count: number
  requested_by: number | null
  started_at: string | null
  finished_at: string | null
  error_summary: string | null
  created_at: string
}

export interface AnalysisTaskPage {
  items: AnalysisTaskSummary[]
  total: number
  page: number
  page_size: number
}

export interface CreateAnalysisTaskResponse {
  task_id: number
  status: AnalysisTaskStatus
}

export interface WordFrequencyItem {
  word: string
  frequency: number
  tfidf: number
  doc_count: number
}

export interface WordFrequencyResult {
  items: WordFrequencyItem[]
  total: number
}

export interface WordRelationItem {
  word1: string
  word2: string
  co_count: number
}

export interface WordRelationResult {
  items: WordRelationItem[]
  nodes: string[]
}

export interface SentimentCategory {
  id: number
  code: string
  name: string
  policy_count: number
  keyword_config_version: number
}

export interface SentimentTerm {
  term: string
  count: number
}

export interface PolicySentimentPoint {
  policy_id: number
  title: string
  occurred_on: string
  published_at: string
  score: number
  label: string
  development_count: number
  security_count: number
  development_terms: SentimentTerm[]
  security_terms: SentimentTerm[]
}

export interface SentimentKeywordDefaults {
  development_keywords: string[]
  security_keywords: string[]
}

export interface SentimentKeywordCategory {
  id: number
  code: string
  name: string
  policy_count: number
  keyword_config_version: number
  is_customized: boolean
  development_keywords: string[]
  security_keywords: string[]
  updated_at: string | null
}

export interface SentimentKeywordSettingsResult {
  defaults: SentimentKeywordDefaults
  categories: SentimentKeywordCategory[]
}

export interface PolicySentimentResult {
  categories: SentimentCategory[]
  category: SentimentCategory | null
  items: PolicySentimentPoint[]
  total: number
}

export type MeetingBaseline = 'year_over_year' | 'previous'

export interface EconomicMeeting {
  policy_id: number
  title: string
  canonical_url: string
  occurred_on: string
  slot: 'regular' | 'extra'
  han_chars: number
}

export interface WordingFrequency {
  count: number
  per_thousand: number
}

interface WordingChange {
  current: WordingFrequency
  baseline: WordingFrequency
  delta_per_thousand: number
}

interface WordingQuotePart {
  text: string
  changed: boolean
}

export interface MeetingWordingResult {
  lexicon_version: number
  comparison: MeetingBaseline
  status: 'ready' | 'no_meetings' | 'missing_baseline' | 'insufficient_text'
  meetings: EconomicMeeting[]
  current: EconomicMeeting | null
  baseline: EconomicMeeting | null
  topics: (WordingChange & {
    key: string
    name: string
    terms: (WordingChange & { term: string })[]
    evidence: { subject: string; current: WordingQuotePart[]; baseline: WordingQuotePart[] } | null
  })[]
}

export interface AnalysisTaskLogItem {
  id: number
  level: 'debug' | 'info' | 'warning' | 'error'
  message: string
  context: Record<string, unknown>
  created_at: string
}

export interface AnalysisTaskLogPage {
  items: AnalysisTaskLogItem[]
  total: number
  page: number
  page_size: number
}

export interface ComparisonPolicyItem {
  id: number
  title: string
  publisher: string
  published_at: string
  top_keywords: string[]
}

export interface PolicyPairDifference {
  left_policy_id: number
  right_policy_id: number
  similarity: number
  shared_keywords: string[]
  left_only_keywords: string[]
  right_only_keywords: string[]
}

export interface PolicyComparisonReport {
  task_id: number
  summary: string
  common_keywords: string[]
  policies: ComparisonPolicyItem[]
  pair_differences: PolicyPairDifference[]
}
