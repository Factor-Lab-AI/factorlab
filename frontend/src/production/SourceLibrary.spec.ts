// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent, nextTick } from 'vue'
import SourceLibrary from './SourceLibrary.vue'
import { command, get } from '../api'
import { setLocale } from '../studio/i18n'
import type { SavedSource } from './types'
import type { CollectorSummary, LegacyCollectorPreview } from './collector-types'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn() }))
enableAutoUnmount(afterEach)

const PIN_A = 'a'.repeat(64)
const PIN_B = 'b'.repeat(64)
const SHA = 'c'.repeat(64)
const SHA_B = 'd'.repeat(64)
const DRAFT = 'e'.repeat(64)
const REVISION = 5
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
const LEGACY_PATH = `/api/studio/production/sources/${PIN_A}`
const LEGACY_SCRIPT = [
  'def collect():',
  '    # <img src=x onerror="window.__collectorXss=1">',
  '    return [{"day": "2025-01-02", "close": 1.5}]',
  '',
].join('\n')
const CONVERTED_SCRIPT = 'def collect():\n    return [{"day": "2025-01-02", "close": 1.5}]\n'

const LEGACY_REF: SavedSource = {
  source_id: PIN_A,
  script_sha256: SHA,
  collected: false,
  spec: { provider: 'yfinance', symbol: 'QQQ', interval: '1d', days: 10, unit: 'calendar' },
}

function legacyDetail(collector: CollectorSummary | null, over: Record<string, unknown> = {}) {
  return { ...LEGACY_REF, script: LEGACY_SCRIPT, collector, ...over }
}

function makeSummary(over: Partial<CollectorSummary> = {}): CollectorSummary {
  return {
    pin: PIN_B,
    spec: {
      version: 1,
      provider: 'yfinance',
      title: 'Legacy QQQ quotes',
      description: 'Converted from the legacy yfinance definition.',
      dependencies: ['yfinance==0.2.50'],
      table: 'qqq_daily',
      columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }],
      keys: ['day'],
      time_column: 'day',
      expected_rows: 10,
    },
    script_sha256: SHA_B,
    script_path: `production/collectors/${PIN_B}/collect.py`,
    collected: true,
    status: 'collected',
    last_attempt: { status: 'collected', at: '2025-01-16T08:00:00Z', error_code: null },
    latest: {
      release_sha256: SHA_B,
      table: 'qqq_daily',
      row_count: 10,
      columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }],
      start: '2025-01-02',
      end: '2025-01-15',
      collected_at: '2025-01-16T08:00:00Z',
      files: ['collector.sqlite', 'manifest.json'],
    },
    command: `.venv/bin/python -I -m factorlab collect ${PIN_B}`,
    ...over,
  }
}

function makeLegacyPreview(over: Partial<LegacyCollectorPreview> = {}): LegacyCollectorPreview {
  return {
    kind: 'collector',
    draft_id: DRAFT,
    revision: 7,
    legacy_pin: PIN_A,
    pin: PIN_B,
    spec: makeSummary().spec,
    script: CONVERTED_SCRIPT,
    script_sha256: SHA_B,
    script_path: `production/collectors/${PIN_B}/collect.py`,
    command: `.venv/bin/python -I -m factorlab collect ${PIN_B}`,
    ...over,
  }
}

function readyEnvelope(preview: unknown = makeLegacyPreview()) {
  return { ok: true, status: 'collector_ready', answer: 'COLLECTOR_READY', preview }
}

function savedEnvelope(collector: unknown, legacyPin: string = PIN_A) {
  return { ok: true, status: 'collector_saved', answer: 'COLLECTOR_SAVED', legacy_pin: legacyPin, collector }
}

let detailAnswer: unknown | Error

function failure(code: string, status = 422) {
  return Object.assign(new Error(code), { code, status })
}

async function settle() {
  await flushPromises()
  await nextTick()
  await flushPromises()
  await flushPromises()
}

async function mountLibrary(initial = '/data', sources: SavedSource[] = [LEGACY_REF]) {
  const Stub = defineComponent({ template: '<div data-stub></div>' })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/data', component: Stub },
      { path: '/', component: Stub },
    ],
  })
  await router.push(initial)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const wrapper = mount(SourceLibrary, {
    props: { sources, runId: 'run-1', revision: REVISION },
    attachTo: document.body,
    global: { plugins: [router, [VueQueryPlugin, { queryClient: client }] as never] },
  })
  await settle()
  return { wrapper, router, client }
}

