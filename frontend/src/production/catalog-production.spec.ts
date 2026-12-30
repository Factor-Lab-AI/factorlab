// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent } from 'vue'
// @ts-expect-error node builtins are provided by the test runner
import { readFileSync } from 'node:fs'
// @ts-expect-error node builtins are provided by the test runner
import { fileURLToPath } from 'node:url'
// @ts-expect-error node builtins are provided by the test runner
import { dirname, join } from 'node:path'
import Catalog from '../Catalog.vue'
import { command, get } from '../api'
import { setLocale } from '../studio/i18n'
import type { ProductionMeta } from './types'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn() }))
vi.mock('element-plus/es/components/pagination/style/css', () => ({}))
enableAutoUnmount(afterEach)

const sha = (ch: string, n = 64) => ch.repeat(n)
const A = sha('a')
const D = sha('d')
const F = sha('f')
const S = sha('s')
const R = sha('9')
const Y = sha('7')
const B = sha('b')

const artifacts = [
  { name: 'prices', kind: 'dataset', version: '1.0', release_sha256: A, tables: ['bars', 'sessions', 'membership'] },
  { name: 'reports_only', kind: 'dataset', version: '3.0', release_sha256: R, tables: ['reports'] },
  { name: 'drift', kind: 'factor', version: '1.0', release_sha256: F, tables: ['factors'] },
  { name: 'sim', kind: 'simulation', version: '2.0', release_sha256: S, tables: ['nav', 'fills'] },
]

function meta(over: Partial<ProductionMeta> = {}): ProductionMeta {
  return {
    run_id: 'run-1',
    skill: { name: 'factorlab-data', sha256: sha('b') },
    calls_enabled: false,
    base: A,
    current: D,
    revision: 4,
    releases: [
      { name: 'prices', kind: 'dataset', version: '1.1', release_sha256: D, tables: ['bars', 'sessions'], parent: A },
      { name: 'prices', kind: 'dataset', version: '1.0', release_sha256: A, tables: ['bars'], parent: '' },
      { name: 'reports_only', kind: 'dataset', version: '3.0', release_sha256: R, tables: ['reports'], parent: '' },
    ],
    local: {
      provider: 'LOCAL_RECIPE', name: 'local', mode: 'local', installed: true, auth: 'ready',
      models: [{ id: 'local-fast', efforts: ['low', 'medium'] }], revision: 'local-rev', description: '',
    },
    ...over,
  }
}

const options = {
  project: 'Demo', run_id: 'run-1', framework: '0.1.0',
  catalog: { L2: [{ id: 'drift', version: '1.0' }] }, releases: {}, fills: 1,
}

let production: ProductionMeta | Error
let tableAnswer: { columns: string[]; items: Record<string, unknown>[]; total: number }

function tableFor(name: string) {
  return {
    columns: ['sid', 'table'],
    items: [{ sid: 'A', table: name }],
    total: 1,
  }
}

beforeEach(() => {
  setLocale('zh-CN')
  production = meta()
  tableAnswer = tableFor('bars')
  vi.mocked(command).mockReset().mockRejectedValue(new Error('unexpected command'))
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    const url = new URL(path, 'https://fixture.invalid')
    const q = url.searchParams
    if (url.pathname === '/api/studio/options') return options as never
    if (url.pathname === '/api/studio/production') {
      if (production instanceof Error) throw production
      return production as never
    }
    if (url.pathname === '/api/artifacts') return { items: artifacts, total: artifacts.length } as never
    if (url.pathname === '/api/artifacts/detail') {
      return { artifact: { inputs: q.get('release_sha256') === S ? [{ name: 'drift', version: '1.0', release_sha256: F }] : [] } } as never
    }
    if (url.pathname === '/api/artifacts/table' || url.pathname === '/api/studio/production/table') {
      return tableFor(q.get('table') ?? '') as never
    }
    return [] as never
  })
})
afterEach(() => setLocale('zh-CN'))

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
  await flushPromises()
  await flushPromises()
  await flushPromises()
  return { wrapper, router, client }
}

