import type {
  DiagnosticsError,
  DiagnosticsResponse,
  ErrorTopItem,
  MetricSummary,
  ResultKind,
  ResultType,
} from './types'

export const LIMIT = 50
export const FILTER_KEYS = ['level', 'component', 'code', 'trace_id', 'since', 'layer', 'status'] as const
export const RESULT_KINDS: ResultKind[] = ['success', 'failure', 'refused', 'cancelled', 'unknown']
export const RESULT_TYPES: ResultType[] = [
  'question', 'recipe', 'patch', 'source', 'spec',
  'plugin', 'proposal', 'trial', 'invalid', 'unavailable',
]

const RESULT_TYPE_SET = new Set<string>(RESULT_TYPES)
const SAFE_CODE_RE = /^[A-Z][A-Z0-9_]{1,63}$/
const RESULT_FIELD_RE = /^[a-z][a-z0-9_]{0,47}$/
const TRACE_ID_RE = /^[0-9a-f]{32}$/
const KNOWN_ERROR_RE = /LOG_(?:FILTER_INVALID|UNAVAILABLE|PATH_UNSAFE)/

export function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export function textOf(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

export function isValidTraceId(value: unknown): value is string {
  return typeof value === 'string' && TRACE_ID_RE.test(value)
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}

export function buildQueryString(filters?: unknown, offset = 0): string {
  const source = isPlainObject(filters) ? filters : {}
  const params = new URLSearchParams()
  for (const key of FILTER_KEYS) {
    const raw = source[key]
    const value = typeof raw === 'string' ? raw.trim() : ''
    if (value) params.set(key, value)
  }
  params.set('limit', String(LIMIT))
  const numericOffset = Number(offset)
  params.set('offset', String(Number.isFinite(numericOffset) && numericOffset > 0 ? Math.trunc(numericOffset) : 0))
  return params.toString()
}

export function diagnosticsPath(filters?: unknown, offset = 0): string {
  return '/api/studio/diagnostics?' + buildQueryString(filters, offset)
}

function isMetricSummary(value: unknown): value is MetricSummary {
  return isPlainObject(value)
    && typeof value.status === 'string'
    && (value.known_total === null || isFiniteNumber(value.known_total))
    && isFiniteNumber(value.known_count)
    && isFiniteNumber(value.unknown_count)
}

export function isDiagnosticsResponse(value: unknown): value is DiagnosticsResponse {
  if (!isPlainObject(value) || value.v !== 1) return false
  if (typeof value.partial !== 'boolean' || typeof value.partial_reason !== 'string') return false
  const { result, summary, models, health, filters, errors, trace } = value

  if (!isPlainObject(result)
    || !Array.isArray(result.items)
    || !isFiniteNumber(result.total)
    || !isFiniteNumber(result.offset)
    || !isFiniteNumber(result.limit)
    || typeof result.has_more !== 'boolean') return false

  if (!isPlainObject(summary)
    || !isFiniteNumber(summary.matched_events)
    || !isFiniteNumber(summary.corrupt_lines)
    || !isFiniteNumber(summary.ignored_files)
    || !isFiniteNumber(summary.scanned_segments)
    || !isFiniteNumber(summary.skipped_segments)
    || !isPlainObject(summary.by_level)
    || !isFiniteNumber(summary.by_level.INFO)
    || !isFiniteNumber(summary.by_level.WARN)
    || !isFiniteNumber(summary.by_level.ERROR)) return false

  if (!isPlainObject(filters)) return false

  if (!isPlainObject(errors) || !Array.isArray(errors.top) || !Array.isArray(errors.frequent)) return false

  if (!isPlainObject(models)
    || !isPlainObject(models.by_type)
    || !isPlainObject(models.by_result)
    || !isPlainObject(models.duration_ms)
    || !Array.isArray(models.failure_codes)) return false
  for (const key of RESULT_KINDS) {
    if (!isFiniteNumber(models.by_result[key])) return false
  }
  for (const key of RESULT_TYPES) {
    if (!isFiniteNumber(models.by_type[key])) return false
  }
  if (!isMetricSummary(models.cost_usd)
    || !isMetricSummary(models.input_tokens)
    || !isMetricSummary(models.output_tokens)) return false

  if (!isPlainObject(trace)
    || typeof trace.trace_id !== 'string'
    || !Array.isArray(trace.events)
    || typeof trace.truncated !== 'boolean') return false

  if (!isPlainObject(health)
    || typeof health.status !== 'string'
    || !isFiniteNumber(health.write_failures)) return false

  return true
}

function knownError(code: string): DiagnosticsError | null {
  if (code === 'LOG_FILTER_INVALID') return { kind: 'invalid', code }
  if (code === 'LOG_UNAVAILABLE') return { kind: 'unavailable', code }
  if (code === 'LOG_PATH_UNSAFE') return { kind: 'unsafe', code }
  return null
}

export function describeError(error: unknown): DiagnosticsError {
  let safeCandidate = ''
  if (typeof error === 'string') {
    const match = KNOWN_ERROR_RE.exec(error)
    if (match) return knownError(match[0]) ?? { kind: 'generic', code: '' }
  } else if (isPlainObject(error)) {
    if (typeof error.code === 'string') {
      const mapped = knownError(error.code)
      if (mapped) return mapped
      if (SAFE_CODE_RE.test(error.code)) safeCandidate = error.code
    }
    if (!safeCandidate && typeof error.message === 'string') {
      const match = KNOWN_ERROR_RE.exec(error.message)
      if (match) return knownError(match[0]) ?? { kind: 'generic', code: '' }
    }
  }
  return { kind: 'generic', code: safeCandidate }
}

export function safeCode(value: unknown): string {
  return typeof value === 'string' && SAFE_CODE_RE.test(value) ? value : ''
}

function summaryValue(value: unknown): string {
  if (typeof value === 'string') return value
  if (isFiniteNumber(value)) return String(value)
  return ''
}

function resultFieldKeys(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  return value
    .filter((key): key is string => typeof key === 'string' && RESULT_FIELD_RE.test(key))
    .slice(0, 32)
}

export function resultSummary(event: unknown): string {
  if (!isPlainObject(event)) return ''
  const component = textOf(event.component)
  const name = textOf(event.event)
  const pick = (keys: string[]): string[] => keys
    .map(key => summaryValue(event[key]))
    .filter(part => part !== '')

  let parts: string[]
  if (name === 'api.command') {
    parts = pick(['worker', 'resource', 'action', 'operation', 'status'])
  } else if (component === 'api') {
    parts = pick(['method', 'route', 'http_status'])
  } else if (component === 'worker') {
    parts = pick(['worker', 'resource', 'action', 'operation', 'status'])
  } else if (component === 'model') {
    parts = pick(['provider', 'model', 'result_kind'])
  } else if (component === 'browser') {
    parts = pick(['page', 'action', 'status'])
  } else if (component === 'cli') {
    parts = pick(['operation', 'status'])
  } else {
    parts = []
  }

  const resultType = textOf(event.result_type)
  if (RESULT_TYPE_SET.has(resultType)) parts.push(resultType)
  const fields = resultFieldKeys(event.result_fields)
  if (fields.length) parts.push(`result_fields: ${fields.join(', ')}`)
  return parts.join(' · ')
}

export function formatDuration(value: unknown): string {
  if (!isFiniteNumber(value)) return '—'
  return `${Number(value.toFixed(3))} ms`
}

export function formatUsd(value: unknown): string {
  if (!isFiniteNumber(value)) return '—'
  const fixed = Number(value.toFixed(6)).toFixed(6)
  const trimmed = fixed.replace(/0+$/, '')
  const [whole, fraction = ''] = trimmed.split('.')
  const decimals = (fraction + '00').slice(0, Math.max(2, fraction.length))
  return `$${whole || '0'}.${decimals}`
}

export function formatMetric(
  metric: unknown,
  kind: 'cost' | 'tokens',
  t: (zh: string, en: string) => string,
): string {
  if (!isPlainObject(metric)) return t('未知', 'Unknown')
  const status = metric.status
  if (status !== 'known' && status !== 'partial') return t('未知', 'Unknown')
  const total = metric.known_total
  const knownText = kind === 'cost'
    ? formatUsd(total)
    : (isFiniteNumber(total) ? String(total) : '—')
  if (status === 'known') return knownText
  const unknown = isFiniteNumber(metric.unknown_count) ? metric.unknown_count : 0
  return t(`${knownText}（未知 ${unknown} 条）`, `${knownText} (${unknown} unknown)`)
}

export function formatLocalTime(ts: unknown, loc: string): string {
  if (typeof ts !== 'string' || ts === '') return '—'
  const date = new Date(ts)
  if (Number.isNaN(date.getTime())) return '—'
  try {
    return date.toLocaleString(loc)
  } catch {
    return date.toISOString()
  }
}

export function numberOr(value: unknown, fallback = 0): number {
  return isFiniteNumber(value) ? value : fallback
}

export function errorTopEntries(value: unknown): ErrorTopItem[] {
  if (!Array.isArray(value)) return []
  return value.filter((item): item is ErrorTopItem =>
    isPlainObject(item) && typeof item.code === 'string' && item.code !== '')
}
