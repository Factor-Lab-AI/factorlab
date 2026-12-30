// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import { command, get } from '../api'
import { setLocale } from '../studio/i18n'
import CollectorDetail from './CollectorDetail.vue'
import type {
  CollectorDetail as CollectorDetailType,
  CollectorLatest,
  CollectorRows,
  CollectorSummary,
} from './collector-types'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn() }))
enableAutoUnmount(afterEach)

const PIN = 'a'.repeat(64)
const SHA = 'b'.repeat(64)
const REL = 'c'.repeat(64)
const SCRIPT = 'def collect():\n    # <img src=x onerror="window.__collectorXss=1">\n    return []\n'

function makeLatest(over: Partial<CollectorLatest> = {}): CollectorLatest {
  return {
    release_sha256: REL,
    table: 'daily_quotes',
    row_count: 6,
    columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }],
    start: '2025-01-02',
    end: '2025-01-15',
    collected_at: '2025-01-16T08:00:00Z',
    files: ['collector.sqlite'],
    ...over,
  }
}

function makeSummary(over: Partial<CollectorSummary> = {}): CollectorSummary {
  return {
    pin: PIN,
    spec: {
      version: 1,
      provider: 'vendor-feed',
      title: 'Daily quotes',
      description: 'Collects daily quotes.',
      dependencies: [],
      table: 'daily_quotes',
      columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }],
      keys: ['day'],
      time_column: 'day',
      expected_rows: 6,
    },
    script_sha256: SHA,
    script_path: `production/collectors/${over.pin ?? PIN}/collect.py`,
    collected: true,
    status: 'collected',
    last_attempt: { status: 'collected', at: '2025-01-16T08:00:00Z', error_code: null },
    latest: makeLatest(),
    command: `.venv/bin/python -I -m factorlab collect ${over.pin ?? PIN}`,
    ...over,
  }
}

function makeDetail(over: Partial<CollectorSummary> = {}): CollectorDetailType {
  return { ...makeSummary(over), script: SCRIPT }
}

function makeRows(page: number, over: Partial<CollectorRows> = {}): CollectorRows {
  return {
    release_sha256: REL,
    table: 'daily_quotes',
    columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }],
    rows: page >= 2 ? [{ day: '2025-01-15', close: 2.5 }] : [{ day: '2025-01-02', close: null }, ...Array.from({ length: 4 }, (_, i) => ({ day: `2025-01-0${i + 4}`, close: i + 2 }))],
    page,
    page_size: 5,
    total: 6,
    ...over,
  }
}

async function settle() {
  await flushPromises()
  await nextTick()
  await flushPromises()
}

/** Asserts the node exists (AssertionError, not VTU's raw "unable to find" Error) before returning it. */
function must(wrapper: VueWrapper, selector: string) {
  const node = wrapper.find(selector)
  expect(node.exists()).toBe(true)
  return node
}

beforeEach(() => {
  setLocale('zh-CN')
  vi.mocked(get).mockReset()
  delete (window as unknown as Record<string, unknown>).__collectorXss
})

afterEach(() => {
  setLocale('zh-CN')
  delete (window as unknown as Record<string, unknown>).__collectorXss
})