it('lists saved source definitions separately and retrieves a script only for the exact identity', async () => {
  const ref = { source_id: A, script_sha256: D, collected: false,
    spec: { provider: 'yfinance', symbol: 'QQQ', days: 10, unit: 'sessions', interval: '1d' } }
  production = { ...meta(), sources: [ref] } as ProductionMeta
  const { wrapper } = await mountCatalog()
  const library = wrapper.get('[data-source-library]')
  expect(library.text()).toContain('QQQ')
  expect(vi.mocked(get)).not.toHaveBeenCalledWith('/api/studio/production/sources/' + A)
  vi.mocked(get).mockResolvedValueOnce({ ...ref, script: 'import yfinance' } as never)
  await library.get('[data-saved-source]').trigger('click')
  await flushPromises()
  expect(vi.mocked(get)).toHaveBeenCalledWith('/api/studio/production/sources/' + A)
  expect(library.get('[data-source-plan]').text()).toContain('10 个交易日')
  expect(library.get('[download]').attributes('download')).toContain('QQQ')
  expect(library.get('[data-source-plan]').text()).toContain('未采集')
  expect(library.text()).not.toContain('sample_daily')
})

it('disallows downloads when the source definition and the listed collection scope differ', async () => {
  const ref = { source_id: A, script_sha256: D, collected: false,
    spec: { provider: 'yfinance', symbol: 'QQQ', days: 10, unit: 'calendar', interval: '1d' } }
  production = { ...meta(), sources: [ref] } as ProductionMeta
  const { wrapper } = await mountCatalog()
  const library = wrapper.get('[data-source-library]')
  vi.mocked(get).mockResolvedValueOnce({ ...ref, spec: { ...ref.spec, days: 90 }, script: 'unrelated' } as never)
  await library.get('[data-saved-source]').trigger('click')
  await flushPromises()
  expect(library.get('[role=alert]').text()).toContain('数据源不可用')
  expect(library.find('[download]').exists()).toBe(false)
  await library.get('[data-saved-source]').trigger('click')
  expect(library.find('[role=alert]').exists()).toBe(false)
})

it('merges production releases into a single L1 bars card, selects current, and keeps added-version requests isolated', async () => {
  const { wrapper, router } = await mountCatalog('/data')
  expect(vi.mocked(get)).toHaveBeenCalledWith('/api/studio/production')
  const select = wrapper.get('select[aria-label="版本"]')
  expect(select.element).toHaveProperty('value', D)
  const values = select.findAll('option').map(o => (o.element as HTMLOptionElement).value)
  expect(values).toEqual([A, R, D, F, S])
  expect(values).not.toContain(Y)
  expect(values.filter(v => v === A)).toHaveLength(1)
  expect(values.filter(v => v === D)).toHaveLength(1)

  const cards = wrapper.findAll('.release-card')
  expect(cards).toHaveLength(4)
  expect(cards.filter(c => c.attributes('data-release') === D)).toHaveLength(1)
  expect(cards.filter(c => c.attributes('data-release') === A)).toHaveLength(0)
  expect(wrapper.find(`[data-release="${A}"]`).exists()).toBe(false)
  expect(wrapper.get(`.release-card[data-release="${D}"]`).classes()).toContain('on')
  expect(wrapper.find(`.release-card[data-release="${R}"]`).exists()).toBe(true)

  const tableUrls = vi.mocked(get).mock.calls.map(([p]) => p)
  expect(tableUrls).toContain(`/api/studio/production/table?release_sha256=${D}&table=bars&page=1&page_size=15`)
  expect(tableUrls.some(p => p.startsWith('/api/artifacts/table') && p.includes(D))).toBe(false)
  expect(tableUrls.some(p => p.includes('/api/artifacts/detail') && p.includes(D))).toBe(false)

  const parent = wrapper.get('.textlink[type="button"]')
  expect(parent.text()).toContain('prices · 1.0')
  await parent.trigger('click')
  await flushPromises()
  await flushPromises()
  expect(router.currentRoute.value.query.release).toBe(A)
  expect(vi.mocked(get)).toHaveBeenCalledWith(expect.stringContaining(`/api/artifacts/table?release_sha256=${A}&table=bars&page_size=15&page=1`))
  expect(vi.mocked(get)).toHaveBeenCalledWith(`/api/artifacts/detail?release_sha256=${A}`)
  expect(wrapper.findAll('.release-card')).toHaveLength(4)
  expect(wrapper.get(`.release-card[data-release="${A}"]`).classes()).toContain('on')
})

