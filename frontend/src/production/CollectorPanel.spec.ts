// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent, nextTick } from 'vue'
import { command, get } from '../api'
import { setLocale } from '../studio/i18n'
import CollectorSummaryCard from './CollectorSummaryCard.vue'
import CollectorPanel from './CollectorPanel.vue'
import type { CollectorLatest, CollectorSummary } from './collector-types'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn() }))
enableAutoUnmount(afterEach)

const PIN_A = 'a'.repeat(64)
const PIN_B = 'b'.repeat(64)
const SHA = 'c'.repeat(64)
const SHA_B = 'd'.repeat(64)
const COMMAND = `.venv/bin/python -I -m factorlab collect ${PIN_A}`

function makeLatest(over: Partial<CollectorLatest> = {}): CollectorLatest {
  return {
    release_sha256: SHA_B,
    table: 'daily_quotes',
    row_count: 42,
    columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }],
    start: '2025-01-02',
    end: '2025-01-15',
    collected_at: '2025-01-16T08:00:00Z',
    files: ['collector.sqlite', 'manifest.json'],
    ...over,
  }
}

function makeSummary(over: Partial<CollectorSummary> = {}): CollectorSummary {
  return {
    pin: PIN_A,
    spec: {
      version: 1,
      provider: 'vendor-feed',
      title: 'Daily quotes',
      description: 'Collects daily quotes from a local vendor feed.',
      dependencies: ['requests==2.32.3', 'pandas'],
      table: 'daily_quotes',
      columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }],
      keys: ['day'],
      time_column: 'day',
      expected_rows: 42,
    },
    script_sha256: SHA,
    script_path: `production/collectors/${PIN_A}/collect.py`,
    collected: true,
    status: 'collected',
    last_attempt: { status: 'collected', at: '2025-01-16T08:00:00Z', error_code: null },
    latest: makeLatest(),
    command: COMMAND,
    ...over,
  }
}

function makeSecond(): CollectorSummary {
  return makeSummary({
    pin: PIN_B,
    status: 'saved',
    collected: false,
    last_attempt: null,
    latest: null,
    spec: { ...makeSummary().spec, title: 'Second source', provider: 'other', dependencies: [] },
    script_sha256: 'e'.repeat(64),
    script_path: `production/collectors/${PIN_B}/collect.py`,
    command: `.venv/bin/python -I -m factorlab collect ${PIN_B}`,
  })
}

function setClipboard(writeText?: (text: string) => Promise<void>) {
  Object.defineProperty(navigator, 'clipboard', {
    value: writeText ? { writeText } : undefined,
    configurable: true,
  })
}

async function settle() {
  await flushPromises()
  await nextTick()
  await flushPromises()
}

function mountCard(summary: CollectorSummary, legacyPin?: string | null) {
  return mount(CollectorSummaryCard, { props: { summary, legacyPin }, attachTo: document.body })
}

async function mountPanel(initial = '/data') {
  const Stub = defineComponent({ template: '<div data-stub></div>' })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/data', component: Stub },
      { path: '/', component: Stub },
    ],
  })
  await router.push(initial)
  const wrapper = mount(CollectorPanel, { attachTo: document.body, global: { plugins: [router] } })
  await settle()
  return { wrapper, router }
}

beforeEach(() => {
  setLocale('zh-CN')
  vi.mocked(get).mockReset()
  vi.mocked(command).mockReset()
  setClipboard()
  delete (window as unknown as Record<string, unknown>).__collectorXss
})

afterEach(() => {
  setLocale('zh-CN')
  setClipboard()
  delete (window as unknown as Record<string, unknown>).__collectorXss
})

