// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
// @ts-expect-error Node built-in fs is available in Vitest without node types in the app tsconfig.
import { readFileSync } from 'node:fs'
import DiagnosticsPanel from './DiagnosticsPanel.vue'
import { get } from '../api'
import { setLocale } from '../studio/i18n'
import type { DiagnosticsEvent, DiagnosticsResponse } from './types'

vi.mock('../api', () => ({ get: vi.fn() }))
enableAutoUnmount(afterEach)

const traceA = 'a'.repeat(32)
const traceB = 'b'.repeat(32)

function makeEvent(patch: Partial<DiagnosticsEvent> = {}): DiagnosticsEvent {
  return {
    v: 1,
    ts: '2026-12-28T12:34:56.789Z',
    trace_id: traceA,
    run_id: 'f'.repeat(64),
    component: 'api',
    event: 'api.request',
    level: 'INFO',
    code: '',
    ...patch,
  }
}

function baseResponse(): DiagnosticsResponse {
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
      scanned_segments: 1,
      skipped_segments: 0,
      scanned_bytes: 100,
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
      managed_segments: 1,
      managed_bytes: 100,
      oldest_segment_ts: '',
      newest_segment_ts: '',
      max_bytes: 100000000,
      retention_days: 7,
      max_segment_bytes: 5000000,
      max_line_bytes: 16384,
    },
  }
}

function mockResponse(response: DiagnosticsResponse) {
  vi.mocked(get).mockResolvedValue(response as never)
}

function requestUrl(index = -1): URL {
  const calls = vi.mocked(get).mock.calls
  const entry = index < 0 ? calls[calls.length + index] : calls[index]
  return new URL(String(entry?.[0]), 'https://fixture.invalid')
}

async function mountPanel(props: { traceId?: string } = {}): Promise<VueWrapper> {
  const wrapper = mount(DiagnosticsPanel, { props })
  await flushPromises()
  await flushPromises()
  return wrapper
}

async function openPanelWithForm(): Promise<VueWrapper> {
  const wrapper = await mountPanel()
  expect(wrapper.find('[data-diag-form]').exists()).toBe(true)
  return wrapper
}

let scrollSpy: ReturnType<typeof vi.fn>
let originalScrollIntoView: PropertyDescriptor | undefined

beforeEach(() => {
  setLocale('zh-CN')
  vi.mocked(get).mockReset()
  Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true, writable: true })
  originalScrollIntoView = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollIntoView')
  scrollSpy = vi.fn()
  Object.defineProperty(Element.prototype, 'scrollIntoView', {
    configurable: true, writable: true, value: scrollSpy,
  })
})

afterEach(() => {
  vi.useRealTimers()
  setLocale('zh-CN')
  if (originalScrollIntoView) Object.defineProperty(Element.prototype, 'scrollIntoView', originalScrollIntoView)
  else delete (Element.prototype as unknown as Record<string, unknown>).scrollIntoView
})

describe('diagnostics panel querying', () => {
  it('loads once on mount with fixed limit/offset and never sends run_id or raw fields', async () => {
    mockResponse(baseResponse())
    const view = await mountPanel()

    expect(vi.mocked(get)).toHaveBeenCalledTimes(1)
    const url = requestUrl()
    expect(url.pathname).toBe('/api/studio/diagnostics')
    expect([...url.searchParams.keys()].sort()).toEqual(['limit', 'offset'])
    expect(url.searchParams.get('limit')).toBe('50')
    expect(url.searchParams.get('offset')).toBe('0')
    expect(url.searchParams.has('run_id')).toBe(false)

    expect(view.find('[data-diagnostics]').exists()).toBe(true)
    expect(view.text()).toContain('应用日志与诊断')
    expect(view.text()).toContain('7 天')
    expect(view.text()).toContain('100MB')
    expect(view.text()).toContain('只读')
    expect(view.text()).toContain('当前运行')
    expect(view.text()).toContain('还没有应用日志')
    expect(view.get('[data-diag-range]').text()).toBe('0 / 0')
    expect(view.get('[data-diag-prev]').attributes('disabled')).toBeDefined()
    expect(view.get('[data-diag-next]').attributes('disabled')).toBeDefined()
    expect(view.find('[data-diag-table]').exists()).toBe(false)
    expect(view.find('section[data-diag-timeline]').exists()).toBe(false)
  })

  it('does not request on filter edits, locale switches, or timer ticks', async () => {
    mockResponse(baseResponse())
    const view = await openPanelWithForm()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(1)

    await view.get('[data-diag-code]').setValue('MODEL_FAILED')
    await view.get('input[data-diag-trace]').setValue(traceA)
    await view.get('[data-diag-level]').setValue('ERROR')
    await view.get('[data-diag-component]').setValue('model')
    await view.get('[data-diag-since]').setValue('24h')
    await view.get('[data-diag-layer]').setValue('L3')
    await view.get('[data-diag-status]').setValue('failed')
    await nextTick()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(1)

    setLocale('en')
    await nextTick()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(1)
    setLocale('zh-CN')
    await nextTick()

    vi.useFakeTimers()
    await vi.advanceTimersByTimeAsync(120000)
    await Promise.resolve()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(1)
    vi.useRealTimers()
  })

  it('submits every filter, supports Enter and form submit, and resets offset to 0', async () => {
    const first = baseResponse()
    first.result.items = [makeEvent()]
    first.result.total = 51
    first.result.has_more = true
    mockResponse(first)
    const view = await openPanelWithForm()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(1)

    await view.get('[data-diag-next]').trigger('click')
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(2)
    expect(requestUrl().searchParams.get('offset')).toBe('50')

    await view.get('[data-diag-code]').setValue(' MODEL_FAILED ')
    await view.get('input[data-diag-trace]').setValue(traceB)
    await view.get('[data-diag-level]').setValue('ERROR')
    await view.get('[data-diag-component]').setValue('model')
    await view.get('[data-diag-since]').setValue('24h')
    await view.get('[data-diag-layer]').setValue('L3')
    await view.get('[data-diag-status]').setValue('failed')
    expect(vi.mocked(get)).toHaveBeenCalledTimes(2)

    await view.get('[data-diag-submit]').trigger('click')
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(3)
    let url = requestUrl()
    expect(url.pathname).toBe('/api/studio/diagnostics')
    const params = url.searchParams
    expect([...params.keys()].sort()).toEqual([
      'code', 'component', 'layer', 'level', 'limit', 'offset', 'since', 'status', 'trace_id',
    ])
    expect(params.get('code')).toBe('MODEL_FAILED')
    expect(params.get('trace_id')).toBe(traceB)
    expect(params.get('level')).toBe('ERROR')
    expect(params.get('component')).toBe('model')
    expect(params.get('since')).toBe('24h')
    expect(params.get('layer')).toBe('L3')
    expect(params.get('status')).toBe('failed')
    expect(params.get('limit')).toBe('50')
    expect(params.get('offset')).toBe('0')
    expect(params.has('run_id')).toBe(false)
    expect(url.href).not.toContain('RAW')

    await view.get('[data-diag-code]').setValue('ENTER_CODE')
    await view.get('[data-diag-code]').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(4)
    expect(requestUrl().searchParams.get('code')).toBe('ENTER_CODE')
    expect(requestUrl().searchParams.get('offset')).toBe('0')

    await view.get('input[data-diag-trace]').setValue(traceA)
    await view.get('[data-diag-form]').trigger('submit')
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(5)
    expect(requestUrl().searchParams.get('trace_id')).toBe(traceA)
    expect(requestUrl().searchParams.get('offset')).toBe('0')
  })

  it('resets all filters and re-queries offset 0 once', async () => {
    const first = baseResponse()
    first.result.items = [makeEvent()]
    first.result.total = 51
    first.result.has_more = true
    mockResponse(first)
    const view = await openPanelWithForm()

    await view.get('[data-diag-code]').setValue('MODEL_FAILED')
    await view.get('input[data-diag-trace]').setValue(traceA)
    await view.get('[data-diag-level]').setValue('WARN')
    await view.get('[data-diag-component]').setValue('worker')
    await view.get('[data-diag-since]').setValue('7d')
    await view.get('[data-diag-layer]').setValue('L1')
    await view.get('[data-diag-status]').setValue('ready')
    await view.get('[data-diag-submit]').trigger('click')
    await flushPromises()
    await view.get('[data-diag-next]').trigger('click')
    await flushPromises()
    const before = vi.mocked(get).mock.calls.length

    await view.get('[data-diag-reset]').trigger('click')
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(before + 1)
    expect((view.get('[data-diag-code]').element as HTMLInputElement).value).toBe('')
    expect((view.get('input[data-diag-trace]').element as HTMLInputElement).value).toBe('')
    expect((view.get('[data-diag-level]').element as HTMLSelectElement).value).toBe('')
    expect((view.get('[data-diag-component]').element as HTMLSelectElement).value).toBe('')
    expect((view.get('[data-diag-since]').element as HTMLSelectElement).value).toBe('')
    expect((view.get('[data-diag-layer]').element as HTMLSelectElement).value).toBe('')
    expect((view.get('[data-diag-status]').element as HTMLInputElement).value).toBe('')
    const url = requestUrl()
    expect([...url.searchParams.keys()].sort()).toEqual(['limit', 'offset'])
    expect(url.searchParams.get('offset')).toBe('0')
  })

  it('refreshes with the applied filters and offset, ignoring unsubmitted draft edits', async () => {
    const first = baseResponse()
    first.result.has_more = true
    first.result.items = [makeEvent()]
    first.result.total = 100
    mockResponse(first)
    const view = await openPanelWithForm()

    await view.get('[data-diag-code]').setValue('APPLIED_CODE')
    await view.get('[data-diag-submit]').trigger('click')
    await flushPromises()
    await view.get('[data-diag-next]').trigger('click')
    await flushPromises()
    const before = vi.mocked(get).mock.calls.length

    await view.get('[data-diag-code]').setValue('DRAFT_ONLY')
    expect(vi.mocked(get)).toHaveBeenCalledTimes(before)
    await view.get('[data-diag-refresh]').trigger('click')
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(before + 1)
    const url = requestUrl()
    expect(url.searchParams.get('code')).toBe('APPLIED_CODE')
    expect(url.searchParams.get('offset')).toBe('50')
    expect(url.searchParams.get('limit')).toBe('50')
  })
})

