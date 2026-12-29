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
const D2 = '2'.repeat(64)
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
const LOCAL = {
  provider: 'LOCAL_RULE', name: '本地规则', mode: 'local-rules', installed: true, auth: 'ready',
  models: [{ id: 'local-fast', efforts: [] }], revision: 'local-rev', description: '离线规则',
}
const SKILL = { name: 'factorlab-factors', sha256: 'e'.repeat(64) }
const PLUGIN_DRIFT = { id: 'drift', version: '1.0', params: { trend_score: true }, choices: { lookback: [3, 5], trend_score: [true, false] } }
const PLUGIN_SLOPE = { id: 'slope', version: '2.0', params: {}, choices: { window: [4, 8] } }
const L2_INITIAL = {
  name: '原研究', layer: 'L2' as const, dataset: 'project' as const, generations: 1, iterations: 1, candidates: 1,
  patience: 0, min_delta: 0, budget: 1, seed: 7, profile_id: '' as const,
  params: { plugin: 'drift', lookback: 3 },
}
const PLAN = {
  strategy: 'strategy/a/v1', strategy_sha: 'a'.repeat(64), symbols: ['X', 'Y'],
  start: '2025-01-02', end_excl: '2025-01-30', benchmark: 'MKT', fee_bps: 4, slippage_bps: 2, initial_cash: 1000,
}
const L5_INITIAL = {
  name: '原账户', mode: 'replay' as const, strategy: PLAN.strategy, strategy_sha: PLAN.strategy_sha,
  symbols: ['X', 'Y'], start: '2025-01-03', end_excl: '2025-01-29', benchmark: 'MKT',
  fee_bps: 5, slippage_bps: 1, initial_cash: 50000, frequency: '1d' as const,
}
const REAL_CHANNELS = [{
  provider: 'LAB', name: 'Lab HTTP', mode: 'compatible', installed: true, auth: 'ready',
  revision: 'rev-lab', description: 'http', models: [{ id: 'unit', efforts: ['low', 'high'] }],
}]

function l2Meta(over: Record<string, unknown> = {}) {
  return {
    run_id: 'run-1', layer: 'L2', source: '', source_name: '', target: 'drift', binding: B,
    skill: SKILL, local: LOCAL, calls_enabled: false, initial: L2_INITIAL,
    catalog: [PLUGIN_DRIFT, PLUGIN_SLOPE], plans: [], ...over,
  }
}
function l2Preview(over: Record<string, unknown> = {}) {
  return {
    draft_id: 'draft-1', digest: D,
    config: { ...L2_INITIAL, name: '新研究', budget: 2, params: { plugin: 'drift', lookback: 5 } },
    trials: 2, ...over,
  }
}
function l5Meta(over: Record<string, unknown> = {}) {
  return {
    run_id: 'run-1', layer: 'L5', source: '', source_name: '', target: PLAN.strategy, binding: B,
    skill: { name: 'factorlab-replay', sha256: 'f'.repeat(64) }, local: LOCAL, calls_enabled: false,
    initial: L5_INITIAL, catalog: [], plans: [PLAN], ...over,
  }
}
function l5Preview(over: Record<string, unknown> = {}) {
  return {
    draft_id: 'draft-l5', digest: D,
    config: { ...L5_INITIAL, name: '新账户', initial_cash: 60000, fee_bps: 6, slippage_bps: 1 },
    trials: null, ...over,
  }
}
function apiError(code: string, message = code) {
  return Object.assign(new Error(message), { code, status: 422 })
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
  api.get.mockReset().mockImplementation(async (path: string) => await getImpl(path))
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
  return { view, router, client }
}

