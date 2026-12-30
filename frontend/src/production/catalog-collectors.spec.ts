// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent, nextTick } from 'vue'
import Catalog from '../Catalog.vue'
import { command, get } from '../api'
import { setLocale } from '../studio/i18n'
import type { ProductionMeta } from './types'
import type { CollectorDetail, CollectorLatest, CollectorRows, CollectorSummary } from './collector-types'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn() }))
vi.mock('element-plus/es/components/pagination/style/css', () => ({}))
enableAutoUnmount(afterEach)

const A = 'a'.repeat(64)
const D = 'd'.repeat(64)
const E = 'e'.repeat(64)
const PIN_A = 'a'.repeat(64)
const PIN_B = 'b'.repeat(64)
const SHA = 'c'.repeat(64)
const SHA_B = 'd'.repeat(64)
const COMMAND = `.venv/bin/python -I -m factorlab collect ${PIN_A}`
const SCRIPT = 'def collect():\n    # <img src=x onerror="window.__collectorXss=1">\n    return [{"day": "2025-01-02", "close": 1.5}]\n'

function makeLatest(): CollectorLatest {
  return {
    release_sha256: SHA_B,
    table: 'daily_quotes',
    row_count: 6,
    columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }],
    start: '2025-01-02',
    end: '2025-01-15',
    collected_at: '2025-01-16T08:00:00Z',
    files: ['collector.sqlite', 'manifest.json'],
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
      dependencies: ['requests==2.32.3'],
      table: 'daily_quotes',
      columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }],
      keys: ['day'],
      time_column: 'day',
      expected_rows: 6,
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

function makeDetail(): CollectorDetail {
  return { ...makeSummary(), script: SCRIPT }
}

function makeRows(page: number): CollectorRows {
  if (page >= 2) {
    return {
      release_sha256: SHA_B,
      table: 'daily_quotes',
      columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }],
      rows: [{ day: '2025-01-15', close: 2.5 }],
      page: 2,
      page_size: 5,
      total: 6,
    }
  }
  return {
    release_sha256: SHA_B,
    table: 'daily_quotes',
    columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }],
    rows: [{ day: '2025-01-02', close: null }, ...Array.from({ length: 4 }, (_, i) => ({ day: `2025-01-0${i + 4}`, close: i + 2 }))],
    page: 1,
    page_size: 5,
    total: 6,
  }
}

function makeMeta(): ProductionMeta {
  return {
    run_id: 'run-1',
    skill: { name: 'factorlab-data', sha256: 'b'.repeat(64) },
    calls_enabled: false,
    base: A,
    current: D,
    revision: 4,
    releases: [{ name: 'prices', kind: 'dataset', version: '1.1', release_sha256: D, tables: ['bars', 'sessions'], parent: A }],
    local: {
      provider: 'LOCAL_RECIPE', name: 'local', mode: 'local', installed: true, auth: 'ready',
      models: [{ id: 'local-fast', efforts: ['low', 'medium'] }],
      revision: 'local-rev', description: '',
    },
  }
}

const artifacts = [{ name: 'prices', kind: 'dataset', version: '1.0', release_sha256: A, tables: ['bars', 'sessions'] }]
const options = { project: 'Demo', run_id: 'run-1', framework: '0.1.0', catalog: { L2: [] }, releases: {}, fills: 1 }

async function settle() {
  await flushPromises()
  await nextTick()
  await flushPromises()
  await flushPromises()
}

async function mountCatalog(initial = '/data') {
  const Stub = defineComponent({ template: '<div data-stub></div>' })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/data', component: Catalog },
      { path: '/data/produce', component: Stub },
      { path: '/', component: Stub },
    ],
  })
  await router.push(initial)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const wrapper = mount(Catalog, {
    attachTo: document.body,
    global: { plugins: [router, [VueQueryPlugin, { queryClient: client }]] },
  })
  await settle()
  return { wrapper, router, client }
}