it('offers AI edit and new buttons only for bars datasets and navigates with exact release', async () => {
  const { wrapper, router } = await mountCatalog('/data')
  const edit = wrapper.find('button[aria-label="AI 修改"]')
  const create = wrapper.find('button[aria-label="新建行情数据"]')
  expect(edit.exists()).toBe(true)
  expect(create.exists()).toBe(true)
  if (!edit.exists() || !create.exists()) return
  expect(edit.text()).toContain('AI 修改')
  expect(create.find('svg').exists()).toBe(true)

  await edit.trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.path).toBe('/data/produce')
  expect(router.currentRoute.value.query).toEqual({ mode: 'edit', release: D })

  await router.push('/data')
  await flushPromises()
  await flushPromises()
  await wrapper.get('button[aria-label="新建行情数据"]').trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.path).toBe('/data/produce')
  expect(router.currentRoute.value.query).toEqual({ mode: 'new', release: D })
})

it('hides production actions for non-bars releases and keeps the existing artifact paths', async () => {
  const { wrapper, router } = await mountCatalog('/data?release=' + S)
  expect(wrapper.find('button[aria-label="AI 修改"]').exists()).toBe(false)
  expect(wrapper.find('button[aria-label="新建行情数据"]').exists()).toBe(false)
  expect(vi.mocked(get)).toHaveBeenCalledWith(expect.stringContaining(`/api/artifacts/table?release_sha256=${S}`))
  expect(vi.mocked(get)).toHaveBeenCalledWith(`/api/artifacts/detail?release_sha256=${S}`)
  expect(wrapper.get(`.release-card[data-release="${A}"]`).classes()).not.toContain('on')

  await router.push('/data?release=' + F)
  await flushPromises()
  await flushPromises()
  expect(wrapper.find('button[aria-label="AI 修改"]').exists()).toBe(false)
  expect(wrapper.find('button[aria-label="新建行情数据"]').exists()).toBe(false)
})

it('does not fall back for an unknown selected release and reports the failure', async () => {
  const { wrapper } = await mountCatalog('/data?release=' + Y)
  expect(wrapper.text()).toContain('该版本不在当前运行中')
  expect(wrapper.find('button[aria-label="AI 修改"]').exists()).toBe(false)
  const tableCalls = vi.mocked(get).mock.calls.map(([p]) => p).filter(p => p.includes('/table'))
  expect(tableCalls).toEqual([])
  expect(wrapper.find('.release-card[data-release="' + Y + '"]').exists()).toBe(false)
})

it('keeps the data center usable when production metadata is unavailable or has no query match', async () => {
  production = new Error('PRODUCTION_UNAVAILABLE')
  const { wrapper } = await mountCatalog('/data')
  const select = wrapper.get('select[aria-label="版本"]')
  expect(select.element).toHaveProperty('value', A)
  expect(wrapper.findAll('.release-card')).toHaveLength(4)
  expect(wrapper.find('button[aria-label="AI 修改"]').exists()).toBe(true)
  expect(wrapper.find('button[aria-label="新建行情数据"]').exists()).toBe(true)
  expect(vi.mocked(get)).toHaveBeenCalledWith(expect.stringContaining(`/api/artifacts/table?release_sha256=${A}`))
})

it('localizes the production actions and keeps reports-only releases out of the L1 card', async () => {
  const { wrapper } = await mountCatalog('/data?release=' + R)
  expect(wrapper.find('button[aria-label="AI 修改"]').exists()).toBe(false)
  expect(wrapper.find('button[aria-label="新建行情数据"]').exists()).toBe(false)
  setLocale('en')
  await flushPromises()
  const select = wrapper.find('select[aria-label="Release"]')
  expect(select.exists()).toBe(true)
  if (!select.exists()) return
  await select.setValue(D)
  await flushPromises()
  await flushPromises()
  const edit = wrapper.find('button[aria-label="AI edit"]')
  expect(edit.exists()).toBe(true)
  expect(wrapper.find('button[aria-label="New market data"]').exists()).toBe(true)
  if (edit.exists()) expect(edit.text()).toContain('AI edit')
})