describe('collector detail', () => {
  it('loads detail and the first page of sample rows for a collected status, and emits close', async () => {
    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) return makeDetail()
      if (path === `/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${REL}`) return makeRows(1)
      throw new Error('unexpected GET ' + path)
    })
    const wrapper = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    await settle()
    expect(wrapper.find('[data-collector-detail]').exists()).toBe(true)
    const script = must(wrapper, '[data-collector-script]')
    expect(script.element.textContent).toBe(SCRIPT)
    expect(wrapper.find('img').exists()).toBe(false)
    expect((window as unknown as Record<string, unknown>).__collectorXss).toBeUndefined()
    const table = must(wrapper, '[data-collector-rows-table]')
    expect(table.text()).toContain('2025-01-02')
    expect(wrapper.find('[data-collector-integrity-notice]').exists()).toBe(false)
    expect(wrapper.find('[data-collector-failure-notice]').exists()).toBe(false)
    expect(wrapper.find('[data-collector-rows-refused]').exists()).toBe(false)

    await must(wrapper, '[data-collector-detail-close]').trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(1)
  })

  it('paginates sample rows with an explicit release_sha256 on every page', async () => {
    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) return makeDetail()
      if (path === `/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${REL}`) return makeRows(1)
      if (path === `/api/studio/collectors/${PIN}/rows?page=2&page_size=5&release_sha256=${REL}`) return makeRows(2)
      throw new Error('unexpected GET ' + path)
    })
    const wrapper = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    await settle()
    expect(must(wrapper, '[data-collector-rows-table]').text()).toContain('2025-01-02')
    const prev = must(wrapper, '[data-collector-rows-prev]')
    expect((prev.element as HTMLButtonElement).disabled).toBe(true)
    await must(wrapper, '[data-collector-rows-next]').trigger('click')
    await settle()
    expect(must(wrapper, '[data-collector-rows-table]').text()).toContain('2025-01-15')
    expect(get).toHaveBeenCalledWith(`/api/studio/collectors/${PIN}/rows?page=2&page_size=5&release_sha256=${REL}`)
  })

  it('shows the integrity-failure notice, labels the historical version and refuses to auto-fetch samples', async () => {
    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) {
        return makeDetail({ status: 'integrity_error', collected: false, latest: makeLatest() })
      }
      throw new Error('unexpected GET ' + path)
    })
    const wrapper = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    await settle()
    expect(wrapper.text()).toContain('本次产出物校验失败')
    expect(wrapper.text()).not.toContain('Current artifact validation failed')
    expect(must(wrapper, '[data-collector-historical-label]').text()).toContain('上次有效版本（历史）')
    expect(must(wrapper, '[data-collector-historical-label]').text()).not.toContain('Last valid version (historical)')
    expect(wrapper.find('[data-collector-rows-table]').exists()).toBe(false)
    expect(must(wrapper, '[data-collector-rows-refused]').text()).toBeTruthy()
    expect(get).toHaveBeenCalledTimes(1)
    expect(get).not.toHaveBeenCalledWith(expect.stringContaining('/rows'))
  })

  it('shows failure details while still preserving and labeling the last valid version', async () => {
    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) {
        return makeDetail({
          status: 'failed',
          last_attempt: { status: 'failed', at: '2025-01-17T09:30:00Z', error_code: 'COLLECTION_FAILED' },
        })
      }
      if (path === `/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${REL}`) return makeRows(1)
      throw new Error('unexpected GET ' + path)
    })
    const wrapper = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    await settle()
    expect(must(wrapper, '[data-collector-failure-notice]').text()).toContain('已保留上次有效版本')
    expect(must(wrapper, '[data-collector-historical-label]').text()).toContain('上次有效版本')
    expect(must(wrapper, '[data-collector-historical-label]').text()).not.toContain('Last valid version')
    expect(must(wrapper, '[data-collector-historical-label]').text()).not.toContain('历史')
    expect(must(wrapper, '[data-collector-historical-label]').text()).not.toContain('(historical)')
    expect(must(wrapper, '[data-collector-rows-table]').text()).toContain('2025-01-02')
    expect(wrapper.find('[data-collector-integrity-notice]').exists()).toBe(false)
  })

  it('shows a detail load error and recovers on retry', async () => {
    vi.mocked(get)
      .mockRejectedValueOnce(Object.assign(new Error('x'), { code: 'SOURCE_NOT_FOUND' }))
      .mockImplementation(async (path: string) => {
        if (path === `/api/studio/collectors/${PIN}`) return makeDetail()
        if (path === `/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${REL}`) return makeRows(1)
        throw new Error('unexpected GET ' + path)
      })
    const wrapper = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    await settle()
    const error = must(wrapper, '[data-collector-detail-error]')
    expect(error.text()).toContain('SOURCE_NOT_FOUND')
    expect(wrapper.find('[data-collector-script]').exists()).toBe(false)
    await must(wrapper, '[data-collector-detail-retry]').trigger('click')
    await settle()
    expect(must(wrapper, '[data-collector-script]').element.textContent).toBe(SCRIPT)
  })

  it('reloads detail and rows when the pin prop changes without remounting', async () => {
    const PIN_B = 'd'.repeat(64)
    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) return makeDetail()
      if (path === `/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${REL}`) return makeRows(1)
      if (path === `/api/studio/collectors/${PIN_B}`) {
        return makeDetail({ pin: PIN_B, spec: { ...makeDetail().spec, title: 'Second source' } })
      }
      if (path === `/api/studio/collectors/${PIN_B}/rows?page=1&page_size=5&release_sha256=${REL}`) return makeRows(1)
      throw new Error('unexpected GET ' + path)
    })
    const wrapper = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    await settle()
    expect(wrapper.text()).toContain('Daily quotes')
    await wrapper.setProps({ pin: PIN_B })
    await settle()
    expect(wrapper.text()).toContain('Second source')
    expect(get).toHaveBeenCalledWith(`/api/studio/collectors/${PIN_B}`)
  })
})

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