it('loads L2 new research, fills suggestions, confirms a draft and starts a new study', async () => {
  api.command.mockImplementation(async (_resource: string, action: string) => {
    if (action === 'generate') return { ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: l2Preview() }
    if (action === 'start') return { ok: true, run_id: 'run-new' }
    throw new Error('unexpected action ' + action)
  })
  const { view, router } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  expect(view.get('h1').text()).toBe('AI 新建研究')
  expect(view.get('[data-layer="L2"]').attributes('aria-pressed')).toBe('true')
  expect(view.get('[data-layer="L3"]').text()).toContain('L3')
  expect(view.get('[data-layer="L4"]').text()).toContain('L4')
  expect(view.get('[data-role="target"]').text()).toContain('drift')
  expect(view.get('[data-role="skill"]').text()).toContain('factorlab-factors')
  expect(view.get('.manual-link').attributes('href')).toBe('/research?new=1')
  expect(view.get('.compose-notice').text()).toContain('仅脚本评估')
  expect(view.get('.compose-notice').text()).toContain('不继承')
  const assistantCall = api.get.mock.calls.map(call => String(call[0])).find(path => path.startsWith('/api/studio/assistant'))
  expect(assistantCall).toBeDefined()
  expect(assistantParams(assistantCall!)).toEqual({ layer: 'L2' })
  const chip = view.findAll('.suggestion-chip').find(button => button.text() === 'lookback=3')
  expect(chip, 'expected dynamic lookback suggestion').toBeDefined()
  await chip!.trigger('click')
  const prompt = view.get('#prompt')
  expect((prompt.element as HTMLTextAreaElement).value).toBe('lookback=3')
  expect(api.command).not.toHaveBeenCalled()
  await prompt.setValue('lookback=5')
  await view.get('button.send').trigger('click')
  await settle()
  const generate = api.command.mock.calls.find(call => call[0] === 'assistant' && call[1] === 'generate')
  expect(generate).toBeDefined()
  expect(generate![2]).toEqual({
    run_id: 'run-1', layer: 'L2', source: '', target: 'drift', binding: B, message: 'lookback=5',
    model: { mode: 'local-rules', provider: 'LOCAL_RULE', model: 'local-fast', effort: '', revision: 'local-rev' },
    confirm_calls: false, prior: '',
  })
  expect(generate![2]).not.toHaveProperty('model.local')
  expect(String(generate![3])).toMatch(UUID)
  expect(typeof generate![4]).toBe('function')
  const card = view.get('[data-preview-card]')
  expect(card.text()).toContain('新研究')
  expect(card.text()).toContain('lookback')
  expect(card.findAll('.diff-row').length).toBeGreaterThan(0)
  expect(view.findAll('.suggestion-chip')).toHaveLength(0)
  expect(api.command.mock.calls.some(call => call[1] === 'start')).toBe(false)
  await view.get('[data-action="start-draft"]').trigger('click')
  const nameInput = view.get('#start-name')
  expect((nameInput.element as HTMLInputElement).value).toBe('新研究')
  await nameInput.setValue('  新研究二  ')
  await view.get('[data-action="confirm-start"]').trigger('click')
  await settle()
  const start = api.command.mock.calls.find(call => call[1] === 'start')
  expect(start![2]).toEqual({ run_id: 'run-1', draft_id: 'draft-1', digest: D, name: '新研究二', confirm: true })
  expect(String(start![3])).toMatch(UUID)
  expect(router.currentRoute.value.path).toBe('/research')
  expect(router.currentRoute.value.query).toEqual({ id: 'run-new' })
  expect(view.find('[data-action="start-draft"]').exists()).toBe(false)
})

it('blocks starting an old draft after typing, keeps prior across clarify and starts the revised draft', async () => {
  const outputs = [
    { ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: l2Preview() },
    { ok: true, status: 'clarify', answer: '请说明要搜索哪个参数？' },
    { ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: l2Preview({ draft_id: 'draft-2', digest: D2 }) },
    { ok: true, run_id: 'run-2' },
  ]
  api.command.mockImplementation(async () => outputs.shift())
  const { view, router } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  await view.get('#prompt').setValue('lookback=5')
  await view.get('button.send').trigger('click')
  await settle()
  expect(view.find('[data-action="start-draft"]').exists()).toBe(true)
  await view.get('#prompt').setValue('把预算改为 2')
  expect(view.find('[data-action="start-draft"]').exists()).toBe(false)
  expect(view.text()).toContain('旧草稿')
  await view.get('button.send').trigger('click')
  await settle()
  const generates = () => api.command.mock.calls.filter(call => call[1] === 'generate')
  expect(generates()).toHaveLength(2)
  expect(generates()[1][2]).toMatchObject({ message: '把预算改为 2', prior: 'draft-1' })
  expect(view.text()).toContain('请说明要搜索哪个参数？')
  expect(view.find('[data-preview-card]').exists()).toBe(false)
  await view.get('#prompt').setValue('budget=3')
  await view.get('button.send').trigger('click')
  await settle()
  expect(generates()).toHaveLength(3)
  expect(generates()[2][2]).toMatchObject({ message: 'budget=3', prior: 'draft-1' })
  const card = view.get('[data-preview-card]')
  expect(card.text()).toContain('新研究')
  await view.get('[data-action="start-draft"]').trigger('click')
  await view.get('[data-action="confirm-start"]').trigger('click')
  await settle()
  const start = api.command.mock.calls.find(call => call[1] === 'start')
  expect(start![2]).toMatchObject({ draft_id: 'draft-2', digest: D2, name: '新研究' })
  expect(router.currentRoute.value.query).toEqual({ id: 'run-2' })
})