describe('diagnostics pagination', () => {
  it('pages forward and back while preserving filters and disabling at the edges', async () => {
    const first = baseResponse()
    first.result.items = [makeEvent(), makeEvent({ ts: '2026-12-28T12:35:00.000Z' })]
    first.result.total = 120
    first.result.has_more = true
    mockResponse(first)
    const view = await openPanelWithForm()

    expect(view.get('[data-diag-range]').text()).toBe('1–2 / 120')
    expect(view.get('[data-diag-prev]').attributes('disabled')).toBeDefined()
    expect(view.get('[data-diag-next]').attributes('disabled')).toBeUndefined()

    const second = baseResponse()
    second.result.items = [makeEvent(), makeEvent()]
    second.result.total = 120
    second.result.offset = 50
    second.result.has_more = false
    mockResponse(second)
    await view.get('[data-diag-next]').trigger('click')
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(2)
    let url = requestUrl()
    expect(url.searchParams.get('offset')).toBe('50')
    expect(url.searchParams.get('limit')).toBe('50')
    expect(view.get('[data-diag-range]').text()).toBe('51–52 / 120')
    expect(view.get('[data-diag-prev]').attributes('disabled')).toBeUndefined()
    expect(view.get('[data-diag-next]').attributes('disabled')).toBeDefined()

    mockResponse(first)
    await view.get('[data-diag-prev]').trigger('click')
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(3)
    url = requestUrl()
    expect(url.searchParams.get('offset')).toBe('0')
    expect(view.get('[data-diag-range]').text()).toBe('1–2 / 120')
  })

  it('labels partial totals as a scanned range in both languages', async () => {
    const response = baseResponse()
    response.partial = true
    response.partial_reason = 'SCAN_LIMIT'
    response.result.items = [makeEvent(), makeEvent()]
    response.result.total = 7
    response.result.has_more = true
    mockResponse(response)
    const view = await openPanelWithForm()
    expect(view.get('[data-diag-range]').text()).toBe('已扫描范围 1–2 / 7')

    setLocale('en')
    await nextTick()
    expect(view.get('[data-diag-range]').text()).toBe('Scanned range 1–2 / 7')
  })
})

