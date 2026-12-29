// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent } from 'vue'
import ComposePage from './ComposePage.vue'
import { CommandNotice } from '../command-notice'
import { closeHelp } from '../studio/guide'
import { setLocale } from '../studio/i18n'

const api = vi.hoisted(() => ({ get: vi.fn(), command: vi.fn() }))
vi.mock('../api', () => api)
enableAutoUnmount(afterEach)
afterEach(() => {
  closeHelp()
  setLocale('zh-CN')
  vi.resetAllMocks()
  document.body.innerHTML = ''
})

const B = 'b'.repeat(64)
const D = 'd'.repeat(64)
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
const LOCAL = {
  provider: 'LOCAL_RULE', name: '本地规则', mode: 'local-rules', installed: true, auth: 'ready',
  models: [{ id: 'local-fast', efforts: [] }], revision: 'local-rev', description: '离线规则',
}
const SKILL = { name: 'factorlab-factors', sha256: 'e'.repeat(64) }
const PLUGIN = {
  id: 'drift', version: '1.0', params: { trend_score: true },
  choices: { lookback: [3, 5], trend_score: [true, false] },
}
const SLOPE = { id: 'slope', version: '2.0', params: {}, choices: { window: [4, 8] } }
const L2_INITIAL = {
  name: '保密旧名', layer: 'L2' as const, dataset: 'project' as const, generations: 1, iterations: 1, candidates: 1,
  patience: 0, min_delta: 0, budget: 1, seed: 7, profile_id: '' as const,
  params: { plugin: 'drift', lookback: 3 },
}
const L2_PREVIEW = {
  draft_id: 'draft-1', digest: D,
  config: { ...L2_INITIAL, name: '新研究', budget: 2, params: { plugin: 'drift', lookback: 5 } },
  trials: 2,
}
const PLAN = {
  strategy: 'strategy/a/v1', strategy_sha: 'a'.repeat(64), symbols: ['X', 'Y'],
  start: '2025-01-02', end_excl: '2025-01-30', benchmark: 'MKT', fee_bps: 4, slippage_bps: 2, initial_cash: 1000,
}
const L5_INITIAL = {
  name: '秘密账户', mode: 'replay' as const, strategy: PLAN.strategy, strategy_sha: PLAN.strategy_sha,
  symbols: ['X', 'Y'], start: '2025-01-03', end_excl: '2025-01-29', benchmark: 'MKT',
  fee_bps: 5, slippage_bps: 1, initial_cash: 50000, frequency: '1d' as const,
}
const REAL_CHANNELS = [
  {
    provider: 'LAB', name: 'Lab HTTP', mode: 'compatible', installed: true, auth: 'ready',
    revision: 'rev-lab', description: 'http', models: [{ id: 'unit', efforts: ['low', 'high'] }],
  },
  {
    provider: 'CLOUD', name: 'Cloud API', mode: 'compatible', installed: true, auth: 'ready',
    revision: 'rev-cloud', description: 'api', models: [{ id: 'pro', efforts: [] }],
  },
]

function l2Meta(over: Record<string, unknown> = {}) {
  return {
    run_id: 'run-1', layer: 'L2', source: '', source_name: '', target: 'drift', binding: B,
    skill: SKILL, local: LOCAL, calls_enabled: false, initial: L2_INITIAL,
    catalog: [PLUGIN, SLOPE], plans: [], ...over,
  }
}
function l5Meta(over: Record<string, unknown> = {}) {
  return {
    run_id: 'run-1', layer: 'L5', source: '', source_name: '', target: PLAN.strategy, binding: B,
    skill: { name: 'factorlab-replay', sha256: 'f'.repeat(64) }, local: LOCAL, calls_enabled: false,
    initial: L5_INITIAL, catalog: [], plans: [PLAN], ...over,
  }
}
function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}
async function settle() {
  await flushPromises()
  await flushPromises()
}
function standardGet(meta: unknown, channels: unknown = []) {
  return (path: string) => {
    if (path.startsWith('/api/studio/assistant')) return meta
    if (path === '/api/studio/preferences') return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
    if (path === '/api/studio/channels') return channels
    throw new Error('unexpected GET ' + path)
  }
}
function assistantParams(path: string) {
  const url = new URL(path, 'http://local')
  return Object.fromEntries(url.searchParams.entries())
}
async function mountCompose(path: string, getImpl: (path: string) => unknown | Promise<unknown>) {
  api.get.mockReset().mockImplementation(async (p: string) => await getImpl(p))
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
    global: { plugins: [router, [VueQueryPlugin, { queryClient: client }]] },
  })
  await settle()
  return { view, router }
}
function requireScope(view: ReturnType<typeof mount>) {
  const scope = view.find('[data-send-scope]')
  expect(scope.exists(), 'real model selection should render the shared send scope').toBe(true)
  return scope
}
function scopeField(scope: { get: (selector: string) => { text: () => string } }, key: string) {
  return scope.get(`[data-scope-key="${key}"]`).text()
}

