// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent } from 'vue'
import ProductionPage from '../production/ProductionPage.vue'
import ComposePage from '../layers/ComposePage.vue'
import { closeHelp } from './guide'
import { setLocale } from './i18n'

const api = vi.hoisted(() => ({ get: vi.fn(), command: vi.fn(), putPreference: vi.fn() }))
vi.mock('../api', () => api)
enableAutoUnmount(afterEach)
afterEach(() => {
  closeHelp()
  setLocale('zh-CN')
  vi.resetAllMocks()
  document.body.innerHTML = ''
})

const A = 'a'.repeat(64)
const D = 'd'.repeat(64)
const B = 'b'.repeat(64)

type LayerKey = 'L1' | 'L2' | 'L3' | 'L4' | 'L5'
type StoredChatLike = { id: string; value: Record<string, unknown> } | null

function pref(id: string, selection: Record<string, unknown>, extra: Record<string, unknown> = {}) {
  const chat: Record<LayerKey, StoredChatLike> = {
    L1: id ? { id, value: selection } : null,
    L2: null,
    L3: null,
    L4: null,
    L5: null,
  }
  return {
    schema: 1,
    project_id: 'a1'.repeat(16),
    revision: 'r'.repeat(64),
    chat,
    history: { chat: { L1: [], L2: [], L3: [], L4: [], L5: [] } },
    ...extra,
  }
}

const SELECTION_CODEX = {
  provider: 'CODEX', mode: 'cli', model: 'gpt-a', effort: 'high', revision: 'rev-codex', local: false,
}
const SELECTION_LAB = {
  provider: 'LAB', mode: 'compatible', model: 'unit', effort: '', revision: 'rev-lab', local: false,
}
const CHANNELS = [
  {
    provider: 'CODEX', name: 'Codex', mode: 'cli', installed: true, auth: 'ready',
    revision: 'rev-codex', description: 'cli',
    models: [{ id: 'gpt-a', efforts: ['low', 'high'] }, { id: 'gpt-b', efforts: ['medium'] }],
    agent: {
      command: 'codex', orca_id: 'codex', adapter: 'native', source: 'path', catalog: 'orca',
      supported: true, enabled: true, preferred: false, is_default: true, model: 'gpt-b',
      effort: 'medium', stale: false, config_revision: 'cfg', calls_enabled: true,
    },
  },
  {
    provider: 'LAB', name: 'Lab HTTP', mode: 'compatible', installed: true, auth: 'ready',
    revision: 'rev-lab', description: 'http', models: [{ id: 'unit', efforts: ['high'] }],
  },
]

function productionMeta(callsEnabled = true) {
  return {
    run_id: 'run-1',
    skill: { name: 'factorlab-data', sha256: 'b'.repeat(64) },
    calls_enabled: callsEnabled,
    base: A, current: A, revision: 5,
    releases: [{ name: 'prices', kind: 'dataset', version: '1.1', release_sha256: D, tables: ['bars', 'sessions'], parent: A }],
    local: {
      provider: 'LOCAL_RECIPE', name: 'local', mode: 'local', installed: true, auth: 'ready',
      models: [{ id: 'local-fast', efforts: ['low', 'medium'] }, { id: 'local-review', efforts: ['medium', 'high'] }],
      revision: 'local-rev-1', description: 'offline rules',
    },
  }
}

async function settle() {
  await flushPromises()
  await new Promise(resolve => setTimeout(resolve, 12))
  await flushPromises()
  await flushPromises()
}