it('restores failed input, shows localized errors and never retries automatically', async () => {
  api.command
    .mockRejectedValueOnce(apiError('ASSISTANT_UNSUPPORTED'))
    .mockResolvedValueOnce({ ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: l2Preview() })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  const prompt = view.get('#prompt')
  await prompt.setValue('帮我写 Python 脚本')
  await view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(1)
  const answer = view.get('.response .answer').text()
  expect(answer).toContain('ASSISTANT_UNSUPPORTED')
  expect(answer).toContain('离线')
  expect((view.get('#prompt').element as HTMLTextAreaElement).value).toBe('帮我写 Python 脚本')
  expect(view.find('[data-action="start-draft"]').exists()).toBe(false)
  await settle()
  expect(api.command).toHaveBeenCalledTimes(1)
  await view.get('#prompt').setValue('lookback=5')
  await view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(2)
  expect(view.find('[data-preview-card]').exists()).toBe(true)
})

it('stops an in-flight round, registers cancel with the generated command key and discards the late reply', async () => {
  const pending = deferred<unknown>()
  api.command
    .mockImplementationOnce(() => pending.promise)
    .mockResolvedValueOnce({ ok: true, status: 'cancelled', answer: '' })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  await view.get('#prompt').setValue('lookback=5')
  await view.get('button.send').trigger('click')
  await flushPromises()
  expect(view.text()).toContain('正在生成草稿')
  const generateId = String(api.command.mock.calls[0][3])
  expect(generateId).toMatch(UUID)
  await view.get('button.send.stop').trigger('click')
  await settle()
  expect(api.command.mock.calls[1][0]).toBe('assistant')
  expect(api.command.mock.calls[1][1]).toBe('cancel')
  expect(api.command.mock.calls[1][2]).toEqual({ run_id: 'run-1', target: generateId })
  expect(String(api.command.mock.calls[1][3])).toMatch(UUID)
  expect((view.get('#prompt').element as HTMLTextAreaElement).value).toBe('lookback=5')
  pending.resolve({ ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: l2Preview() })
  await settle()
  expect(view.find('[data-action="start-draft"]').exists()).toBe(false)
  expect(view.text()).toContain('已停止')
})

it('guides unknown outcomes to the activity log without resubmitting for generate and cancel', async () => {
  api.command.mockRejectedValueOnce(new CommandNotice('unknown', 503))
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  await view.get('#prompt').setValue('lookback=5')
  await view.get('button.send').trigger('click')
  await settle()
  expect(api.command).toHaveBeenCalledTimes(1)
  expect(view.get('.page-alert').text()).toContain('操作记录')
  expect(view.get('.page-alert .to-records').attributes('href')).toBe('/records')
  expect(view.get('.page-alert .to-list').attributes('href')).toBe('/research')
  expect((view.get('#prompt').element as HTMLTextAreaElement).value).toBe('lookback=5')
  expect(view.find('[data-action="start-draft"]').exists()).toBe(false)
  await settle()
  expect(api.command).toHaveBeenCalledTimes(1)
})

