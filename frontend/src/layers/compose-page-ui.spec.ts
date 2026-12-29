// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent } from 'vue'
import ComposePage from './ComposePage.vue'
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
const LOCAL = {
  provider: 'LOCAL_RULE', name: '本地规则', mode: 'local-rules', installed: true, auth: 'ready',
  models: [{ id: 'local-fast', efforts: [] }], revision: 'local-rev', description: '离线规则',
}
const SKILL = { name: 'factorlab-factors', sha256: 'e'.repeat(64) }
const PLUGIN = { id: 'drift', version: '1.0', params: { trend_score: true }, choices: { lookback: [3, 5], trend_score: [true, false] } }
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
const L5_PREVIEW = {
  draft_id: 'draft-l5', digest: D,
  config: { ...L5_INITIAL, name: '新账户', initial_cash: 60000, fee_bps: 6, slippage_bps: 1 },
  trials: null,
}
const REAL_CHANNELS = [{
  provider: 'LAB', name: 'Lab HTTP', mode: 'compatible', installed: true, auth: 'ready',
  revision: 'rev-lab', description: 'http', models: [{ id: 'unit', efforts: ['low', 'high'] }],
}]

function l2Meta(over: Record<string, unknown> = {}) {
  return {
    run_id: 'run-1', layer: 'L2', source: '', source_name: '', target: 'drift', binding: B,
    skill: SKILL, local: LOCAL, calls_enabled: false, initial: L2_INITIAL, catalog: [PLUGIN], plans: [], ...over,
  }
}
function l5Meta(over: Record<string, unknown> = {}) {
  return {
    run_id: 'run-1', layer: 'L5', source: '', source_name: '', target: PLAN.strategy, binding: B,
    skill: { name: 'factorlab-replay', sha256: 'f'.repeat(64) }, local: LOCAL, calls_enabled: false,
    initial: L5_INITIAL, catalog: [], plans: [PLAN], ...over,
  }
}
function apiError(code: string, message = code) {
  return Object.assign(new Error(message), { code, status: 422 })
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

it.each([
  ['/research/compose?layer=L2', l2Meta({ calls_enabled: true })],
  ['/books/compose?layer=L5', l5Meta({ calls_enabled: true })],
] as const)('isolates model browsing from selection and the target picker at %s', async (path, meta) => {
  const { view } = await mountCompose(path, standardGet(meta, REAL_CHANNELS))
  const trigger = view.get('.model-trigger')
  await view.get('#prompt').setValue('保留草稿')
  await view.get('[data-role="target"]').trigger('click')
  expect(view.find('.target-panel').exists()).toBe(true)
  await trigger.trigger('click')
  expect(view.find('.target-panel').exists()).toBe(false)
  expect(view.findAll('[data-model-key]').map(row => row.text())).toEqual(['unit'])
  const search = view.get('.model-panel input[type="search"]')
  await search.setValue('  local-fast ')
  expect(view.find('[data-model-key="LAB::unit"]').exists()).toBe(false)
  expect(view.get('[data-model-key="LOCAL_RULE::local-fast"]').attributes('aria-pressed')).toBe('false')
  expect(trigger.text()).toContain('Lab HTTP')
  document.body.click()
  await settle()
  expect(view.find('.model-panel').exists()).toBe(false)
  await trigger.trigger('click')
  expect(view.get('[data-model-key="LAB::unit"]').attributes('aria-pressed')).toBe('true')
  await view.get('[data-provider="LOCAL_RULE"]').trigger('click')
  expect(view.find('[data-model-key="LAB::unit"]').exists()).toBe(false)
  await view.get('[data-model-key="LOCAL_RULE::local-fast"]').trigger('click')
  expect(view.find('.model-panel').exists()).toBe(false)
  expect(trigger.text()).toContain('内置离线规则')
  expect(view.get('#prompt').element).toHaveProperty('value', '保留草稿')
  await trigger.trigger('click')
  expect(view.find('[data-effort="high"]').exists()).toBe(false)
  await view.get('[data-role="target"]').trigger('click')
  expect(view.find('.model-panel').exists()).toBe(false)
  expect(view.find('.target-panel').exists()).toBe(true)
  expect(api.command).not.toHaveBeenCalled()
})

it('shows the agent default at send scope and in the transcript without renaming the request', async () => {
  const channels = [{ ...REAL_CHANNELS[0], mode: 'cli', models: [{ id: '@agent-default', efforts: [] }] }]
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta({ calls_enabled: true }), channels))
  setLocale('en')
  await settle()
  await view.get('#prompt').setValue('lookback=5')
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(view.find('[data-send-scope]').exists()).toBe(true)
  const scope = view.get('[data-send-scope]')
  expect(scope.find('[data-scope-toggle]').exists()).toBe(true)
  expect(scope.get('.confirm-model').text()).toContain('Follow agent default')
  expect(scope.get('.confirm-message').text()).toContain('lookback=5')
  expect(api.command).not.toHaveBeenCalled()
  api.command.mockResolvedValue({ ok: true, status: 'clarify', answer: 'Please clarify' })
  await view.get('button.send').trigger('click')
  await settle()
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(api.command).toHaveBeenCalledTimes(1)
  expect(api.command.mock.calls[0][2].confirm_calls).toBe(true)
  expect(api.command.mock.calls[0][2].model).toMatchObject({ provider: 'LAB', model: '@agent-default', effort: '' })
  expect(view.get('.author').text()).toContain('Follow agent default')
  expect(view.get('.user-bubble').text()).toContain('Follow agent default')
})

