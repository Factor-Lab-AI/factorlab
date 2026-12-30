// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent } from 'vue'
import Catalog from '../Catalog.vue'
import ProductionPage from './ProductionPage.vue'
import { command, get } from '../api'
import { closeHelp } from '../studio/guide'
import { setLocale } from '../studio/i18n'
import type { ProductionMeta } from './types'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn() }))
vi.mock('element-plus/es/components/pagination/style/css', () => ({}))
enableAutoUnmount(afterEach)

const A = 'a'.repeat(64)
const PIN = 'e2564b1272eb1f916b0ed5808a4cdda72cc7d7027966bb23a0f24487df5069e4'
const LEGACY = 'f'.repeat(64)
const SHA = 'c643be48daecda1eb6a3543f2581a49d4dd74d0176796e4f8e839dd9d018afa1'
const DRAFT = '0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef'
const RELEASE = 'a'.repeat(64)
const RUN = 'run-fixture-1'

const SPEC = {
  version: 1 as const, provider: 'Fixture', title: '样本', description: '两条离线记录', dependencies: [],
  table: 'quotes',
  columns: [{ name: 'day', type: 'TEXT' as const }, { name: 'value', type: 'REAL' as const }],
  keys: ['day'], time_column: 'day', expected_rows: 2,
}
const SCRIPT = 'def collect():\n    return [{"day":"2026-01-02","value":1.5},{"day":"2026-01-05","value":2.0}]\n'
const SCRIPT_PATH = `production/collectors/${PIN}/collect.py`
const COLLECT_COMMAND = `.venv/bin/python -I -m factorlab collect ${PIN}`

const PREVIEW = {
  kind: 'collector' as const, draft_id: DRAFT, revision: 1, pin: PIN, spec: SPEC,
  script: SCRIPT, script_sha256: SHA, script_path: SCRIPT_PATH, command: COLLECT_COMMAND,
}
const SUMMARY = {
  pin: PIN, spec: SPEC, script_sha256: SHA, script_path: SCRIPT_PATH,
  collected: false, status: 'saved' as const, last_attempt: null, latest: null, command: COLLECT_COMMAND,
}
function readyEnvelope(preview: Record<string, unknown> = PREVIEW) {
  return { ok: true, status: 'collector_ready', answer: 'COLLECTOR_READY', preview }
}
function savedEnvelope(collector: Record<string, unknown> = SUMMARY) {
  return { ok: true, status: 'collector_saved', answer: 'COLLECTOR_SAVED', collector }
}
const LATEST = {
  release_sha256: RELEASE, table: 'quotes', row_count: 2, columns: SPEC.columns,
  start: '2026-01-02', end: '2026-01-05', collected_at: '2026-01-06T00:00:00Z', files: [],
}
const DETAIL = { ...SUMMARY, status: 'collected', collected: true, latest: LATEST, script: SCRIPT }
const ROWS = {
  release_sha256: RELEASE, table: 'quotes', columns: SPEC.columns,
  rows: [{ day: '2026-01-02', value: 1.5 }, { day: '2026-01-05', value: 2.0 }],
  page: 1, page_size: 5, total: 2,
}

const LEGACY_REF = {
  source_id: LEGACY, script_sha256: 'b'.repeat(64), collected: false as const,
  spec: { provider: 'yfinance' as const, symbol: 'QQQ', interval: '1d' as const, days: 10, unit: 'sessions' as const },
}
const LEGACY_DETAIL = {
  ...LEGACY_REF, script: 'import yfinance as yf\n', collector: null,
}

function meta(): ProductionMeta {
  return {
    run_id: RUN, skill: { name: 'factorlab-data', sha256: 'b'.repeat(64) }, calls_enabled: false,
    base: A, current: A, revision: 1, releases: [{
      name: 'bars', kind: 'bars', version: '1.0', release_sha256: A, tables: ['bars'], parent: '',
    }], sources: [LEGACY_REF],
    local: {
      provider: 'LOCAL_RECIPE', name: 'local', mode: 'local', installed: true, auth: 'ready',
      models: [{ id: 'local-fast', efforts: ['low', 'medium'] }],
      revision: 'local-rev-1', description: 'offline rules',
    },
  }
}

let saved = false