describe('collector summary card', () => {
  it('shows complete metadata, statuses, attempts, snapshots and dependencies', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    setClipboard(writeText)
    const summary = makeSummary()
    const card = mountCard(summary)
    const text = card.text()
    for (const value of [
      'Daily quotes', 'vendor-feed', 'Collects daily quotes from a local vendor feed.',
      PIN_A, SHA, `production/collectors/${PIN_A}/collect.py`, COMMAND,
      '已采集', 'daily_quotes', '42', '2025-01-02 ~ 2025-01-15', '2025-01-16T08:00:00Z', SHA_B,
      'collector.sqlite', 'manifest.json', 'requests==2.32.3', 'pandas',
    ]) expect(text).toContain(value)
    expect(card.get('[data-collector-status]').text()).toContain('已采集')
    expect(card.get('[data-collector-collected]').text()).toBe('已采集')
    expect(card.get('[data-collector-script-sha]').text()).toBe(SHA)
    expect(card.get('[data-collector-command]').text()).toBe(COMMAND)
    expect(card.get('[data-collector-attempt]').text()).toContain('2025-01-16T08:00:00Z')
    expect(card.get('[data-collector-warning]').text()).toContain('审阅')
    expect(card.get('[data-collector-warning]').text()).toContain('current.json')
    expect(card.get('[data-collector-deps]').text()).toContain('运行前需自行安装的依赖')
    expect(card.find('[data-collector-integrity]').exists()).toBe(false)

    const copy = card.get('[data-copy-command]')
    expect(copy.text()).toContain('复制命令')
    await copy.trigger('click')
    await flushPromises()
    expect(writeText).toHaveBeenCalledWith(COMMAND)
    expect(copy.text()).toContain('已复制')

    const withLegacy = mountCard(summary, PIN_B)
    expect(withLegacy.text()).toContain('旧来源 pin')
    expect(withLegacy.text()).toContain(PIN_B)

    const failed = mountCard(makeSummary({
      status: 'failed',
      collected: true,
      last_attempt: { status: 'failed', at: '2025-01-17T09:30:00Z', error_code: 'COLLECTION_FAILED' },
    }))
    expect(failed.text()).toContain('上次运行失败')
    expect(failed.get('[data-collector-attempt]').text()).toContain('失败')
    expect(failed.get('[data-collector-attempt]').text()).toContain('2025-01-17T09:30:00Z')
    expect(failed.get('[data-collector-attempt]').text()).toContain('COLLECTION_FAILED')
    expect(failed.get('[data-collector-attempt]').text()).toContain('已保留上次有效版本')
    expect(failed.get('[data-collector-latest]').text()).toContain('daily_quotes')

    const integrity = mountCard(makeSummary({
      status: 'integrity_error',
      collected: true,
      latest: makeLatest({ start: null, end: null, files: [] }),
    }))
    expect(integrity.text()).toContain('完整性错误')
    expect(integrity.get('[data-collector-collected]').text()).toBe('未采集')
    expect(integrity.get('[data-collector-integrity]').text()).toContain('损坏')
    expect(integrity.get('[data-collector-integrity]').text()).toContain('拒绝读取')
    expect(integrity.get('[data-collector-latest]').text()).toContain('— ~ —')

    const running = mountCard(makeSummary({ status: 'running', collected: false, last_attempt: null, latest: null }))
    expect(running.text()).toContain('运行中')
    expect(running.get('[data-collector-collected]').text()).toBe('未采集')
    expect(running.find('[data-collector-attempt]').exists()).toBe(false)
    expect(running.find('[data-collector-latest]').exists()).toBe(false)
    expect(running.get('[data-collector-deps]').text()).toContain('requests==2.32.3')

    const saved = mountCard(makeSecond())
    expect(saved.text()).toContain('仅保存，未采集')
    expect(saved.get('[data-collector-collected]').text()).toBe('未采集')
    expect(saved.get('[data-collector-deps]').text()).toContain('无第三方依赖')
    expect(saved.text()).toContain('Second source')
  })

  it('escapes hostile text, localizes to English and survives copy failures and long file lists', async () => {
    const writeText = vi.fn().mockRejectedValue(new Error('denied'))
    setClipboard(writeText)
    const hostile = '<img src=x onerror="window.__collectorXss=1">'
    const files = Array.from({ length: 40 }, (_, index) => `snapshot-${index}.sqlite`)
    const card = mountCard(makeSummary({
      spec: {
        ...makeSummary().spec,
        title: hostile,
        description: `desc ${hostile}`,
        dependencies: [],
      },
      command: `${COMMAND} && echo '<script>window.__collectorXss=1</script>'`,
      script_path: `production/collectors/${PIN_A}/${hostile}`,
      latest: makeLatest({ files }),
    }))
    expect(card.find('img').exists()).toBe(false)
    expect(card.find('script').exists()).toBe(false)
    expect(card.text()).toContain(hostile)
    expect(card.get('[data-collector-command]').text()).toContain('<script>')
    expect((window as unknown as Record<string, unknown>).__collectorXss).toBeUndefined()
    const fileItems = card.findAll('[data-collector-file]')
    expect(fileItems).toHaveLength(40)
    expect(card.text()).toContain('snapshot-39.sqlite')

    const copy = card.get('[data-copy-command]')
    await copy.trigger('click')
    await flushPromises()
    expect(writeText).toHaveBeenCalledTimes(1)
    expect(copy.text()).toContain('复制命令')
    expect(copy.text()).not.toContain('已复制')

    setClipboard()
    await copy.trigger('click')
    await flushPromises()
    expect(copy.text()).toContain('复制命令')

    setLocale('en')
    await nextTick()
    await flushPromises()
    expect(card.text()).toContain('Collected')
    expect(card.get('[data-collector-historical-label]').text()).toBe('Latest valid version')
    expect(card.text()).toContain('No third-party dependencies')
    expect(card.text()).toContain('Copy command')
    expect(card.text()).toContain('Review the script')
    expect(card.text()).toContain('current.json')
  })
})