async function mountProduction(preferences: unknown, overrides: { put?: (action: string, payload: object, commandId?: string) => Promise<unknown> } = {}) {
  api.get.mockImplementation(async (path: string) => {
    if (path === '/api/studio/production') return productionMeta() as never
    if (path === '/api/studio/channels') return CHANNELS as never
    if (path === '/api/studio/preferences') return preferences as never
    throw new Error('unexpected GET ' + path)
  })
  api.command.mockRejectedValue(new Error('unexpected command'))
  api.putPreference.mockImplementation(overrides.put ?? (async (_action: string, payload: any) => ({
    ok: true, layer: payload.layer, id: 'v-saved', selection: payload.selection,
  })))
  const Stub = defineComponent({ template: '<div data-stub></div>' })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/data/produce', component: ProductionPage },
      { path: '/data', component: Stub }, { path: '/records', component: Stub }, { path: '/', component: Stub },
    ],
  })
  await router.push('/data/produce?mode=new')
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const wrapper = mount(ProductionPage, {
    attachTo: document.body,
    global: { plugins: [router, [VueQueryPlugin, { queryClient: client }] as never] },
  })
  await settle()
  return wrapper
}

async function openModelPicker(wrapper: ReturnType<typeof mount>) {
  const trigger = wrapper.get('.model-trigger')
  if (trigger.attributes('aria-expanded') !== 'true') await trigger.trigger('click')
  await settle()
}

async function chooseModel(wrapper: ReturnType<typeof mount>, key: string) {
  await openModelPicker(wrapper)
  if (!wrapper.find(`[data-model-key="${key}"]`).exists()) {
    const provider = key.split('::')[0]
    const rail = wrapper.findAll('[data-provider]').find(item => item.attributes('data-provider') === provider)
    if (rail) {
      await rail.trigger('click')
      await settle()
    }
  }
  await wrapper.get(`[data-model-key="${key}"]`).trigger('click')
  await settle()
}

async function chooseEffort(wrapper: ReturnType<typeof mount>, effort: string) {
  const trigger = wrapper.get('.effort-trigger')
  if (trigger.attributes('aria-expanded') !== 'true') await trigger.trigger('click')
  await settle()
  await wrapper.get(`[data-effort="${effort}"]`).trigger('click')
  await settle()
}

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

beforeEach(() => setLocale('zh-CN'))

it('production page restores a valid saved L1 choice and writes only on explicit user picks', async () => {
  const wrapper = await mountProduction(pref('v-l1', SELECTION_CODEX))
  expect(wrapper.get('.model-trigger').text()).toContain('gpt-a')
  expect(api.putPreference).not.toHaveBeenCalled()
  // Opening, searching and closing the picker never writes.
  await openModelPicker(wrapper)
  await wrapper.get('input[type="search"]').setValue('unit')
  await settle()
  await wrapper.get('.model-trigger').trigger('click')
  await settle()
  expect(api.putPreference).not.toHaveBeenCalled()
  await chooseModel(wrapper, 'LAB::unit')
  expect(api.putPreference).toHaveBeenCalledTimes(1)
  expect(api.putPreference.mock.calls[0][0]).toBe('chat')
  expect(api.putPreference.mock.calls[0][1]).toEqual({
    layer: 'L1',
    selection: { ...SELECTION_LAB, effort: 'high' },
    expected_revision: 'v-l1',
  })
  expect(typeof api.putPreference.mock.calls[0][2]).toBe('string')
  expect(wrapper.get('.model-trigger').text()).toContain('unit')
})

it('production page keeps a stale saved choice with a notice and refuses silent fallback or send', async () => {
  const stale = { ...SELECTION_CODEX, revision: 'rev-old' }
  const wrapper = await mountProduction(pref('v-old', stale))
  expect(wrapper.get('.model-trigger').text()).toContain('选择模型')
  expect(wrapper.get('[data-preference-notice]').text()).toContain('上次保存的模型选择已失效')
  expect(wrapper.get('.model-trigger').text()).not.toContain('gpt-b')
  await wrapper.get('#prompt').setValue('描述需求')
  await wrapper.get('.send').trigger('click')
  await settle()
  const alert = wrapper.get('[role="alert"]').text()
  expect(alert).toContain('PREFERENCE_STALE')
  expect(alert).toContain('上次保存的模型选择已失效')
  expect(api.command).not.toHaveBeenCalled()
  // Explicit pick replaces the stale choice and saves with the stale current revision.
  await chooseModel(wrapper, 'LAB::unit')
  expect(wrapper.find('[data-preference-notice]').exists()).toBe(false)
  expect(api.putPreference.mock.calls[0][1]).toMatchObject({
    expected_revision: 'v-old', selection: SELECTION_LAB,
  })
})