describe('collector detail isolation', () => {
  it('discards a superseded detail response and a superseded out-of-order sample page', async () => {
    const PIN_B = 'd'.repeat(64)
    const REL_B = 'e'.repeat(64)
    const detailA = deferred<CollectorDetailType>()
    const detailB = deferred<CollectorDetailType>()
    const pages = [deferred<CollectorRows>(), deferred<CollectorRows>(), deferred<CollectorRows>()]
    let rowsCall = 0
    vi.mocked(get).mockImplementation((path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) return detailA.promise
      if (path === `/api/studio/collectors/${PIN_B}`) return detailB.promise
      if (path === `/api/studio/collectors/${PIN_B}/rows?page=1&page_size=5&release_sha256=${REL_B}`) return pages[rowsCall++].promise
      if (path === `/api/studio/collectors/${PIN_B}/rows?page=2&page_size=5&release_sha256=${REL_B}`) return pages[rowsCall++].promise
      throw new Error('unexpected GET ' + path)
    })

    const wrapper = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    expect(vi.mocked(command)).not.toHaveBeenCalled()
    await wrapper.setProps({ pin: PIN_B })
    detailB.resolve(makeDetail({
      pin: PIN_B,
      spec: { ...makeSummary().spec, title: 'Second source' },
      latest: makeLatest({ release_sha256: REL_B }),
    }))
    await settle()
    expect(wrapper.text()).toContain('Second source')
    expect(wrapper.text()).toContain(REL_B)

    // The superseded first pin answers last and must not replace the new detail.
    detailA.resolve(makeDetail({ spec: { ...makeSummary().spec, title: 'First source' } }))
    await settle()
    expect(wrapper.text()).toContain('Second source')
    expect(wrapper.text()).not.toContain('First source')
    expect(wrapper.text()).toContain(REL_B)

    pages[0].resolve(makeRows(1, { release_sha256: REL_B, rows: [{ day: '2025-01-02', close: 1.5 }, ...Array.from({ length: 4 }, (_, i) => ({ day: `2025-01-0${i + 4}`, close: i + 2 }))] }))
    await settle()
    expect(must(wrapper, '[data-collector-rows-table]').text()).toContain('2025-01-02')

    // Two page-2 requests are issued in the same tick (double click before the DOM reacts);
    // only the most recent one may land even when the earlier answers later.
    const next = must(wrapper, '[data-collector-rows-next]')
    void next.trigger('click')
    void next.trigger('click')
    await settle()
    expect(rowsCall).toBe(3)
    pages[2].resolve(makeRows(2, { release_sha256: REL_B, rows: [{ day: '2025-01-15', close: 9.5 }] }))
    await settle()
    expect(must(wrapper, '[data-collector-rows-table]').text()).toContain('2025-01-15')
    pages[1].resolve(makeRows(2, { release_sha256: REL_B, rows: [{ day: '2025-01-09', close: 7.5 }] }))
    await settle()
    expect(must(wrapper, '[data-collector-rows-table]').text()).toContain('2025-01-15')
    expect(must(wrapper, '[data-collector-rows-table]').text()).not.toContain('2025-01-09')
    expect(wrapper.find('[data-collector-rows-error]').exists()).toBe(false)
    expect(vi.mocked(command)).not.toHaveBeenCalled()
  })

  it('ignores a late detail failure from the previous pin and a response arriving after unmount', async () => {
    const PIN_B = 'd'.repeat(64)
    const REL_B = 'e'.repeat(64)
    const detailA = deferred<CollectorDetailType>()
    const detailB = deferred<CollectorDetailType>()
    const detailC = deferred<CollectorDetailType>()
    vi.mocked(get).mockImplementation((path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) return detailA.promise
      if (path === `/api/studio/collectors/${PIN_B}`) return detailB.promise
      if (path === `/api/studio/collectors/${PIN_B}/rows?page=1&page_size=5&release_sha256=${REL_B}`) {
        return Promise.resolve(makeRows(1, { release_sha256: REL_B }))
      }
      throw new Error('unexpected GET ' + path)
    })

    const wrapper = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    await wrapper.setProps({ pin: PIN_B })
    detailB.resolve(makeDetail({
      pin: PIN_B,
      spec: { ...makeSummary().spec, title: 'Second source' },
      latest: makeLatest({ release_sha256: REL_B }),
    }))
    await settle()
    detailA.reject(Object.assign(new Error('late'), { code: 'SOURCE_NOT_FOUND' }))
    await settle()
    expect(wrapper.find('[data-collector-detail-error]').exists()).toBe(false)
    expect(wrapper.text()).toContain('Second source')

    const PIN_C = 'f'.repeat(64)
    vi.mocked(get).mockImplementation((path: string) => {
      if (path === `/api/studio/collectors/${PIN_C}`) return detailC.promise
      throw new Error('unexpected GET ' + path)
    })
    const closing = mount(CollectorDetail, { props: { pin: PIN_C }, attachTo: document.body })
    expect(vi.mocked(command)).not.toHaveBeenCalled()
    closing.unmount()
    detailC.resolve(makeDetail({ pin: PIN_C, spec: { ...makeSummary().spec, title: 'Closed source' } }))
    await settle()
    expect(vi.mocked(command)).not.toHaveBeenCalled()
  })
})