it('keeps the send scope on the current draft context, updates it on changes and sends local offline without a modal', async () => {
  let step = 0
  api.command.mockImplementation(async (_resource: string, action: string, payload: Record<string, unknown>) => {
    step += 1
    if (action === 'generate' && payload.confirm_calls === false) {
      return step === 1
        ? { ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: L2_PREVIEW }
        : { ok: true, status: 'clarify', answer: '请继续' }
    }
    return { ok: true, status: 'clarify', answer: '收到' }
  })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta({ calls_enabled: true }), REAL_CHANNELS))
  await view.get('.model-trigger').trigger('click')
  await view.get('[data-provider="LOCAL_RULE"]').trigger('click')
  await view.get('[data-model-key="LOCAL_RULE::local-fast"]').trigger('click')
  await view.get('#prompt').setValue('lookback=5')
  await view.get('button.send').trigger('click')
  await settle()
  expect(view.find('[data-preview-card]').exists()).toBe(true)
  expect(api.command).toHaveBeenCalledTimes(1)
  expect(view.find('[data-send-scope]').exists()).toBe(false)
  expect(view.get('.model-note.local').text()).toContain('内置离线规则')
  await view.get('.model-trigger').trigger('click')
  await view.get('[data-provider="LAB"]').trigger('click')
  await view.get('[data-model-key="LAB::unit"]').trigger('click')
  await view.get('#prompt').setValue('budget=3')
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(api.command).toHaveBeenCalledTimes(1)
  expect(view.find('[data-send-scope]').exists()).toBe(true)
  const dialog = view.get('[data-send-scope]')
  expect(dialog.text()).toContain('budget=3')
  expect(dialog.text()).toContain('Lab HTTP')
  expect(dialog.text()).toContain('unit')
  expect(dialog.text()).toContain('factorlab-factors')
  expect(dialog.text()).toContain('eeeeeeeeeeee')
  expect(dialog.text()).toContain('L2')
  const scope = (key: string) => dialog.get(`[data-scope-key="${key}"]`).text()
  expect(scope('budget')).toContain('2')
  expect(scope('params')).toContain('lookback=5')
  expect(scope('param.lookback')).toContain('3 / 5')
  expect(scope('generations')).toContain('1')
  expect(scope('iterations')).toContain('1')
  expect(scope('candidates')).toContain('1')
  expect(scope('patience')).toContain('0')
  expect(scope('min_delta')).toContain('0')
  expect(scope('seed')).toContain('7')
  expect(dialog.text()).not.toContain('保密旧名')
  expect(dialog.text()).not.toContain('新研究')
  expect(dialog.get('.confirm-message').text()).toContain('budget=3')
  await view.get('#prompt').setValue('budget=4')
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(dialog.get('.confirm-message').text()).toContain('budget=4')
  expect(api.command).toHaveBeenCalledTimes(1)
  await view.get('.model-trigger').trigger('click')
  await view.get('[data-provider="LOCAL_RULE"]').trigger('click')
  await view.get('[data-model-key="LOCAL_RULE::local-fast"]').trigger('click')
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(view.find('[data-send-scope]').exists()).toBe(false)
  expect(view.get('.model-note.local').text()).toContain('内置离线规则')
  expect((view.get('#prompt').element as HTMLTextAreaElement).value).toBe('budget=4')
  await view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(2)
  const offline = api.command.mock.calls[1]
  expect(offline[2]).toMatchObject({ message: 'budget=4', confirm_calls: false })
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
})