it.each([
  {
    path: '/research/compose?layer=L2',
    meta: l2Meta({ calls_enabled: true }),
    layer: 'L2',
    skill: 'factorlab-factors',
    skillSha: 'eeeeeeeeeeee',
    fieldKey: 'plugin',
    fieldValue: 'drift · 1.0',
    message: 'lookback=5',
  },
  {
    path: '/research/compose?layer=L3',
    meta: l2Meta({
      layer: 'L3', target: 'ridge', calls_enabled: true,
      initial: { ...L2_INITIAL, layer: 'L3', params: { plugin: 'ridge' } },
      catalog: [{ id: 'ridge', version: '1.0', params: {}, choices: { alpha: [0.1, 1] } }],
    }),
    layer: 'L3',
    skill: 'factorlab-factors',
    skillSha: 'eeeeeeeeeeee',
    fieldKey: 'plugin',
    fieldValue: 'ridge · 1.0',
    message: 'alpha=1',
  },
  {
    path: '/research/compose?layer=L4',
    meta: l2Meta({
      layer: 'L4', target: 'leaders', calls_enabled: true,
      initial: { ...L2_INITIAL, layer: 'L4', params: { plugin: 'leaders' } },
      catalog: [{ id: 'leaders', version: '1.0', params: {}, choices: { count: [1, 2] } }],
    }),
    layer: 'L4',
    skill: 'factorlab-factors',
    skillSha: 'eeeeeeeeeeee',
    fieldKey: 'plugin',
    fieldValue: 'leaders · 1.0',
    message: 'count=2',
  },
  {
    path: '/books/compose?layer=L5',
    meta: l5Meta({ calls_enabled: true }),
    layer: 'L5',
    skill: 'factorlab-replay',
    skillSha: 'ffffffffffff',
    fieldKey: 'initial_cash',
    fieldValue: '50000',
    message: '初始资金 60000',
  },
] as const)('discloses the shared send scope and sends once in one click for $layer', async (item) => {
  api.command.mockResolvedValue({ ok: true, status: 'clarify', answer: '收到' })
  const { view } = await mountCompose(item.path, standardGet(item.meta, REAL_CHANNELS))
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(view.find('[data-action="confirm-send"]').exists()).toBe(false)
  const scope = requireScope(view)
  expect(scope.find('[data-scope-toggle]').exists()).toBe(true)
  expect(scope.get('[data-scope-toggle]').text()).toContain('Lab HTTP')
  expect(scope.classes()).toContain('model-note')
  const model = scope.get('.confirm-model').text()
  expect(model).toContain('Lab HTTP')
  expect(model).toContain('unit')
  expect(model).toContain('rev-lab')
  expect(model).toContain(item.layer)
  expect(model).toContain(item.skill)
  expect(model).toContain(item.skillSha)
  expect(scope.get('.confirm-message').text()).toContain('尚未输入')
  expect(scopeField(scope, item.fieldKey)).toContain(item.fieldValue)
  expect(api.command).not.toHaveBeenCalled()
  await view.get('#prompt').setValue(item.message)
  expect(scope.get('.confirm-message').text()).toContain(item.message)
  expect(api.command).not.toHaveBeenCalled()
  await view.get('button.send').trigger('click')
  await settle()
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(api.command).toHaveBeenCalledTimes(1)
  const [resource, action, payload, commandId] = api.command.mock.calls[0]
  expect(resource).toBe('assistant')
  expect(action).toBe('generate')
  expect(payload).toMatchObject({
    layer: item.layer, message: item.message, confirm_calls: true,
    model: { mode: 'compatible', provider: 'LAB', model: 'unit', effort: '', revision: 'rev-lab' },
  })
  expect(payload.model).not.toHaveProperty('local')
  expect(String(commandId)).toMatch(UUID)
  expect(view.text()).toContain('收到')
  expect(scope.get('.confirm-message').text()).not.toContain(item.message)
})