describe('diagnostics notices and states', () => {
  it('shows partial, corrupt, ignored and degraded health notices with safe codes', async () => {
    const response = baseResponse()
    response.partial = true
    response.partial_reason = 'TIME_LIMIT'
    response.summary.scanned_segments = 3
    response.summary.skipped_segments = 2
    response.summary.corrupt_lines = 4
    response.summary.ignored_files = 2
    response.health.status = 'degraded'
    response.health.write_failures = 3
    response.health.last_write_error = 'LOG_WRITE_FAILED'
    mockResponse(response)
    const view = await openPanelWithForm()

    const partial = view.get('[data-diag-partial]')
    expect(partial.text()).toContain('TIME_LIMIT')
    expect(partial.text()).toContain('时间上限')
    expect(partial.text()).toContain('3')
    expect(partial.text()).toContain('2')
    expect(partial.text()).toContain('不代表全部日志')
    expect(view.get('[data-diag-corrupt]').text()).toContain('4')
    expect(view.get('[data-diag-ignored]').text()).toContain('2')
    const health = view.get('[data-diag-health]')
    expect(health.text()).toContain('3')
    expect(health.text()).toContain('LOG_WRITE_FAILED')

    setLocale('en')
    await nextTick()
    expect(view.get('[data-diag-partial]').text()).toContain('TIME_LIMIT')
    expect(view.get('[data-diag-partial]').text()).toContain('time limit')
    expect(view.get('[data-diag-partial]').text()).toContain('not the full log')
    expect(view.get('[data-diag-health]').text()).toContain('write failure')
  })

  it('shows the scan limit reason and never leaks an unsafe last_write_error', async () => {
    const response = baseResponse()
    response.partial = true
    response.partial_reason = 'SCAN_LIMIT'
    response.health.status = 'ok'
    response.health.write_failures = 1
    response.health.last_write_error = '/Users/mark/private/secret.log'
    mockResponse(response)
    const view = await openPanelWithForm()

    const partial = view.get('[data-diag-partial]')
    expect(partial.text()).toContain('SCAN_LIMIT')
    expect(partial.text()).toContain('扫描')
    expect(partial.text()).toContain('字节上限')
    const health = view.get('[data-diag-health]')
    expect(health.text()).toContain('1')
    expect(health.text()).not.toContain('/Users/mark')
    expect(health.text()).not.toContain('private')
    expect(health.text()).not.toContain('secret.log')
    expect(view.find('[data-diag-corrupt]').exists()).toBe(false)
    expect(view.find('[data-diag-ignored]').exists()).toBe(false)

    setLocale('en')
    await nextTick()
    expect(view.get('[data-diag-partial]').text()).toContain('byte limit')
  })

  it('shows an unknown partial reason fallback and a missing timestamp safely', async () => {
    const response = baseResponse()
    response.partial = true
    response.partial_reason = 'OTHER_REASON'
    response.result.items = [makeEvent({ ts: undefined })]
    response.result.total = 1
    mockResponse(response)
    const view = await openPanelWithForm()
    expect(view.get('[data-diag-partial]').text()).toContain('日志扫描未完成')
    expect(view.get('[data-diag-row]').text()).toContain('—')
    expect(view.get('[data-diag-row]').find('time').exists()).toBe(false)
  })

  it('shows a loading status while the initial request is pending', async () => {
    let release: (value: DiagnosticsResponse) => void = () => undefined
    vi.mocked(get).mockImplementation(() => new Promise<DiagnosticsResponse>(resolve => { release = resolve }) as never)
    const wrapper = mount(DiagnosticsPanel)
    await nextTick()
    expect(wrapper.find('[data-diag-loading]').exists()).toBe(true)
    expect(wrapper.get('[data-diag-loading]').attributes('role')).toBe('status')
    expect(vi.mocked(get)).toHaveBeenCalledTimes(1)
    release(baseResponse())
    await flushPromises()
    await flushPromises()
    expect(wrapper.find('[data-diag-loading]').exists()).toBe(false)
    expect(wrapper.find('[data-diag-empty="no-logs"]').exists()).toBe(true)
  })

  it('explains degraded health when only partial/corrupt/ignored conditions are present', async () => {
    const response = baseResponse()
    response.health.status = 'degraded'
    response.health.write_failures = 0
    response.health.last_write_error = ''
    response.partial = true
    response.partial_reason = 'SCAN_LIMIT'
    response.summary.corrupt_lines = 2
    response.summary.ignored_files = 1
    mockResponse(response)
    const view = await openPanelWithForm()
    const health = view.get('[data-diag-health]')
    expect(health.text()).toContain('日志健康状态降级（degraded）')
    expect(health.text()).toContain('请查看损坏行、非受管文件或部分结果提示')
    expect(health.text()).not.toContain('落盘失败')
    expect(health.text()).not.toContain('0 次')
    expect(health.text()).not.toContain('—')
    setLocale('en')
    await nextTick()
    const en = view.get('[data-diag-health]').text()
    expect(en).toContain('Log health is degraded; see the corrupt line, unmanaged file or partial-result notices.')
    expect(en).not.toContain('write failure')
    expect(en).not.toContain('0 write')
  })

  it('uses write-failure details when write_failures or last_write_error are present', async () => {
    const response = baseResponse()
    response.health.status = 'degraded'
    response.health.write_failures = 0
    response.health.last_write_error = 'LOG_WRITE_FAILED'
    mockResponse(response)
    const view = await openPanelWithForm()
    const health = view.get('[data-diag-health]')
    expect(health.text()).toContain('落盘失败')
    expect(health.text()).toContain('LOG_WRITE_FAILED')
    expect(health.text()).not.toContain('请查看损坏行')

    const unsafe = baseResponse()
    unsafe.health.status = 'ok'
    unsafe.health.write_failures = 2
    unsafe.health.last_write_error = '/home/secret/app.log'
    mockResponse(unsafe)
    const second = mount(DiagnosticsPanel)
    await flushPromises()
    await flushPromises()
    const notice = second.get('[data-diag-health]')
    expect(notice.text()).toContain('2')
    expect(notice.text()).not.toContain('/home')
    expect(notice.text()).not.toContain('secret')
    expect(notice.text()).not.toContain('app.log')
    expect(notice.text()).not.toContain('请查看损坏行')
    setLocale('en')
    await nextTick()
    expect(second.get('[data-diag-health]').text()).toContain('write failure')
  })

  it('does not show a health notice when health is ok with no write failures', async () => {
    mockResponse(baseResponse())
    const view = await openPanelWithForm()
    expect(view.find('[data-diag-health]').exists()).toBe(false)
  })

  it('distinguishes no logs from no matching results and clears filters', async () => {
    const empty = baseResponse()
    let current: DiagnosticsResponse = empty
    vi.mocked(get).mockImplementation(async () => current as never)
    const view = await openPanelWithForm()

    expect(view.find('[data-diag-empty="no-logs"]').exists()).toBe(true)
    expect(view.text()).toContain('还没有应用日志')
    expect(view.find('[data-diag-empty="no-match"]').exists()).toBe(false)

    const noMatch = baseResponse()
    noMatch.filters.code = 'MODEL_FAILED'
    current = noMatch
    await view.get('[data-diag-code]').setValue('MODEL_FAILED')
    await view.get('[data-diag-submit]').trigger('click')
    await flushPromises()
    expect(view.find('[data-diag-empty="no-match"]').exists()).toBe(true)
    expect(view.text()).toContain('暂无匹配的日志')
    expect(view.find('[data-diag-empty="no-logs"]').exists()).toBe(false)
    expect(view.find('[data-diag-table]').exists()).toBe(false)
    expect(vi.mocked(get)).toHaveBeenCalledTimes(2)

    current = baseResponse()
    await view.get('[data-diag-clear]').trigger('click')
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(3)
    expect((view.get('[data-diag-code]').element as HTMLInputElement).value).toBe('')
    expect(requestUrl().searchParams.has('code')).toBe(false)
    expect(requestUrl().searchParams.get('offset')).toBe('0')
    expect(view.find('[data-diag-empty="no-logs"]').exists()).toBe(true)

    setLocale('en')
    await nextTick()
    expect(view.text()).toContain('No application logs yet.')
  })
})

