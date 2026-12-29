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
const DRIFT = { id: 'drift', version: '1.0', params: {}, choices: { lookback: [3, 5] } }
const SLOPE = { id: 'slope', version: '2.0', params: {}, choices: { window: [4, 8] } }
const L2_INITIAL = {
  name: '原研究', layer: 'L2' as const, dataset: 'project' as const, generations: 1, iterations: 1, candidates: 1,
  patience: 0, min_delta: 0, budget: 1, seed: 7, profile_id: '' as const, params: { plugin: 'drift', lookback: 3 },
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
const PLAN2 = {
  strategy: 'strategy/b/v2', strategy_sha: 'b'.repeat(64), symbols: ['X'],
  start: '2025-01-05', end_excl: '2025-01-25', benchmark: 'BMK', fee_bps: 3, slippage_bps: 1, initial_cash: 500,
}
const L5_INITIAL = {
  name: '原账户', mode: 'replay' as const, strategy: PLAN.strategy, strategy_sha: PLAN.strategy_sha,
  symbols: ['X', 'Y'], start: '2025-01-03', end_excl: '2025-01-29', benchmark: 'MKT',
  fee_bps: 5, slippage_bps: 1, initial_cash: 50000, frequency: '1d' as const,
}
const L5_PREVIEW = {
  draft_id: 'draft-l5', digest: D,
  config: { ...L5_INITIAL, name: '新账户', initial_cash: 60000 },
  trials: null,
}
const REAL_CHANNELS = [{
  provider: 'LAB', name: 'Lab HTTP', mode: 'compatible', installed: true, auth: 'ready',
  revision: 'rev-lab', description: 'http', models: [{ id: 'unit', efforts: ['low', 'high'] }],
}]

function l2Meta(over: Record<string, unknown> = {}) {
  return {
    run_id: 'run-1', layer: 'L2', source: '', source_name: '', target: 'drift', binding: B,
    skill: SKILL, local: LOCAL, calls_enabled: false, initial: L2_INITIAL,
    catalog: [DRIFT, SLOPE], plans: [], ...over,
  }
}
function l5Meta(over: Record<string, unknown> = {}) {
  return {
    run_id: 'run-1', layer: 'L5', source: '', source_name: '', target: PLAN.strategy, binding: B,
    skill: { name: 'factorlab-replay', sha256: 'f'.repeat(64) }, local: LOCAL, calls_enabled: false,
    initial: L5_INITIAL, catalog: [], plans: [PLAN, PLAN2], ...over,
  }
}
function apiError(code: string, message = code) {
  return Object.assign(new Error(message), { code, status: 422 })
}
function errorCodeOf(error: unknown): string {
  if (error && typeof error === 'object' && typeof (error as { code?: unknown }).code === 'string') {
    return (error as { code: string }).code
  }
  return 'ASSISTANT_UNKNOWN'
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
async function mountCompose(path: string, getImpl: (path: string) => unknown | Promise<unknown>) {
  api.get.mockReset().mockImplementation(async (p: string) => await getImpl(p))
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/research/compose', component: ComposePage },
      { path: '/books/compose', component: ComposePage },
      { path: '/research', component: defineComponent({ template: '<div>research</div>' }) },
      { path: '/books', component: defineComponent({ template: '<div>books</div>' }) },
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
async function sendText(view: ReturnType<typeof mount>, text: string) {
  await view.get('#prompt').setValue(text)
  await view.get('button.send').trigger('click')
  await settle()
}

it('handles cancelled generate responses and cancelled submissions without starting', async () => {
  api.command
    .mockResolvedValueOnce({ ok: true, status: 'cancelled', answer: '' })
    .mockRejectedValueOnce(new CommandNotice('cancelled'))
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  await sendText(view, 'lookback=5')
  expect(view.get('.response .answer').text()).toContain('本轮已取消')
  expect((view.get('#prompt').element as HTMLTextAreaElement).value).toBe('lookback=5')
  expect(view.find('[data-preview-card]').exists()).toBe(false)
  await sendText(view, 'lookback=5')
  expect(view.get('.response:last-of-type .answer').text()).toContain('CANCELLED_NO_SUBMIT')
  expect(view.find('.page-alert').exists()).toBe(false)
  expect(view.find('[data-preview-card]').exists()).toBe(false)
})

it('distinguishes unknown, scope and generic generate failures with safe fallbacks', async () => {
  api.command
    .mockRejectedValueOnce(apiError('ASSISTANT_UNKNOWN'))
    .mockRejectedValueOnce(apiError('ASSISTANT_SCOPE'))
    .mockRejectedValueOnce(apiError('SOME_NEW_CODE', 'Server detail'))
    .mockRejectedValueOnce('plain failure')
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  await sendText(view, 'lookback=5')
  expect(view.get('.page-alert').classes()).toContain('unknown')
  expect(view.get('.page-alert').text()).toContain('ASSISTANT_UNKNOWN')
  await view.get('.page-alert .alert-close').trigger('click')
  await sendText(view, 'lookback=5')
  expect(view.get('.page-alert').classes()).toContain('error')
  expect(view.get('.page-alert').text()).toContain('ASSISTANT_SCOPE')
  await sendText(view, 'lookback=5')
  const answers = () => view.findAll('.response .answer').map(item => item.text())
  expect(answers().at(-1)).toContain('Server detail')
  expect(answers().at(-1)).toContain('SOME_NEW_CODE')
  await sendText(view, 'lookback=5')
  expect(answers().at(-1)).toContain('plain failure')
  expect(answers().at(-1)).toContain('INVALID_REQUEST')
})

it('reports unknown or rejected cancel registrations without overwriting with retries', async () => {
  for (const rejection of [new CommandNotice('unknown', 502), apiError('ASSISTANT_UNKNOWN'), apiError('ASSISTANT_SCOPE')]) {
    const pending = deferred<unknown>()
    api.command
      .mockImplementationOnce(() => pending.promise)
      .mockRejectedValueOnce(rejection)
    const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
    await view.get('#prompt').setValue('lookback=5')
    await view.get('button.send').trigger('click')
    await flushPromises()
    await view.get('button.send.stop').trigger('click')
    await settle()
    expect(api.command.mock.calls[1][1]).toBe('cancel')
    expect(String(api.command.mock.calls[1][3])).toMatch(UUID)
    expect(view.get('.page-alert').text()).toContain(errorCodeOf(rejection))
    if (rejection instanceof Error && (rejection as { code?: string }).code === 'ASSISTANT_SCOPE') {
      expect(view.find('.page-alert .to-records').exists()).toBe(false)
      expect(view.get('.page-alert').classes()).toContain('error')
    } else {
      expect(view.find('.page-alert .to-records').exists()).toBe(true)
    }
    view.unmount()
    vi.resetAllMocks()
  }
})

it('keeps the start dialog for cancelled or generic start failures and invalidates on invalid params', async () => {
  api.command
    .mockResolvedValueOnce({ ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: L2_PREVIEW })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  await sendText(view, 'lookback=5')
  await view.get('[data-action="start-draft"]').trigger('click')
  api.command.mockRejectedValueOnce(new CommandNotice('cancelled'))
  await view.get('[data-action="confirm-start"]').trigger('click')
  await settle()
  expect(view.get('[data-modal="start"]').text()).toContain('CANCELLED_NO_SUBMIT')
  api.command.mockRejectedValueOnce(apiError('WHATEVER', 'detail'))
  await view.get('[data-action="confirm-start"]').trigger('click')
  await settle()
  expect(view.get('[data-modal="start"]').text()).toContain('WHATEVER')
  api.command.mockRejectedValueOnce(apiError('INVALID_PARAMS'))
  await view.get('[data-action="confirm-start"]').trigger('click')
  await settle()
  expect(view.find('[data-modal="start"]').exists()).toBe(false)
  expect(view.get('.page-alert').text()).toContain('INVALID_PARAMS')
  expect(view.find('[data-action="start-draft"]').exists()).toBe(false)
  view.unmount()
  for (const rejection of [apiError('ASSISTANT_UNKNOWN'), apiError('BUDGET_LIMIT')]) {
    vi.resetAllMocks()
    api.command.mockResolvedValueOnce({ ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: L2_PREVIEW })
    const next = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
    await sendText(next.view, 'lookback=5')
    await next.view.get('[data-action="start-draft"]').trigger('click')
    api.command.mockRejectedValueOnce(rejection)
    await next.view.get('[data-action="confirm-start"]').trigger('click')
    await settle()
    expect(next.view.find('[data-modal="start"]').exists()).toBe(false)
    expect(next.view.get('.page-alert').text()).toContain(rejection.code)
    expect(next.view.find('[data-action="start-draft"]').exists()).toBe(false)
    next.view.unmount()
  }
})

it('guards unsaved input when switching targets and supports L5 plan targets', async () => {
  const { view, router } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  await view.get('#prompt').setValue('未发送输入')
  await view.get('[data-role="target"]').trigger('click')
  await view.get('[data-target-option="drift"]').trigger('click')
  expect(view.find('[data-modal="switch"]').exists()).toBe(false)
  expect(view.find('.pick-panel.target-panel').exists()).toBe(false)
  await view.get('[data-role="target"]').trigger('click')
  await view.get('[data-target-option="slope"]').trigger('click')
  expect(view.find('[data-modal="switch"]').exists()).toBe(true)
  await view.get('[data-action="cancel-modal"]').trigger('click')
  expect((view.get('#prompt').element as HTMLTextAreaElement).value).toBe('未发送输入')
  await view.get('[data-role="target"]').trigger('click')
  await view.get('[data-target-option="slope"]').trigger('click')
  await view.get('[data-action="confirm-switch"]').trigger('click')
  await settle()
  expect(router.currentRoute.value.query).toEqual({ layer: 'L2', target: 'slope' })
  view.unmount()
  const l5Get = (path: string) => {
    if (path === '/api/studio/preferences') return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
    if (path === '/api/studio/channels') return []
    const params = new URL(path, 'http://local').searchParams
    if (params.get('target') === PLAN2.strategy) {
      return l5Meta({
        target: PLAN2.strategy,
        initial: {
          ...L5_INITIAL, strategy: PLAN2.strategy, strategy_sha: PLAN2.strategy_sha, benchmark: PLAN2.benchmark,
          start: '2025-01-06', end_excl: '2025-01-24', symbols: ['X'], fee_bps: 3, slippage_bps: 1, initial_cash: 500,
        },
      })
    }
    return l5Meta()
  }
  const l5 = await mountCompose('/books/compose?layer=L5', l5Get)
  await l5.view.get('[data-role="target"]').trigger('click')
  expect(l5.view.find('[data-target-option="strategy/b/v2"]').exists()).toBe(true)
  await l5.view.get('[data-target-option="strategy/b/v2"]').trigger('click')
  await settle()
  expect(l5.router.currentRoute.value.query).toEqual({ layer: 'L5', target: 'strategy/b/v2' })
  expect(l5.view.get('[data-role="target"]').text()).toContain('strategy/b/v2')
})

it('validates empty and oversized prompts and ignores Escape while composing', async () => {
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  const prompt = view.get('#prompt')
  await prompt.setValue('   ')
  await prompt.trigger('keydown', { key: 'Enter' })
  expect(api.command).not.toHaveBeenCalled()
  await prompt.setValue('x'.repeat(2401))
  await prompt.trigger('keydown', { key: 'Enter' })
  await settle()
  expect(view.get('.page-alert').text()).toContain('ASSISTANT_INPUT_INVALID')
  expect(api.command).not.toHaveBeenCalled()
  await view.get('[data-role="skill"]').trigger('click')
  await view.get('[data-modal="skill"]')
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, isComposing: true }))
  await settle()
  expect(view.find('[data-modal="skill"]').exists()).toBe(true)
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'a', bubbles: true }))
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
  await settle()
  expect(view.find('[data-modal="skill"]').exists()).toBe(false)
  await view.get('.model-trigger').trigger('click')
  expect(view.find('.pick-panel.model-panel').exists()).toBe(true)
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
  await settle()
  expect(view.find('.pick-panel.model-panel').exists()).toBe(false)
})