it('switches targets with a fresh session, ignores late replies and protects unsaved input on layer switches', async () => {
  const pending = deferred<unknown>()
  api.command.mockImplementationOnce(() => pending.promise)
  const gets: string[] = []
  const getImpl = (path: string) => {
    gets.push(path)
    if (path === '/api/studio/preferences') return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
    if (path === '/api/studio/channels') return []
    const params = assistantParams(path)
    if (params.layer === 'L3') {
      return l2Meta({
        layer: 'L3', target: 'ridge', initial: { ...L2_INITIAL, layer: 'L3', params: { plugin: 'ridge' } },
        catalog: [{ id: 'ridge', version: '1.0', params: {}, choices: { alpha: [0.1, 1] } }],
      })
    }
    if (params.target === 'slope') {
      return l2Meta({ target: 'slope', initial: { ...L2_INITIAL, params: { plugin: 'slope' } } })
    }
    return l2Meta()
  }
  const { view, router } = await mountCompose('/research/compose?layer=L2', getImpl)
  await view.get('#prompt').setValue('lookback=5')
  await view.get('button.send').trigger('click')
  await flushPromises()
  await view.get('[data-role="target"]').trigger('click')
  await view.get('[data-target-option="slope"]').trigger('click')
  await settle()
  expect(router.currentRoute.value.query).toEqual({ layer: 'L2', target: 'slope' })
  expect(gets.some(path => path.startsWith('/api/studio/assistant') && assistantParams(path).target === 'slope')).toBe(true)
  expect(view.get('[data-role="target"]').text()).toContain('slope')
  expect(view.find('.user-bubble').exists()).toBe(false)
  pending.resolve({ ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: l2Preview() })
  await settle()
  expect(view.find('[data-action="start-draft"]').exists()).toBe(false)
  expect(view.find('[data-preview-card]').exists()).toBe(false)
  await view.get('#prompt').setValue('未发送输入')
  await view.get('[data-layer="L3"]').trigger('click')
  expect(view.get('[data-modal="switch"]').text()).toContain('清空当前会话')
  expect(router.currentRoute.value.query.layer).toBe('L2')
  expect((view.get('#prompt').element as HTMLTextAreaElement).value).toBe('未发送输入')
  await view.get('[data-action="cancel-modal"]').trigger('click')
  expect(view.find('[data-modal="switch"]').exists()).toBe(false)
  expect((view.get('#prompt').element as HTMLTextAreaElement).value).toBe('未发送输入')
  await view.get('[data-layer="L3"]').trigger('click')
  await view.get('[data-action="confirm-switch"]').trigger('click')
  await settle()
  expect(router.currentRoute.value.query).toEqual({ layer: 'L3' })
  expect(view.get('[data-layer="L3"]').attributes('aria-pressed')).toBe('true')
  expect((view.get('#prompt').element as HTMLTextAreaElement).value).toBe('')
  expect(view.find('.user-bubble').exists()).toBe(false)
})

it('runs the L5 plan flow with offline preview, renamed start and detail redirect', async () => {
  api.command.mockImplementation(async (_resource: string, action: string) => {
    if (action === 'generate') return { ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: l5Preview() }
    if (action === 'start') return { ok: true, account_id: 'acc-new' }
    throw new Error('unexpected action ' + action)
  })
  const { view, router } = await mountCompose('/books/compose?layer=L5', standardGet(l5Meta()))
  expect(view.get('h1').text()).toBe('AI 新建模拟盘')
  expect(view.get('[data-role="target"]').text()).toContain(PLAN.strategy)
  expect(view.get('[data-role="skill"]').text()).toContain('factorlab-replay')
  expect(view.get('.compose-notice').text()).toContain('只复制起始配置')
  expect(view.get('.compose-notice').text()).toContain('不复制持仓或账本')
  expect(view.get('.manual-link').attributes('href')).toBe('/books?new=1')
  const assistantCall = api.get.mock.calls.map(call => String(call[0])).find(path => path.startsWith('/api/studio/assistant'))!
  expect(assistantParams(assistantCall)).toEqual({ layer: 'L5' })
  const chip = view.findAll('.suggestion-chip').find(button => button.text() === '历史回放')
  expect(chip).toBeDefined()
  await chip!.trigger('click')
  await view.get('#prompt').setValue('初始资金 60000')
  await view.get('button.send').trigger('click')
  await settle()
  const generate = api.command.mock.calls.find(call => call[1] === 'generate')
  expect(generate![2]).toMatchObject({
    layer: 'L5', source: '', target: PLAN.strategy, message: '初始资金 60000', confirm_calls: false, prior: '',
    model: { mode: 'local-rules', provider: 'LOCAL_RULE', model: 'local-fast', effort: '', revision: 'local-rev' },
  })
  const card = view.get('[data-preview-card]')
  expect(card.text()).toContain('新账户')
  expect(card.text()).toContain('MKT')
  expect(card.text()).toContain('60000')
  expect(card.text()).toContain('X')
  await view.get('[data-action="start-draft"]').trigger('click')
  const nameInput = view.get('#start-name')
  expect((nameInput.element as HTMLInputElement).value).toBe('新账户')
  await nameInput.setValue('  新账户二 ')
  await view.get('[data-action="confirm-start"]').trigger('click')
  await settle()
  const start = api.command.mock.calls.find(call => call[1] === 'start')
  expect(start![2]).toEqual({ run_id: 'run-1', draft_id: 'draft-l5', digest: D, name: '新账户二', confirm: true })
  expect(router.currentRoute.value.path).toBe('/books')
  expect(router.currentRoute.value.query).toEqual({ id: 'acc-new' })
})