it('sends a real request in one click with the disclosed effort and scope', async () => {
  api.command.mockImplementation(async (_resource: string, action: string) => {
    if (action === 'generate') return { ok: true, status: 'clarify', answer: '收到' }
    throw new Error('unexpected')
  })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta({ calls_enabled: true }), REAL_CHANNELS))
  await view.get('#prompt').setValue('lookback=5')
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(view.find('[data-send-scope]').exists()).toBe(true)
  const scope = view.get('[data-send-scope]')
  expect(scope.get('[data-scope-toggle]').text()).toContain('Lab HTTP')
  expect(scope.get('.confirm-model').text()).toContain('unit')
  expect(scope.get('.confirm-model').text()).toContain('默认')
  expect(scope.get('.confirm-message').text()).toContain('lookback=5')
  expect(api.command).not.toHaveBeenCalled()
  await view.get('.effort-trigger').trigger('click')
  await view.get('[data-effort="low"]').trigger('click')
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(api.command).not.toHaveBeenCalled()
  expect(view.get('.effort-trigger').text()).toContain('低')
  expect(scope.get('.confirm-model').text()).toContain('低')
  await view.get('button.send').trigger('click')
  await settle()
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(api.command).toHaveBeenCalledTimes(1)
  const [resource, action, payload] = api.command.mock.calls[0]
  expect(resource).toBe('assistant')
  expect(action).toBe('generate')
  expect(payload.message).toBe('lookback=5')
  expect(payload.confirm_calls).toBe(true)
  expect(payload.model).toEqual({ mode: 'compatible', provider: 'LAB', model: 'unit', effort: 'low', revision: 'rev-lab' })
  expect(payload.model).not.toHaveProperty('local')
  expect(view.text()).toContain('收到')
})