async function openSource(wrapper: Awaited<ReturnType<typeof mountLibrary>>['wrapper']) {
  const button = wrapper.find('[data-saved-source]')
  expect(button.exists()).toBe(true)
  await button.trigger('click')
  await settle()
}

beforeEach(() => {
  setLocale('zh-CN')
  delete (window as unknown as Record<string, unknown>).__collectorXss
  detailAnswer = legacyDetail(null)
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    if (path === LEGACY_PATH) {
      if (detailAnswer instanceof Error) throw detailAnswer
      return detailAnswer as never
    }
    throw new Error('unexpected GET ' + path)
  })
  vi.mocked(command).mockReset().mockRejectedValue(new Error('unexpected command'))
})

afterEach(() => {
  setLocale('zh-CN')
  delete (window as unknown as Record<string, unknown>).__collectorXss
})

describe('legacy source transfer', () => {
  it('never writes while reading or refreshing a legacy source', async () => {
    const { wrapper } = await mountLibrary()
    expect(wrapper.find('[data-saved-source]').exists()).toBe(true)
    expect(command).not.toHaveBeenCalled()
    await openSource(wrapper)
    expect(wrapper.find('[data-source-plan]').exists()).toBe(true)
    const meta = wrapper.find('[data-legacy-meta]')
    expect(meta.exists()).toBe(true)
    expect(wrapper.get('[data-legacy-pin]').text()).toBe(PIN_A)
    expect(wrapper.get('[data-legacy-sha]').text()).toBe(SHA)
    const box = wrapper.find('[data-transfer-box]')
    expect(box.exists()).toBe(true)
    expect(box.text()).toContain('转存到项目采集脚本')
    expect(box.text()).toContain('production/collectors/<id>/collect.py')
    expect(box.text()).toContain('不改变旧 pin')
    expect(box.text()).toContain('不会执行脚本或联网')
    const preview = wrapper.find('[data-transfer-preview]')
    expect(preview.exists()).toBe(true)
    expect(preview.attributes('disabled')).toBeUndefined()
    expect(wrapper.find('[data-transfer-confirm]').exists()).toBe(false)
    expect(command).not.toHaveBeenCalled()

    await wrapper.get('[data-saved-source]').trigger('click')
    await settle()
    await openSource(wrapper)
    const detailCalls = vi.mocked(get).mock.calls.filter(([path]) => path === LEGACY_PATH)
    expect(detailCalls.length).toBeGreaterThanOrEqual(2)
    expect(wrapper.find('[data-transfer-box]').exists()).toBe(true)
    expect(command).not.toHaveBeenCalled()
    expect(wrapper.find('[data-legacy-collector]').exists()).toBe(false)

    detailAnswer = legacyDetail(null, { collector: undefined })
    const missing = await mountLibrary('/data?source=' + PIN_A)
    expect(missing.wrapper.find('[data-transfer-box]').exists()).toBe(true)
    expect(missing.wrapper.get('[data-transfer-preview]').text()).toContain('转存到项目采集脚本')
    expect(command).not.toHaveBeenCalled()
  })

  it('previews the converted script before confirming with strict draft identity', async () => {
    const { wrapper } = await mountLibrary()
    await openSource(wrapper)
    const previewButton = wrapper.find('[data-transfer-preview]')
    expect(previewButton.exists()).toBe(true)
    vi.mocked(command).mockResolvedValueOnce(readyEnvelope() as never)
    await previewButton.trigger('click')
    await settle()
    expect(command).toHaveBeenCalledTimes(1)
    const previewCall = vi.mocked(command).mock.calls[0]
    expect(previewCall.slice(0, 2)).toEqual(['production', 'preview_transfer_source'])
    expect(previewCall[2]).toEqual({ run_id: 'run-1', revision: REVISION, pin: PIN_A })
    expect(Object.keys(previewCall[2] as object).sort()).toEqual(['pin', 'revision', 'run_id'])
    expect(String(previewCall[3])).toMatch(UUID)
    expect(vi.mocked(command).mock.calls.some(call => call[1] === 'transfer_source')).toBe(false)

    const confirm = wrapper.find('[data-transfer-confirm]')
    expect(confirm.exists()).toBe(true)
    const script = confirm.find('[data-transfer-script]')
    expect(script.exists()).toBe(true)
    expect(script.element.tagName).toBe('PRE')
    expect(script.element.textContent).toBe(CONVERTED_SCRIPT)
    expect(wrapper.find('img').exists()).toBe(false)
    expect((window as unknown as Record<string, unknown>).__collectorXss).toBeUndefined()
    const text = confirm.text()
    for (const value of [
      'Legacy QQQ quotes', 'yfinance', 'Converted from the legacy yfinance definition.',
      `production/collectors/${PIN_B}/collect.py`, SHA_B, PIN_B, 'yfinance==0.2.50',
      '审阅', '确认', '不改变旧 pin', '不会执行脚本或联网',
    ]) expect(text).toContain(value)
    expect(confirm.find('[data-transfer-confirm-button]').exists()).toBe(true)
    expect(confirm.find('[data-transfer-cancel]').exists()).toBe(true)

    await confirm.find('[data-transfer-cancel]').trigger('click')
    await settle()
    expect(wrapper.find('[data-transfer-confirm]').exists()).toBe(false)
    expect(wrapper.find('[data-transfer-preview]').exists()).toBe(true)
    expect(command).toHaveBeenCalledTimes(1)

    vi.mocked(command).mockResolvedValueOnce(readyEnvelope() as never)
    await wrapper.get('[data-transfer-preview]').trigger('click')
    await settle()
    expect(command).toHaveBeenCalledTimes(2)
    const confirmButton = wrapper.find('[data-transfer-confirm-button]')
    expect(confirmButton.exists()).toBe(true)
    let resolveTransfer!: (value: unknown) => void
    vi.mocked(command).mockImplementationOnce(() => new Promise(resolve => { resolveTransfer = resolve }) as never)
    await confirmButton.trigger('click')
    await flushPromises()
    expect(command).toHaveBeenCalledTimes(3)
    const transferCall = vi.mocked(command).mock.calls[2]
    expect(transferCall.slice(0, 2)).toEqual(['production', 'transfer_source'])
    expect(transferCall[2]).toEqual({ run_id: 'run-1', draft_id: DRAFT, revision: 7, pin: PIN_B, legacy_pin: PIN_A })
    expect(Object.keys(transferCall[2] as object).sort()).toEqual(['draft_id', 'legacy_pin', 'pin', 'revision', 'run_id'])
    expect(JSON.stringify(transferCall[2])).not.toContain('script')
    expect(JSON.stringify(transferCall[2])).not.toContain('spec')
    expect(JSON.stringify(transferCall[2])).not.toContain('path')
    expect(String(transferCall[3])).toMatch(UUID)
    expect(confirmButton.attributes('disabled')).toBeDefined()
    expect(confirmButton.attributes('aria-busy')).toBe('true')
    expect(wrapper.find('[data-transfer-cancel]').attributes('disabled')).toBeDefined()
    await confirmButton.trigger('click')
    await flushPromises()
    expect(command).toHaveBeenCalledTimes(3)

    const transferred = makeSummary()
    resolveTransfer(savedEnvelope(transferred, PIN_A))
    await settle()
    expect(command).toHaveBeenCalledTimes(3)
    const result = wrapper.find('[data-legacy-collector]')
    expect(result.exists()).toBe(true)
    expect(result.find('[data-collector-summary]').exists()).toBe(true)
    const resultText = result.text()
    for (const value of ['Legacy QQQ quotes', '已采集', PIN_B, `production/collectors/${PIN_B}/collect.py`, transferred.command, 'qqq_daily', '10']) {
      expect(resultText).toContain(value)
    }
    expect(wrapper.get('[data-legacy-pin]').text()).toBe(PIN_A)
    expect(wrapper.get('[data-legacy-sha]').text()).toBe(SHA)
    expect(wrapper.find('[data-transfer-confirm]').exists()).toBe(false)
    expect(wrapper.find('[data-transfer-preview]').exists()).toBe(false)
    expect(wrapper.find('[data-source-plan]').exists()).toBe(true)
  })

  it('shows controlled preview and transfer errors with manual retry and no automatic loop', async () => {
    const { wrapper } = await mountLibrary()
    await openSource(wrapper)
    const previewButton = wrapper.find('[data-transfer-preview]')
    expect(previewButton.exists()).toBe(true)
    vi.mocked(command).mockRejectedValueOnce(failure('SOURCE_INTEGRITY', 409))
    await previewButton.trigger('click')
    await settle()
    let error = wrapper.find('[data-transfer-error]')
    expect(error.exists()).toBe(true)
    expect(error.text()).toContain('SOURCE_INTEGRITY')
    expect(error.text()).toContain('完整性')
    const retryPreview = wrapper.find('[data-transfer-preview]')
    expect(retryPreview.exists()).toBe(true)
    expect(retryPreview.attributes('disabled')).toBeUndefined()
    expect(command).toHaveBeenCalledTimes(1)
    await settle()
    expect(command).toHaveBeenCalledTimes(1)

    vi.mocked(command).mockResolvedValueOnce(readyEnvelope() as never)
    await retryPreview.trigger('click')
    await settle()
    expect(command).toHaveBeenCalledTimes(2)
    const confirmButton = wrapper.find('[data-transfer-confirm-button]')
    expect(confirmButton.exists()).toBe(true)
    vi.mocked(command).mockRejectedValueOnce(failure('STALE_REVISION', 409))
    await confirmButton.trigger('click')
    await settle()
    error = wrapper.find('[data-transfer-error]')
    expect(error.exists()).toBe(true)
    expect(error.text()).toContain('STALE_REVISION')
    expect(error.text()).toContain('刷新')
    expect(wrapper.find('[data-transfer-confirm]').exists()).toBe(false)
    expect(wrapper.find('[data-transfer-confirm-button]').exists()).toBe(false)
    expect(wrapper.get('[data-legacy-pin]').text()).toBe(PIN_A)
    expect(wrapper.get('[data-legacy-sha]').text()).toBe(SHA)
    expect(wrapper.find('[data-legacy-collector]').exists()).toBe(false)
    expect(command).toHaveBeenCalledTimes(3)
    await settle()
    expect(command).toHaveBeenCalledTimes(3)

    const freshEnvelope = readyEnvelope({ ...makeLegacyPreview(), draft_id: 'fresh-transfer-draft' })
    vi.mocked(command).mockResolvedValueOnce(freshEnvelope as never)
    await wrapper.get('[data-transfer-preview]').trigger('click')
    await settle()
    expect(command).toHaveBeenCalledTimes(4)
    vi.mocked(command).mockResolvedValueOnce(savedEnvelope(makeSummary(), PIN_A) as never)
    await wrapper.get('[data-transfer-confirm-button]').trigger('click')
    await settle()
    expect(command).toHaveBeenCalledTimes(5)
    expect(vi.mocked(command).mock.calls[4][2]).toMatchObject({ draft_id: 'fresh-transfer-draft' })
    expect(wrapper.find('[data-transfer-error]').exists()).toBe(false)
    expect(wrapper.find('[data-legacy-collector]').exists()).toBe(true)
    expect(wrapper.find('[data-transfer-box]').exists()).toBe(false)
  })

  it('restores a transferred collector from the detail projection without writes', async () => {
    detailAnswer = legacyDetail(makeSummary())
    const { wrapper } = await mountLibrary('/data?source=' + PIN_A)
    await settle()
    const result = wrapper.find('[data-legacy-collector]')
    expect(result.exists()).toBe(true)
    expect(result.find('[data-collector-summary]').exists()).toBe(true)
    expect(result.text()).toContain('Legacy QQQ quotes')
    expect(result.text()).toContain('已采集')
    expect(result.text()).toContain(`production/collectors/${PIN_B}/collect.py`)
    expect(result.text()).toContain('qqq_daily')
    expect(wrapper.get('[data-legacy-pin]').text()).toBe(PIN_A)
    expect(wrapper.get('[data-legacy-sha]').text()).toBe(SHA)
    expect(wrapper.find('[data-transfer-box]').exists()).toBe(false)
    expect(wrapper.find('[data-transfer-preview]').exists()).toBe(false)
    expect(wrapper.find('[data-source-plan]').exists()).toBe(true)
    expect(command).not.toHaveBeenCalled()

    detailAnswer = legacyDetail(null, { collector: { bad: true } })
    const broken = await mountLibrary()
    await openSource(broken.wrapper)
    const alert = broken.wrapper.find('[role=alert]')
    expect(alert.exists()).toBe(true)
    expect(alert.text()).toContain('数据源不可用')
    expect(broken.wrapper.find('[data-transfer-box]').exists()).toBe(false)
    expect(command).not.toHaveBeenCalled()
  })
})
