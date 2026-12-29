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
  vi.restoreAllMocks()
  vi.resetAllMocks()
  document.body.innerHTML = ''
})

const B = 'b'.repeat(64)
const D = 'd'.repeat(64)
const LOCAL = {
  provider: 'LOCAL_RECIPE', name: '本地规则', mode: 'local', installed: true, auth: 'ready',
  models: [{ id: 'local-rules', efforts: [] }], revision: 'local-rev', description: '离线规则',
}
const SKILL = { name: 'factorlab-factors', sha256: 'e'.repeat(64) }
const PLUGIN = { id: 'drift', version: '1.0', params: {}, choices: { lookback: [3, 5] } }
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
const L5_INITIAL = {
  name: '原账户', mode: 'replay' as const, strategy: PLAN.strategy, strategy_sha: PLAN.strategy_sha,
  symbols: ['X', 'Y'], start: '2025-01-03', end_excl: '2025-01-29', benchmark: 'MKT',
  fee_bps: 5, slippage_bps: 1, initial_cash: 50000, frequency: '1d' as const,
}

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
function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(res => { resolve = res })
  return { promise, resolve }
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
function setRect(element: Element, rect: Partial<Pick<DOMRect, 'left' | 'top' | 'width' | 'height'>>) {
  const left = rect.left ?? 0
  const top = rect.top ?? 0
  const width = rect.width ?? 0
  const height = rect.height ?? 0
  const value = {
    x: left, y: top, left, top, width, height, right: left + width, bottom: top + height,
    toJSON: () => ({}),
  } as DOMRect
  Object.defineProperty(element, 'getBoundingClientRect', { value: () => value, configurable: true })
}

it('positions pickers as fixed overlays inside the viewport and repositions on resize/scroll/locale', async () => {
  Object.defineProperty(window, 'innerWidth', { value: 1024, configurable: true })
  Object.defineProperty(window, 'innerHeight', { value: 768, configurable: true })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  const trigger = view.get('.model-trigger').element
  setRect(trigger, { left: 900, top: 700, width: 150, height: 35 })
  await view.get('.model-trigger').trigger('click')
  await settle()
  const panel = view.get('.pick-panel.model-panel').element as HTMLElement
  Object.defineProperty(panel, 'scrollHeight', { value: 300, configurable: true })
  window.dispatchEvent(new Event('resize'))
  await settle()
  expect(panel.style.position).toBe('fixed')
  expect(panel.style.zIndex === '' || Number(panel.style.zIndex) >= 50).toBe(true)
  const topUp = parseFloat(panel.style.top)
  const left = parseFloat(panel.style.left)
  const width = parseFloat(panel.style.width)
  const maxHeight = parseFloat(panel.style.maxHeight)
  expect(left).toBeGreaterThanOrEqual(8)
  expect(left + width).toBeLessThanOrEqual(1024 - 8 + 0.5)
  expect(topUp).toBeGreaterThanOrEqual(8)
  expect(topUp + Math.min(maxHeight, 300)).toBeLessThanOrEqual(768 - 8 + 1)
  expect(topUp).toBeLessThan(700)
  setRect(trigger, { left: 30, top: 70, width: 150, height: 35 })
  window.dispatchEvent(new Event('scroll'))
  await settle()
  const topDown = parseFloat(panel.style.top)
  expect(topDown).toBeGreaterThanOrEqual(105)
  expect(topDown + Math.min(maxHeight, 300)).toBeLessThanOrEqual(768 - 8 + 1)
  setLocale('en')
  await settle()
  expect(panel.style.position).toBe('fixed')
})

it('closes an open picker when clicking outside while keeping trigger and option clicks', async () => {
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  await view.get('.model-trigger').trigger('click')
  expect(view.find('.pick-panel.model-panel').exists()).toBe(true)
  document.body.dispatchEvent(new MouseEvent('click', { bubbles: true }))
  await settle()
  expect(view.find('.pick-panel.model-panel').exists()).toBe(false)
  await view.get('.model-trigger').trigger('click')
  await view.get('[data-model-key="LOCAL_RECIPE::local-rules"]').trigger('click')
  expect(view.find('.pick-panel.model-panel').exists()).toBe(false)
})

it('scrolls the thread to the top of the latest preview instead of the bottom', async () => {
  const pending = deferred<unknown>()
  api.command.mockImplementationOnce(() => pending.promise)
  const original = HTMLElement.prototype.getBoundingClientRect
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
    if (this.matches('[data-preview-card]')) return { top: 320, bottom: 720, left: 10, right: 300, width: 290, height: 400, x: 10, y: 320, toJSON: () => ({}) } as DOMRect
    if (this.matches('.thread')) return { top: 100, bottom: 300, left: 10, right: 300, width: 290, height: 200, x: 10, y: 100, toJSON: () => ({}) } as DOMRect
    return original.call(this)
  })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  await view.get('#prompt').setValue('lookback=5')
  await view.get('button.send').trigger('click')
  await flushPromises()
  const thread = view.get('.thread').element as HTMLElement
  Object.defineProperty(thread, 'scrollHeight', { value: 900, configurable: true })
  Object.defineProperty(thread, 'clientHeight', { value: 200, configurable: true })
  thread.scrollTop = 0
  pending.resolve({ ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: L2_PREVIEW })
  await settle()
  expect(thread.scrollTop).toBe(210)
})