it('shows the current draft simulation context without strategy path or digest in the send scope', async () => {
  let step = 0
  api.command.mockImplementation(async (_resource: string, action: string, payload: Record<string, unknown>) => {
    step += 1
    if (action !== 'generate') throw new Error('unexpected action')
    if (payload.confirm_calls === false) return { ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: L5_PREVIEW }
    return { ok: true, status: 'clarify', answer: '收到' }
  })
  const { view } = await mountCompose('/books/compose?layer=L5', standardGet(l5Meta({ calls_enabled: true }), REAL_CHANNELS))
  await view.get('.model-trigger').trigger('click')
  await view.get('[data-provider="LOCAL_RULE"]').trigger('click')
  await view.get('[data-model-key="LOCAL_RULE::local-fast"]').trigger('click')
  await view.get('#prompt').setValue('初始资金 60000')
  await view.get('button.send').trigger('click')
  await settle()
  expect(step).toBe(1)
  await view.get('.model-trigger').trigger('click')
  await view.get('[data-provider="LAB"]').trigger('click')
  await view.get('[data-model-key="LAB::unit"]').trigger('click')
  await view.get('#prompt').setValue('初始资金 70000')
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(view.find('[data-send-scope]').exists()).toBe(true)
  const dialog = view.get('[data-send-scope]')
  expect(dialog.get('.confirm-model').text()).toContain('Lab HTTP')
  expect(dialog.get('.confirm-model').text()).toContain('unit')
  expect(dialog.get('.confirm-model').text()).toContain('L5')
  expect(dialog.get('.confirm-model').text()).toContain('factorlab-replay')
  expect(dialog.get('.confirm-message').text()).toContain('初始资金 70000')
  const scope = (key: string) => dialog.get(`[data-scope-key="${key}"]`).text()
  expect(scope('initial_cash')).toContain('60000')
  expect(scope('fee_bps')).toContain('6 bp')
  expect(scope('slippage_bps')).toContain('1 bp')
  expect(scope('window')).toContain('2025-01-03')
  expect(scope('window')).toContain('2025-01-29')
  expect(scope('symbols')).toContain('X, Y')
  expect(scope('benchmark')).toContain('MKT')
  expect(scope('mode')).toContain('历史回放')
  expect(scope('plan_symbols')).toContain('X, Y')
  expect(scope('plan_window')).toContain('2025-01-02')
  expect(dialog.text()).not.toContain('strategy/a/v1')
  expect(dialog.text()).not.toContain('a'.repeat(64))
  expect(dialog.text()).not.toContain('新账户')
  expect(dialog.text()).not.toContain('秘密账户')
  expect(dialog.find('[data-scope-key="strategy"]').exists()).toBe(false)
  expect(dialog.find('[data-scope-key="strategy_sha"]').exists()).toBe(false)
  expect(api.command).toHaveBeenCalledTimes(1)
  await view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(2)
  expect(api.command.mock.calls[1][2]).toMatchObject({
    layer: 'L5', message: '初始资金 70000', confirm_calls: true,
    model: { mode: 'compatible', provider: 'LAB', model: 'unit', effort: '', revision: 'rev-lab' },
  })
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
})

it('supports Enter, Shift+Enter and IME composition on the prompt', async () => {
  api.command.mockResolvedValue({ ok: true, status: 'clarify', answer: '请补充' })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  const prompt = view.get('#prompt')
  await prompt.setValue('lookback=5')
  await prompt.trigger('keydown', { key: 'Enter', isComposing: true })
  await prompt.trigger('keydown', { key: 'Enter', shiftKey: true })
  expect(api.command).not.toHaveBeenCalled()
  await prompt.trigger('keydown', { key: 'Enter' })
  await settle()
  expect(api.command).toHaveBeenCalledTimes(1)
  expect(api.command.mock.calls[0][2]).toMatchObject({ message: 'lookback=5' })
  await prompt.setValue('继续')
  await prompt.trigger('keydown', { key: 'Enter', keyCode: 229 })
  expect(api.command).toHaveBeenCalledTimes(1)
})

it('switches language without losing input and shows the Skill dialog', async () => {
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  await view.get('#prompt').setValue('未发送中文需求')
  setLocale('en')
  await settle()
  expect(view.get('h1').text()).toBe('AI new research')
  expect(view.get('button.send').attributes('aria-label')).toBe('Send')
  expect((view.get('#prompt').element as HTMLTextAreaElement).value).toBe('未发送中文需求')
  expect(view.get('.manual-link').text()).toBe('Manual form')
  await view.get('[data-role="skill"]').trigger('click')
  const dialog = view.get('[data-modal="skill"]')
  expect(dialog.text()).toContain('factorlab-factors')
  expect(dialog.text()).toContain('e'.repeat(64))
  expect(dialog.text()).toContain('never executes code')
  await dialog.get('[data-action="cancel-modal"]').trigger('click')
  expect((view.get('#prompt').element as HTMLTextAreaElement).value).toBe('未发送中文需求')
  setLocale('zh-CN')
  await settle()
  expect(view.get('h1').text()).toBe('AI 新建研究')
  expect((view.get('#prompt').element as HTMLTextAreaElement).value).toBe('未发送中文需求')
})