it('shows the parent SHA fallback and a dash for fresh added versions without detail calls', async () => {
  const P1 = sha('1')
  const P2 = sha('2')
  const parentSha = sha('c')
  production = meta({
    releases: [
      { name: 'prices', kind: 'dataset', version: '1.2', release_sha256: P1, tables: ['bars'], parent: parentSha },
      { name: 'prices', kind: 'dataset', version: '1.3', release_sha256: P2, tables: ['bars'], parent: '' },
    ],
  })
  const { wrapper, router } = await mountCatalog('/data?release=' + P1)
  expect(wrapper.get(`code[title="${parentSha}"]`).text()).toBe('cccccccccccc')
  expect(vi.mocked(get).mock.calls.some(([p]) => p.includes('/api/artifacts/detail') && p.includes(P1))).toBe(false)
  expect(vi.mocked(get)).toHaveBeenCalledWith(`/api/studio/production/table?release_sha256=${P1}&table=bars&page=1&page_size=15`)
  await router.push('/data?release=' + P2)
  await flushPromises()
  await flushPromises()
  await flushPromises()
  const row = wrapper.findAll('.headline .row').find(item => item.text().includes('直接依赖'))!
  expect(row.text()).toContain('—')
  expect(wrapper.find(`.release-card[data-release="${P2}"]`).exists()).toBe(true)
  expect(vi.mocked(get).mock.calls.some(([p]) => p.includes('/api/artifacts/detail') && p.includes(P2))).toBe(false)
})

it('lays out the preview toolbar as a grid with filter before the action buttons and a square add button', async () => {
  const source = readFileSync(join(dirname(fileURLToPath(import.meta.url)), '..', 'Catalog.vue'), 'utf8')
  const { wrapper } = await mountCatalog('/data')
  const top = wrapper.get('.preview-top')
  expect(top.find('.table-choose h2').exists()).toBe(true)
  expect(top.find('.field-search').exists()).toBe(true)
  expect(top.find('.preview-actions .edit-action').exists()).toBe(true)
  expect(top.find('.preview-actions .create-action').exists()).toBe(true)
  expect(source).toMatch(/\.preview-top\s*\{[^}]*display:\s*grid[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)\s+auto\s+auto/s)
  expect(source).toMatch(/\.create-action\s*\{[^}]*width:\s*40px/s)
  expect(source).toMatch(/\.create-action\s*\{[^}]*height:\s*39px/s)
  expect(source).toMatch(/\.edit-action\s*\{[^}]*color:\s*#6cebd7/s)
  expect(source).toMatch(/@media\s*\(max-width:\s*650px\)\s*\{[\s\S]*?\.field-search\s*\{[^}]*grid-column:\s*1\/-1[^}]*grid-row:\s*2/s)
  expect(source).toMatch(/@media\s*\(max-width:\s*650px\)\s*\{[\s\S]*?\.preview-actions\s*\{[^}]*grid-column:\s*2/s)
})

it('passes production revision to SourceLibrary so transfer previews use the run context', async () => {
  const ref = { source_id: A, script_sha256: D, collected: false,
    spec: { provider: 'yfinance', symbol: 'QQQ', days: 10, unit: 'sessions', interval: '1d' } }
  production = { ...meta({ revision: 9 }), run_id: 'run-catalog', sources: [ref] } as ProductionMeta
  const { wrapper } = await mountCatalog()
  const library = wrapper.get('[data-source-library]')
  vi.mocked(get).mockResolvedValueOnce({ ...ref, script: 'import yfinance', collector: null } as never)
  await library.get('[data-saved-source]').trigger('click')
  await flushPromises()
  vi.mocked(command).mockResolvedValueOnce({
    ok: true, status: 'collector_ready', answer: 'COLLECTOR_READY',
    preview: {
      kind: 'collector', draft_id: 'e'.repeat(64), revision: 7, legacy_pin: A, pin: B,
      spec: {
        version: 1, provider: 'yfinance', title: 'Legacy QQQ quotes', description: 'desc',
        dependencies: [], table: 'qqq_daily', columns: [{ name: 'day', type: 'TEXT' }],
        keys: ['day'], time_column: 'day', expected_rows: 10,
      },
      script: 'def collect():\n    return []\n', script_sha256: D,
      script_path: `production/collectors/${B}/collect.py`,
      command: `.venv/bin/python -I -m factorlab collect ${B}`,
    },
  } as never)
  await library.get('[data-transfer-preview]').trigger('click')
  await flushPromises()
  expect(command).toHaveBeenCalledTimes(1)
  expect(vi.mocked(command).mock.calls[0].slice(0, 2)).toEqual(['production', 'preview_transfer_source'])
  expect(vi.mocked(command).mock.calls[0][2]).toEqual({ run_id: 'run-catalog', revision: 9, pin: A })
})