describe('collector panel', () => {
  it('loads the list once with GET, keeps server order and refreshes without writes', async () => {
    let resolveList!: (value: unknown) => void
    vi.mocked(get).mockReturnValueOnce(new Promise(resolve => { resolveList = resolve }) as never)
    const { wrapper } = await mountPanel()
    expect(wrapper.find('[data-collector-panel]').exists()).toBe(true)
    expect(wrapper.find('[data-collector-loading]').exists()).toBe(true)
    expect(get).toHaveBeenCalledWith('/api/studio/collectors')
    const first = makeSummary()
    const second = makeSecond()
    resolveList({ collectors: [first, second] })
    await settle()
    const items = wrapper.findAll('[data-collector-item]')
    expect(items).toHaveLength(2)
    expect(items[0].attributes('data-collector-item')).toBe(PIN_A)
    expect(items[1].attributes('data-collector-item')).toBe(PIN_B)
    expect(items[0].text()).toContain('Daily quotes')
    expect(items[1].text()).toContain('Second source')
    expect(wrapper.find('[data-collector-loading]').exists()).toBe(false)
    expect(get).toHaveBeenCalledTimes(1)
    expect(command).not.toHaveBeenCalled()

    const refresh = wrapper.get('[data-collector-refresh]')
    vi.mocked(get).mockResolvedValueOnce({ collectors: [second] } as never)
    await refresh.trigger('click')
    await settle()
    expect(get).toHaveBeenCalledTimes(2)
    expect(get).toHaveBeenLastCalledWith('/api/studio/collectors')
    expect(wrapper.findAll('[data-collector-item]')).toHaveLength(1)
    expect(command).not.toHaveBeenCalled()
  })

  it('shows an empty state when no collector scripts exist', async () => {
    vi.mocked(get).mockResolvedValueOnce({ collectors: [] } as never)
    const { wrapper } = await mountPanel()
    const empty = wrapper.find('[data-collector-empty]')
    expect(empty.exists()).toBe(true)
    expect(empty.text()).toContain('还没有保存的采集脚本')
    expect(wrapper.find('[data-collector-loading]').exists()).toBe(false)
    expect(wrapper.find('[data-collector-error]').exists()).toBe(false)
    expect(command).not.toHaveBeenCalled()
  })

  it('shows controlled errors and retries with GET only', async () => {
    vi.mocked(get).mockRejectedValueOnce(Object.assign(new Error('failed'), { code: 'PRODUCTION_UNAVAILABLE' }))
    const { wrapper } = await mountPanel()
    const error = wrapper.find('[data-collector-error]')
    expect(error.exists()).toBe(true)
    expect(error.text()).toContain('PRODUCTION_UNAVAILABLE')
    expect(error.text()).toContain('暂不可用')
    const retry = wrapper.find('[data-collector-retry]')
    expect(retry.exists()).toBe(true)
    vi.mocked(get).mockResolvedValueOnce({ collectors: [makeSummary()] } as never)
    await retry.trigger('click')
    await settle()
    expect(wrapper.findAll('[data-collector-item]')).toHaveLength(1)
    expect(wrapper.find('[data-collector-error]').exists()).toBe(false)
    expect(command).not.toHaveBeenCalled()

    vi.mocked(get).mockRejectedValueOnce(new TypeError('fetch failed'))
    const second = await mountPanel()
    expect(second.wrapper.find('[data-collector-error]').text()).toContain('PRODUCTION_UNAVAILABLE')
  })

  it('opens details through the URL query, restores it on mount and never writes', async () => {
    vi.mocked(get).mockResolvedValue({ collectors: [makeSummary()] } as never)
    const { wrapper, router } = await mountPanel('/data?release=keep')
    const item = wrapper.find('[data-collector-item]')
    expect(item.exists()).toBe(true)
    await item.trigger('click')
    await settle()
    expect(router.currentRoute.value.query).toEqual({ release: 'keep', collector: PIN_A })
    expect(wrapper.find('[data-collector-detail]').exists()).toBe(true)
    const open = wrapper.find('[data-collector-open]')
    expect(open.exists()).toBe(true)
    expect(open.attributes('aria-expanded')).toBe('true')
    await open.trigger('click')
    await settle()
    expect(router.currentRoute.value.query.collector).toBeUndefined()
    expect(router.currentRoute.value.query.release).toBe('keep')
    expect(wrapper.find('[data-collector-detail]').exists()).toBe(false)
    await open.trigger('click')
    await settle()
    expect(router.currentRoute.value.query.collector).toBe(PIN_A)

    const copy = wrapper.find('[data-copy-command]')
    expect(copy.exists()).toBe(true)
    await copy.trigger('click')
    await settle()
    expect(router.currentRoute.value.query.collector).toBe(PIN_A)
    expect(command).not.toHaveBeenCalled()
  })

  it('restores the selected collector from the URL on a fresh mount', async () => {
    vi.mocked(get).mockResolvedValue({ collectors: [makeSummary()] } as never)
    const { wrapper, router } = await mountPanel('/data?collector=' + PIN_A)
    expect(router.currentRoute.value.query.collector).toBe(PIN_A)
    expect(wrapper.find('[data-collector-detail]').exists()).toBe(true)
    expect(get).toHaveBeenCalledWith('/api/studio/collectors')
    expect(command).not.toHaveBeenCalled()
  })

  it('renders hostile list text as text and switches language without writes', async () => {
    const hostile = '<img src=x onerror="window.__collectorXss=1">'
    vi.mocked(get).mockResolvedValueOnce({ collectors: [makeSummary({ spec: { ...makeSummary().spec, title: hostile } })] } as never)
    const { wrapper } = await mountPanel()
    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.text()).toContain(hostile)
    expect((window as unknown as Record<string, unknown>).__collectorXss).toBeUndefined()
    setLocale('en')
    await settle()
    expect(wrapper.text()).toContain('Collection scripts')
    expect(wrapper.text()).toContain('Refresh')
    expect(command).not.toHaveBeenCalled()
  })
})