beforeEach(() => {
  setLocale('zh-CN')
  delete (window as unknown as Record<string, unknown>).__collectorXss
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    const url = new URL(path, 'https://fixture.invalid')
    const q = url.searchParams
    if (url.pathname === '/api/studio/options') return options as never
    if (url.pathname === '/api/studio/production') return makeMeta() as never
    if (url.pathname === '/api/artifacts') return { items: artifacts, total: artifacts.length } as never
    if (url.pathname === '/api/artifacts/detail') return { artifact: { inputs: [] } } as never
    if (url.pathname === '/api/artifacts/table' || url.pathname === '/api/studio/production/table') {
      return { columns: ['sid'], items: [{ sid: 'A' }], total: 1 } as never
    }
    if (url.pathname === '/api/studio/collectors') return { collectors: [makeSummary()] } as never
    if (url.pathname === `/api/studio/collectors/${PIN_A}`) return makeDetail() as never
    if (url.pathname === `/api/studio/collectors/${PIN_A}/rows`) return makeRows(Number(q.get('page') ?? 1)) as never
    if (url.pathname === `/api/studio/collectors/${PIN_B}`) return { ...makeDetail(), pin: PIN_B } as never
    if (url.pathname === `/api/studio/collectors/${PIN_B}/rows`) return makeRows(Number(q.get('page') ?? 1)) as never
    throw new Error('unexpected GET ' + path)
  })
  vi.mocked(command).mockReset().mockRejectedValue(new Error('unexpected command'))
})

afterEach(() => {
  setLocale('zh-CN')
  delete (window as unknown as Record<string, unknown>).__collectorXss
})

describe('data center collectors', () => {
  it('shows the collector panel and opens detail through the URL query', async () => {
    const { wrapper, router } = await mountCatalog('/data')
    const panel = wrapper.find('[data-collector-panel]')
    expect(panel.exists()).toBe(true)
    const item = wrapper.find('[data-collector-item]')
    expect(item.exists()).toBe(true)
    expect(item.text()).toContain('Daily quotes')
    expect(get).toHaveBeenCalledWith('/api/studio/collectors')
    expect(command).not.toHaveBeenCalled()
    const open = wrapper.find('[data-collector-open]')
    expect(open.exists()).toBe(true)
    await open.trigger('click')
    await settle()
    expect(router.currentRoute.value.query.collector).toBe(PIN_A)
    const detail = wrapper.find('[data-collector-detail]')
    expect(detail.exists()).toBe(true)
    const script = detail.find('[data-collector-script]')
    expect(script.exists()).toBe(true)
    expect(script.element.textContent).toBe(SCRIPT)
    expect(wrapper.find('img').exists()).toBe(false)
    expect((window as unknown as Record<string, unknown>).__collectorXss).toBeUndefined()
    const rows = detail.find('[data-collector-rows-table]')
    expect(rows.exists()).toBe(true)
    expect(rows.text()).toContain('2025-01-02')
    expect(get).toHaveBeenCalledWith(`/api/studio/collectors/${PIN_A}`)
    expect(get).toHaveBeenCalledWith(`/api/studio/collectors/${PIN_A}/rows?page=1&page_size=5&release_sha256=${SHA_B}`)
    expect(command).not.toHaveBeenCalled()
  })

  it('rebuilds the selected collector from the URL after a fresh mount and closes through the query', async () => {
    const { wrapper, router } = await mountCatalog('/data?collector=' + PIN_A)
    const detail = wrapper.find('[data-collector-detail]')
    expect(detail.exists()).toBe(true)
    const script = detail.find('[data-collector-script]')
    expect(script.exists()).toBe(true)
    expect(script.element.textContent).toBe(SCRIPT)
    const rows = detail.find('[data-collector-rows-table]')
    expect(rows.exists()).toBe(true)
    expect(get).toHaveBeenCalledWith('/api/studio/collectors')
    expect(get).toHaveBeenCalledWith(`/api/studio/collectors/${PIN_A}`)
    expect(command).not.toHaveBeenCalled()

    const close = detail.find('[data-collector-detail-close]')
    expect(close.exists()).toBe(true)
    await close.trigger('click')
    await settle()
    expect(router.currentRoute.value.query.collector).toBeUndefined()
    expect(wrapper.find('[data-collector-detail]').exists()).toBe(false)

    const item = wrapper.find('[data-collector-item]')
    expect(item.exists()).toBe(true)
    await item.get('[data-collector-open]').trigger('click')
    await settle()
    expect(router.currentRoute.value.query.collector).toBe(PIN_A)
    expect(wrapper.find('[data-collector-detail]').exists()).toBe(true)
    expect(command).not.toHaveBeenCalled()
  })
})