it('production page serializes rapid effort picks so a late reply cannot overwrite the latest choice', async () => {
  const first = deferred<any>()
  const second = deferred<any>()
  const queued = [first, second]
  const wrapper = await mountProduction(pref('v-l1', { ...SELECTION_CODEX, effort: 'low' }), {
    put: () => queued.shift()!.promise,
  })
  await chooseEffort(wrapper, 'high')
  await chooseEffort(wrapper, 'low')
  expect(api.putPreference).toHaveBeenCalledTimes(1)
  expect(api.putPreference.mock.calls[0][1]).toMatchObject({
    expected_revision: 'v-l1', selection: { ...SELECTION_CODEX, effort: 'high' },
  })
  first.resolve({ ok: true, id: 'v-high', layer: 'L1', selection: { ...SELECTION_CODEX, effort: 'high' } })
  await settle()
  expect(api.putPreference).toHaveBeenCalledTimes(2)
  expect(api.putPreference.mock.calls[1][1]).toMatchObject({
    expected_revision: 'v-high', selection: { ...SELECTION_CODEX, effort: 'low' },
  })
  second.resolve({ ok: true, id: 'v-low', layer: 'L1', selection: { ...SELECTION_CODEX, effort: 'low' } })
  await settle()
  expect(api.putPreference).toHaveBeenCalledTimes(2)
  expect(wrapper.get('.model-trigger').text()).toContain('gpt-a')
})

it('production page reports save failures without discarding the explicit local choice', async () => {
  const wrapper = await mountProduction(pref('v-l1', SELECTION_CODEX), {
    put: async () => { throw new Error('保存失败测试') },
  })
  await chooseModel(wrapper, 'LAB::unit')
  expect(wrapper.get('.model-trigger').text()).toContain('unit')
  expect(wrapper.get('[data-preference-error]').text()).toContain('偏好未保存')
})

it('production page degrades safely when preferences cannot be loaded', async () => {
  api.get.mockImplementation(async (path: string) => {
    if (path === '/api/studio/production') return productionMeta() as never
    if (path === '/api/studio/channels') return CHANNELS as never
    if (path === '/api/studio/preferences') throw new Error('offline')
    throw new Error('unexpected GET ' + path)
  })
  api.putPreference.mockResolvedValue({ ok: true, id: 'v1' })
  const Stub = defineComponent({ template: '<div data-stub></div>' })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/data/produce', component: ProductionPage }, { path: '/data', component: Stub }],
  })
  await router.push('/data/produce?mode=new')
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const wrapper = mount(ProductionPage, {
    attachTo: document.body,
    global: { plugins: [router, [VueQueryPlugin, { queryClient: client }] as never] },
  })
  await settle()
  expect(wrapper.get('.model-trigger').text()).toContain('选择模型')
  expect(wrapper.get('[data-preference-notice]').text()).toContain('无法读取')
  expect(api.putPreference).not.toHaveBeenCalled()
  await wrapper.get('#prompt').setValue('描述需求')
  await wrapper.get('.send').trigger('click')
  await settle()
  expect(api.command).not.toHaveBeenCalled()
  await chooseModel(wrapper, 'LAB::unit')
  expect(wrapper.get('.model-trigger').text()).toContain('unit')
  expect(wrapper.find('[data-preference-notice]').exists()).toBe(false)
})

