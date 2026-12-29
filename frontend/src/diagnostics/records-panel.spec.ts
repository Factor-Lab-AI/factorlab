// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent } from 'vue'
import Records from '../Records.vue'
import { get } from '../api'
import { closeHelp } from '../studio/guide'
import { setLocale } from '../studio/i18n'
import type { DiagnosticsResponse } from './types'

vi.mock('../api', () => ({ get: vi.fn() }))
enableAutoUnmount(afterEach)

const traceA = 'a'.repeat(32)
const traceB = 'b'.repeat(32)
const LONG_COMMAND = 'jobs-start-' + '0123456789'.repeat(5)
const receipts = [
  {
    seq: 1, actor: 'owner', action: 'start', resource: 'jobs', object_id: 'run-1',
    command_id: LONG_COMMAND, request_sha: 'a'.repeat(64), at: '2026-12-28T10:00:00Z',
  },
  {
    seq: 2, actor: 'owner', action: 'save', resource: 'profiles', object_id: 'p1',
    command_id: 'cmd-m', request_sha: 'b'.repeat(64), at: '2026-12-28T10:01:00Z',
  },
  {
    seq: 3, actor: 'owner', action: 'generate', resource: 'assistant', object_id: 'draft-1',
    command_id: 'cmd-assistant', request_sha: 'c'.repeat(64), at: '2026-12-28T10:02:00Z',
  },
]

function diagnosticsResponse(): DiagnosticsResponse {
  return {
    v: 1,
    generated_at: '2026-12-28T12:34:56.789Z',
    partial: false,
    partial_reason: '',
    filters: {
      level: '', component: '', code: '', trace_id: '', run_id: '',
      since: '', layer: '', status: '', limit: 50, offset: 0,
    },
    result: {
      items: [{
        v: 1, ts: '2026-12-28T12:34:56.789Z', trace_id: 'a'.repeat(32),
        component: 'api', event: 'api.request', level: 'INFO', code: '', duration_ms: 12,
        method: 'GET', route: '/api/studio/records', http_status: 200,
      }],
      total: 1, limit: 50, offset: 0, has_more: false,
    },
    summary: {
      scanned_segments: 1, skipped_segments: 0, scanned_bytes: 100, scanned_events: 1,
      matched_events: 1, corrupt_lines: 0, ignored_files: 0,
      by_level: { INFO: 1, WARN: 0, ERROR: 0 },
      by_component: { cli: 0, server: 0, api: 1, worker: 0, model: 0, browser: 0 },
    },
    errors: { top: [], frequent: [], threshold: 3 },
    models: {
      starts: 0, total: 0,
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
      status: 'ok', write_failures: 0, last_write_error: '', last_failure_ts: '',
      managed_segments: 1, managed_bytes: 100, oldest_segment_ts: '', newest_segment_ts: '',
      max_bytes: 100000000, retention_days: 7, max_segment_bytes: 5000000, max_line_bytes: 16384,
    },
  }
}

let diagnosticsPayload: unknown = diagnosticsResponse()
let receiptsPayload: unknown = receipts
let scrollSpy: ReturnType<typeof vi.fn>
let originalScrollIntoView: PropertyDescriptor | undefined

function installGetMock() {
  vi.mocked(get).mockReset().mockImplementation(async path => {
    const url = new URL(path, 'https://fixture.invalid')
    if (url.pathname === '/api/studio/records') return receiptsPayload as never
    if (url.pathname === '/api/studio/diagnostics') return diagnosticsPayload as never
    return [] as never
  })
}

beforeEach(() => {
  setLocale('zh-CN')
  diagnosticsPayload = diagnosticsResponse()
  receiptsPayload = receipts
  installGetMock()
  originalScrollIntoView = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollIntoView')
  scrollSpy = vi.fn()
  Object.defineProperty(Element.prototype, 'scrollIntoView', {
    configurable: true, writable: true, value: scrollSpy,
  })
})

afterEach(() => {
  closeHelp()
  setLocale('zh-CN')
  if (originalScrollIntoView) Object.defineProperty(Element.prototype, 'scrollIntoView', originalScrollIntoView)
  else delete (Element.prototype as unknown as Record<string, unknown>).scrollIntoView
})

function countCalls(pathname: string): number {
  return vi.mocked(get).mock.calls.filter(([path]) => String(path).startsWith(pathname)).length
}

async function openRecordsRoute(initial = '/records') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: ['/', '/research', '/books', '/records', '/settings'].map(path => ({
      path, component: defineComponent({ template: '<div/>' }),
    })),
  })
  await router.push(initial)
  await router.isReady()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const view = mount(Records, { global: { plugins: [router, [VueQueryPlugin, { queryClient: client }]] } })
  await flushPromises()
  await flushPromises()
  return { view, router }
}

async function openRecords(): Promise<VueWrapper> {
  return (await openRecordsRoute()).view
}

function diagnosticsUrl(): URL {
  const calls = vi.mocked(get).mock.calls.filter(([path]) => String(path).startsWith('/api/studio/diagnostics'))
  const entry = calls[calls.length - 1]
  return new URL(String(entry?.[0]), 'https://fixture.invalid')
}