describe('collector detail rows identity', () => {
  it.each([
    ['release digest', { release_sha256: 'f'.repeat(64) }],
    ['page number', { page: 2 }],
    ['negative total', { total: -1 }],
    ['fractional total', { total: 1.5 }],
    ['page size', { page_size: 0 }],
  ])('rejects a sample page whose %s does not match the request and keeps no table', async (_label, over) => {
    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) return makeDetail()
      if (path === `/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${REL}`) {
        return makeRows(1, over as Partial<CollectorRows>)
      }
      throw new Error('unexpected GET ' + path)
    })
    const wrapper = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    expect(vi.mocked(command)).not.toHaveBeenCalled()
    await settle()
    expect(wrapper.find('[data-collector-rows-table]').exists()).toBe(false)
    expect(must(wrapper, '[data-collector-rows-error]').text()).toContain('INVALID_RESPONSE')
    expect(vi.mocked(command)).not.toHaveBeenCalled()
  })

  it('discards a late sample-page failure after a newer refresh succeeds', async () => {
    const first = deferred<CollectorRows>()
    let rowsCall = 0
    vi.mocked(get).mockImplementation((path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) return Promise.resolve(makeDetail())
      if (path === `/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${REL}`) {
        rowsCall++
        return rowsCall === 1
          ? first.promise
          : Promise.resolve(makeRows(1, { rows: [{ day: '2025-01-03', close: 3.5 }, ...Array.from({ length: 4 }, (_, i) => ({ day: `2025-01-0${i + 4}`, close: i + 2 }))] }))
      }
      throw new Error('unexpected GET ' + path)
    })
    const wrapper = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    await settle()
    await must(wrapper, '[data-collector-detail-refresh]').trigger('click')
    await settle()
    expect(must(wrapper, '[data-collector-rows-table]').text()).toContain('2025-01-03')
    first.reject(Object.assign(new Error('late'), { code: 'SOURCE_NOT_FOUND' }))
    await settle()
    expect(wrapper.find('[data-collector-rows-error]').exists()).toBe(false)
    expect(must(wrapper, '[data-collector-rows-table]').text()).toContain('2025-01-03')
  })
})