describe('diagnostics errors and malformed responses', () => {
  it.each([
    ['LOG_FILTER_INVALID', '检查筛选条件', 'Check the filter values'],
    ['LOG_UNAVAILABLE', '日志暂不可读', 'Logs are temporarily unavailable'],
    ['LOG_PATH_UNSAFE', '日志路径不安全', 'The log path is unsafe'],
  ])('shows safe localized text for %s', async (code, zhText, enText) => {
    vi.mocked(get).mockRejectedValue(Object.assign(new Error(`internal failure ${code} /secret/path`), { code }))
    const view = await mountPanel()
    expect(view.find('[data-diag-error]').exists()).toBe(true)
    const alert = view.get('[data-diag-error]')
    expect(alert.attributes('role')).toBe('alert')
    expect(alert.text()).toContain(zhText)
    expect(alert.text()).toContain(code)
    expect(alert.text()).not.toContain('/secret/path')
    expect(alert.text()).not.toContain('internal failure')
    expect(view.find('[data-diag-table]').exists()).toBe(false)

    setLocale('en')
    await nextTick()
    expect(view.get('[data-diag-error]').text()).toContain(enText)
  })

  it('shows a generic safe error for unknown failures and never exposes stack or messages', async () => {
    vi.mocked(get).mockRejectedValue(new Error('secret stack trace /private/dir'))
    const view = await mountPanel()
    expect(view.find('[data-diag-error]').exists()).toBe(true)
    const alert = view.get('[data-diag-error]')
    expect(alert.attributes('role')).toBe('alert')
    expect(alert.text()).toContain('读取诊断信息失败')
    expect(alert.text()).not.toContain('secret stack')
    expect(alert.text()).not.toContain('/private/dir')
    expect(alert.find('pre').exists()).toBe(false)

    setLocale('en')
    await nextTick()
    expect(view.get('[data-diag-error]').text()).toContain('Could not load diagnostics')
  })

  it('shows a safe error for malformed responses instead of crashing', async () => {
    const malformed = [
      [],
      null,
      { v: 1 },
      { v: 1, secret: 'RAW_SENTINEL', models: {} },
      { ...baseResponse(), models: { ...baseResponse().models, by_type: undefined } },
    ]
    for (const value of malformed) {
      vi.mocked(get).mockReset().mockResolvedValue(value as never)
      const view = await mountPanel()
      expect(view.find('[data-diag-error]').exists()).toBe(true)
      const alert = view.get('[data-diag-error]')
      expect(alert.attributes('role')).toBe('alert')
      expect(alert.text()).toContain('响应格式无效')
      expect(alert.text()).not.toContain('RAW_SENTINEL')
      expect(view.find('[data-diag-table]').exists()).toBe(false)
      expect(vi.mocked(get)).toHaveBeenCalledTimes(1)
      setLocale('en')
      await nextTick()
      expect(view.get('[data-diag-error]').text()).toContain('malformed')
      setLocale('zh-CN')
      await nextTick()
      view.unmount()
    }
  })
})

describe('overview and model analytics', () => {
  it('shows overview counts, durations and cost/token metric semantics', async () => {
    const response = baseResponse()
    response.summary.matched_events = 9
    response.summary.by_level = { INFO: 4, WARN: 3, ERROR: 2 }
    response.models.total = 6
    response.models.by_result = { success: 1, failure: 2, refused: 1, cancelled: 1, unknown: 1 }
    response.models.duration_ms = { count: 2, avg: 12.5, max: 99, success_avg: 10, failure_avg: 20 }
    response.models.cost_usd = { status: 'unknown', known_total: null, known_count: 0, unknown_count: 4 }
    response.models.input_tokens = { status: 'partial', known_total: 1200, known_count: 2, unknown_count: 1 }
    response.models.output_tokens = { status: 'known', known_total: 340, known_count: 3, unknown_count: 0 }
    mockResponse(response)
    const view = await openPanelWithForm()

    expect(view.get('[data-stat="matched"]').text()).toContain('9')
    expect(view.get('[data-stat="INFO"]').text()).toContain('4')
    expect(view.get('[data-stat="WARN"]').text()).toContain('3')
    expect(view.get('[data-stat="ERROR"]').text()).toContain('2')
    expect(view.get('[data-stat="model-calls"]').text()).toContain('6')
    expect(view.get('[data-stat="model-failure"]').text()).toContain('2')
    expect(view.get('[data-stat="model-refused"]').text()).toContain('1')
    expect(view.get('[data-stat="model-cancelled"]').text()).toContain('1')
    expect(view.get('[data-stat="model-unknown"]').text()).toContain('1')
    expect(view.get('[data-stat="avg-duration"]').text()).toContain('12.5 ms')
    expect(view.get('[data-stat="max-duration"]').text()).toContain('99 ms')

    const cost = view.get('[data-metric="cost_usd"]').text()
    expect(cost).toContain('未知')
    expect(cost).not.toContain('0')
    expect(view.get('[data-metric="input_tokens"]').text()).toContain('1200')
    expect(view.get('[data-metric="input_tokens"]').text()).toContain('未知 1 条')
    const output = view.get('[data-metric="output_tokens"]').text()
    expect(output).toContain('340')
    expect(output).not.toContain('未知')

    setLocale('en')
    await nextTick()
    expect(view.get('[data-metric="cost_usd"]').text()).toContain('Unknown')
    expect(view.get('[data-metric="input_tokens"]').text()).toContain('(1 unknown)')
  })

  it('renders null durations and unknown metrics as dashes/unknown instead of zero', async () => {
    mockResponse(baseResponse())
    const view = await openPanelWithForm()

    for (const key of ['avg-duration', 'max-duration']) {
      const text = view.get(`[data-stat="${key}"]`).text()
      expect(text).toContain('—')
      expect(text).not.toContain('0')
    }
    for (const key of ['count', 'avg', 'max', 'success_avg', 'failure_avg']) {
      const text = view.get(`[data-model-duration="${key}"]`).text()
      if (key === 'count') expect(text).toContain('0')
      else {
        expect(text).toContain('—')
        expect(text).not.toContain(' ms')
      }
    }
    for (const metric of ['cost_usd', 'input_tokens', 'output_tokens']) {
      const text = view.get(`[data-metric="${metric}"]`).text()
      expect(text).toContain('未知')
      expect(text).not.toContain('$0')
    }
  })

  it('renders by_result buckets, by_type counts, duration stats and failure codes', async () => {
    const response = baseResponse()
    response.models.by_result = { success: 2, failure: 3, refused: 1, cancelled: 4, unknown: 5 }
    response.models.by_type = {
      question: 1, recipe: 2, patch: 3, source: 4, spec: 5,
      plugin: 6, proposal: 7, trial: 8, invalid: 9, unavailable: 10,
    }
    response.models.duration_ms = {
      count: 4, avg: 10.5, max: 50, success_avg: 8, failure_avg: null,
    }
    response.models.failure_codes = [
      { code: 'MODEL_TIMEOUT', count: 3 },
      { code: 'MODEL_REFUSED', count: 1 },
    ]
    mockResponse(response)
    const view = await openPanelWithForm()

    for (const [key, value] of Object.entries({ success: 2, failure: 3, refused: 1, cancelled: 4, unknown: 5 })) {
      expect(view.get(`[data-model-result="${key}"]`).text()).toContain(String(value))
    }
    expect(view.get('[data-model-result="success"]').text()).toContain('成功')
    expect(view.get('[data-model-result="refused"]').text()).toContain('拒答')
    expect(view.get('[data-model-result="cancelled"]').text()).toContain('取消')
    for (const [key, value] of Object.entries(response.models.by_type)) {
      const text = view.get(`[data-model-type="${key}"]`).text()
      expect(text).toContain(key)
      expect(text).toContain(String(value))
    }
    const sourceZh = view.get('[data-model-type="source"]').text()
    expect(sourceZh).toContain('数据源定义 · source')
    expect(sourceZh).not.toContain('源码')
    expect(view.get('[data-model-duration="count"]').text()).toContain('4')
    expect(view.get('[data-model-duration="avg"]').text()).toContain('10.5 ms')
    expect(view.get('[data-model-duration="max"]').text()).toContain('50 ms')
    expect(view.get('[data-model-duration="success_avg"]').text()).toContain('8 ms')
    expect(view.get('[data-model-duration="failure_avg"]').text()).toContain('—')
    const failures = view.get('[data-model-failure-codes]').text()
    expect(failures).toContain('MODEL_TIMEOUT')
    expect(failures).toContain('3')
    expect(failures).toContain('MODEL_REFUSED')

    setLocale('en')
    await nextTick()
    expect(view.get('[data-model-result="success"]').text()).toContain('Success')
    expect(view.get('[data-model-result="failure"]').text()).toContain('Failure')
    expect(view.get('[data-model-result="refused"]').text()).toContain('Refused')
    expect(view.get('[data-model-result="cancelled"]').text()).toContain('Cancelled')
    expect(view.get('[data-model-result="unknown"]').text()).toContain('Unknown')
    expect(view.get('[data-model-type="question"]').text()).toContain('Question')
    const sourceEn = view.get('[data-model-type="source"]').text()
    expect(sourceEn).toContain('Data source definition · source')
    expect(sourceEn).not.toContain('Source')
  })

  it('shows safe empty text when there are no failure codes', async () => {
    mockResponse(baseResponse())
    const view = await openPanelWithForm()
    expect(view.get('[data-model-failure-codes]').text()).toContain('没有失败错误码')
    setLocale('en')
    await nextTick()
    expect(view.get('[data-model-failure-codes]').text()).toContain('No failure codes')
  })
})

