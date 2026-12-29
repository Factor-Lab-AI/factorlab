import { afterEach, describe, expect, it } from 'vitest'
import { setLocale, t } from '../studio/i18n'
import {
  LIMIT,
  buildQueryString,
  describeError,
  diagnosticsPath,
  formatDuration,
  formatLocalTime,
  formatMetric,
  formatUsd,
  isDiagnosticsResponse,
  isPlainObject,
  numberOr,
  resultSummary,
  safeCode,
  textOf,
} from './format'
import type { DiagnosticsResponse } from './types'

function validResponse(): DiagnosticsResponse {
  return {
    v: 1,
    generated_at: '2026-12-28T12:34:56.789Z',
    partial: false,
    partial_reason: '',
    filters: {
      level: '', component: '', code: '', trace_id: '', run_id: '',
      since: '', layer: '', status: '', limit: 50, offset: 0,
    },
    result: { items: [], total: 0, limit: 50, offset: 0, has_more: false },
    summary: {
      scanned_segments: 0,
      skipped_segments: 0,
      scanned_bytes: 0,
      scanned_events: 0,
      matched_events: 0,
      corrupt_lines: 0,
      ignored_files: 0,
      by_level: { INFO: 0, WARN: 0, ERROR: 0 },
      by_component: { cli: 0, server: 0, api: 0, worker: 0, model: 0, browser: 0 },
    },
    errors: { top: [], frequent: [], threshold: 3 },
    models: {
      starts: 0,
      total: 0,
      by_result: { success: 0, failure: 0, refused: 0, cancelled: 0, unknown: 0 },
      by_type: {
        question: 0, recipe: 0, patch: 0, source: 0, spec: 0,
        plugin: 0, proposal: 0, trial: 0, invalid: 0, unavailable: 0,
      },
      duration_ms: { count: 0, avg: null, max: null, success_avg: null, failure_avg: null },
      cost_usd: { status: 'unknown', known_total: null, known_count: 0, unknown_count: 0 },
      input_tokens: { status: 'unknown', known_total: null, known_count: 0, unknown_count: 0 },
      output_tokens: { status: 'unknown', known_total: null, known_count: 0, unknown_count: 0 },
      failure_codes: [],
    },
    trace: { trace_id: '', count: 0, truncated: false, components: [], events: [] },
    health: {
      status: 'ok',
      write_failures: 0,
      last_write_error: '',
      last_failure_ts: '',
      managed_segments: 0,
      managed_bytes: 0,
      oldest_segment_ts: '',
      newest_segment_ts: '',
      max_bytes: 100000000,
      retention_days: 7,
      max_segment_bytes: 5000000,
      max_line_bytes: 16384,
    },
  }
}

describe('query parameters', () => {
  it('always sends the fixed limit and offset and no empty filters', () => {
    expect(LIMIT).toBe(50)
    expect(buildQueryString({}, 0)).toBe('limit=50&offset=0')
    expect(diagnosticsPath({}, 0)).toBe('/api/studio/diagnostics?limit=50&offset=0')
    expect(diagnosticsPath({}, 50)).toBe('/api/studio/diagnostics?limit=50&offset=50')
  })

  it('sends only allow-listed filters, trimmed, and never run_id or raw event fields', () => {
    const traceId = 'a'.repeat(32)
    const query = buildQueryString({
      level: 'ERROR',
      component: 'api',
      code: ' MODEL_FAILED ',
      trace_id: ` ${traceId} `,
      since: '24h',
      layer: 'L3',
      status: ' failed ',
      run_id: 'f'.repeat(64),
      message: 'RAW_SECRET_MESSAGE',
      body: 'raw event body',
      events: ['raw'],
    }, 50)
    const params = new URLSearchParams(query)
    expect(query).toBe(
      'level=ERROR&component=api&code=MODEL_FAILED&trace_id=' + traceId +
      '&since=24h&layer=L3&status=failed&limit=50&offset=50',
    )
    expect([...params.keys()].sort()).toEqual([
      'code', 'component', 'layer', 'level', 'limit', 'offset', 'since', 'status', 'trace_id',
    ])
    expect(params.has('run_id')).toBe(false)
    expect(params.has('message')).toBe(false)
    expect(params.has('body')).toBe(false)
    expect(query).not.toContain('RAW_SECRET_MESSAGE')
    expect(query).not.toContain('raw event body')
  })

  it('omits blank whitespace only filters and handles missing input', () => {
    expect(buildQueryString({ level: '', component: '   ', code: '', trace_id: '', since: '', layer: '', status: '' }, 0))
      .toBe('limit=50&offset=0')
    expect(buildQueryString(undefined, 0)).toBe('limit=50&offset=0')
    expect(buildQueryString(null, 0)).toBe('limit=50&offset=0')
  })
})

