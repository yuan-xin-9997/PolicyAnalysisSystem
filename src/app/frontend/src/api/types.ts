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

export interface SentimentModelInfo {
  name: string
  version: number
  score_min: number
  score_max: number
  threshold: number
  description: string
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
  agenda_kind: 'economic' | 'non_economic' | 'unspecified'
  agenda_label: string
  scored: boolean
}

export interface SentimentDeltaTerm {
  term: string
  topic: string
  baseline_count: number
  consecutive_before: number
}

export interface SentimentFirstUseTerm {
  term: string
  topic: string
  count: number
}

export interface SentimentDeltaPoint {
  policy_id: number
  title: string
  occurred_on: string
  score: number
  label: string
  baseline_policy_id: number | null
  baseline_occurred_on: string | null
  baseline_score: number | null
  delta: number | null
  development_delta: number | null
  security_delta: number | null
  disappeared: SentimentDeltaTerm[]
  first_use: SentimentFirstUseTerm[]
}

export interface AxisDefinition {
  key: string
  name: string
  left_label: string
  right_label: string
  description: string
}

export interface SubjectDefinition {
  key: string
  name: string
  description: string
}

export interface RejectedAxis {
  key: string
  name: string
  reason: string
}

export interface AxisValue {
  key: string
  left_count: number
  right_count: number
  score: number | null
  baseline_score: number | null
  delta: number | null
  left_terms: SentimentTerm[]
  right_terms: SentimentTerm[]
}

export interface SubjectValue {
  key: string
  count: number
  per_thousand: number
  baseline_count: number | null
  baseline_per_thousand: number | null
  delta_per_thousand: number | null
  terms: SentimentTerm[]
}

export interface MeetingAxes {
  policy_id: number
  title: string
  occurred_on: string
  han_chars: number
  baseline_policy_id: number | null
  baseline_occurred_on: string | null
  axes: AxisValue[]
  subjects: SubjectValue[]
}

export interface SentimentAxesResult {
  category: SentimentCategory | null
  comparison: 'year_over_year' | 'previous'
  axes: AxisDefinition[]
  subjects: SubjectDefinition[]
  rejected_axes: RejectedAxis[]
  excluded: number
  items: MeetingAxes[]
}