describe('error aggregation', () => {
  it('lists top errors, frequent errors, and filters by a clicked code chip with offset 0', async () => {
    const response = baseResponse()
    response.result.items = [makeEvent()]
    response.result.total = 51
    response.result.has_more = true
    response.errors.top = [
      { code: 'MODEL_FAILED', count: 9, trace_count: 4, last_ts: '2026-12-28T11:22:33.000Z' },
      { code: 'WORKER_STALL', count: 2, last_ts: '2026-12-28T10:00:00.000Z' },
    ]
    response.errors.frequent = ['MODEL_FAILED']
    mockResponse(response)
    const view = await openPanelWithForm()

    const chips = view.findAll('[data-diag-code-chip]')
    expect(chips).toHaveLength(2)
    expect(chips[0].text()).toContain('MODEL_FAILED')
    const firstRow = view.get('[data-diag-errors] li')
    expect(firstRow.text()).toContain('4')
    expect(firstRow.text()).toContain('9 条事件')
    expect(firstRow.get('time').attributes('title')).toBe('2026-12-28T11:22:33.000Z')
    const frequent = view.get('[data-diag-frequent]')
    expect(frequent.text()).toContain('频繁错误')
    expect(frequent.text()).toContain('MODEL_FAILED')
    expect(frequent.text()).toContain('4')

    setLocale('en')
    await nextTick()
    expect(view.get('[data-diag-frequent]').text()).toContain('Frequent errors: MODEL_FAILED occurred 4 times')
    setLocale('zh-CN')
    await nextTick()

    await view.get('[data-diag-next]').trigger('click')
    await flushPromises()
    expect(requestUrl().searchParams.get('offset')).toBe('50')
    const before = vi.mocked(get).mock.calls.length
    await chips[0].trigger('click')
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(before + 1)
    expect((view.get('[data-diag-code]').element as HTMLInputElement).value).toBe('MODEL_FAILED')
    expect(requestUrl().searchParams.get('code')).toBe('MODEL_FAILED')
    expect(requestUrl().searchParams.get('offset')).toBe('0')
  })

  it('shows a safe empty message when there are no aggregated errors', async () => {
    mockResponse(baseResponse())
    const view = await openPanelWithForm()
    expect(view.get('[data-diag-errors]').text()).toContain('没有警告或错误码记录')
    expect(view.findAll('[data-diag-code-chip]')).toHaveLength(0)
    expect(view.find('[data-diag-frequent]').exists()).toBe(false)
    setLocale('en')
    await nextTick()
    expect(view.get('[data-diag-errors]').text()).toContain('No warning or error codes')
  })
})