it('keeps the scope on the current model, channel, effort and text without sending while browsing', async () => {
  api.command.mockResolvedValue({ ok: true, status: 'clarify', answer: '收到' })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta({ calls_enabled: true }), REAL_CHANNELS))
  let scope = requireScope(view)
  expect(scope.get('.confirm-model').text()).toContain('Lab HTTP')
  expect(scope.get('.confirm-model').text()).toContain('unit')
  await view.get('#prompt').setValue('第一轮文本')
  expect(scope.get('.confirm-message').text()).toContain('第一轮文本')
  await view.get('.model-trigger').trigger('click')
  await view.get('[data-provider="CLOUD"]').trigger('click')
  expect(view.find('[data-model-key="CLOUD::pro"]').exists()).toBe(true)
  expect(scope.get('.confirm-model').text()).toContain('Lab HTTP')
  expect(scope.get('.confirm-model').text()).not.toContain('Cloud API')
  expect(api.command).not.toHaveBeenCalled()
  document.body.click()
  await settle()
  expect(view.find('.model-panel').exists()).toBe(false)
  expect(scope.get('.confirm-model').text()).toContain('unit')
  await view.get('.model-trigger').trigger('click')
  await view.get('[data-provider="CLOUD"]').trigger('click')
  await view.get('[data-model-key="CLOUD::pro"]').trigger('click')
  expect(scope.get('[data-scope-toggle]').text()).toContain('Cloud API')
  expect(scope.get('.confirm-model').text()).toContain('Cloud API')
  expect(scope.get('.confirm-model').text()).toContain('pro')
  expect(scope.get('.confirm-model').text()).toContain('rev-cloud')
  expect(scope.get('.confirm-model').text()).not.toContain('Lab HTTP')
  expect(api.command).not.toHaveBeenCalled()
  await view.get('.model-trigger').trigger('click')
  await view.get('[data-provider="LAB"]').trigger('click')
  await view.get('[data-model-key="LAB::unit"]').trigger('click')
  await view.get('.effort-trigger').trigger('click')
  await view.get('[data-effort="low"]').trigger('click')
  expect(view.get('.effort-trigger').text()).toContain('低')
  expect(scope.get('.confirm-model').text()).toContain('低')
  expect(api.command).not.toHaveBeenCalled()
  await view.get('#prompt').setValue('第二轮文本')
  expect(scope.get('.confirm-message').text()).toContain('第二轮文本')
  expect(scope.get('.confirm-message').text()).not.toContain('第一轮文本')
  await view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(1)
  expect(api.command.mock.calls[0][2]).toMatchObject({
    message: '第二轮文本', confirm_calls: true,
    model: { mode: 'compatible', provider: 'LAB', model: 'unit', effort: 'low', revision: 'rev-lab' },
  })
  await view.get('#prompt').setValue('第三轮文本')
  await view.get('.model-trigger').trigger('click')
  await view.get('[data-provider="CLOUD"]').trigger('click')
  await view.get('[data-model-key="CLOUD::pro"]').trigger('click')
  expect(scope.get('.confirm-model').text()).toContain('pro')
  expect(scope.get('.confirm-model').text()).toContain('默认')
  expect(api.command).toHaveBeenCalledTimes(1)
  await view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(2)
  expect(api.command.mock.calls[1][2]).toMatchObject({
    message: '第三轮文本', confirm_calls: true,
    model: { mode: 'compatible', provider: 'CLOUD', model: 'pro', effort: '', revision: 'rev-cloud' },
  })
  expect(String(api.command.mock.calls[1][3])).not.toBe(String(api.command.mock.calls[0][3]))
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
})