it('resets the conversation, draft and prior id after confirmation', async () => {
  api.command
    .mockResolvedValueOnce({ ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: L2_PREVIEW })
    .mockResolvedValueOnce({ ok: true, status: 'clarify', answer: '请补充' })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  await view.get('#prompt').setValue('lookback=5')
  await view.get('button.send').trigger('click')
  await settle()
  expect(view.find('[data-preview-card]').exists()).toBe(true)
  await view.get('.reset-btn').trigger('click')
  expect(view.find('[data-modal="reset"]').exists()).toBe(true)
  await view.get('[data-action="cancel-modal"]').trigger('click')
  expect(view.find('[data-preview-card]').exists()).toBe(true)
  await view.get('.reset-btn').trigger('click')
  await view.get('[data-action="confirm-reset"]').trigger('click')
  await settle()
  expect(view.find('[data-preview-card]').exists()).toBe(false)
  expect(view.find('.user-bubble').exists()).toBe(false)
  expect((view.get('#prompt').element as HTMLTextAreaElement).value).toBe('')
  expect(view.findAll('.suggestion-chip').length).toBeGreaterThan(0)
  await view.get('#prompt').setValue('lookback=3')
  await view.get('button.send').trigger('click')
  await settle()
  expect(api.command.mock.calls[1][2]).toMatchObject({ message: 'lookback=3', prior: '' })
})

it('falls back to offline rules when channels fail and blocks sends without any model option', async () => {
  const getImpl = (path: string) => {
    if (path === '/api/studio/preferences') return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
    if (path === '/api/studio/channels') throw new Error('channels down')
    return l2Meta()
  }
  const { view } = await mountCompose('/research/compose?layer=L2', getImpl)
  expect(view.get('.channels-warning').text()).toContain('模型目录读取失败')
  expect(view.findAll('.suggestion-chip').length).toBeGreaterThan(0)
  view.unmount()
  const noModels = l2Meta({ local: { ...LOCAL, models: [] } })
  const second = await mountCompose('/research/compose?layer=L2', standardGet(noModels))
  await second.view.get('#prompt').setValue('lookback=5')
  await second.view.get('button.send').trigger('click')
  await settle()
  expect(second.view.get('.page-alert').text()).toContain('MODEL_UNAVAILABLE')
  expect(api.command).not.toHaveBeenCalled()
})

it('disables unavailable real models when the host has not enabled calls', async () => {
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta({ calls_enabled: false }), REAL_CHANNELS))
  await view.get('.model-trigger').trigger('click')
  await view.get('[data-provider="LAB"]').trigger('click')
  expect(view.get('[data-model-key="LAB::unit"]').attributes()).toHaveProperty('disabled')
  expect(view.get('.model-trigger').text()).toContain('内置离线规则')
  expect(view.text()).toContain('内置离线规则')
})

it('blocks chat and start when no plugins or frozen plans are available', async () => {
  const emptyL2 = l2Meta({ catalog: [], target: '', initial: { ...L2_INITIAL, params: { plugin: '' } } })
  const first = await mountCompose('/research/compose?layer=L2', standardGet(emptyL2))
  expect(first.view.get('.compose-empty').text()).toContain('没有可用')
  expect(first.view.get('#prompt').attributes()).toHaveProperty('disabled')
  expect(first.view.findAll('.suggestion-chip')).toHaveLength(0)
  expect(api.command).not.toHaveBeenCalled()
  first.view.unmount()
  const emptyL5 = l5Meta({
    plans: [], target: '',
    initial: { ...L5_INITIAL, name: '', strategy: '', strategy_sha: '', symbols: [] },
  })
  const second = await mountCompose('/books/compose?layer=L5', standardGet(emptyL5))
  expect(second.view.get('.compose-empty').text()).toContain('冻结计划')
  expect(second.view.get('#prompt').attributes()).toHaveProperty('disabled')
})