describe('event table and trace timeline', () => {
  it('renders localized times, levels, codes, summaries, durations and trace operations', async () => {
    const ts1 = '2026-12-28T12:34:56.789Z'
    const ts2 = '2026-12-28T12:35:00.000Z'
    const response = baseResponse()
    response.result.items = [
      makeEvent({
        ts: ts1, trace_id: traceA, component: 'api', event: 'api.request', level: 'INFO',
        code: '', duration_ms: 12, method: 'GET', route: '/api/studio/records', http_status: 200,
        message: 'RAW_SECRET_MESSAGE', body: 'raw event body',
      }),
      makeEvent({
        ts: ts2, trace_id: traceB, component: 'worker', event: 'worker.error', level: 'ERROR',
        code: 'WORKER_FAILED', worker: 'runner', resource: 'jobs', action: 'start',
        operation: 'tick', status: 'failed', raw: 'RAW_WORKER_TEXT',
      }),
      makeEvent({
        ts: ts2, trace_id: '', component: 'model', event: 'model.result', level: 'WARN',
        code: 'MODEL_REFUSED', duration_ms: 0, provider: 'CODEBUDDY', model: 'GPT-5.6',
        result_kind: 'refused', result_type: 'question', result_fields: ['lookback', 'window'],
        message: 'never show assistant text',
      }),
    ]
    response.result.total = 3
    mockResponse(response)
    const view = await openPanelWithForm()

    const rows = view.findAll('[data-diag-row]')
    expect(rows).toHaveLength(3)

    const first = rows[0]
    const time = first.get('time')
    expect(time.attributes('title')).toBe(ts1)
    expect(time.attributes('datetime')).toBe(ts1)
    expect(time.text()).toBe(new Date(ts1).toLocaleString('zh-CN'))
    expect(first.text()).toContain('INFO')
    expect(first.text()).toContain('api')
    expect(first.text()).toContain('api.request')
    expect(first.findAll('td')[4].text()).toBe('—')
    expect(first.text()).toContain('GET · /api/studio/records · 200')
    expect(first.text()).toContain('12 ms')
    expect(first.text()).not.toContain('RAW_SECRET_MESSAGE')
    expect(first.text()).not.toContain('raw event body')
    expect(first.get('.trace-id').text()).toBe(traceA)
    expect(first.find('[data-diag-copy]').exists()).toBe(true)
    expect(first.find('[data-diag-trace-open]').exists()).toBe(true)

    const second = rows[1]
    expect(second.text()).toContain('ERROR')
    expect(second.text()).toContain('WORKER_FAILED')
    expect(second.text()).toContain('runner · jobs · start · tick · failed')
    expect(second.findAll('td')[6].text()).toBe('—')
    expect(second.text()).not.toContain('RAW_WORKER_TEXT')

    const third = rows[2]
    expect(third.text()).toContain('WARN')
    expect(third.text()).toContain('MODEL_REFUSED')
    expect(third.text()).toContain('0 ms')
    expect(third.text()).toContain('CODEBUDDY · GPT-5.6 · refused · question · result_fields: lookback, window')
    expect(third.text()).not.toContain('never show assistant text')
    expect(third.findAll('td')[7].text()).toBe('—')
    expect(third.find('[data-diag-copy]').exists()).toBe(false)
    expect(third.find('[data-diag-trace-open]').exists()).toBe(false)

    setLocale('en')
    await nextTick()
    expect(view.findAll('[data-diag-row]')[0].get('time').text()).toBe(new Date(ts1).toLocaleString('en'))
  })

  it('renders hostile strings as text, never as markup or executable script', async () => {
    const hostile = '<img src=x onerror="window.__pwned=1"><script>window.__pwned=1</script>'
    const response = baseResponse()
    response.result.items = [
      makeEvent({
        component: hostile, event: hostile, code: hostile, trace_id: hostile,
        method: 'POST', route: hostile, http_status: 500,
      }),
    ]
    response.result.total = 1
    mockResponse(response)
    const view = await openPanelWithForm()

    expect(view.find('img').exists()).toBe(false)
    expect(view.find('script').exists()).toBe(false)
    expect((window as unknown as Record<string, unknown>).__pwned).toBeUndefined()
    expect(view.text()).toContain('<img src=x onerror="window.__pwned=1">')
    expect(view.text()).toContain('<script>window.__pwned=1</script>')
  })

  it('wraps the table in a scroll container and keeps long route and trace identifiers intact', async () => {
    const longRoute = '/' + Array.from({ length: 20 }, (_, i) => `segment${i}`).join('/')
    const response = baseResponse()
    response.result.items = [
      makeEvent({
        trace_id: traceA, method: 'GET', route: longRoute, http_status: 200,
      }),
    ]
    response.result.total = 1
    mockResponse(response)
    const view = await openPanelWithForm()

    const wrap = view.get('.diag-table-wrap')
    expect(wrap.classes()).toContain('scroll')
    expect(wrap.classes()).toContain('diag-table-wrap')
    expect(wrap.attributes('style')).toBeUndefined()
    expect(wrap.get('table').attributes('data-diag-table')).toBeDefined()
    const summary = view.get('[data-diag-row] .summary-cell')
    expect(summary.text()).toContain(longRoute)
    expect(summary.classes()).toContain('summary-cell')
    expect(summary.attributes('style')).toBeUndefined()
    const trace = view.get('[data-diag-row] .trace-id')
    expect(trace.text()).toBe(traceA)
    expect(trace.classes()).toContain('trace-id')
    expect(trace.attributes('style')).toBeUndefined()
    expect(view.html()).not.toContain('style="')
    expect(view.html()).not.toMatch(/:style=/)
  })

  it('opens a trace timeline from a row, preserves chronological order and shows truncation', async () => {
    const initial = baseResponse()
    initial.result.items = [makeEvent({ trace_id: traceA })]
    initial.result.total = 1
    mockResponse(initial)
    const view = await openPanelWithForm()
    expect(view.find('section[data-diag-timeline]').exists()).toBe(false)

    const traced = baseResponse()
    traced.filters.trace_id = traceA
    traced.result.items = [makeEvent({ trace_id: traceA })]
    traced.result.total = 1
    traced.trace = {
      trace_id: traceA,
      count: 201,
      truncated: true,
      components: ['browser', 'api', 'model'],
      events: [
        makeEvent({
          ts: '2026-12-28T12:00:00.000Z', trace_id: traceA, component: 'browser',
          event: 'browser.page', level: 'INFO', code: '', duration_ms: 8,
          page: 'records', action: 'open', status: 'ready',
        }),
        makeEvent({
          ts: '2026-12-28T12:00:01.000Z', trace_id: traceA, component: 'model',
          event: 'model.result', level: 'ERROR', code: 'MODEL_FAILED', duration_ms: 120,
          provider: 'LOCAL', model: 'Claude-Sonnet-5', result_kind: 'failure',
          result_type: 'patch', result_fields: ['window'],
        }),
      ],
    }
    mockResponse(traced)
    const before = vi.mocked(get).mock.calls.length
    await view.get('[data-diag-trace-open]').trigger('click')
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(before + 1)
    const url = requestUrl()
    expect(url.searchParams.get('trace_id')).toBe(traceA)
    expect(url.searchParams.get('offset')).toBe('0')
    expect((view.get('input[data-diag-trace]').element as HTMLInputElement).value).toBe(traceA)

    const timeline = view.get('section[data-diag-timeline]')
    expect(timeline.element.compareDocumentPosition(view.get('[data-diag-overview]').element)
      & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(timeline.attributes('data-diag-trace')).toBeUndefined()
    expect(view.get('input[data-diag-trace]').attributes('data-diag-trace')).toBeDefined()
    expect(timeline.text()).toContain(traceA)
    expect(timeline.text()).toContain('201')
    const stages = timeline.get('[data-diag-trace-components]')
    expect(stages.attributes('aria-label')).toBe('组件阶段')
    expect(stages.findAll('[data-diag-trace-component]').map(node => node.text())).toEqual(['browser', 'api', 'model'])
    expect(stages.text().replace(/\s+/g, ' ')).toContain('browser → api → model')
    expect(stages.get('[data-diag-trace-component]').attributes('aria-label')).toBe('组件：browser')
    const events = timeline.findAll('[data-diag-trace-event]')
    expect(events).toHaveLength(2)
    expect(events[0].text()).toContain('browser')
    expect(events[0].text()).toContain('browser.page')
    expect(events[0].text()).toContain('INFO')
    expect(events[0].text()).toContain('—')
    expect(events[0].text()).toContain('8 ms')
    expect(events[0].text()).toContain('records · open · ready')
    expect(events[1].text()).toContain('model')
    expect(events[1].text()).toContain('model.result')
    expect(events[1].text()).toContain('ERROR')
    expect(events[1].text()).toContain('MODEL_FAILED')
    expect(events[1].text()).toContain('120 ms')
    expect(events[1].text()).toContain('LOCAL · Claude-Sonnet-5 · failure · patch · result_fields: window')
    expect(timeline.text().indexOf('browser.page')).toBeLessThan(timeline.text().indexOf('model.result'))
    const truncated = view.get('[data-diag-trace-truncated]')
    expect(truncated.text()).toContain('更多')
    expect(truncated.text()).toContain('200')

    setLocale('en')
    await nextTick()
    expect(view.get('[data-diag-trace-truncated]').text()).toContain('more')
    expect(view.get('[data-diag-trace-components]').attributes('aria-label')).toBe('Component stages')
    expect(view.get('[data-diag-trace-components]').findAll('[data-diag-trace-component]').map(node => node.text()))
      .toEqual(['browser', 'api', 'model'])
    expect(view.get('[data-diag-trace-components]').text().replace(/\s+/g, ' ')).toContain('browser → api → model')
    expect(view.get('[data-diag-trace-component]').attributes('aria-label')).toBe('Component: browser')
  })

  it('does not show a truncation notice when the trace is complete', async () => {
    const initial = baseResponse()
    initial.result.items = [makeEvent({ trace_id: traceA })]
    initial.result.total = 1
    initial.trace = {
      trace_id: traceA,
      count: 1,
      truncated: false,
      components: ['api'],
      events: [makeEvent({ trace_id: traceA })],
    }
    mockResponse(initial)
    const view = await openPanelWithForm()
    expect(view.find('section[data-diag-timeline]').exists()).toBe(true)
    expect(view.find('[data-diag-trace-truncated]').exists()).toBe(false)
    expect(view.findAll('[data-diag-trace-event]')).toHaveLength(1)
  })

  it('omits the component stage chain when trace.components is empty', async () => {
    const initial = baseResponse()
    initial.result.items = [makeEvent({ trace_id: traceA })]
    initial.result.total = 1
    initial.trace = {
      trace_id: traceA,
      count: 1,
      truncated: false,
      components: [],
      events: [makeEvent({ trace_id: traceA })],
    }
    mockResponse(initial)
    const view = await openPanelWithForm()
    expect(view.find('section[data-diag-timeline]').exists()).toBe(true)
    expect(view.find('[data-diag-trace-components]').exists()).toBe(false)
    expect(view.findAll('[data-diag-trace-event]')).toHaveLength(1)
  })

  it('opens the trace filter when the trace identifier itself is clicked', async () => {
    const initial = baseResponse()
    initial.result.items = [makeEvent({ trace_id: traceA })]
    initial.result.total = 1
    mockResponse(initial)
    const view = await openPanelWithForm()
    const before = vi.mocked(get).mock.calls.length
    await view.get('[data-diag-trace-id]').trigger('click')
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(before + 1)
    expect(requestUrl().searchParams.get('trace_id')).toBe(traceA)
    expect(requestUrl().searchParams.get('offset')).toBe('0')
    expect((view.get('input[data-diag-trace]').element as HTMLInputElement).value).toBe(traceA)
  })

  it('copies full trace ids and shows success, failure and unavailable feedback', async () => {
    const response = baseResponse()
    response.result.items = [makeEvent({ trace_id: traceA })]
    response.result.total = 1
    mockResponse(response)
    const view = await openPanelWithForm()

    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true, writable: true })
    await view.get('[data-diag-copy]').trigger('click')
    await flushPromises()
    expect(writeText).toHaveBeenCalledWith(traceA)
    expect(view.get('[data-diag-copy-status]').text()).toBe('已复制')
    expect(view.get('[data-diag-copy]').text()).toContain('已复制')
    expect(vi.mocked(get)).toHaveBeenCalledTimes(1)
    setLocale('en')
    await nextTick()
    expect(view.get('[data-diag-copy-status]').text()).toBe('Copied')
    expect(view.get('[data-diag-copy]').text()).toContain('Copied')

    writeText.mockRejectedValueOnce(new Error('denied'))
    await view.get('[data-diag-copy]').trigger('click')
    await flushPromises()
    expect(view.get('[data-diag-copy-status]').text()).toBe('Copy failed')
    expect(view.get('[data-diag-copy-status]').classes()).toContain('negative')
    setLocale('zh-CN')
    await nextTick()
    expect(view.get('[data-diag-copy-status]').text()).toBe('复制失败')
    expect(view.get('[data-diag-copy]').text()).toBe('复制')

    Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true, writable: true })
    await view.get('[data-diag-copy]').trigger('click')
    await flushPromises()
    expect(view.get('[data-diag-copy-status]').text()).toBe('复制不可用')
    setLocale('en')
    await nextTick()
    expect(view.get('[data-diag-copy-status]').text()).toBe('Copy unavailable')
  })
})