describe('response guard', () => {
  it('accepts a complete v1 response and rejects malformed shapes without throwing', () => {
    const valid = validResponse()
    expect(isDiagnosticsResponse(valid)).toBe(true)
    expect(isDiagnosticsResponse([])).toBe(false)
    expect(isDiagnosticsResponse(null)).toBe(false)
    expect(isDiagnosticsResponse(undefined)).toBe(false)
    expect(isDiagnosticsResponse('v1')).toBe(false)
    expect(isDiagnosticsResponse({ ...valid, v: 2 })).toBe(false)
    expect(isDiagnosticsResponse({ v: 1 })).toBe(false)
    for (const key of ['result', 'summary', 'models', 'health', 'filters', 'errors', 'trace'] as const) {
      const copy: Record<string, unknown> = { ...valid }
      delete copy[key]
      expect(isDiagnosticsResponse(copy)).toBe(false)
    }
    const noByType: Record<string, unknown> = {
      ...valid,
      models: { ...valid.models, by_type: undefined },
    }
    expect(isDiagnosticsResponse(noByType)).toBe(false)
    const partialByType = {
      ...valid,
      models: { ...valid.models, by_type: { question: 0 } },
    }
    expect(isDiagnosticsResponse(partialByType)).toBe(false)
    const missingTraceEvents = { ...valid, trace: { ...valid.trace, events: undefined } }
    expect(isDiagnosticsResponse(missingTraceEvents)).toBe(false)
    const missingTop = { ...valid, errors: { ...valid.errors, top: undefined } }
    expect(isDiagnosticsResponse(missingTop)).toBe(false)
    expect(isDiagnosticsResponse({ ...valid, partial: 'yes' })).toBe(false)
  })
})

describe('error mapping', () => {
  afterEach(() => setLocale('zh-CN'))

  it('maps known error codes from code properties and message text', () => {
    expect(describeError({ code: 'LOG_FILTER_INVALID' })).toEqual({ kind: 'invalid', code: 'LOG_FILTER_INVALID' })
    expect(describeError({ code: 'LOG_UNAVAILABLE' })).toEqual({ kind: 'unavailable', code: 'LOG_UNAVAILABLE' })
    expect(describeError({ code: 'LOG_PATH_UNSAFE' })).toEqual({ kind: 'unsafe', code: 'LOG_PATH_UNSAFE' })
    expect(describeError(new Error('boom · LOG_UNAVAILABLE'))).toEqual({ kind: 'unavailable', code: 'LOG_UNAVAILABLE' })
    expect(describeError('LOG_PATH_UNSAFE')).toEqual({ kind: 'unsafe', code: 'LOG_PATH_UNSAFE' })
  })

  it('keeps only a safe code for unknown failures and never raw messages', () => {
    expect(describeError(Object.assign(new Error('secret stack /tmp/private'), { code: 'OTHER_CODE' })))
      .toEqual({ kind: 'generic', code: 'OTHER_CODE' })
    expect(describeError(new Error('secret stack /tmp/private'))).toEqual({ kind: 'generic', code: '' })
    expect(describeError({ code: '/tmp/private' })).toEqual({ kind: 'generic', code: '' })
    expect(describeError('raw failure text')).toEqual({ kind: 'generic', code: '' })
    expect(describeError(null)).toEqual({ kind: 'generic', code: '' })
  })

  it('sanitizes codes to the safe uppercase format', () => {
    expect(safeCode('LOG_WRITE_FAILED')).toBe('LOG_WRITE_FAILED')
    expect(safeCode('LOG_PATH_UNSAFE')).toBe('LOG_PATH_UNSAFE')
    expect(safeCode('/Users/mark/secret')).toBe('')
    expect(safeCode('lowercase')).toBe('')
    expect(safeCode(123)).toBe('')
    expect(safeCode(null)).toBe('')
  })
})

