// @vitest-environment jsdom
// Coverage-only supplement (not a TDD cycle): exercises two CollectorDetail.vue
// branches that cycle jr-ui-redo-detail's retained spec does not reach — going
// back to an earlier sample-rows page via prevPage(), and displaying a
// rows-load failure (rowsError). Both behaviors were already implemented and
// passing as part of that cycle's minimal pagination/error-handling code; this
// file only adds test coverage and never changes CollectorDetail.vue or
// CollectorDetail.redo.spec.ts, and is not driven through tools/tdd.py.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import { get } from '../api'
import { setLocale } from '../studio/i18n'
import CollectorDetail from './CollectorDetail.vue'
import type { CollectorDetail as CollectorDetailType, CollectorLatest, CollectorRows, CollectorSummary } from './collector-types'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn() }))
enableAutoUnmount(afterEach)

const PIN = 'a'.repeat(64)
const SHA = 'b'.repeat(64)
const REL = 'c'.repeat(64)
const SCRIPT = 'def collect():\n    return []\n'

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
    script_path: `production/collectors/${PIN}/collect.py`,
    collected: true,
    status: 'collected',
    last_attempt: { status: 'collected', at: '2025-01-16T08:00:00Z', error_code: null },
    latest: makeLatest(),
    command: `.venv/bin/python -I -m factorlab collect ${PIN}`,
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

function must(wrapper: VueWrapper, selector: string) {
  const node = wrapper.find(selector)
  expect(node.exists()).toBe(true)
  return node
}

beforeEach(() => {
  setLocale('zh-CN')
  vi.mocked(get).mockReset()
})

afterEach(() => {
  setLocale('zh-CN')
})

describe('collector detail coverage supplement', () => {
  it('navigates back to an earlier page after moving forward', async () => {
    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) return makeDetail()
      if (path === `/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${REL}`) return makeRows(1)
      if (path === `/api/studio/collectors/${PIN}/rows?page=2&page_size=5&release_sha256=${REL}`) return makeRows(2)
      throw new Error('unexpected GET ' + path)
    })
    const wrapper = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    await settle()
    await must(wrapper, '[data-collector-rows-next]').trigger('click')
    await settle()
    expect(must(wrapper, '[data-collector-rows-table]').text()).toContain('2025-01-15')
    await must(wrapper, '[data-collector-rows-prev]').trigger('click')
    await settle()
    expect(must(wrapper, '[data-collector-rows-table]').text()).toContain('2025-01-02')
    expect(must(wrapper, '[data-collector-rows-prev]').attributes('disabled')).toBeDefined()
    expect(get).toHaveBeenCalledWith(`/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${REL}`)
  })

  it('shows a rows-load failure without rendering a stale table', async () => {
    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) return makeDetail()
      if (path === `/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${REL}`) {
        throw Object.assign(new Error('x'), { code: 'SOURCE_INTEGRITY' })
      }
      throw new Error('unexpected GET ' + path)
    })
    const wrapper = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    await settle()
    const rowsError = must(wrapper, '[data-collector-rows-error]')
    expect(rowsError.text()).toContain('完整性校验失败')
    expect(rowsError.text()).toContain('SOURCE_INTEGRITY')
    expect(wrapper.find('[data-collector-rows-table]').exists()).toBe(false)
  })
})