it('recomputes the send scope after switching targets and keeps the switch dialog', async () => {
  const getImpl = (path: string) => {
    if (path === '/api/studio/preferences') return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
    if (path === '/api/studio/channels') return REAL_CHANNELS
    const params = assistantParams(path)
    if (params.target === 'slope') {
      return l2Meta({
        target: 'slope', calls_enabled: true,
        initial: { ...L2_INITIAL, params: { plugin: 'slope', window: 4 } },
        catalog: [PLUGIN, { ...SLOPE, params: {}, choices: { window: [4, 8] } }],
      })
    }
    return l2Meta({ calls_enabled: true })
  }
  const { view, router } = await mountCompose('/research/compose?layer=L2', getImpl)
  const scope = requireScope(view)
  expect(scopeField(scope, 'plugin')).toContain('drift · 1.0')
  expect(scopeField(scope, 'params')).toContain('lookback=3')
  await view.get('#prompt').setValue('未发送输入')
  await view.get('[data-role="target"]').trigger('click')
  await view.get('[data-target-option="slope"]').trigger('click')
  expect(view.find('[data-modal="switch"]').exists()).toBe(true)
  expect(router.currentRoute.value.query).toEqual({ layer: 'L2' })
  expect(api.command).not.toHaveBeenCalled()
  await view.get('[data-action="confirm-switch"]').trigger('click')
  await settle()
  expect(router.currentRoute.value.query).toEqual({ layer: 'L2', target: 'slope' })
  const next = requireScope(view)
  expect(scopeField(next, 'plugin')).toContain('slope · 2.0')
  expect(scopeField(next, 'params')).toContain('window=4')
  expect(next.get('.confirm-message').text()).toContain('尚未输入')
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(api.command).not.toHaveBeenCalled()
})

it('shows the current draft configuration in the scope after switching from local to a real model', async () => {
  api.command
    .mockResolvedValueOnce({ ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: L2_PREVIEW })
    .mockResolvedValueOnce({ ok: true, status: 'clarify', answer: '收到' })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta({ calls_enabled: true }), REAL_CHANNELS))
  await view.get('.model-trigger').trigger('click')
  await view.get('[data-provider="LOCAL_RULE"]').trigger('click')
  await view.get('[data-model-key="LOCAL_RULE::local-fast"]').trigger('click')
  expect(view.find('[data-send-scope]').exists()).toBe(false)
  await view.get('#prompt').setValue('lookback=5')
  await view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(1)
  expect(api.command.mock.calls[0][2]).toMatchObject({ confirm_calls: false, message: 'lookback=5' })
  expect(view.find('[data-preview-card]').exists()).toBe(true)
  await view.get('.model-trigger').trigger('click')
  await view.get('[data-provider="LAB"]').trigger('click')
  await view.get('[data-model-key="LAB::unit"]').trigger('click')
  const scope = requireScope(view)
  expect(scopeField(scope, 'budget')).toContain('2')
  expect(scopeField(scope, 'params')).toContain('lookback=5')
  expect(scopeField(scope, 'param.lookback')).toContain('3 / 5')
  await view.get('#prompt').setValue('budget=3')
  expect(scope.get('.confirm-message').text()).toContain('budget=3')
  expect(api.command).toHaveBeenCalledTimes(1)
  await view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(2)
  expect(api.command.mock.calls[1][2]).toMatchObject({
    message: 'budget=3', confirm_calls: true,
    model: { provider: 'LAB', model: 'unit', effort: '', revision: 'rev-lab' },
  })
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
})