describe('collector detail schema and summary', () => {
  it('shows the complete table schema, files and copyable full summary', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) return makeDetail({
        spec: {
          ...makeSummary().spec,
          columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }, { name: 'volume', type: 'INTEGER' }],
          keys: ['day', 'close'],
          time_column: 'day',
          expected_rows: 42,
        },
        latest: makeLatest({ files: ['collector.sqlite', 'manifest.json'] }),
      })
      if (path === `/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${REL}`) return makeRows(1)
      throw new Error('unexpected GET ' + path)
    })
    const wrapper = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    expect(vi.mocked(command)).not.toHaveBeenCalled()
    await settle()
    const schema = must(wrapper, '[data-collector-schema]')
    expect(schema.text()).toContain('daily_quotes')
    expect(schema.text()).toContain('day')
    expect(schema.text()).toContain('TEXT')
    expect(schema.text()).toContain('close')
    expect(schema.text()).toContain('REAL')
    expect(schema.text()).toContain('volume')
    expect(schema.text()).toContain('INTEGER')
    expect(schema.text()).toContain('day, close')
    expect(schema.text()).toContain('day')
    expect(schema.text()).toContain('42')
    const files = must(wrapper, '[data-collector-files]')
    expect(files.text()).toContain('collector.sqlite')
    expect(files.text()).toContain('manifest.json')
    const summary = must(wrapper, '[data-collector-full-summary]')
    for (const value of [PIN, SHA, `production/collectors/${PIN}/collect.py`, `.venv/bin/python -I -m factorlab collect ${PIN}`, REL]) {
      expect(summary.text()).toContain(value)
    }
    const copy = must(wrapper, '[data-collector-copy-command]')
    await copy.trigger('click')
    await flushPromises()
    expect(writeText).toHaveBeenCalledWith(`.venv/bin/python -I -m factorlab collect ${PIN}`)
    expect(copy.text()).toContain('已复制')
    expect(vi.mocked(command)).not.toHaveBeenCalled()
  })

  it('renders null schema fields as em dashes and rejects mismatched totals', async () => {
    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) return makeDetail({
        spec: { ...makeSummary().spec, time_column: null, expected_rows: null, keys: [] },
        latest: makeLatest({ files: [] }),
      })
      if (path === `/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${REL}`) {
        return makeRows(1, { rows: [], total: 0 })
      }
      throw new Error('unexpected GET ' + path)
    })
    const wrapper = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    await settle()
    const schema = must(wrapper, '[data-collector-schema]')
    expect(must(wrapper, '[data-collector-time-column]').text()).toBe('—')
    expect(must(wrapper, '[data-collector-expected-rows]').text()).toBe('—')
    expect(schema.text()).toContain('—')
    expect(must(wrapper, '[data-collector-files]').text()).toContain('—')
    expect(wrapper.find('[data-collector-rows-table]').exists()).toBe(false)
    expect(wrapper.find('[data-collector-rows-empty]').exists()).toBe(false)
    expect(must(wrapper, '[data-collector-rows-error]').text()).toContain('INVALID_RESPONSE')
  })

  it('renders null cells as em dashes and switches labels to English', async () => {
    setLocale('en')
    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) return makeDetail()
      if (path === `/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${REL}`) {
        return makeRows(1, { rows: [{ day: '2025-01-02', close: null }, ...Array.from({ length: 4 }, (_, i) => ({ day: `2025-01-0${i + 4}`, close: i + 2 }))] })
      }
      throw new Error('unexpected GET ' + path)
    })
    const wrapper = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    await settle()
    const table = must(wrapper, '[data-collector-rows-table]')
    const cells = table.findAll('tbody td')
    expect(cells[1].text()).toBe('—')
    expect(wrapper.text()).toContain('Refresh')
    expect(wrapper.text()).toContain('Collection script detail')
    expect(must(wrapper, '[data-collector-historical-label]').text()).toBe('Latest valid version')
    expect(must(wrapper, '[data-collector-rows-total]').text()).toContain('Total')
  })

  it('reports integrity errors as not collected and keeps failed/running collected flags separate', async () => {
    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) {
        return makeDetail({ status: 'integrity_error', collected: true, last_attempt: { status: 'failed', at: '2025-01-17T09:30:00Z', error_code: 'ARTIFACT_INTEGRITY' } })
      }
      throw new Error('unexpected GET ' + path)
    })
    const integrity = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    await settle()
    expect(must(integrity, '[data-collector-integrity-notice]').text()).toContain('本次产出物校验失败')
    expect(must(integrity, '[data-collector-collected]').text()).toBe('未采集')
    expect(must(integrity, '[data-collector-attempt]').text()).toContain('2025-01-17T09:30:00Z')
    expect(integrity.find('[data-collector-latest]').exists()).toBe(true)

    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) {
        return makeDetail({ status: 'failed', collected: true, last_attempt: { status: 'failed', at: '2025-01-17T09:30:00Z', error_code: 'COLLECTION_FAILED' } })
      }
      if (path === `/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${REL}`) return makeRows(1)
      throw new Error('unexpected GET ' + path)
    })
    const failed = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    await settle()
    expect(must(failed, '[data-collector-collected]').text()).toBe('已采集')
    expect(must(failed, '[data-collector-attempt]').text()).toContain('COLLECTION_FAILED')
    expect(must(failed, '[data-collector-attempt]').text()).toContain('2025-01-17T09:30:00Z')
    expect(failed.find('[data-collector-integrity-notice]').exists()).toBe(false)

    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) return makeDetail({ status: 'running', collected: false, last_attempt: null, latest: null })
      throw new Error('unexpected GET ' + path)
    })
    const running = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    await settle()
    expect(must(running, '[data-collector-collected]').text()).toBe('未采集')
    expect(must(running, '[data-collector-attempt]').text()).toBeTruthy()
    expect(running.find('[data-collector-rows-table]').exists()).toBe(false)
  })
})