const L2_INITIAL = {
  name: '原研究', layer: 'L2' as const, dataset: 'project' as const, generations: 1, iterations: 1, candidates: 1,
  patience: 0, min_delta: 0, budget: 1, seed: 7, profile_id: '' as const,
  params: { plugin: 'drift', lookback: 3 },
}
const L5_INITIAL = {
  name: '原账户', mode: 'replay' as const, strategy: 'strategy/a/v1', strategy_sha: 'c'.repeat(64),
  symbols: ['X', 'Y'], start: '2025-01-03', end_excl: '2025-01-29', benchmark: 'MKT',
  fee_bps: 5, slippage_bps: 1, initial_cash: 50000, frequency: '1d' as const,
}
function assistantMeta(layer: 'L2' | 'L5') {
  return {
    run_id: 'run-1', layer, source: '', source_name: '', target: layer === 'L2' ? 'drift' : 'strategy/a/v1',
    binding: B, skill: { name: layer === 'L2' ? 'factorlab-factors' : 'factorlab-replay', sha256: 'e'.repeat(64) },
    local: {
      provider: 'LOCAL_RULE', name: '本地规则', mode: 'local-rules', installed: true, auth: 'ready',
      models: [{ id: 'local-fast', efforts: [] }], revision: 'local-rev', description: '离线规则',
    },
    calls_enabled: true,
    initial: layer === 'L2' ? L2_INITIAL : L5_INITIAL,
    catalog: layer === 'L2' ? [{
      id: 'drift', version: '1.0', params: { trend_score: true },
      choices: { lookback: [3, 5], trend_score: [true, false] },
    }] : [],
    plans: layer === 'L5' ? [{
      strategy: 'strategy/a/v1', strategy_sha: 'c'.repeat(64), symbols: ['X', 'Y'],
      start: '2025-01-02', end_excl: '2025-01-30', benchmark: 'MKT', fee_bps: 4, slippage_bps: 2, initial_cash: 1000,
    }] : [],
  }
}

async function mountCompose(
  path: string,
  layer: 'L2' | 'L5',
  preferences: unknown,
  put?: (action: string, payload: object, commandId?: string) => Promise<unknown>,
) {
  api.get.mockImplementation(async (request: string) => {
    if (request.startsWith('/api/studio/assistant')) return assistantMeta(layer) as never
    if (request === '/api/studio/channels') return CHANNELS as never
    if (request === '/api/studio/preferences') return preferences as never
    throw new Error('unexpected GET ' + request)
  })
  api.command.mockRejectedValue(new Error('unexpected command'))
  api.putPreference.mockImplementation(put ?? (async (_action: string, payload: any) => ({
    ok: true, id: 'v-saved', selection: payload.selection,
  })))
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/research/compose', component: ComposePage },
      { path: '/books/compose', component: ComposePage },
      { path: '/research', component: defineComponent({ template: '<div>research-list</div>' }) },
      { path: '/books', component: defineComponent({ template: '<div>books-list</div>' }) },
      { path: '/records', component: defineComponent({ template: '<div>records</div>' }) },
    ],
  })
  await router.push(path)
  await router.isReady()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const view = mount(ComposePage, {
    attachTo: document.body,
    global: { plugins: [router, [VueQueryPlugin, { queryClient: client }] as never] },
  })
  await settle()
  return view
}

it('compose page restores the saved layer choice and saves explicit picks under that layer', async () => {
  const prefs = pref('', SELECTION_CODEX)
  prefs.chat.L2 = { id: 'v-l2', value: SELECTION_CODEX }
  const view = await mountCompose('/research/compose?layer=L2', 'L2', prefs)
  expect(view.get('.model-trigger').text()).toContain('gpt-a')
  expect(api.putPreference).not.toHaveBeenCalled()
  await openModelPicker(view)
  await view.get('input[type="search"]').setValue('unit')
  await settle()
  await view.get('.model-trigger').trigger('click')
  await settle()
  expect(api.putPreference).not.toHaveBeenCalled()
  await chooseModel(view, 'LAB::unit')
  expect(api.putPreference).toHaveBeenCalledTimes(1)
  expect(api.putPreference.mock.calls[0][1]).toEqual({
    layer: 'L2', selection: { ...SELECTION_LAB, effort: 'high' }, expected_revision: 'v-l2',
  })
})