it('keeps edit sources, disclosures and excluded names, history and paths with one send per round', async () => {
  api.command.mockResolvedValue({ ok: true, status: 'clarify', answer: '收到' })
  const editL2 = l2Meta({
    source: 'run-old', source_name: '原研究机密', calls_enabled: true,
    initial: { ...L2_INITIAL, name: '保密旧名' },
  })
  const first = await mountCompose('/research/compose?layer=L2&source=run-old', standardGet(editL2, REAL_CHANNELS))
  let scope = requireScope(first.view)
  expect(first.view.get('h1').text()).toBe('AI 修改研究')
  expect(scopeField(scope, 'plugin')).toContain('drift · 1.0')
  expect(scopeField(scope, 'params')).toContain('lookback=3')
  expect(scope.get('.confirm-model').text()).toContain('L2')
  for (const hidden of ['保密旧名', '原研究机密', 'run-old', 'run-1', B]) {
    expect(scope.text()).not.toContain(hidden)
  }
  expect(first.view.find('[data-scope-key="name"]').exists()).toBe(false)
  expect(scope.text()).toContain('已有名称不会')
  expect(scope.text()).toContain('路径')
  expect(scope.text()).toContain('历史原话')
  await first.view.get('#prompt').setValue('name=新名称')
  expect(scope.get('.confirm-message').text()).toContain('name=新名称')
  expect(api.command).not.toHaveBeenCalled()
  await first.view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(1)
  expect(api.command.mock.calls[0][2]).toMatchObject({
    source: 'run-old', target: 'drift', message: 'name=新名称', confirm_calls: true,
  })
  await first.view.get('#prompt').setValue('budget=2')
  expect(scope.get('.confirm-message').text()).toContain('budget=2')
  expect(scope.get('.confirm-message').text()).not.toContain('name=新名称')
  await first.view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(2)
  expect(api.command.mock.calls[1][2]).toMatchObject({ source: 'run-old', message: 'budget=2', confirm_calls: true })
  expect(first.view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  first.view.unmount()

  api.command.mockReset().mockResolvedValue({ ok: true, status: 'clarify', answer: '收到' })
  const editL5 = l5Meta({
    source: 'acc-1', source_name: '旧账户机密', calls_enabled: true,
    initial: { ...L5_INITIAL, name: '秘密账户' },
  })
  const second = await mountCompose('/books/compose?layer=L5&source=acc-1', standardGet(editL5, REAL_CHANNELS))
  scope = requireScope(second.view)
  expect(second.view.get('h1').text()).toBe('AI 修改模拟盘')
  expect(scopeField(scope, 'initial_cash')).toContain('50000')
  expect(scopeField(scope, 'fee_bps')).toContain('5 bp')
  expect(scopeField(scope, 'window')).toContain('2025-01-03')
  expect(scopeField(scope, 'window')).toContain('2025-01-29')
  for (const hidden of ['秘密账户', '旧账户机密', 'strategy/a/v1', 'a'.repeat(64), 'acc-1', 'run-1', B]) {
    expect(scope.text()).not.toContain(hidden)
  }
  expect(scope.find('[data-scope-key="strategy"]').exists()).toBe(false)
  expect(scope.find('[data-scope-key="strategy_sha"]').exists()).toBe(false)
  await second.view.get('#prompt').setValue('初始资金 70000')
  expect(scope.get('.confirm-message').text()).toContain('初始资金 70000')
  expect(api.command).not.toHaveBeenCalled()
  await second.view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(1)
  expect(api.command.mock.calls[0][2]).toMatchObject({
    source: 'acc-1', layer: 'L5', message: '初始资金 70000', confirm_calls: true,
  })
})

it('keeps two clarification rounds on the latest text and scope, and updates scope after a draft', async () => {
  let step = 0
  api.command.mockImplementation(async () => {
    step += 1
    if (step === 1) return { ok: true, status: 'clarify', answer: '需要澄清' }
    if (step === 2) return { ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: L2_PREVIEW }
    return { ok: true, status: 'clarify', answer: '继续' }
  })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta({ calls_enabled: true }), REAL_CHANNELS))
  const scope = requireScope(view)
  await view.get('#prompt').setValue('第一轮旧话')
  expect(scope.get('.confirm-message').text()).toContain('第一轮旧话')
  expect(scopeField(scope, 'budget')).toContain('1')
  await view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(1)
  expect(api.command.mock.calls[0][2]).toMatchObject({ message: '第一轮旧话', confirm_calls: true })
  expect(view.text()).toContain('需要澄清')
  expect(view.find('[data-preview-card]').exists()).toBe(false)
  await view.get('#prompt').setValue('第二轮新话')
  expect(scope.get('.confirm-message').text()).toContain('第二轮新话')
  expect(scope.get('.confirm-message').text()).not.toContain('第一轮旧话')
  expect(scopeField(scope, 'budget')).toContain('1')
  expect(api.command).toHaveBeenCalledTimes(1)
  await view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(2)
  expect(api.command.mock.calls[1][2]).toMatchObject({ message: '第二轮新话', confirm_calls: true, prior: '' })
  expect(view.find('[data-preview-card]').exists()).toBe(true)
  expect(scopeField(scope, 'budget')).toContain('2')
  expect(scopeField(scope, 'params')).toContain('lookback=5')
  expect(scope.get('.confirm-message').text()).not.toContain('第二轮新话')
  await view.get('#prompt').setValue('按预算 2 继续')
  expect(view.find('[data-action="start-draft"]').exists()).toBe(false)
  expect(scope.get('.confirm-message').text()).toContain('按预算 2 继续')
  expect(scopeField(scope, 'budget')).toContain('2')
  expect(api.command).toHaveBeenCalledTimes(2)
  await view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(3)
  expect(api.command.mock.calls[2][2]).toMatchObject({
    message: '按预算 2 继续', confirm_calls: true, prior: 'draft-1',
  })
  const ids = api.command.mock.calls.map(call => String(call[3]))
  expect(new Set(ids).size).toBe(3)
  ids.forEach(id => expect(id).toMatch(UUID))
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
})