it('localizes the built-in offline rules in English across composer, picker and messages', async () => {
  api.command.mockResolvedValue({ ok: true, status: 'clarify', answer: 'Got it' })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  expect(view.get('.model-trigger').text()).toContain('内置离线规则')
  setLocale('en')
  await settle()
  expect(view.get('.model-trigger').text()).toContain('Built-in offline rules')
  expect(view.get('.model-trigger').text()).not.toContain('本地规则')
  await view.get('.model-trigger').trigger('click')
  const option = view.get('[data-model-key="LOCAL_RECIPE::local-rules"]')
  expect(view.get('.model-panel').text()).toContain('Built-in offline rules')
  expect(view.get('.model-panel').text()).not.toContain('本地规则')
  expect(option.text()).toContain('local-rules')
  await option.trigger('click')
  await view.get('#prompt').setValue('lookback=3')
  await view.get('button.send').trigger('click')
  await settle()
  expect(view.get('.user-bubble small').text()).toContain('Built-in offline rules')
  expect(view.get('.user-bubble small').text()).not.toContain('本地规则')
  expect(view.get('.author small').text()).toContain('Built-in offline rules')
  expect(view.text()).not.toContain('本地规则')
})

it('shows layer-specific welcome copy and concise context notices', async () => {
  const cases: Array<[string, unknown, string]> = [
    ['/research/compose?layer=L2', l2Meta(), '因子'],
    ['/research/compose?layer=L3', l2Meta({
      layer: 'L3', target: 'ridge', catalog: [{ id: 'ridge', version: '1', params: {}, choices: { alpha: [0.1, 1] } }],
      initial: { ...L2_INITIAL, layer: 'L3', params: { plugin: 'ridge' } },
    }), '模型'],
    ['/research/compose?layer=L4', l2Meta({
      layer: 'L4', target: 'leaders', catalog: [{ id: 'leaders', version: '1', params: {}, choices: { count: [1, 2] } }],
      initial: { ...L2_INITIAL, layer: 'L4', params: { plugin: 'leaders' } },
    }), '策略'],
    ['/books/compose?layer=L5', l5Meta(), '模拟盘'],
  ]
  for (const [path, meta, word] of cases) {
    const { view } = await mountCompose(path, standardGet(meta))
    expect(view.get('.welcome h2').text()).toContain(word)
    expect(view.findAll('.compose-notice p')).toHaveLength(1)
    view.unmount()
  }
})

it('shows edit source compactly in the compose bar and keeps L5 English notices short', async () => {
  const meta = l5Meta({
    source: 'acc-1', source_name: 'Chat L5 1', initial: { ...L5_INITIAL, name: 'Chat L5 1' },
  })
  const { view } = await mountCompose('/books/compose?layer=L5&source=acc-1', standardGet(meta))
  setLocale('en')
  await settle()
  const source = view.get('.compose-bar .source-chip')
  expect(source.text()).toContain('Chat L5 1')
  expect(view.findAll('.compose-notice p')).toHaveLength(1)
  expect(view.get('.compose-notice').text()).toContain('not positions or the ledger')
  expect(view.get('.context-line').text()).not.toContain('Source')
})

it('explains in the send scope that typed names are sent while existing names are not', async () => {
  const meta = l2Meta({ calls_enabled: true })
  const channels = [{
    provider: 'LAB', name: 'Lab HTTP', mode: 'compatible', installed: true, auth: 'ready',
    revision: 'rev-lab', description: 'http', models: [{ id: 'unit', efforts: [] }],
  }]
  api.command.mockResolvedValue({ ok: true, status: 'clarify', answer: '收到' })
  const { view } = await mountCompose('/research/compose?layer=L2', standardGet(meta, channels))
  await view.get('#prompt').setValue('name=New title')
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(view.find('[data-send-scope]').exists()).toBe(true)
  const dialog = view.get('[data-send-scope]')
  expect(dialog.get('.confirm-message').text()).toContain('name=New title')
  expect(dialog.text()).toContain('本轮文本中主动输入的名称')
  expect(dialog.text()).toContain('已有名称不会')
  expect(dialog.text()).not.toContain('不会发送项目标识、用户命名')
  expect(dialog.find('[data-scope-key="name"]').exists()).toBe(false)
  expect(dialog.text()).not.toContain('原研究')
  expect(api.command).not.toHaveBeenCalled()
  await view.get('button.send').trigger('click')
  await settle()
  expect(view.find('[data-modal="confirm-send"]').exists()).toBe(false)
  expect(api.command).toHaveBeenCalledTimes(1)
  expect(api.command.mock.calls[0][2]).toMatchObject({ message: 'name=New title', confirm_calls: true })
})

it('keeps start confirmation localized in English while preserving the chosen name', async () => {
  api.command
    .mockResolvedValueOnce({ ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: L2_PREVIEW })
    .mockResolvedValueOnce({ ok: true, run_id: 'run-en' })
  const { view, router } = await mountCompose('/research/compose?layer=L2', standardGet(l2Meta()))
  await view.get('#prompt').setValue('lookback=5')
  await view.get('button.send').trigger('click')
  await settle()
  await view.get('[data-action="start-draft"]').trigger('click')
  setLocale('en')
  await settle()
  const dialog = view.get('[data-modal="start"]')
  expect(dialog.text()).toContain('Start new study')
  expect(dialog.text()).toContain('Name')
  expect(dialog.get('#start-name').attributes('aria-label')).toBe('Name')
  expect((dialog.get('#start-name').element as HTMLInputElement).value).toBe('新研究')
  const confirm = dialog.get('[data-action="confirm-start"]')
  expect(confirm.text()).toBe('Confirm start')
  await confirm.trigger('click')
  await settle()
  expect(api.command.mock.calls[1][2]).toMatchObject({ name: '新研究', confirm: true })
  expect(router.currentRoute.value.query).toEqual({ id: 'run-en' })
})