describe('event result summaries', () => {
  it('builds controlled whitelisted summaries only', () => {
    expect(resultSummary({
      component: 'api', event: 'api.request', method: 'GET', route: '/api/studio/records',
      http_status: 200, message: 'RAW_MESSAGE', body: 'raw body', detail: 'raw detail',
    })).toBe('GET · /api/studio/records · 200')

    expect(resultSummary({
      component: 'api', event: 'api.command', worker: 'runner', resource: 'jobs',
      action: 'start', operation: 'tick', status: 'failed', message: 'RAW',
    })).toBe('runner · jobs · start · tick · failed')

    expect(resultSummary({
      component: 'worker', event: 'worker.error', worker: 'solo', resource: 'jobs',
      action: 'tick', operation: 'scan', status: 'failed', raw: 'RAW',
    })).toBe('solo · jobs · tick · scan · failed')

    expect(resultSummary({
      component: 'model', event: 'model.result', provider: 'CODEBUDDY', model: 'GPT-5.6',
      result_kind: 'success', result_type: 'recipe', result_fields: ['lookback', 'window'],
      message: 'never render raw assistant text',
    })).toBe('CODEBUDDY · GPT-5.6 · success · recipe · result_fields: lookback, window')

    expect(resultSummary({
      component: 'model', event: 'model.result', provider: 'LOCAL', model: 'Claude-Sonnet-5',
      result_kind: 'failure',
    })).toBe('LOCAL · Claude-Sonnet-5 · failure')

    expect(resultSummary({
      component: 'browser', event: 'browser.page', page: 'records', action: 'open', status: 'ready',
    })).toBe('records · open · ready')

    expect(resultSummary({
      component: 'cli', event: 'cli.finish', operation: 'check', status: 'success',
    })).toBe('check · success')

    expect(resultSummary({
      component: 'server', event: 'server.start',
    })).toBe('')
  })

  it('filters invalid result_type and result_fields keys and caps result_fields', () => {
    expect(resultSummary({
      component: 'model', event: 'model.result', provider: 'LOCAL', model: 'm',
      result_kind: 'success', result_type: 'INVALID_ENUM', result_fields: ['BAD KEY', 'ok_key'],
    })).toBe('LOCAL · m · success · result_fields: ok_key')
    expect(resultSummary({
      component: 'model', event: 'model.result', provider: 'LOCAL', model: 'm',
      result_kind: 'success', result_fields: [],
    })).toBe('LOCAL · m · success')
    const many = Array.from({ length: 40 }, (_, i) => `field_${i}`)
    const summary = resultSummary({
      component: 'model', event: 'model.result', result_kind: 'success', result_fields: many,
    })
    expect(summary).toContain('field_31')
    expect(summary).not.toContain('field_32')
    expect(resultSummary({
      component: 'browser', event: 'browser.page', page: 'records',
      result_type: 'question', result_fields: ['lookback'],
    })).toBe('records · question · result_fields: lookback')
  })

  it('keeps hostile strings as plain text and ignores unknown fields', () => {
    const hostile = '<img src=x onerror=alert(1)>'
    expect(resultSummary({
      component: 'api', event: 'api.request', method: hostile, route: hostile, http_status: 500,
    })).toBe(`${hostile} · ${hostile} · 500`)
    expect(resultSummary(null)).toBe('')
    expect(resultSummary('raw')).toBe('')
  })
})