it('validates input, ignores IME composition and repeated Enter, and sends once', async () => {
  api.command.mockResolvedValue({ ok: true, status: 'clarify', answer: '收到' })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta({ calls_enabled: true }), REAL_CHANNELS))
  const prompt = view.get('#prompt')
  await prompt.setValue('   ')
  await view.get('button.send').trigger('click')
  await prompt.trigger('keydown', { key: 'Enter' })
  expect(api.command).not.toHaveBeenCalled()
  await prompt.setValue('x'.repeat(2401))
  await prompt.trigger('keydown', { key: 'Enter' })
  await settle()
  expect(view.get('.page-alert').text()).toContain('ASSISTANT_INPUT_INVALID')
  expect(api.command).not.toHaveBeenCalled()
  expect(requireScope(view).get('.confirm-message').text()).toContain('x'.repeat(2401))
  await prompt.setValue('lookback=5')
  await prompt.trigger('keydown', { key: 'Enter', isComposing: true })
  await prompt.trigger('keydown', { key: 'Enter', keyCode: 229 })
  await prompt.trigger('keydown', { key: 'Enter', repeat: true })
  await prompt.trigger('compositionstart')
  await prompt.trigger('keydown', { key: 'Enter' })
  expect(api.command).not.toHaveBeenCalled()
  await prompt.trigger('compositionend')
  await prompt.trigger('keydown', { key: 'Enter' })
  await settle()
  expect(api.command).toHaveBeenCalledTimes(1)
  expect(api.command.mock.calls[0][2]).toMatchObject({
    message: 'lookback=5', confirm_calls: true,
    model: { provider: 'LAB', model: 'unit', effort: '', revision: 'rev-lab' },
  })
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
})

it('guards busy double clicks and Enter while generating without duplicate commands', async () => {
  const pending = deferred<unknown>()
  api.command.mockImplementationOnce(() => pending.promise)
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta({ calls_enabled: true }), REAL_CHANNELS))
  await view.get('#prompt').setValue('lookback=5')
  const button = view.get('button.send').element as HTMLButtonElement
  button.click()
  button.click()
  await flushPromises()
  expect(api.command).toHaveBeenCalledTimes(1)
  expect(view.find('button.send.stop').exists()).toBe(true)
  expect(String(api.command.mock.calls[0][3])).toMatch(UUID)
  await view.get('#prompt').trigger('keydown', { key: 'Enter' })
  await flushPromises()
  expect(api.command).toHaveBeenCalledTimes(1)
  pending.resolve({ ok: true, status: 'clarify', answer: '收到' })
  await settle()
  expect(api.command).toHaveBeenCalledTimes(1)
  expect(view.text()).toContain('收到')
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
})

it('keeps unknown receipts and manual resends safe without automatic retry', async () => {
  api.command
    .mockRejectedValueOnce(new CommandNotice('unknown', 503))
    .mockResolvedValueOnce({ ok: true, status: 'clarify', answer: '已恢复' })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta({ calls_enabled: true }), REAL_CHANNELS))
  await view.get('#prompt').setValue('lookback=5')
  await view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(1)
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(view.get('.page-alert').classes()).toContain('unknown')
  expect(view.get('.page-alert').text()).toContain('ASSISTANT_UNKNOWN')
  expect(view.get('.page-alert .to-records').attributes('href')).toBe('/records')
  expect((view.get('#prompt').element as HTMLTextAreaElement).value).toBe('lookback=5')
  expect(requireScope(view).get('.confirm-message').text()).toContain('lookback=5')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(1)
  await view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(2)
  expect(api.command.mock.calls[1][2]).toMatchObject({ message: 'lookback=5', confirm_calls: true })
  expect(view.text()).toContain('已恢复')
})