it('closes pickers on repeat toggles, updates the send scope and sends the chosen model once', async () => {
  api.command.mockResolvedValue({ ok: true, status: 'clarify', answer: '收到' })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta({ calls_enabled: true }), REAL_CHANNELS))
  const trigger = view.get('.model-trigger')
  await trigger.trigger('click')
  expect(view.find('.pick-panel.model-panel').exists()).toBe(true)
  await trigger.trigger('click')
  expect(view.find('.pick-panel.model-panel').exists()).toBe(false)
  await trigger.trigger('click')
  await view.get('[data-model-key="LAB::unit"]').trigger('click')
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(view.find('[data-send-scope]').exists()).toBe(true)
  expect(view.get('.model-trigger').text()).toContain('unit')
  await view.get('.effort-trigger').trigger('click')
  await view.get('[data-effort=""]').trigger('click')
  expect(view.find('.model-panel').exists()).toBe(false)
  expect(view.get('.effort-trigger').text()).toContain('默认')
  await view.get('#prompt').setValue('lookback=5')
  const scope = view.get('[data-send-scope]')
  expect(scope.get('.confirm-message').text()).toContain('lookback=5')
  expect(api.command).not.toHaveBeenCalled()
  await view.get('.effort-trigger').trigger('click')
  await view.get('[data-effort="high"]').trigger('click')
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(view.get('.effort-trigger').text()).toContain('高')
  expect(scope.get('.confirm-model').text()).toContain('高')
  expect(api.command).not.toHaveBeenCalled()
  await view.get('button.send').trigger('click')
  await settle()
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(api.command).toHaveBeenCalledTimes(1)
  expect(api.command.mock.calls[0][2].model).toMatchObject({ model: 'unit', effort: 'high' })
  expect(api.command.mock.calls[0][2].confirm_calls).toBe(true)
})

it('shows a fatal fallback for unknown metadata errors with fallback text', async () => {
  const { view } = await mountCompose('/research/compose?layer=L2', path => {
    if (path === '/api/studio/preferences') return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
    if (path === '/api/studio/channels') return []
    throw apiError('SOME_META_FAILURE', 'Server detail')
  })
  const fatal = view.get('.fatal')
  expect(fatal.text()).toContain('Server detail')
  expect(fatal.text()).toContain('SOME_META_FAILURE')
  expect(fatal.get('.back-link').attributes('href')).toBe('/research')
  expect(view.find('#prompt').exists()).toBe(false)
})
