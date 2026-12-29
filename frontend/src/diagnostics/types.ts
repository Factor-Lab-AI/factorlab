export type LogLevel = 'INFO' | 'WARN' | 'ERROR'
export type ComponentName = 'cli' | 'server' | 'api' | 'worker' | 'model' | 'browser'
export type ResultKind = 'success' | 'failure' | 'refused' | 'cancelled' | 'unknown'
export type ResultType =
  | 'question' | 'recipe' | 'patch' | 'source' | 'spec'
  | 'plugin' | 'proposal' | 'trial' | 'invalid' | 'unavailable'
export type MetricStatus = 'unknown' | 'partial' | 'known'

export interface DiagnosticsEvent {
  ts?: string
  trace_id?: string
  run_id?: string
  component?: string
  event?: string
  level?: string
  code?: string
  duration_ms?: number
  route?: string
  method?: string
  http_status?: number
  resource?: string
  action?: string
  status?: string
  worker?: string
  operation?: string
  provider?: string
  model?: string
  effort?: string
  mode?: string
  role?: string
  skill?: string
  result_kind?: string
  result_type?: string
  result_fields?: string[]
  page?: string
  layer?: string
  reply_format?: string
  reply_bytes?: number
  input_tokens?: number
  output_tokens?: number
  cost_usd?: number
  item_count?: number
  [key: string]: unknown
}

export interface MetricSummary {
  status: MetricStatus | string
  known_total: number | null
  known_count: number
  unknown_count: number
}

export interface ModelDuration {
  count: number
  avg: number | null
  max: number | null
  success_avg: number | null
  failure_avg: number | null
}

export interface FailureCode {
  code: string
  count: number
}

export interface ErrorTopItem {
  code: string
  count: number
  trace_count?: number
  last_ts: string
}

export interface ModelsSummary {
  starts: number
  total: number
  by_result: Record<ResultKind, number>
  by_type: Record<ResultType, number>
  duration_ms: ModelDuration
  cost_usd: MetricSummary
  input_tokens: MetricSummary
  output_tokens: MetricSummary
  failure_codes: FailureCode[]
}

export interface HealthSummary {
  status: string
  write_failures: number
  last_write_error: string
  last_failure_ts: string
  managed_segments: number
  managed_bytes: number
  oldest_segment_ts: string
  newest_segment_ts: string
  max_bytes: number
  retention_days: number
  max_segment_bytes: number
  max_line_bytes: number
}

export interface TraceSummary {
  trace_id: string
  count: number
  truncated: boolean
  components: string[]
  events: DiagnosticsEvent[]
}

export interface DiagnosticsResponse {
  v: 1
  generated_at: string
  partial: boolean
  partial_reason: string
  filters: {
    level: string
    component: string
    code: string
    trace_id: string
    run_id?: string
    since: string
    layer: string
    status: string
    limit: number
    offset: number
  }
  result: {
    items: DiagnosticsEvent[]
    total: number
    limit: number
    offset: number
    has_more: boolean
  }
  summary: {
    scanned_segments: number
    skipped_segments: number
    scanned_bytes: number
    scanned_events: number
    matched_events: number
    corrupt_lines: number
    ignored_files: number
    by_level: { INFO: number; WARN: number; ERROR: number }
    by_component: Record<string, number>
  }
  errors: {
    top: ErrorTopItem[]
    frequent: string[]
    threshold: number
  }
  models: ModelsSummary
  trace: TraceSummary
  health: HealthSummary
}

export type ErrorKind = 'invalid' | 'unavailable' | 'unsafe' | 'generic' | 'malformed'

export interface DiagnosticsError {
  kind: ErrorKind
  code: string
}