it('keeps disabled real models from being called and uses the local offline path', async () => {
  api.command.mockResolvedValue({ ok: true, status: 'clarify', answer: '收到' })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta({ calls_enabled: false }), REAL_CHANNELS))
  expect(view.find('[data-send-scope]').exists()).toBe(false)
  expect(view.get('.model-note.local').text()).toContain('内置离线规则')
  expect(view.get('.model-note.local').text()).toContain('不调用外部模型')
  await view.get('.model-trigger').trigger('click')
  await view.get('[data-provider="LAB"]').trigger('click')
  expect(view.get('[data-model-key="LAB::unit"]').attributes()).toHaveProperty('disabled')
  await view.get('[data-model-key="LAB::unit"]').trigger('click')
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(view.get('.model-trigger').text()).toContain('内置离线规则')
  expect(view.find('[data-send-scope]').exists()).toBe(false)
  await view.get('#prompt').setValue('lookback=5')
  expect(api.command).not.toHaveBeenCalled()
  await view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(1)
  const payload = api.command.mock.calls[0][2]
  expect(payload).toMatchObject({
    message: 'lookback=5', confirm_calls: false,
    model: { mode: 'local-rules', provider: 'LOCAL_RULE', model: 'local-fast', effort: '', revision: 'local-rev' },
  })
  expect(payload.model).not.toHaveProperty('local')
})

it('localizes the send scope disclosure and preserves input across language switches', async () => {
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta({ calls_enabled: true }), REAL_CHANNELS))
  await view.get('#prompt').setValue('保留的输入')
  const zh = requireScope(view)
  expect(zh.get('[data-scope-toggle]').text()).toContain('发送至')
  expect(zh.get('[data-scope-toggle]').text()).toContain('查看范围')
  expect(zh.text()).toContain('结构化参数范围')
  expect(zh.text()).toContain('本轮文本中主动输入的名称')
  expect(zh.text()).toContain('已有名称不会')
  expect(zh.text()).toContain('历史原话')
  expect(zh.text()).toContain('不会沿用本轮授权')
  expect(zh.text()).not.toContain('确认只对本次内容有效')
  expect(zh.get('[data-scope-key="budget"]').text()).toContain('1')
  setLocale('en')
  await settle()
  expect((view.get('#prompt').element as HTMLTextAreaElement).value).toBe('保留的输入')
  const en = requireScope(view)
  expect(en.get('[data-scope-toggle]').text()).toContain('Send to')
  expect(en.get('[data-scope-toggle]').text()).toContain('View scope')
  expect(en.text()).toContain('Structured parameter scope')
  expect(en.text()).toContain('including any name you type in it')
  expect(en.text()).toContain('Existing names are not sent implicitly')
  expect(en.text()).toContain('earlier messages')
  expect(en.text()).toContain('never reuses this round’s authorization')
  expect(en.text()).not.toContain('本轮文本中主动输入的名称')
  expect(en.get('.confirm-message').text()).toContain('保留的输入')
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(view.find('[data-action="confirm-send"]').exists()).toBe(false)
  setLocale('zh-CN')
  await settle()
  expect((view.get('#prompt').element as HTMLTextAreaElement).value).toBe('保留的输入')
  expect(requireScope(view).text()).toContain('本轮文本中主动输入的名称')
})

it('keeps the offline note when local rules are selected or no model exists', async () => {
  const local = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta({ calls_enabled: false }), REAL_CHANNELS))
  expect(local.view.find('[data-send-scope]').exists()).toBe(false)
  expect(local.view.get('.model-note.local').text()).toContain('内置离线规则')
  setLocale('en')
  await settle()
  expect(local.view.get('.model-note.local').text()).toContain('Built-in offline rules')
  local.view.unmount()
  setLocale('zh-CN')
  const none = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta({
    calls_enabled: false, local: { ...LOCAL, models: [] },
  })))
  expect(none.view.find('[data-send-scope]').exists()).toBe(false)
  expect(none.view.get('.model-note.local').text()).toContain('内置离线规则')
  await none.view.get('#prompt').setValue('lookback=5')
  await none.view.get('button.send').trigger('click')
  await settle()
  expect(none.view.get('.page-alert').text()).toContain('MODEL_UNAVAILABLE')
  expect(api.command).not.toHaveBeenCalled()
})