export interface SentimentDeltaResult {
  category: SentimentCategory | null
  comparison: 'year_over_year' | 'previous'
  model: SentimentModelInfo
  excluded: number
  items: SentimentDeltaPoint[]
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

export interface PolitburoMeetingOption {
  policy_id: number
  title: string
  occurred_on: string
  series: 'politburo' | 'cewc'
  series_label: string
  meeting_type: string
  agenda_kind: string
  han_chars: number
  canonical_url: string
  interpreted: boolean
  llm_status: 'disabled' | 'succeeded' | 'failed' | null
  upgradeable: boolean
}

export interface PolitburoMeetingOptionList {
  items: PolitburoMeetingOption[]
}

export interface CommuniqueChange {
  change_id: string
  kind: 'add' | 'delete' | 'rewrite' | 'reorder' | 'punctuation'
  role: string
  role_label: string
  paragraph_index: number
  before: string
  after: string
  before_context: string
  after_context: string
  similarity: number
  scope: 'fragment' | 'clause' | 'structure'
}

export interface CommuniqueTermRow {
  term: string
  current: number
  baseline: number
  delta: number
  meetings_in_history: number
}

export interface CommuniqueTopicRow {
  key: string
  name: string
  current: number
  baseline: number
  delta: number
  terms: CommuniqueTermRow[]
}

export interface FirstUseTerm {
  term: string
  topic: string
  current: number
}

export interface DisappearedTerm {
  term: string
  topic: string
  baseline: number
  consecutive_before: number
}

export interface DiffConfounder {
  key: string
  detail: string
}

export interface MeetingRef {
  policy_id: number
  title: string
  canonical_url: string
  occurred_on: string
  series: 'politburo' | 'cewc'
  series_label: string
  meeting_type: string
  agenda_kind: string
  han_chars: number
}

export interface BaselineSelectionSummary {
  year_over_year: MeetingRef | null
  same_slot_previous: MeetingRef | null
  immediately_previous: MeetingRef | null
  primary: string
  history_size: number
}

export interface MeetingDiff {
  lexicon_version: number
  confounders: DiffConfounder[]
  meeting: MeetingRef
  meeting_type_label: string
  agenda_label: string
  baseline: MeetingRef | null
  baseline_selection: BaselineSelectionSummary
  structure: {
    current_han: number
    baseline_han: number
    paragraphs: Array<{
      index: number
      role: string
      role_label: string
      han_chars: number
      role_total_han_chars: number | null
      role_baseline_han_chars: number | null
      role_delta: number | null
    }>
    roles_current: string[]
    roles_baseline: string[]
  }
  changes: CommuniqueChange[]
  rotation?: StanceRotation
  term_matrix: { topics: CommuniqueTopicRow[]; vocabulary: number; history_meetings: number }
  first_use: FirstUseTerm[]
  disappeared: DisappearedTerm[]
  stats: {
    add: number
    delete: number
    rewrite: number
    punctuation: number
    reorder: number
    frequency: number
    total_changes: number
    returned_changes: number
  }
}

export interface RotationYear {
  year: number
  policy_id: number
  title?: string
  occurred_on?: string
  han_chars: number
}

export interface RotationStanceHit {
  term: string
  hits: number
}

export interface RotationDomainYear {
  year: number
  policy_id: number
  a_hits: number
  b_hits: number
  a_terms: RotationStanceHit[]
  b_terms: RotationStanceHit[]
}

export interface RotationSection {
  year: number
  index: number
  heading: string
  hits: number
}

export interface RotationTurn {
  kind: 'flip' | 'shift'
  direction: 'incoming' | 'previous'
  strength: number
  from_year: number
  to_year: number
}

export interface RotationDomain {
  key: string
  label: string
  previous: string
  incoming: string
  question: string
  years: RotationDomainYear[]
  sections: RotationSection[]
  moved: boolean
  turn: RotationTurn | null
}

export interface RotationCandidate {
  domain: string
  label: string
  from: string
  to: string
  question: string
  kind: 'flip' | 'shift'
  strength: number
  from_year: number
  to_year: number
  evidence_previous: RotationStanceHit[]
  evidence_current: RotationStanceHit[]
  sections: RotationSection[]
}

export interface RotationQualifierYear {
  year: number
  phrase: string
  level: number
  hits: number
}

export interface RotationQualifier {
  key: string
  label: string
  years: RotationQualifierYear[]
  delta: number | null
  direction: 'upgrade' | 'downgrade' | 'flat'
}

export interface StanceRotation {
  version: number
  series: string
  series_label: string
  window_years: number
  years: RotationYear[]
  domains: RotationDomain[]
  candidates: RotationCandidate[]
  qualifiers: RotationQualifier[]
  cuts: Array<{ year: number; text: string; han_chars: number }>
  first_use: FirstUseTerm[]
  disappeared: DisappearedTerm[]
  coverage: { years: number; sufficient: boolean; note: string }
}

export interface GuardReport {
  ok: boolean
  verified_quotes: number
  rejected_quotes: Array<{ path: string; quote: string }>
  tone_flags: Array<{ path: string; terms: string[]; action: string }>
  over_interpretation: Array<{ change_id: string; reason: string; translations: number }>
  rejected_predictions: Array<{ index: number; claim: string; reason: string }>
  violations: string[]
  confidence_counts: Record<string, number>
  repairs: number
  thresholds?: Record<string, number>
}

export interface NarrativeSection {
  key: string
  title: string
  text: string
  color: 'fact' | 'inference' | 'prediction'
  confidence: 'low' | 'medium' | 'high'
  quote?: string
  quote_source?: string
}

export interface NarrativeTranslation {
  hypothesis: string
  basis: 'policy' | 'rhetoric' | 'agenda' | 'convention'
  confidence: 'low' | 'medium' | 'high'
}

export interface NarrativeReading {
  change_id: string
  translation?: string
  translations: NarrativeTranslation[]
  risk?: 'low' | 'medium' | 'high'
}

export interface NarrativeInstitutional {
  text: string
  winners?: string
  losers?: string
  color: 'fact' | 'inference' | 'prediction'
  confidence: 'low' | 'medium' | 'high'
  quote?: string
}

export interface NarrativeMainline {
  thesis: string
  series: Array<{ year: number; one_line: string }>
  conditional_on?: string
}

export interface NarrativeRotationEvidence {
  year: number
  quote: string
  quote_source?: string
}

export interface NarrativeRotation {
  domain: string
  from: string
  to: string
  mechanism: string
  evidence: NarrativeRotationEvidence[]
  winners?: string
  losers?: string
  signal?: string
  confidence: 'low' | 'medium' | 'high'
  risk?: string
}

export interface Narrative {
  headline: string
  one_liner: string
  mainline?: NarrativeMainline
  rotations?: NarrativeRotation[]
  sections: NarrativeSection[]
  readings: NarrativeReading[]
  institutional: NarrativeInstitutional[]
  predictions: Array<{
    claim: string
    verify_indicator: string
    verify_by: string
    falsified_if: string
    confidence: string
  }>
  caveats: string[]
  guard?: GuardReport
}

export interface PredictionItem {
  id: number
  interpretation_id: number
  claim: string
  confidence: 'low' | 'medium' | 'high'
  verify_indicator: string
  verify_by: string
  falsified_if: string
  outcome: 'hit' | 'miss' | 'unclear' | null
  reviewed_at: string | null
  reviewed_by: number | null
  review_note: string | null
  overdue: boolean
}

export interface InterpretationDetail {
  interpretation_id: number
  task_id: number
  policy_id: number
  baseline_policy_id: number | null
  meeting_type: string
  agenda_kind: string
  lexicon_version: number
  llm_status: 'disabled' | 'succeeded' | 'failed'
  llm_model: string | null
  created_at: string
  diff: MeetingDiff
  narrative: Narrative | null
  guard: GuardReport
  predictions: PredictionItem[]
}

export interface PredictionStats {
  total: number
  reviewed: number
  pending: number
  overdue: number
  by_confidence: Record<string, { hit: number; miss: number; unclear: number; total: number; hit_rate: number | null }>
}