function receiptRows(view: VueWrapper) {
  return view.findAll('tbody tr').filter(row => !row.element.closest('[data-diag-table]'))
}

describe('Records page with diagnostics panel', () => {
  it('keeps receipt filtering and long command ids while rendering both sections', async () => {
    const view = await openRecords()
    expect(countCalls('/api/studio/records')).toBe(1)
    expect(countCalls('/api/studio/diagnostics')).toBe(1)
    expect(view.text()).toContain('最近 200 条操作回执')
    expect(view.text()).toContain('应用日志与诊断')
    expect(view.find('[data-diagnostics]').exists()).toBe(true)
    expect(view.find('[data-diag-table]').exists()).toBe(true)

    const rows = receiptRows(view)
    expect(rows).toHaveLength(3)
    const longCell = rows[0].findAll('td')[5]
    expect(longCell.find('summary').exists()).toBe(true)
    expect(longCell.get('summary').text().length).toBeLessThan(25)
    expect(longCell.get('code').text()).toBe(LONG_COMMAND)

    const diagnosticsRow = view.get('[data-diag-row]')
    expect(diagnosticsRow.text()).toContain('GET · /api/studio/records · 200')
    expect(diagnosticsRow.text()).toContain('12 ms')

    await view.get('[data-log-filter]').setValue('CMD-ASSISTANT')
    expect(receiptRows(view)).toHaveLength(1)
    expect(receiptRows(view)[0].text()).toContain('对话助手 · 生成草稿')
    await view.get('[data-log-filter]').setValue('')
    await view.get('[data-log-kind="settings"]').trigger('click')
    expect(receiptRows(view)).toHaveLength(1)
    expect(receiptRows(view)[0].text()).toContain('cmd-m')
    await view.get('[data-log-kind="research"]').trigger('click')
    expect(receiptRows(view)).toHaveLength(1)
    expect(receiptRows(view)[0].text()).toContain(LONG_COMMAND)

    const receiptsBefore = countCalls('/api/studio/records')
    const diagnosticsBefore = countCalls('/api/studio/diagnostics')
    await view.get('[data-diag-refresh]').trigger('click')
    await flushPromises()
    expect(countCalls('/api/studio/diagnostics')).toBe(diagnosticsBefore + 1)
    expect(countCalls('/api/studio/records')).toBe(receiptsBefore)
    expect(receiptRows(view)).toHaveLength(1)
  })

  it('keeps receipts working when diagnostics returns malformed []', async () => {
    diagnosticsPayload = []
    const view = await openRecords()

    expect(vi.mocked(get)).toHaveBeenCalledTimes(2)
    expect(receiptRows(view)).toHaveLength(3)
    expect(view.findAll('tbody')).toHaveLength(1)
    expect(view.findAll('[data-diag-row]')).toHaveLength(0)
    expect(view.find('[data-diag-table]').exists()).toBe(false)
    const alert = view.get('[data-diag-error]')
    expect(alert.attributes('role')).toBe('alert')
    expect(alert.text()).toContain('响应格式无效')
    expect(alert.text()).not.toContain('[]')

    await view.get('[data-log-filter]').setValue('cmd-m')
    expect(receiptRows(view)).toHaveLength(1)
    expect(receiptRows(view)[0].text()).toContain('cmd-m')
    await view.get('[data-log-filter]').setValue('')
    await view.get('[data-log-kind="settings"]').trigger('click')
    expect(receiptRows(view)).toHaveLength(1)
    expect(receiptRows(view)[0].text()).toContain('模型 · 保存')

    await view.get('[data-diag-refresh]').trigger('click')
    await flushPromises()
    expect(vi.mocked(get)).toHaveBeenCalledTimes(3)
    expect(receiptRows(view)).toHaveLength(1)
    expect(receiptRows(view)[0].text()).toContain('cmd-m')
    expect(view.get('[data-diag-error]').text()).toContain('响应格式无效')
  })

  it('opens a valid trace_id deep link with one diagnostics request and scrolls the panel', async () => {
    const { view } = await openRecordsRoute(`/records?trace_id=${traceA}`)
    expect(countCalls('/api/studio/records')).toBe(1)
    expect(countCalls('/api/studio/diagnostics')).toBe(1)
    const url = diagnosticsUrl()
    expect(url.searchParams.get('trace_id')).toBe(traceA)
    expect(url.searchParams.get('offset')).toBe('0')
    expect((view.get('input[data-diag-trace]').element as HTMLInputElement).value).toBe(traceA)
    expect(receiptRows(view)).toHaveLength(3)
    expect(view.find('[data-diagnostics]').exists()).toBe(true)
    expect(view.find('[data-diag-table]').exists()).toBe(true)
    expect(scrollSpy).toHaveBeenCalledTimes(1)
    expect(scrollSpy).toHaveBeenCalledWith({ behavior: 'smooth', block: 'start' })
  })

  it('reacts to trace_id query changes A to B without refetching receipts and ignores invalid values', async () => {
    const { view, router } = await openRecordsRoute(`/records?trace_id=${traceA}`)
    expect(countCalls('/api/studio/diagnostics')).toBe(1)
    expect(scrollSpy).toHaveBeenCalledTimes(1)

    await router.push(`/records?trace_id=${traceB}`)
    await flushPromises()
    await flushPromises()
    expect(countCalls('/api/studio/diagnostics')).toBe(2)
    expect(countCalls('/api/studio/records')).toBe(1)
    expect(diagnosticsUrl().searchParams.get('trace_id')).toBe(traceB)
    expect(diagnosticsUrl().searchParams.get('offset')).toBe('0')
    expect((view.get('input[data-diag-trace]').element as HTMLInputElement).value).toBe(traceB)
    expect(scrollSpy).toHaveBeenCalledTimes(2)
    expect(scrollSpy).toHaveBeenLastCalledWith({ behavior: 'smooth', block: 'start' })
    expect(receiptRows(view)).toHaveLength(3)

    await router.push('/records?trace_id=INVALID')
    await flushPromises()
    await flushPromises()
    expect(countCalls('/api/studio/diagnostics')).toBe(2)
    expect(scrollSpy).toHaveBeenCalledTimes(2)
    expect((view.get('input[data-diag-trace]').element as HTMLInputElement).value).toBe(traceB)

    await router.push('/records?trace_id=')
    await flushPromises()
    await flushPromises()
    expect(countCalls('/api/studio/diagnostics')).toBe(2)
    expect(scrollSpy).toHaveBeenCalledTimes(2)
    expect((view.get('input[data-diag-trace]').element as HTMLInputElement).value).toBe(traceB)
  })

  it('ignores invalid and non-string trace_id query values on initial load', async () => {
    const paths = [
      '/records',
      '/records?trace_id=INVALID',
      `/records?trace_id=${'A'.repeat(32)}`,
      `/records?trace_id=${traceA}&trace_id=${traceB}`,
    ]
    for (const path of paths) {
      installGetMock()
      scrollSpy.mockClear()
      const { view } = await openRecordsRoute(path)
      expect(countCalls('/api/studio/records')).toBe(1)
      expect(countCalls('/api/studio/diagnostics')).toBe(1)
      expect(diagnosticsUrl().searchParams.has('trace_id')).toBe(false)
      expect((view.get('input[data-diag-trace]').element as HTMLInputElement).value).toBe('')
      expect(scrollSpy).not.toHaveBeenCalled()
      expect(receiptRows(view)).toHaveLength(3)
      view.unmount()
    }
  })

  it('labels production and preference receipts in both languages and keeps them searchable', async () => {
    receiptsPayload = [
      {
        seq: 1, actor: 'owner', action: 'hypotheses', resource: 'production', object_id: 'o1',
        command_id: 'cmd-prod', request_sha: 'a'.repeat(64), at: '2026-12-28T10:00:00Z',
      },
      {
        seq: 2, actor: 'owner', action: 'save_source', resource: 'preferences', object_id: 'o2',
        command_id: 'cmd-src', request_sha: 'b'.repeat(64), at: '2026-12-28T10:01:00Z',
      },
      {
        seq: 3, actor: 'owner', action: 'restore', resource: 'chat', object_id: 'o3',
        command_id: 'cmd-chat', request_sha: 'c'.repeat(64), at: '2026-12-28T10:02:00Z',
      },
    ]
    const { view } = await openRecordsRoute()
    expect(receiptRows(view)).toHaveLength(3)
    let texts = receiptRows(view).map(row => row.text())
    expect(texts[0]).toContain('数据生产 · 假设生成')
    expect(texts[1]).toContain('项目偏好 · 保存数据源')
    expect(texts[2]).toContain('保存对话选择 · 恢复偏好')

    await view.get('[data-log-filter]').setValue('数据生产')
    expect(receiptRows(view)).toHaveLength(1)
    expect(receiptRows(view)[0].text()).toContain('cmd-prod')
    await view.get('[data-log-filter]').setValue('保存数据源')
    expect(receiptRows(view)).toHaveLength(1)
    expect(receiptRows(view)[0].text()).toContain('cmd-src')
    await view.get('[data-log-filter]').setValue('恢复偏好')
    expect(receiptRows(view)).toHaveLength(1)
    expect(receiptRows(view)[0].text()).toContain('cmd-chat')
    await view.get('[data-log-filter]').setValue('')

    setLocale('en')
    await flushPromises()
    texts = receiptRows(view).map(row => row.text())
    expect(texts[0]).toContain('Data production · Hypothesis generation')
    expect(texts[1]).toContain('Project preferences · Save data source')
    expect(texts[2]).toContain('Save chat choices · Restore preferences')
    await view.get('[data-log-filter]').setValue('Data production')
    expect(receiptRows(view)).toHaveLength(1)
    expect(receiptRows(view)[0].text()).toContain('cmd-prod')
    await view.get('[data-log-filter]').setValue('Save data source')
    expect(receiptRows(view)).toHaveLength(1)
    expect(receiptRows(view)[0].text()).toContain('cmd-src')
  })
})