describe('component source and router independence', () => {
  const source = readFileSync('src/diagnostics/DiagnosticsPanel.vue', 'utf8')

  it('keeps all styling in scoped classes with no inline style attributes', () => {
    expect(source).not.toContain('style="')
    expect(source).not.toMatch(/:style\s*=/)
    expect(source).toContain('.diag-table-wrap')
    expect(source).toMatch(/overflow-x:\s*auto/)
    expect(source).toContain('.summary-cell')
    expect(source).toMatch(/overflow-wrap:\s*anywhere/)
  })

  it('does not depend on router injection and mounts without router warnings', async () => {
    expect(source).not.toMatch(/useRoute|useRouter/)
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    mockResponse(baseResponse())
    const view = await mountPanel()
    expect(view.find('[data-diag-form]').exists()).toBe(true)
    expect(warn.mock.calls.flat().map(String).join(' ')).not.toMatch(/injection|router/i)
    warn.mockRestore()
  })
})

describe('trace id prop navigation and scrolling', () => {
  it('mounts with a valid initial trace id in the single initial request and scrolls once', async () => {
    mockResponse(baseResponse())
    const view = await mountPanel({ traceId: traceA })
    expect(view.find('[data-diag-form]').exists()).toBe(true)
    expect(vi.mocked(get)).toHaveBeenCalledTimes(1)
    const url = requestUrl()
    expect(url.searchParams.get('trace_id')).toBe(traceA)
    expect(url.searchParams.get('offset')).toBe('0')
    expect(url.searchParams.get('limit')).toBe('50')
    expect((view.get('input[data-diag-trace]').element as HTMLInputElement).value).toBe(traceA)
    expect(scrollSpy).toHaveBeenCalledTimes(1)
    expect(scrollSpy).toHaveBeenCalledWith({ behavior: 'smooth', block: 'start' })
  })

  it('ignores empty and malformed initial trace props without scrolling', async () => {
    for (const traceId of ['', 'not-hex', 'A'.repeat(32), 'a'.repeat(31), ` ${traceA} `]) {
      vi.mocked(get).mockReset().mockResolvedValue(baseResponse() as never)
      scrollSpy.mockClear()
      const view = await mountPanel({ traceId })
      expect(view.find('[data-diag-form]').exists()).toBe(true)
      expect(vi.mocked(get)).toHaveBeenCalledTimes(1)
      expect(requestUrl().searchParams.has('trace_id')).toBe(false)
      expect((view.get('input[data-diag-trace]').element as HTMLInputElement).value).toBe('')
      expect(scrollSpy).not.toHaveBeenCalled()
      view.unmount()
    }
  })

  it('applies prop A to B once, resets offset, keeps applied filters and scrolls', async () => {
    const response = baseResponse()
    response.result.items = [makeEvent()]
    response.result.total = 51
    response.result.has_more = true
    mockResponse(response)
    const view = await mountPanel({ traceId: traceA })
    expect(vi.mocked(get)).toHaveBeenCalledTimes(1)
    expect(scrollSpy).toHaveBeenCalledTimes(1)

    await view.get('[data-diag-code]').setValue('MODEL_FAILED')
    await view.get('[data-diag-submit]').trigger('click')
    await flushPromises()
    await view.get('[data-diag-next]').trigger('click')
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(3)
    expect(requestUrl().searchParams.get('offset')).toBe('50')
    expect(scrollSpy).toHaveBeenCalledTimes(1)

    await view.setProps({ traceId: traceB })
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(4)
    const url = requestUrl()
    expect(url.searchParams.get('trace_id')).toBe(traceB)
    expect(url.searchParams.get('code')).toBe('MODEL_FAILED')
    expect(url.searchParams.get('offset')).toBe('0')
    expect((view.get('input[data-diag-trace]').element as HTMLInputElement).value).toBe(traceB)
    expect(scrollSpy).toHaveBeenCalledTimes(2)
    expect(scrollSpy).toHaveBeenLastCalledWith({ behavior: 'smooth', block: 'start' })
  })

  it('does not query or scroll when the prop repeats the applied trace id or becomes invalid', async () => {
    mockResponse(baseResponse())
    const view = await mountPanel({ traceId: traceA })
    expect(vi.mocked(get)).toHaveBeenCalledTimes(1)
    expect(scrollSpy).toHaveBeenCalledTimes(1)

    await view.setProps({ traceId: traceA })
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(1)
    expect(scrollSpy).toHaveBeenCalledTimes(1)

    await view.setProps({ traceId: traceB })
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(2)
    expect(scrollSpy).toHaveBeenCalledTimes(2)

    await view.setProps({ traceId: '' })
    await flushPromises()
    await view.setProps({ traceId: 'INVALID' })
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(2)
    expect(scrollSpy).toHaveBeenCalledTimes(2)
    expect((view.get('input[data-diag-trace]').element as HTMLInputElement).value).toBe(traceB)
    await view.get('[data-diag-refresh]').trigger('click')
    await flushPromises()
    expect(requestUrl().searchParams.get('trace_id')).toBe(traceB)
  })

  it('never scrolls on submit, reset, refresh, paging, code chips, trace open or copy', async () => {
    const response = baseResponse()
    response.result.items = [makeEvent({ trace_id: traceA })]
    response.result.total = 51
    response.result.has_more = true
    response.errors.top = [{ code: 'MODEL_FAILED', count: 4, last_ts: '2026-12-28T11:22:33.000Z' }]
    mockResponse(response)
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true, writable: true })
    const view = await mountPanel()
    expect(scrollSpy).not.toHaveBeenCalled()

    await view.get('[data-diag-code]').setValue('MODEL_FAILED')
    await view.get('[data-diag-submit]').trigger('click')
    await flushPromises()
    await view.get('[data-diag-refresh]').trigger('click')
    await flushPromises()
    await view.get('[data-diag-next]').trigger('click')
    await flushPromises()
    await view.get('[data-diag-code-chip]').trigger('click')
    await flushPromises()
    await view.get('[data-diag-trace-open]').trigger('click')
    await flushPromises()
    await view.get('[data-diag-copy]').trigger('click')
    await flushPromises()
    await view.get('[data-diag-reset]').trigger('click')
    await flushPromises()
    expect(scrollSpy).not.toHaveBeenCalled()
  })

  it('stays safe when scrollIntoView is unavailable or throws', async () => {
    scrollSpy.mockImplementation(() => { throw new Error('scroll blocked') })
    mockResponse(baseResponse())
    const view = await mountPanel({ traceId: traceA })
    expect(view.find('[data-diag-form]').exists()).toBe(true)
    expect(vi.mocked(get)).toHaveBeenCalledTimes(1)
    expect((view.get('input[data-diag-trace]').element as HTMLInputElement).value).toBe(traceA)

    const descriptor = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollIntoView')
    delete (Element.prototype as unknown as Record<string, unknown>).scrollIntoView
    try {
      const second = await mountPanel({ traceId: traceB })
      expect(second.find('[data-diag-form]').exists()).toBe(true)
      expect(vi.mocked(get)).toHaveBeenCalledTimes(2)
    } finally {
      if (descriptor) Object.defineProperty(Element.prototype, 'scrollIntoView', descriptor)
    }
  })
})