it('compose page rejects a stale saved layer choice without silently switching or sending', async () => {
  const prefs = pref('', SELECTION_CODEX)
  prefs.chat.L2 = { id: 'v-old', value: { ...SELECTION_CODEX, revision: 'rev-old' } }
  const view = await mountCompose('/research/compose?layer=L2', 'L2', prefs)
  expect(view.get('.model-trigger').text()).toContain('选择模型')
  expect(view.get('[data-preference-notice]').text()).toContain('上次保存的模型选择已失效')
  await view.get('#prompt').setValue('lookback=5')
  await view.get('button.send').trigger('click')
  await settle()
  expect(view.get('.page-alert').text()).toContain('PREFERENCE_STALE')
  expect(api.command).not.toHaveBeenCalled()
})

it('books compose page saves explicit L5 picks under the L5 preference', async () => {
  const prefs = pref('', SELECTION_CODEX)
  prefs.chat.L5 = { id: 'v-l5', value: { ...SELECTION_LAB, effort: 'high' } }
  const view = await mountCompose('/books/compose?layer=L5', 'L5', prefs)
  expect(view.get('.model-trigger').text()).toContain('unit')
  await chooseModel(view, 'LOCAL_RULE::local-fast')
  expect(api.putPreference).toHaveBeenCalledTimes(1)
  expect(api.putPreference.mock.calls[0][1]).toMatchObject({
    layer: 'L5',
    expected_revision: 'v-l5',
    selection: {
      provider: 'LOCAL_RULE', mode: 'local-rules', model: 'local-fast', effort: '', revision: 'local-rev', local: true,
    },
  })
})

it('finishes the last explicit effort selection for its original layer when leaving the editor', async () => {
  const wait = deferred<unknown>()
  let index = 0
  const p = await mountProduction(pref('first', { ...SELECTION_CODEX, effort: 'low' }), {
    put: async (_a, payload: any) => ++index === 1
      ? wait.promise : { ok: true, layer: payload.layer, id: 'third', selection: payload.selection },
  })
  await chooseEffort(p, 'high')
  await chooseEffort(p, 'low')
  p.unmount()
  wait.resolve({ ok: true, id: 'second', layer: 'L1', selection: SELECTION_CODEX })
  await settle()
  expect(api.putPreference).toHaveBeenCalledTimes(2)
  expect(api.putPreference.mock.calls[1][1]).toEqual({
    expected_revision:'second', layer:'L1', selection:{...SELECTION_CODEX,effort:'low'},
  })
  expect(api.command).not.toHaveBeenCalled()
})

it('keeps the selection from a competing tab, and never submits a model request during recovery', async () => {
  const data = pref('first', SELECTION_CODEX)
  const p = await mountProduction(data, {put: async () => {
    data.chat.L1 = { id:'elsewhere', value:{ ...SELECTION_CODEX, effort:'low' } }
    throw {status:409,code:'STALE_PREFERENCE'}
  }})
  await chooseModel(p,'LAB::unit')
  expect(api.putPreference).toHaveBeenCalledTimes(1)
  expect(p.get('[data-preference-error]').text()).toContain('其他页面')
  expect(api.command).not.toHaveBeenCalled()
})

it('reloads only the chosen layer after a completed change without replaying the input', async () => {
  const data = pref('v-l1', SELECTION_CODEX)
  const view = await mountCompose('/books/compose?layer=L5','L5',data,async (_action, payload: any)=>{
    data.chat.L5 = { id:'remember', value:payload.selection }
    return {ok:true,id:'remember',selection:payload.selection}
  })
  await chooseModel(view,'LAB::unit')
  view.unmount()
  const restored = await mountCompose('/books/compose?layer=L5','L5',data)
  expect(restored.get('.model-trigger').text()).toContain('unit')
  expect(data.chat.L1?.value).toEqual(SELECTION_CODEX)
  expect(api.putPreference).toHaveBeenCalledTimes(1)
  expect(api.command).not.toHaveBeenCalled()
})