describe('number, duration, metric and time formatting', () => {
  afterEach(() => setLocale('zh-CN'))

  it('formats nullable durations without turning null into zero', () => {
    expect(formatDuration(null)).toBe('—')
    expect(formatDuration(undefined)).toBe('—')
    expect(formatDuration(Number.NaN)).toBe('—')
    expect(formatDuration(0)).toBe('0 ms')
    expect(formatDuration(12)).toBe('12 ms')
    expect(formatDuration(12.3456)).toBe('12.346 ms')
  })

  it('formats USD values and unknown metrics safely', () => {
    expect(formatUsd(null)).toBe('—')
    expect(formatUsd(0)).toBe('$0.00')
    expect(formatUsd(0.0123456)).toBe('$0.012346')
    expect(formatUsd(12.5)).toBe('$12.50')
    expect(formatUsd(1.2)).toBe('$1.20')
  })

  it('renders unknown, partial and known metrics with localized text', () => {
    setLocale('zh-CN')
    expect(formatMetric({ status: 'unknown', known_total: null, known_count: 0, unknown_count: 4 }, 'cost', t))
      .toBe('未知')
    expect(formatMetric({ status: 'unknown', known_total: 0, known_count: 0, unknown_count: 4 }, 'tokens', t))
      .toBe('未知')
    expect(formatMetric({ status: 'partial', known_total: 0.0123, known_count: 2, unknown_count: 2 }, 'cost', t))
      .toBe('$0.0123（未知 2 条）')
    expect(formatMetric({ status: 'partial', known_total: 1200, known_count: 2, unknown_count: 1 }, 'tokens', t))
      .toBe('1200（未知 1 条）')
    expect(formatMetric({ status: 'known', known_total: 3.5, known_count: 2, unknown_count: 0 }, 'cost', t))
      .toBe('$3.50')
    expect(formatMetric({ status: 'known', known_total: 340, known_count: 2, unknown_count: 0 }, 'tokens', t))
      .toBe('340')
    expect(formatMetric(undefined, 'cost', t)).toBe('未知')
    expect(formatMetric({ status: 'weird', known_total: 5, known_count: 1, unknown_count: 0 }, 'cost', t))
      .toBe('未知')
    expect(formatMetric({ status: 'partial', known_total: 5, known_count: 1 }, 'tokens', t))
      .toBe('5（未知 0 条）')

    setLocale('en')
    expect(formatMetric({ status: 'unknown', known_total: null, known_count: 0, unknown_count: 4 }, 'cost', t))
      .toBe('Unknown')
    expect(formatMetric({ status: 'partial', known_total: 0.0123, known_count: 2, unknown_count: 2 }, 'cost', t))
      .toBe('$0.0123 (2 unknown)')
    expect(formatMetric({ status: 'partial', known_total: 1200, known_count: 2, unknown_count: 1 }, 'tokens', t))
      .toBe('1200 (1 unknown)')
  })

  it('localizes timestamps and tolerates invalid values', () => {
    const ts = '2026-12-28T12:34:56.789Z'
    expect(formatLocalTime(ts, 'zh-CN')).toBe(new Date(ts).toLocaleString('zh-CN'))
    expect(formatLocalTime(ts, 'en')).toBe(new Date(ts).toLocaleString('en'))
    expect(formatLocalTime('', 'zh-CN')).toBe('—')
    expect(formatLocalTime('not-a-date', 'zh-CN')).toBe('—')
    expect(formatLocalTime(null, 'en')).toBe('—')
    expect(formatLocalTime(ts, 'not a locale')).toBe(new Date(ts).toISOString())
  })

  it('coerces only finite numbers', () => {
    expect(numberOr(3)).toBe(3)
    expect(numberOr(0)).toBe(0)
    expect(numberOr('4')).toBe(0)
    expect(numberOr(null, 7)).toBe(7)
    expect(numberOr(Number.NaN, 2)).toBe(2)
    expect(isPlainObject({})).toBe(true)
    expect(isPlainObject([])).toBe(false)
    expect(isPlainObject(null)).toBe(false)
    expect(textOf('  ')).toBe('  ')
    expect(textOf('x')).toBe('x')
    expect(textOf(3)).toBe('')
    expect(textOf(null)).toBe('')
  })
})