describe('localization and accessibility', () => {
  it('switches all labels between Chinese and English without issuing new requests', async () => {
    const response = baseResponse()
    response.result.items = [makeEvent({ trace_id: traceA })]
    response.result.total = 1
    response.errors.top = [{ code: 'MODEL_FAILED', count: 4, last_ts: '2026-12-28T11:22:33.000Z' }]
    response.errors.frequent = ['MODEL_FAILED']
    mockResponse(response)
    const view = await openPanelWithForm()
    expect(view.text()).toContain('应用日志与诊断')
    expect(view.text()).toContain('错误码')
    expect(view.get('thead').text()).toContain('结果摘要')
    expect(view.get('[data-diag-trace-open]').text()).toContain('查看追踪')
    expect(view.get('[data-diag-copy]').text()).toContain('复制')
    expect(view.get('[data-diag-prev]').text()).toContain('上一页')
    expect(view.get('[data-diag-refresh]').text()).toContain('刷新诊断')

    setLocale('en')
    await nextTick()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(1)
    expect(view.text()).toContain('Application logs & diagnostics')
    expect(view.text()).toContain('Read-only')
    expect(view.text()).toContain('current run')
    expect(view.text()).toContain('7-day')
    expect(view.text()).toContain('100MB')
    expect(view.get('[data-diag-refresh]').text()).toContain('Refresh diagnostics')
    expect(view.get('[data-diag-submit]').text()).toContain('Search')
    expect(view.get('[data-diag-reset]').text()).toContain('Reset')
    expect(view.get('thead').text()).toContain('Result summary')
    expect(view.get('[data-diag-trace-open]').text()).toContain('View trace')
    expect(view.get('[data-diag-copy]').text()).toContain('Copy')
    expect(view.get('[data-diag-prev]').text()).toContain('Previous')
    expect(view.get('[data-diag-next]').text()).toContain('Next')
    expect(view.get('[data-stat="matched"]').text()).toContain('Matched events')
    expect(view.get('[data-metric="cost_usd"]').text()).toContain('Cost')
    expect(view.get('[data-diag-errors]').text()).toContain('Error summary')
    expect(view.get('[data-diag-models]').text()).toContain('Model analysis')
    expect(view.get('[data-diag-code]').attributes('aria-label')).toBe('Error code')
  })

  it('provides labels for every control, type=button on all buttons, and scrollable table wrapper', async () => {
    const response = baseResponse()
    response.result.items = [makeEvent()]
    response.result.total = 1
    mockResponse(response)
    const view = await openPanelWithForm()

    const controls = view.findAll('input, select')
    expect(controls.length).toBeGreaterThanOrEqual(7)
    for (const control of controls) {
      expect((control.attributes('aria-label') ?? '').length).toBeGreaterThan(0)
    }
    const buttons = view.findAll('button')
    expect(buttons.length).toBeGreaterThan(5)
    for (const button of buttons) {
      expect(button.attributes('type')).toBe('button')
    }
    for (const attr of [
      'data-diag-form', 'data-diag-code', 'data-diag-trace', 'data-diag-level',
      'data-diag-component', 'data-diag-since', 'data-diag-layer', 'data-diag-status',
      'data-diag-submit', 'data-diag-reset', 'data-diag-refresh', 'data-diag-table',
      'data-diag-row', 'data-diag-copy', 'data-diag-trace-open', 'data-diag-prev',
      'data-diag-next', 'data-diag-code-chip',
    ]) {
      if (attr === 'data-diag-code-chip') {
        expect(view.find(`[${attr}]`).exists()).toBe(false)
      } else {
        expect(view.find(`[${attr}]`).exists()).toBe(true)
      }
    }
  })
})