describe('collector detail summary copy', () => {
  it('shows a readable summary with expandable copyable full values', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    const LONG_PATH = `production/collectors/${PIN}/` + 'nested/'.repeat(30) + 'collect.py'
    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) {
        return makeDetail({ latest: makeLatest({ files: ['collector.sqlite', LONG_PATH] }) })
      }
      if (path === `/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${REL}`) return makeRows(1)
      throw new Error('unexpected GET ' + path)
    })
    const wrapper = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    expect(vi.mocked(command)).not.toHaveBeenCalled()
    await settle()
    const readable = must(wrapper, '[data-collector-readable-summary]')
    expect(readable.text()).toContain('共 6 行')
    expect(readable.text()).toContain('2025-01-02 ~ 2025-01-15')
    expect(readable.text()).toContain('2025-01-16T08:00:00Z')
    const toggle = must(wrapper, '[data-collector-expand-summary]')
    expect(toggle.element.tagName).toBe('SUMMARY')
    expect(toggle.text()).toContain('展开完整值')
    expect(wrapper.find('[data-collector-summary-values]').exists()).toBe(true)
    const copy = must(wrapper, '[data-collector-copy-summary]')
    await copy.trigger('click')
    await settle()
    expect(writeText).toHaveBeenCalledTimes(1)
    const copiedText = String(writeText.mock.calls[0][0])
    expect(copiedText).toContain(PIN)
    expect(copiedText).toContain(SHA)
    expect(copiedText).toContain(LONG_PATH)
    expect(copiedText).toContain(REL)
    expect(copiedText).toContain(`.venv/bin/python -I -m factorlab collect ${PIN}`)
    expect(copiedText).toContain('collector.sqlite')
    expect(copy.text()).toContain('已复制')
    expect(vi.mocked(command)).not.toHaveBeenCalled()

    writeText.mockRejectedValueOnce(new Error('denied'))
    await copy.trigger('click')
    await settle()
    expect(copy.text()).toContain('复制完整值')
    expect(vi.mocked(command)).not.toHaveBeenCalled()
  })
})