it('shows fatal guidance for invalid links and rejected or malformed metadata', async () => {
  const noGet = () => { throw new Error('GET should not run for invalid links') }
  const invalid = await mountCompose('/research/compose?layer=L5', noGet)
  expect(invalid.view.get('.fatal').text()).toContain('链接')
  expect(invalid.view.get('.fatal .back-link').attributes('href')).toBe('/research')
  expect(api.get).not.toHaveBeenCalled()
  invalid.view.unmount()
  const scope = await mountCompose('/research/compose?layer=L2', path => {
    if (path === '/api/studio/preferences') return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
    if (path === '/api/studio/channels') return []
    throw apiError('ASSISTANT_SCOPE')
  })
  expect(scope.view.get('.fatal').text()).toContain('ASSISTANT_SCOPE')
  expect(scope.view.get('.fatal .back-link').attributes('href')).toBe('/research')
  expect(scope.view.find('#prompt').exists()).toBe(false)
  scope.view.unmount()
  const malformed = await mountCompose('/books/compose?layer=L5', path => {
    if (path === '/api/studio/preferences') return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
    if (path === '/api/studio/channels') return []
    return { layer: 'L5' }
  })
  expect(malformed.view.get('.fatal').text()).toContain('校验')
  expect(malformed.view.get('.fatal .back-link').attributes('href')).toBe('/books')
})

it('locks layer and target in AI edit and links to manual clone or list', async () => {
  const meta = l2Meta({ source: 'run-old', source_name: '原研究', initial: { ...L2_INITIAL, name: '原研究' } })
  const { view, router } = await mountCompose('/research/compose?layer=L2&source=run-old', standardGet(meta))
  expect(view.get('h1').text()).toBe('AI 修改研究')
  expect(view.get('.source-chip').text()).toContain('原研究')
  expect(view.get('[data-layer="L3"]').attributes()).toHaveProperty('disabled')
  expect(view.get('[data-role="target"]').attributes()).toHaveProperty('disabled')
  expect(view.get('.compose-notice').text()).toContain('复制配置')
  expect(view.get('.compose-notice').text()).toContain('旧任务保持不变')
  expect(view.get('.manual-link').attributes('href')).toBe('/research?new=1&clone=run-old')
  const assistantCall = api.get.mock.calls.map(call => String(call[0])).find(path => path.startsWith('/api/studio/assistant'))!
  expect(assistantParams(assistantCall)).toEqual({ layer: 'L2', source: 'run-old' })
  await view.get('.back-btn').trigger('click')
  await settle()
  expect(router.currentRoute.value.path).toBe('/research')
  expect(router.currentRoute.value.query).toEqual({ id: 'run-old' })
  view.unmount()
  const books = l5Meta({
    source: 'acc-1', source_name: '旧账户',
    initial: { ...L5_INITIAL, name: '旧账户' },
  })
  const second = await mountCompose('/books/compose?layer=L5&source=acc-1', standardGet(books))
  expect(second.view.get('h1').text()).toBe('AI 修改模拟盘')
  expect(second.view.get('.source-chip').text()).toContain('旧账户')
  expect(second.view.get('[data-role="target"]').attributes()).toHaveProperty('disabled')
  expect(second.view.get('.manual-link').attributes('href')).toBe('/books?new=1')
  await second.view.get('.back-btn').trigger('click')
  await settle()
  expect(second.router.currentRoute.value.path).toBe('/books')
  expect(second.router.currentRoute.value.query).toEqual({ id: 'acc-1' })
})