it('rejects an unvalidated ready response so an invalid draft is never startable', async () => {
  api.command.mockResolvedValueOnce({
    ok: true, status: 'ready', answer: 'ASSISTANT_READY',
    preview: l5Preview({ trials: 3 }),
  })
  const { view } = await mountCompose('/books/compose?layer=L5', standardGet(l5Meta()))
  await view.get('#prompt').setValue('初始资金 60000')
  await view.get('button.send').trigger('click')
  await settle()
  expect(view.find('[data-preview-card]').exists()).toBe(false)
  expect(view.find('[data-action="start-draft"]').exists()).toBe(false)
  expect(view.get('.response .answer').text()).toContain('INVALID_RESPONSE')
  expect((view.get('#prompt').element as HTMLTextAreaElement).value).toBe('初始资金 60000')
})

it('validates the start name, handles invalid drafts and treats unknown start receipts as unknown', async () => {
  api.command.mockImplementationOnce(async () => ({ ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: l2Preview() }))
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  await view.get('#prompt').setValue('lookback=5')
  await view.get('button.send').trigger('click')
  await settle()
  await view.get('[data-action="start-draft"]').trigger('click')
  await view.get('#start-name').setValue('   ')
  await view.get('[data-action="confirm-start"]').trigger('click')
  await settle()
  expect(view.get('.start-error').text()).toContain('1–80')
  expect(api.command.mock.calls.filter(call => call[1] === 'start')).toHaveLength(0)
  api.command.mockRejectedValueOnce(new CommandNotice('unknown', 504))
  await view.get('#start-name').setValue('新研究')
  await view.get('[data-action="confirm-start"]').trigger('click')
  await settle()
  expect(view.find('[data-modal="start"]').exists()).toBe(false)
  expect(view.get('.page-alert').text()).toContain('操作记录')
  expect(view.find('[data-action="start-draft"]').exists()).toBe(false)
  expect(api.command.mock.calls.filter(call => call[1] === 'start')).toHaveLength(1)
  await settle()
  expect(api.command.mock.calls.filter(call => call[1] === 'start')).toHaveLength(1)
})

it('invalidates the draft on ASSISTANT_INVALID_DRAFT and rejects missing start receipts without retry', async () => {
  api.command
    .mockResolvedValueOnce({ ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: l2Preview() })
    .mockRejectedValueOnce(apiError('ASSISTANT_INVALID_DRAFT'))
  const first = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  await first.view.get('#prompt').setValue('lookback=5')
  await first.view.get('button.send').trigger('click')
  await settle()
  await first.view.get('[data-action="start-draft"]').trigger('click')
  await first.view.get('[data-action="confirm-start"]').trigger('click')
  await settle()
  expect(first.view.find('[data-modal="start"]').exists()).toBe(false)
  expect(first.view.get('.page-alert').text()).toContain('ASSISTANT_INVALID_DRAFT')
  expect(first.view.find('[data-action="start-draft"]').exists()).toBe(false)
  first.view.unmount()
  api.command.mockReset()
  api.command
    .mockResolvedValueOnce({ ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: l2Preview() })
    .mockResolvedValueOnce({ ok: true })
  const second = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  await second.view.get('#prompt').setValue('lookback=5')
  await second.view.get('button.send').trigger('click')
  await settle()
  await second.view.get('[data-action="start-draft"]').trigger('click')
  await second.view.get('[data-action="confirm-start"]').trigger('click')
  await settle()
  expect(second.view.find('[data-modal="start"]').exists()).toBe(false)
  expect(second.view.get('.page-alert').text()).toContain('INVALID_RESPONSE')
  expect(second.view.find('[data-action="start-draft"]').exists()).toBe(false)
  expect(api.command.mock.calls.filter(call => call[1] === 'start')).toHaveLength(1)
})