function installApi() {
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    if (path === '/api/studio/production') return meta() as never
    if (path === '/api/studio/preferences') return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
    if (path === '/api/studio/channels') return [] as never
    if (path === '/api/studio/options') return { project: 'Demo', run_id: RUN, framework: '0.1.0', catalog: {}, releases: {}, fills: 0 } as never
    if (path === '/api/artifacts') return { items: [{ name: 'bars', kind: 'bars', version: '1.0', release_sha256: A, tables: ['bars'] }], total: 1 } as never
    if (path === '/api/studio/collectors') return { collectors: saved ? [SUMMARY] : [] } as never
    if (path === `/api/studio/collectors/${PIN}`) return (saved ? DETAIL : null) as never
    if (path.startsWith(`/api/studio/collectors/${PIN}/rows?`)) return (saved ? ROWS : null) as never
    if (path.startsWith('/api/studio/collectors/')) throw Object.assign(new Error('not found'), { code: 'SOURCE_NOT_FOUND' })
    if (path === '/api/studio/production/sources/' + LEGACY) return LEGACY_DETAIL as never
    if (path === `/api/studio/production/${A}`) throw Object.assign(new Error('missing'), { code: 'PRODUCTION_UNKNOWN' })
    if (path.startsWith('/api/artifacts/table')) return { columns: ['sid'], items: [], total: 0 } as never
    if (path.startsWith('/api/artifacts/detail')) return { artifact: { inputs: [] } } as never
    throw new Error('unexpected GET ' + path)
  })
  vi.mocked(command).mockReset().mockRejectedValue(new Error('unexpected command'))
}

const Stub = defineComponent({ template: '<div data-stub></div>' })

async function settle() {
  await flushPromises()
  await new Promise(resolve => setTimeout(resolve, 12))
  await flushPromises()
  await flushPromises()
}

async function mountApp(path = '/data/produce?mode=new') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/data/produce', component: ProductionPage },
      { path: '/data', component: Catalog },
      { path: '/', component: Stub },
    ],
  })
  await router.push(path)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const wrapper = mount(defineComponent({
    template: '<router-view />',
  }), {
    attachTo: document.body,
    global: { plugins: [router, [VueQueryPlugin, { queryClient: client }] as never] },
  })
  await settle()
  return { wrapper, router, client }
}

beforeEach(() => {
  setLocale('zh-CN')
  closeHelp()
  saved = false
  installApi()
})
afterEach(() => {
  closeHelp()
  setLocale('zh-CN')
})

describe('production page collector route integration', () => {
  it('routes a saved collector to the real data center, restores detail by query on reopen, and keeps the legacy source library', async () => {
    // 1. New source -> collector preview -> save -> route to /data?collector=<pin>.
    const { wrapper, router, client } = await mountApp('/data/produce?mode=new')
    await wrapper.get('#prompt').setValue('用某数据网站采集一份指数')
    vi.mocked(command).mockResolvedValueOnce(readyEnvelope())
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.find('[data-collector-preview]').exists()).toBe(true)
    await wrapper.get('[data-save-collector]').trigger('click')
    saved = true
    vi.mocked(command).mockResolvedValueOnce(savedEnvelope())
    await wrapper.get('[data-confirm-collector]').trigger('click')
    await settle()
    await settle()
    expect(vi.mocked(command).mock.calls[1].slice(0, 3)).toEqual([
      'production', 'save_collector',
      { run_id: RUN, draft_id: DRAFT, revision: 1, pin: PIN },
    ])
    expect(router.currentRoute.value.fullPath).toBe('/data?collector=' + PIN)

    // 2. Real Catalog + real CollectorPanel + real CollectorDetail read back the saved collector.
    await settle()
    expect(wrapper.find('[data-source-library]').exists()).toBe(true)
    const item = wrapper.get(`[data-collector-item="${PIN}"]`)
    expect(item.text()).toContain('样本')
    expect(wrapper.find('[data-collector-detail]').exists()).toBe(true)
    await settle()
    expect(wrapper.get('[data-collector-script]').text()).toContain('def collect()')
    expect(wrapper.get('[data-collector-summary] [data-collector-command]').text()).toBe(COLLECT_COMMAND)
    expect(wrapper.find('[data-collector-rows-table]').exists()).toBe(true)
    expect(wrapper.get('[data-collector-rows-table]').text()).toContain('2026-01-05')
    expect(vi.mocked(get)).toHaveBeenCalledWith(`/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${RELEASE}`)

    // 3. Reopen the data center from scratch by query: detail is restored without any extra command.
    wrapper.unmount()
    client.clear()
    const reopened = await mountApp('/data?collector=' + PIN)
    await settle()
    expect(reopened.router.currentRoute.value.fullPath).toBe('/data?collector=' + PIN)
    expect(reopened.wrapper.find(`[data-collector-item="${PIN}"]`).exists()).toBe(true)
    await settle()
    expect(reopened.wrapper.get('[data-collector-detail]').text()).toContain('def collect()')
    expect(reopened.wrapper.get('[data-collector-rows-table]').text()).toContain('1.5')
    expect(command).toHaveBeenCalledTimes(2)
    reopened.wrapper.unmount()

    // 4. The legacy saved source still renders its transfer entry on /data?source=<pin>.
    const legacy = await mountApp('/data?source=' + LEGACY)
    await settle()
    expect(legacy.wrapper.find('[data-saved-source="' + LEGACY + '"]').exists()).toBe(true)
    expect(legacy.wrapper.get('[data-source-library]').text()).toContain('QQQ')
    expect(legacy.wrapper.find('[data-transfer-preview]').exists()).toBe(true)
    expect(legacy.wrapper.find('[data-legacy-collector]').exists()).toBe(false)
  })
})
