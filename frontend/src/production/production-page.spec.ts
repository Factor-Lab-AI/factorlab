// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent, h } from 'vue'
import { RouterView } from 'vue-router'
import ProductionPage from './ProductionPage.vue'
import * as port from './logic'
import WorkspaceShell from '../studio/WorkspaceShell.vue'
import { get, command } from '../api'
import { CommandNotice } from '../command-notice'
import { closeHelp } from '../studio/guide'
import { setLocale } from '../studio/i18n'
import type { Preview, ProductionMeta } from './types'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn() }))
vi.mock('element-plus/es/components/pagination/style/css', () => ({}))
enableAutoUnmount(afterEach)

const A = 'a'.repeat(64)
const D = 'd'.repeat(64)
const E = 'e'.repeat(64)
const Y = 'f'.repeat(64)
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
const ALL_CHECKS = ['daily', 'events', 'manifest', 'window', 'script']
const SOURCE_PLAN = {
  source_id: A, draft_id: D, digest: E, script_sha256: Y, collected: false,
  spec: { provider: 'yfinance', symbol: 'QQQ', interval: '1d', days: 10, unit: 'calendar' },
  script: 'import yfinance\n# controlled QQQ snapshot',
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

function contextPreview(over: Partial<Preview> = {}): Preview {
  return {
    draft_id: 'ctx-draft', digest: '1'.repeat(64), name: 'prices', version: '1.0',
    release_sha256: A, parent: '', days: 60, symbols: 4, rows: 240, previous: null,
    sample: [{ sid: 'A', bar_end: '2025-01-06T16:00:00Z', close: 30.2 }],
    script: 'def build():\n    return "base"\n', previous_script: '', module: 'prices',
    files: [{ name: 'artifact.sqlite', sha256: '9'.repeat(64), bytes: 1024 }],
    checks: [...ALL_CHECKS], source: 'current', ...over,
  }
}

function draftPreview(over: Partial<Preview> = {}): Preview {
  return {
    draft_id: 'draft-1', digest: '2'.repeat(64), name: 'prices', version: '1.1',
    release_sha256: D, parent: A, days: 65, symbols: 4, rows: 260,
    previous: { days: 60, symbols: 4, rows: 240 },
    sample: [{ sid: 'A', bar_end: '2025-01-07T16:00:00Z', close: 31.2 }],
    script: 'def build():\n    return "next"\n', previous_script: 'def build():\n    return "base"\n',
    module: 'prices',
    files: [
      { name: 'artifact.sqlite', sha256: '3'.repeat(64), bytes: 4096 },
      { name: 'manifest.json', sha256: '4'.repeat(64), bytes: 128 },
    ],
    checks: [...ALL_CHECKS], source: 'current', ...over,
  }
}

function makeMeta(over: Partial<ProductionMeta> = {}): ProductionMeta {
  return {
    run_id: 'run-1',
    skill: { name: 'factorlab-data', sha256: 'b'.repeat(64) },
    calls_enabled: false,
    base: A,
    current: A,
    revision: 5,
    releases: [{ name: 'prices', kind: 'dataset', version: '1.1', release_sha256: D, tables: ['bars', 'sessions'], parent: A }],
    local: {
      provider: 'LOCAL_RECIPE', name: 'local', mode: 'local', installed: true, auth: 'ready',
      models: [
        { id: 'local-fast', efforts: ['low', 'medium'] },
        { id: 'local-review', efforts: ['medium', 'high'] },
      ],
      revision: 'local-rev-1', description: 'offline rules',
    },
    ...over,
  }
}

const realChannels = [
  {
    provider: 'CODEX', name: 'Codex', mode: 'cli', installed: true, auth: 'unknown',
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

let meta: ProductionMeta
let channels: unknown
let channelsError: Error | null
let previews: Record<string, Preview | Error>

function installApi() {
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    if (path === '/api/studio/production') return meta as never
    if (path === '/api/studio/preferences') return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
    if (path === '/api/studio/channels') {
      if (channelsError) throw channelsError
      return channels as never
    }
    if (path.startsWith('/api/studio/production/')) {
      const sha = decodeURIComponent(path.slice('/api/studio/production/'.length))
      const value = previews[sha]
      if (!value) throw apiError('PRODUCTION_UNKNOWN')
      if (value instanceof Error) throw value
      return value as never
    }
    throw new Error('unexpected GET ' + path)
  })
  vi.mocked(command).mockReset().mockRejectedValue(new Error('unexpected command'))
}

beforeEach(() => {
  setLocale('zh-CN')
  closeHelp()
  meta = makeMeta()
  channels = realChannels
  channelsError = null
  previews = { [A]: contextPreview(), [D]: draftPreview(), [E]: draftPreview({ draft_id: 'draft-2', release_sha256: E, version: '1.2' }) }
  installApi()
})

afterEach(() => {
  closeHelp()
  setLocale('zh-CN')
})

async function settle() {
  await flushPromises()
  await new Promise(resolve => setTimeout(resolve, 12))
  await flushPromises()
  await flushPromises()
}

async function mountPage(path = `/data/produce?mode=new&release=${A}`, shell = false) {
  const Stub = defineComponent({ template: '<div data-stub></div>' })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/data/produce', component: ProductionPage },
      { path: '/data', component: Stub },
      { path: '/records', component: Stub },
      { path: '/', component: Stub },
    ],
  })
  await router.push(path)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const plugins = [router, [VueQueryPlugin, { queryClient: client }] as never]
  const wrapper = shell
    ? mount(WorkspaceShell, {
        props: { project: 'Demo', live: true },
        slots: { default: () => h(RouterView) },
        attachTo: document.body,
        global: { plugins },
      })
    : mount(ProductionPage, { attachTo: document.body, global: { plugins } })
  await settle()
  return { wrapper, router, client }
}

function setInput(wrapper: Awaited<ReturnType<typeof mountPage>>['wrapper'], value: string) {
  return wrapper.get('#prompt').setValue(value)
}

async function chooseSource(wrapper: Awaited<ReturnType<typeof mountPage>>['wrapper'], label: string) {
  const trigger = wrapper.get('.source-trigger')
  if (trigger.attributes('aria-expanded') !== 'true') await trigger.trigger('click')
  const option = wrapper.findAll('.pick-panel .pick').find(item => item.text().includes(label))
  expect(option, 'source option ' + label).toBeTruthy()
  await option!.trigger('click')
  await flushPromises()
}

async function chooseModel(wrapper: Awaited<ReturnType<typeof mountPage>>['wrapper'], label: string) {
  const trigger = wrapper.get('.model-trigger')
  if (trigger.attributes('aria-expanded') !== 'true') await trigger.trigger('click')
  const option = wrapper.findAll('.pick-panel .pick').find(item => item.text().includes(label))
  expect(option, 'model option ' + label).toBeTruthy()
  await option!.trigger('click')
  await flushPromises()
}

async function chooseEffort(wrapper: Awaited<ReturnType<typeof mountPage>>['wrapper'], label: string) {
  const trigger = wrapper.get('.effort-trigger')
  if (trigger.attributes('aria-expanded') !== 'true') await trigger.trigger('click')
  const option = wrapper.findAll('.pick-effort [data-effort]').find(item => item.text().includes(label))
  expect(option, 'effort option ' + label).toBeTruthy()
  await option!.trigger('click')
  await flushPromises()
}

async function attachFiles(wrapper: Awaited<ReturnType<typeof mountPage>>['wrapper'], files: File[]) {
  const input = wrapper.get('input[type="file"]')
  Object.defineProperty(input.element, 'files', { value: files, configurable: true })
  await input.trigger('change')
  await flushPromises()
  await new Promise(resolve => setTimeout(resolve, 40))
  await settle()
}

function previewPayload(over: Record<string, unknown> = {}) {
  return {
    ok: true, status: 'ready', answer: '已准备草稿。', preview: draftPreview(), ...over,
  }
}

describe('Plan A page initialization and composer', () => {
  it('opens an unbound new conversation without requiring a price preview', async () => {
    previews[A] = apiError('PRODUCTION_UNKNOWN')
    const { wrapper } = await mountPage('/data/produce?mode=new')
    expect(get).not.toHaveBeenCalledWith('/api/studio/production/' + A)
    expect(wrapper.get('.source-trigger').text()).toContain('从零新建')
    await chooseSource(wrapper, '当前行情')
    expect(wrapper.get('[role=alert]').text()).toContain('已失效')
    expect(wrapper.get('.source-trigger').text()).toContain('从零新建')
    previews[A] = contextPreview()
    await chooseSource(wrapper, '当前行情')
    expect(wrapper.get('.source-trigger').text()).toContain('prices · 1.0')
    expect(wrapper.find('[role=alert]').exists()).toBe(false)
  })

  it('keeps independent checks on a subsequent edit of a short synthetic source', async () => {
    const { wrapper } = await mountPage(editingPath)
    const preview = { ...draftPreview(), source: 'current', independent: true,
      checks: ['daily', 'events', 'manifest', 'independent', 'script'], warnings: ['RESEARCH_WINDOW_UNMET'] }
    vi.mocked(command).mockResolvedValueOnce(previewPayload({ preview }))
    await setInput(wrapper, '追加 5 个交易日')
    await wrapper.get('.send').trigger('click')
    await settle()
    const save = wrapper.get('.summary-card .btn.primary')
    expect(save.attributes('disabled')).toBeUndefined()
    await save.trigger('click')
    expect(wrapper.get('.save-dialog .notice-copy').text()).toContain('独立数据源')
  })

  it('does not navigate away or retry when a definition save returns another identity', async () => {
    const { wrapper, router } = await mountPage('/data/produce?mode=new')
    await setInput(wrapper, 'yfinance QQQ 10 天')
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'source_ready', answer: 'SOURCE_READY', preview: SOURCE_PLAN })
    await wrapper.get('.send').trigger('click')
    await settle()
    await wrapper.get('[data-save-source]').trigger('click')
    vi.mocked(command).mockResolvedValueOnce({ ok: true, revision: 6, source_id: D })
    await wrapper.get('[data-confirm-source]').trigger('click')
    await settle()
    expect(wrapper.get('.save-dialog [role=alert]').text()).toContain('INVALID_RESPONSE')
    expect(command).toHaveBeenCalledTimes(2)
    expect(router.currentRoute.value.fullPath).toBe('/data/produce?mode=new')
  })

  it('previews a source definition from scratch, confirms only its save, and opens its own catalog entry', async () => {
    const { wrapper, router } = await mountPage('/data/produce?mode=new')
    const message = '我想创建一个新的数据源，用yfinance的接口拉取QQQ近10天的日K线记录'
    await setInput(wrapper, message)
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'source_ready', answer: 'SOURCE_READY', preview: SOURCE_PLAN })
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(vi.mocked(command).mock.calls[0][2]).toMatchObject({ message, source: 'auto', release: '', files: [], prior: '' })
    expect(wrapper.find('.summary-card').exists()).toBe(false)
    const plan = wrapper.get('[data-source-plan]')
    for (const label of ['yfinance', 'QQQ', '10 个自然日', '未采集', 'import yfinance']) expect(plan.text()).toContain(label)
    expect(plan.find('[download]').exists()).toBe(false)
    await plan.get('[data-save-source]').trigger('click')
    expect(wrapper.get('[role=dialog]').text()).toContain('不会联网')
    await wrapper.get('.modal-close').trigger('click')
    expect(command).toHaveBeenCalledTimes(1)
    await plan.get('[data-save-source]').trigger('click')
    vi.mocked(command).mockResolvedValueOnce({ ok: true, revision: 6, source_id: A })
    await wrapper.get('[data-confirm-source]').trigger('click')
    await settle()
    expect(vi.mocked(command).mock.calls[1].slice(0, 3)).toEqual(['production', 'save_source', {
      run_id: 'run-1', revision: 5, draft_id: D, digest: E, confirm: true,
    }])
    expect(router.currentRoute.value.fullPath).toBe('/data?source=' + A)
  })

  it('invalidates an old collection plan after typing and rejects malformed or unexpected provider scripts', async () => {
    const { wrapper } = await mountPage()
    for (const preview of [SOURCE_PLAN, { ...SOURCE_PLAN, collected: true }, {
      ...SOURCE_PLAN, spec: { ...SOURCE_PLAN.spec, provider: 'shell' },
    }]) {
      await setInput(wrapper, 'yfinance QQQ 10 天')
      vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'source_ready', answer: 'SOURCE_READY', preview })
      await wrapper.get('.send').trigger('click')
      await settle()
      expect(wrapper.find('[data-save-source]').exists()).toBe(preview === SOURCE_PLAN)
      await setInput(wrapper, '重新描述')
      expect(wrapper.find('[data-save-source]').exists()).toBe(false)
    }
    expect(wrapper.get('.answer.warning').text()).toContain('INVALID_RESPONSE')
  })

  it('keeps standalone validation separate from eligibility for research', async () => {
    const { wrapper } = await mountPage()
    const preview = draftPreview({ source: 'auto', days: 10, rows: 30, symbols: 3, previous: null,
      checks: ['daily', 'events', 'manifest', 'independent', 'script'], warnings: ['RESEARCH_WINDOW_UNMET'] })
    vi.mocked(command).mockResolvedValueOnce(previewPayload({ preview }))
    await setInput(wrapper, '生成 3 只虚构证券 10 个交易日的合成行情')
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.get('.summary-card').text()).toContain('独立数据源')
    expect(wrapper.get('.summary-card .btn.primary').attributes('disabled')).toBeUndefined()
    await wrapper.get('.jump-row button:last-child').trigger('click')
    expect(wrapper.get('.checklist').text()).toContain('独立来源')
    expect(wrapper.get('.checklist').text()).not.toContain('研究窗口')
    expect(wrapper.find('.checklist .negative').exists()).toBe(false)
  })

  it('prevents key repeat and IME submission on the integrated composer', async () => {
    const { wrapper } = await mountPage(editingPath)
    await setInput(wrapper, '输入法选词')
    await wrapper.get('#prompt').trigger('keydown', { key: 'Enter', repeat: true })
    await wrapper.get('#prompt').trigger('compositionstart')
    await wrapper.get('#prompt').trigger('keydown', { key: 'Enter' })
    await wrapper.get('#prompt').trigger('compositionend')
    expect(command).not.toHaveBeenCalled()
  })
  it('sends the current turn once from the disclosed scope without a separate modal', async () => {
    meta = makeMeta({ calls_enabled: true })
    const { wrapper } = await mountPage(editingPath)
    await setInput(wrapper, '这里有那些数据')
    const scope = wrapper.get('details[data-send-scope]')
    expect(scope.attributes('open')).toBeUndefined()
    expect(scope.get('summary').text()).toContain('发送至 Codex')
    await scope.get('summary').trigger('click')
    expect(scope.get('.confirm-message').text()).toBe('这里有那些数据')
    expect(scope.text()).toContain('240')
    expect(scope.text()).toContain('factorlab-data')
    expect(scope.text()).not.toContain('30.2')
    expect(scope.text()).not.toContain('def build')
    expect(command).not.toHaveBeenCalled()
    await wrapper.get('#prompt').trigger('keydown', { key: 'Enter', isComposing: true })
    await wrapper.get('#prompt').trigger('keydown', { key: 'Enter', shiftKey: true })
    expect(command).not.toHaveBeenCalled()
    const first = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(first.promise)
    await wrapper.get('#prompt').trigger('keydown', { key: 'Enter' })
    await wrapper.get('#prompt').trigger('keydown', { key: 'Enter' })
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(command).toHaveBeenCalledTimes(1)
    expect(vi.mocked(command).mock.calls[0][2]).toMatchObject({
      source: 'current', message: '这里有那些数据', confirm_calls: true,
      model: { provider: 'CODEX', model: 'gpt-b', effort: 'medium', revision: 'rev-codex' },
    })
    first.resolve({ ok: true, status: 'clarify', answer: '请说明' })
    await settle()
    expect(scope.attributes('open')).toBeUndefined()
    await setInput(wrapper, '只调整时间')
    expect(command).toHaveBeenCalledTimes(1)
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'clarify', answer: '哪个时间' })
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(command).toHaveBeenCalledTimes(2)
    expect(vi.mocked(command).mock.calls[1][2]).toMatchObject({ message: '只调整时间', confirm_calls: true })
    expect(vi.mocked(command).mock.calls[1][3]).not.toBe(vi.mocked(command).mock.calls[0][3])
  })

  it('starts from a blank request without a release or a source selection', async () => {
    const { wrapper } = await mountPage('/data/produce?mode=new')
    expect(wrapper.get('.source-trigger').text()).toContain('从零新建')
    await setInput(wrapper, '创建 SYN 市场 3 只虚构证券、10 个交易日日K线的合成数据源')
    vi.mocked(command).mockResolvedValueOnce(previewPayload())
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(command).toHaveBeenCalledTimes(1)
    expect(vi.mocked(command).mock.calls[0][2]).toMatchObject({
      mode: 'new', source: 'auto', files: [], prior: '', confirm_calls: false,
    })
    expect(wrapper.find('.pick-source').exists()).toBe(false)
  })

  it.each(['CHANNEL_OUTPUT_PARSE_FAILED', 'CHANNEL_OUTPUT_SCHEMA_INVALID'])('explains %s and keeps manual retry under user control', async code => {
    meta = makeMeta({ calls_enabled: true })
    const { wrapper } = await mountPage(editingPath)
    await setInput(wrapper, '这里有那些数据')
    vi.mocked(command).mockRejectedValueOnce(apiError(code, 'PRIVATE_SENTINEL'))
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.get('.answer').text()).toContain(code)
    expect(wrapper.get('.answer').text()).toContain('重新发送')
    expect(wrapper.text()).not.toContain('PRIVATE_SENTINEL')
    expect(wrapper.get('#prompt').element).toHaveProperty('value', '这里有那些数据')
    expect(command).toHaveBeenCalledTimes(1)
    setLocale('en')
    await settle()
    expect(wrapper.get('.answer').text()).toContain('send again')
    expect(command).toHaveBeenCalledTimes(1)
  })
  it.each(['new', 'edit'])('browses one agent at a time and commits the exact same-name model in %s', async mode => {
    meta = makeMeta({ calls_enabled: true })
    channels = [realChannels[0], {
      ...realChannels[1], models: [{ id: 'gpt-b', efforts: ['low'] }, { id: 'lab-only', efforts: [] }],
    }]
    const { wrapper } = await mountPage(`/data/produce?mode=${mode}&release=${A}`)
    if (mode === 'new') await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '保留此次输入')
    const trigger = wrapper.get('.model-trigger')
    const modelKeys = () => wrapper.findAll('[data-model-key]').map(row => row.attributes('data-model-key'))
    const readCount = vi.mocked(get).mock.calls.length
    await trigger.trigger('click')
    expect(wrapper.get('.pick-model').text()).not.toContain('lab-only')
    expect(wrapper.get('.pick-model').text()).not.toContain('local-fast')
    expect(modelKeys()).toEqual(['CODEX::gpt-a', 'CODEX::gpt-b'])
    const current = wrapper.get('[data-model-key="CODEX::gpt-b"]')
    expect(current.attributes('aria-pressed')).toBe('true')
    expect(current.text()).toBe('gpt-b')
    await wrapper.get('[data-provider="LAB"]').trigger('click')
    expect(modelKeys()).toEqual(['LAB::gpt-b', 'LAB::lab-only'])
    expect(wrapper.find('[data-model-key][aria-pressed="true"]').exists()).toBe(false)
    expect(trigger.text()).toContain('Codex')
    expect(wrapper.get('.effort-trigger').text()).toContain('中等')
    const search = wrapper.get('.pick-model input[type="search"]')
    await search.setValue('  GPT-a  ')
    expect(modelKeys()).toEqual(['CODEX::gpt-a'])
    await search.trigger('keydown', { key: 'Enter', isComposing: true })
    expect(trigger.text()).toContain('gpt-b')
    await search.trigger('keydown', { key: 'Escape' })
    await flushPromises()
    expect(wrapper.find('.pick-model').exists()).toBe(false)
    expect(document.activeElement).toBe(trigger.element)
    expect(wrapper.get('#prompt').element).toHaveProperty('value', '保留此次输入')
    await trigger.trigger('click')
    expect(modelKeys()).toEqual(['CODEX::gpt-a', 'CODEX::gpt-b'])
    await wrapper.get('.pick-model input[type="search"]').setValue('lab http')
    await wrapper.get('[data-model-key="LAB::gpt-b"]').trigger('click')
    expect(trigger.text()).toContain('Lab HTTP')
    expect(wrapper.get('.effort-trigger').text()).toContain('默认')
    await trigger.trigger('click')
    expect(wrapper.findAll('.pick-effort [data-effort]').map(b => b.attributes('data-effort'))).toEqual(['', 'low'])
    await wrapper.get('[data-effort="low"]').trigger('click')
    expect(wrapper.get('.effort-trigger').text()).toContain('低')
    expect(get).toHaveBeenCalledTimes(readCount)
    await wrapper.get('[data-scope-toggle]').trigger('click')
    expect(wrapper.get('.confirm-scope').text()).toContain('Lab HTTP')
    expect(command).not.toHaveBeenCalled()
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'clarify', answer: '确认' })
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(command).toHaveBeenCalledTimes(1)
    expect(vi.mocked(command).mock.calls[0][2]).toMatchObject({
      model: { provider: 'LAB', mode: 'compatible', model: 'gpt-b', effort: 'low', revision: 'rev-lab' },
      confirm_calls: true, message: '保留此次输入',
    })
  })

  it('closes the source and model pickers independently when switching between them', async () => {
    const { wrapper } = await mountPage()
    await wrapper.get('.source-trigger').trigger('click')
    await wrapper.get('.model-trigger').trigger('click')
    expect(wrapper.find('.pick-source').exists()).toBe(false)
    expect(wrapper.find('.pick-model input[type="search"]').exists()).toBe(true)
    await wrapper.get('.source-trigger').trigger('click')
    expect(wrapper.find('.pick-model').exists()).toBe(false)
    expect(wrapper.find('.pick-source').exists()).toBe(true)
    expect(command).not.toHaveBeenCalled()
  })

  it('identifies remote channels by their actual mode and labels an agent-managed choice', async () => {
    meta = makeMeta({ calls_enabled: true })
    channels = [
      { ...realChannels[0], models: [{ id: '@agent-default', efforts: [] }] },
      { ...realChannels[1], name: 'Offline experiments' },
    ]
    const { wrapper } = await mountPage()
    const trigger = wrapper.get('.model-trigger')
    await trigger.trigger('click')
    expect(wrapper.get('[data-provider="LAB"]').classes()).not.toContain('kind-local')
    expect(wrapper.get('[data-provider="LOCAL_RECIPE"]').classes()).toContain('kind-local')
    expect(wrapper.get('[data-model-key="CODEX::@agent-default"]').text()).toContain('智能体默认')
    expect(trigger.text()).not.toContain('@agent-default')
    expect(wrapper.find('.effort-trigger').exists()).toBe(false)
    await wrapper.get('[data-provider="LAB"]').trigger('click')
    expect(wrapper.get('.pick-model').text()).not.toContain('不调用外部模型')
    expect(command).not.toHaveBeenCalled()
  })

  it('shows the agent default in the disclosure and keeps its reserved value in the request', async () => {
    meta = makeMeta({ calls_enabled: true })
    channels = [{ ...realChannels[0], models: [{ id: '@agent-default', efforts: [] }] }]
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '生成行情')
    await wrapper.get('[data-scope-toggle]').trigger('click')
    expect(wrapper.get('.confirm-model').text()).toContain('跟随智能体默认')
    expect(command).not.toHaveBeenCalled()
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'clarify', answer: '请说明' })
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(vi.mocked(command).mock.calls[0][2]).toMatchObject({
      model: { provider: 'CODEX', model: '@agent-default', effort: '', revision: 'rev-codex' },
      confirm_calls: true,
    })
    expect(wrapper.get('.author').text()).toContain('跟随智能体默认')
  })

  it('loads production metadata, context preview and channels, defaults to local rules, and keeps blank new state', async () => {
    const { wrapper } = await mountPage()
    expect(vi.mocked(get)).toHaveBeenCalledWith('/api/studio/production')
    expect(vi.mocked(get)).toHaveBeenCalledWith('/api/studio/production/' + A)
    expect(vi.mocked(get)).toHaveBeenCalledWith('/api/studio/channels')
    expect(wrapper.get('h1').text()).toBe('新建行情数据')
    expect(wrapper.find('button[aria-label="返回数据中心"]').exists()).toBe(true)
    expect(wrapper.find('.guide-button').exists()).toBe(true)
    expect(wrapper.get('.skill-chip').attributes('aria-label')).toBe('数据生成 Skill')
    expect(wrapper.get('.skill-chip').text()).toContain('factorlab-data')
    expect(wrapper.get('.skill-chip').text()).toContain('已加载')
    expect(wrapper.get('.source-trigger').text()).toContain('从零新建')
    expect(wrapper.get('.model-trigger').text()).toContain('内置离线规则')
    expect(wrapper.get('.model-trigger').text()).toContain('local-fast')
    expect(wrapper.get('.effort-trigger').text()).toContain('默认')
    expect(wrapper.get('.attach-icon').attributes('aria-label')).toBe('添加文件')
    expect(wrapper.get('.send').attributes('aria-label')).toBe('发送')
    expect(wrapper.get('.send').attributes('disabled')).toBeDefined()
    expect(wrapper.get('.model-note').text()).toContain('内置离线规则')
    expect(wrapper.get('.model-note').text()).toContain('不调用外部模型')
    expect(wrapper.text()).toContain('想生成什么行情数据？')
    const suggestions = wrapper.findAll('.suggestions .hint-btn').map(item => item.text())
    expect(suggestions).toEqual(['导入示例 CSV', '生成合成行情', '基于当前版本新建'])
    expect(wrapper.get('.composer').attributes('aria-label')).toBe('数据生成对话')

    await setInput(wrapper, '   ')
    await wrapper.get('#prompt').trigger('keydown', { key: 'Enter' })
    await settle()
    expect(command).not.toHaveBeenCalled()

    await setInput(wrapper, '生成 60 个交易日')
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'clarify', answer: '请说明希望使用哪种数据来源。' })
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(command).toHaveBeenCalledTimes(1)
    expect(vi.mocked(command).mock.calls[0][2]).toMatchObject({ source: 'auto', message: '生成 60 个交易日', confirm_calls: false })
    expect(wrapper.get('.source-trigger').attributes('aria-expanded')).toBe('false')
    expect(wrapper.get('.answer').text()).toContain('数据来源')
    await chooseSource(wrapper, '合成行情')
    expect(wrapper.get('.source-trigger').text()).toContain('合成行情')
    expect(wrapper.find('.pick-panel').exists()).toBe(false)
    expect(wrapper.get('#prompt').element).toBeTruthy()
  })

  it('loads channels with real defaults when calls are enabled and shows the per-send notice', async () => {
    meta = makeMeta({ calls_enabled: true })
    const { wrapper } = await mountPage()
    expect(wrapper.get('.model-trigger').text()).toContain('Codex')
    expect(wrapper.get('.model-trigger').text()).toContain('gpt-b')
    expect(wrapper.get('.effort-trigger').text()).toContain('中等')
    expect(wrapper.get('.model-note').text()).toContain('外部模型')
    expect(wrapper.get('.model-note').text()).toContain('确认')
  })

  it('keeps working with local rules when runtime channels fail to load', async () => {
    channelsError = apiError('PRODUCTION_UNAVAILABLE')
    const { wrapper } = await mountPage()
    expect(wrapper.get('h1').text()).toBe('新建行情数据')
    expect(wrapper.get('.model-trigger').text()).toContain('内置离线规则')
    expect(wrapper.find('.channels-warning').exists()).toBe(true)
  })

  it('shows explicit errors for missing, invalid, expired or unavailable route context without fallback', async () => {
    for (const [path, expected] of [
      [`/data/produce?release=${A}`, '缺少有效的模式或行情版本'],
      [`/data/produce?mode=create&release=${A}`, '缺少有效的模式或行情版本'],
      [`/data/produce?mode=edit&release=${Y}`, '所选行情版本不在当前运行或已失效'],
    ] as const) {
      const { wrapper } = await mountPage(path)
      const alert = wrapper.get('[role="alert"]')
      expect(alert.text(), path).toContain(expected)
      if (path.includes(Y)) {
        expect(alert.text()).not.toContain('PRODUCTION_UNKNOWN')
        expect(vi.mocked(get).mock.calls.some(([p]) => p.includes(Y))).toBe(false)
      }
      expect(wrapper.find('.composer').exists()).toBe(false)
      expect(wrapper.find('button[aria-label="返回数据中心"]').exists()).toBe(true)
      await wrapper.get('button[aria-label="返回数据中心"]').trigger('click')
      await flushPromises()
    }
    meta = new Error('down') as never
    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === '/api/studio/production') throw apiError('PRODUCTION_UNAVAILABLE')
      return [] as never
    })
    const { wrapper } = await mountPage()
    expect(wrapper.get('[role="alert"]').text()).toContain('PRODUCTION_UNAVAILABLE')
    expect(wrapper.find('.composer').exists()).toBe(false)

    meta = makeMeta()
    previews = { [A]: apiError('PRODUCTION_UNKNOWN') }
    installApi()
    const second = await mountPage()
    expect(second.wrapper.get('[role="alert"]').text()).toContain('所选行情版本不在当前运行或已失效')
  })

  it('supports edit mode with read-only original context and edit suggestions', async () => {
    const { wrapper, router } = await mountPage(`/data/produce?mode=edit&release=${A}`)
    expect(wrapper.get('h1').text()).toBe('AI 修改')
    expect(wrapper.text()).toContain('想怎么修改')
    expect(wrapper.text()).toContain('prices · 1.0')
    const contextChips = wrapper.findAll('.context-chips button')
    expect(contextChips.map(b => b.attributes('aria-label'))).toEqual(['查看原始数据', '查看原始脚本', '查看原始产物'])
    expect(contextChips.map(b => b.text())).toEqual(['prices · 1.0', 'prices.py', '1 个产物'])
    expect(wrapper.findAll('.suggestions .hint-btn').map(b => b.text())).toEqual(['追加 5 个交易日', '调整可知时间', '重新生成产物'])
    expect(wrapper.get('.source-trigger').text()).toContain('prices · 1.0')
    await wrapper.get('.source-trigger').trigger('click')
    await flushPromises()
    const currentOption = wrapper.findAll('.pick-panel .pick').find(item => item.text().includes('prices · 1.0'))!
    expect(currentOption.text()).toContain('本次修改的原版本，保持只读')
    await currentOption.trigger('click')
    await flushPromises()
    expect(wrapper.find('.pick-panel').exists()).toBe(false)
    expect(wrapper.get('.source-trigger').text()).toContain('prices · 1.0')
    const chips = wrapper.findAll('.context-chips button')
    await chips[1].trigger('click')
    await flushPromises()
    const dialog = wrapper.get('[role="dialog"]')
    expect(dialog.text()).toContain('原始版本')
    expect(dialog.text()).toContain('prices · 1.0')
    expect(dialog.find('.production-preview').exists()).toBe(true)
    expect(dialog.text()).toContain('原版重建示意（只读）')
    expect(dialog.text()).toContain('base')
    expect(dialog.text()).not.toContain('已生成版本脚本（只读）')
    expect(dialog.find('.summary-actions').exists()).toBe(false)
    expect(dialog.text()).not.toContain('保存为新版本')
    await wrapper.get('.modal-close').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    await wrapper.get('button[aria-label="返回数据中心"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/data')
    expect(router.currentRoute.value.query.release).toBe(A)
  })
})

describe('suggestions, local generation, preview and save', () => {
  it('fills suggestions without sending, honors IME/Shift+Enter, and runs the local generate flow', async () => {
    const { wrapper } = await mountPage()
    const suggestion = wrapper.findAll('.suggestions .hint-btn').find(b => b.text() === '生成合成行情')!
    await suggestion.trigger('click')
    await flushPromises()
    expect(command).not.toHaveBeenCalled()
    expect((wrapper.get('#prompt').element as HTMLTextAreaElement).value).toContain('60 个交易日')
    expect(wrapper.get('.source-trigger').text()).toContain('合成行情')
    expect(wrapper.findAll('.user-line')).toHaveLength(0)
    await wrapper.findAll('.suggestions .hint-btn').find(b => b.text() === '生成合成行情')!.trigger('click')
    await flushPromises()
    expect(wrapper.get('.source-trigger').text()).toContain('合成行情')

    await wrapper.get('#prompt').trigger('keydown', { key: 'Enter', isComposing: true })
    await wrapper.get('#prompt').trigger('keydown', { key: 'Enter', shiftKey: true })
    expect(command).not.toHaveBeenCalled()

    const pending = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(pending.promise)
    await wrapper.get('#prompt').trigger('keydown', { key: 'Enter' })
    await settle()
    expect(command).toHaveBeenCalledTimes(1)
    const [resource, action, payload, commandId] = vi.mocked(command).mock.calls[0]
    expect(resource).toBe('production')
    expect(action).toBe('generate')
    expect(commandId).toMatch(UUID)
    expect(payload).toMatchObject({
      run_id: 'run-1', revision: 5, mode: 'new', release: A, source: 'sample',
      message: '为 A、B、C、D 四只虚构证券生成 60 个交易日的日线行情，包含交易日历和成分，按 UTC 记录。',
      files: [], model: { provider: 'LOCAL_RECIPE', mode: 'local', model: 'local-fast', effort: '', revision: 'local-rev-1' },
      confirm_calls: false, prior: '',
    })
    expect(wrapper.findAll('.user-line')).toHaveLength(1)
    expect(wrapper.get('.user-line').text()).toContain('合成行情')
    expect(wrapper.get('.working').text()).toContain('正在生成草稿')
    expect(wrapper.find('.send.stop').exists()).toBe(true)
    expect(wrapper.get('.send.stop').attributes('aria-label')).toBe('停止生成')
    expect(wrapper.get('#prompt').attributes('readonly')).toBeDefined()
    await wrapper.get('#prompt').trigger('keydown', { key: 'Enter' })
    expect(command).toHaveBeenCalledTimes(1)

    pending.resolve(previewPayload())
    await settle()
    expect(wrapper.find('.working').exists()).toBe(false)
    expect(wrapper.find('.summary-card').exists()).toBe(true)
    expect(wrapper.get('.summary-card').text()).toContain('prices')
    expect(wrapper.get('.summary-card').text()).toContain('1.1')
    expect(wrapper.get('.summary-card').text()).toContain('校验通过')
    expect(wrapper.get('.summary-card').text()).toContain('65')
    expect(wrapper.get('.summary-card').text()).toContain('260')
    expect(wrapper.get('.summary-card').find('del').text()).toBe('60')
    expect(wrapper.get('.summary-card').text()).toContain('保存为新版本')
    expect(wrapper.find('.draft-link').exists()).toBe(true)
    expect(wrapper.get('.send').attributes('aria-label')).toBe('发送')

    await wrapper.get('.summary-card .summary-actions .btn.primary').trigger('click')
    await flushPromises()
    expect(wrapper.find('.save-info').exists()).toBe(true)
    await wrapper.get('.popup .btn').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)

    await wrapper.get('.summary-card .jump-row button:nth-child(2)').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="dialog"]').text()).toContain('草稿')
    expect(wrapper.get('[aria-pressed="true"].review-tab').text()).toBe('生产脚本')
    expect(wrapper.get('[role="dialog"]').text()).toContain('重建原版脚本（只读）')
    expect(wrapper.get('[role="dialog"] .diff.minus').text()).toContain('base')
    await wrapper.get('[role="dialog"] .review-tab:nth-child(4)').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="dialog"]').text()).toContain('校验通过')
    await wrapper.get('[role="dialog"] .review-tab:nth-child(3)').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="dialog"]').text()).toContain('artifact.sqlite')
    expect(wrapper.get('[role="dialog"]').text()).toContain('4096 B')
    await wrapper.get('[role="dialog"] .review-tab:nth-child(1)').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="dialog"]').text()).toContain('31.2')
    await wrapper.get('.popup footer .btn').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
  })

  it('runs multiple turns with prior, invalidates old drafts on a new send, and handles clarification', async () => {
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '第一轮')
    const first = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(first.promise)
    await wrapper.get('.send').trigger('click')
    await settle()
    first.resolve(previewPayload({ preview: draftPreview({ draft_id: 'd1' }) }))
    await settle()
    expect(wrapper.find('.summary-card').exists()).toBe(true)

    await setInput(wrapper, '第二轮')
    const second = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(second.promise)
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.find('.summary-card').exists()).toBe(false)
    expect(wrapper.get('.old-draft').text()).toContain('prices')
    expect(wrapper.get('.old-draft').text()).toContain('1.1')
    expect(vi.mocked(command).mock.calls[1][2]).toMatchObject({ prior: 'd1', message: '第二轮' })
    expect(wrapper.get('#prompt').element).toHaveProperty('value', '')
    second.resolve({ ok: true, status: 'clarify', answer: '请说明需要多少交易日。' })
    await settle()
    expect(wrapper.text()).toContain('请说明需要多少交易日。')
    expect(wrapper.find('.summary-card').exists()).toBe(false)
    expect(wrapper.find('.old-draft').exists()).toBe(true)

    await setInput(wrapper, '追加 5 个交易日')
    const third = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(third.promise)
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(vi.mocked(command).mock.calls[2][2]).toMatchObject({ prior: 'd1', message: '追加 5 个交易日' })
    third.resolve(previewPayload({ answer: 'PRODUCTION_SUPPORTED_ONLY', preview: draftPreview({ draft_id: 'd2', version: '1.2' }) }))
    await settle()
    expect(wrapper.find('.summary-card').exists()).toBe(true)
    expect(wrapper.get('.summary-card').text()).toContain('1.2')

    await setInput(wrapper, '第四轮')
    const fourth = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(fourth.promise)
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(vi.mocked(command).mock.calls[3][2]).toMatchObject({ prior: 'd2' })
    fourth.resolve({ ok: true, status: 'cancelled', answer: '已取消' })
    await settle()
    expect(wrapper.find('.summary-card').exists()).toBe(false)
  })

  it('clears unsupported effort when switching models and updates the scope on edits', async () => {
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await chooseEffort(wrapper, '低')
    expect(wrapper.get('.effort-trigger').text()).toContain('低')
    await chooseModel(wrapper, 'local-review')
    expect(wrapper.get('.model-trigger').text()).toContain('local-review')
    expect(wrapper.get('.effort-trigger').text()).toContain('默认')

    await chooseModel(wrapper, 'local-fast')
    await chooseEffort(wrapper, '中等')
    await chooseModel(wrapper, 'local-review')
    expect(wrapper.get('.effort-trigger').text()).toContain('中等')

    await setInput(wrapper, '测试')
    const first = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(first.promise)
    await wrapper.get('#prompt').trigger('keydown', { key: 'Enter' })
    await settle()
    expect((vi.mocked(command).mock.calls[0][2] as { model?: unknown }).model).toMatchObject({ model: 'local-review', effort: 'medium' })
    first.resolve(previewPayload())
    await settle()

    await wrapper.get('.draft-link').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(true)
    await wrapper.get('.modal-close').trigger('click')
    await flushPromises()

    // The current scope updates as the user types, without granting a future request.
    const callsBefore = vi.mocked(command).mock.calls.length
    meta = makeMeta({ calls_enabled: true })
    const real = await mountPage()
    await chooseSource(real.wrapper, '合成行情')
    await setInput(real.wrapper, '发送范围')
    await real.wrapper.get('[data-scope-toggle]').trigger('click')
    await flushPromises()
    expect(real.wrapper.find('.confirm-scope').exists()).toBe(true)
    await setInput(real.wrapper, '发送范围已修改')
    await flushPromises()
    expect(real.wrapper.get('.confirm-message').text()).toBe('发送范围已修改')
    expect(vi.mocked(command).mock.calls.length).toBe(callsBefore)
  })

  it('validates and sends real CSV attachments with their content, mapping and limits', async () => {
    const { wrapper } = await mountPage()
    const files = [
      new File(['open_at,bar_end,available_at\n2025-01-06T09:00:00Z,2025-01-06T16:00:00Z,2025-01-06T09:00:00Z\n'], 'sessions.csv', { type: 'text/csv' }),
      new File(['sid,start,end_excl,available_at\n001,2025-01-06T00:00:00Z,,2025-01-06T00:00:00Z\n'], 'membership.csv', { type: 'text/csv' }),
      new File(['sid,bar_end,available_at,open_at,open_available_at,open,close,volume,execution_open,split_ratio\n001,2025-01-06T16:00:00Z,2025-01-06T16:00:00Z,2025-01-06T09:00:00Z,2025-01-06T09:00:00Z,10,10.5,100,10,1.0\n'], 'bars.csv', { type: 'text/csv' }),
      new File(['ticker=sid\nshares=volume\n'], 'mapping.txt', { type: 'text/plain' }),
      new File(['{}'], 'bad.json', { type: 'application/json' }),
    ]
    await attachFiles(wrapper, files)
    const chipTexts = wrapper.findAll('.file-chip').map(c => c.text())
    expect(chipTexts).toHaveLength(4)
    expect(chipTexts[0]).toContain('sessions.csv')
    expect(chipTexts[0]).toContain('1 KB')
    expect(chipTexts[1]).toContain('membership.csv')
    expect(chipTexts[2]).toContain('bars.csv')
    expect(chipTexts[3]).toContain('mapping.txt')
    expect(wrapper.get('.attachment-errors').text()).toContain('bad.json')
    expect(wrapper.get('.attachment-errors').text()).toContain('只支持 CSV')
    expect(wrapper.get('.source-trigger').text()).toContain('本地文件')

    await setInput(wrapper, '  用本地 CSV 生成  ')
    const pending = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(pending.promise)
    await wrapper.get('.send').trigger('click')
    await settle()
    const payload = vi.mocked(command).mock.calls[0][2] as Record<string, any>
    expect(payload.source).toBe('csv')
    expect(payload.message).toBe('用本地 CSV 生成')
    expect(payload.files.map((f: any) => f.name)).toEqual(['sessions.csv', 'membership.csv', 'bars.csv', 'mapping.txt'])
    expect(payload.files[2].content).toContain('001,2025-01-06T16:00:00Z')
    expect(payload.files[3].content).toBe('ticker=sid\nshares=volume\n')
    pending.resolve(previewPayload())
    await settle()

    await attachFiles(wrapper, [new File(['sid\nA\n'], 'bars.csv', { type: 'text/csv' })])
    expect(wrapper.get('.attachment-errors').text()).toContain('已存在同名附件')
    await attachFiles(wrapper, [new File(['sid\nA\n'], 'dup.txt', { type: 'text/plain' })])
    expect(wrapper.get('.attachment-errors').text()).toContain('最多附 1 份')
    await attachFiles(wrapper, [new File(['x'.repeat(768 * 1024 + 1)], 'reports.csv', { type: 'text/csv' })])
    expect(wrapper.get('.attachment-errors').text()).toContain('768 KiB')
    await attachFiles(wrapper, [new File(['x'.repeat(4097)], 'large.md', { type: 'text/markdown' })])
    expect(wrapper.get('.attachment-errors').text()).toContain('4 KiB')
    expect(wrapper.findAll('.file-chip')).toHaveLength(4)
    await attachFiles(wrapper, [new File(['sid,period_end,available_at,net_profit\nA,2024-12-31,2025-02-01T00:00:00Z,10\n'], 'reports.csv')])
    expect(wrapper.findAll('.file-chip')).toHaveLength(5)

    while (wrapper.findAll('.remove-file').length) {
      await wrapper.get('.remove-file').trigger('click')
      await flushPromises()
    }
    expect(wrapper.findAll('.file-chip')).toHaveLength(0)
    expect(wrapper.get('.source-trigger').text()).toContain('从零新建')
    await wrapper.get('.composer').trigger('drop', { dataTransfer: { files: [new File(['a=b\n'], 'map.md')] } })
    await flushPromises()
    await new Promise(resolve => setTimeout(resolve, 40))
    await settle()
    expect(wrapper.findAll('.file-chip').map(c => c.text()).join(' ')).toContain('map.md')
    expect(wrapper.get('.source-trigger').text()).toContain('本地文件')
  })

  it('sends example CSV source with no fabricated attachments or files', async () => {
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '示例 CSV')
    expect(wrapper.findAll('.file-chip')).toHaveLength(0)
    await setInput(wrapper, '示例生成')
    const pending = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(pending.promise)
    await wrapper.get('.send').trigger('click')
    await settle()
    const payload = vi.mocked(command).mock.calls[0][2] as Record<string, any>
    expect(payload.source).toBe('example')
    expect(payload.files).toEqual([])
    pending.resolve(previewPayload({ preview: draftPreview({ previous: null, version: '1.1' }) }))
    await settle()
    expect(wrapper.get('.summary-card').text()).toContain('1.1')
    expect(wrapper.get('.summary-card').text()).not.toContain('1.0 →')
  })

  it('confirms each real-model send with the exact scope and never exposes raw rows or files', async () => {
    meta = makeMeta({ calls_enabled: true, current: A })
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await chooseModel(wrapper, 'gpt-a')
    await chooseEffort(wrapper, '高')
    await setInput(wrapper, '生成 60 个交易日')
    await wrapper.get('[data-scope-toggle]').trigger('click')
    await flushPromises()
    expect(command).not.toHaveBeenCalled()
    const dialog = wrapper.get('[data-send-scope]')
    expect(dialog.attributes('open')).toBeDefined()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    const text = dialog.text()
    expect(text).toContain('查看范围')
    expect(text).toContain('Codex')
    expect(text).toContain('gpt-a')
    expect(text).toContain('高')
    expect(text).toContain('rev-codex')
    expect(text).toContain('生成 60 个交易日')
    expect(text).toContain('合成行情')
    // A new synthetic recipe does not send current prices or their metadata.
    expect(text).not.toContain('sid')
    expect(text).not.toContain('240 条已有记录')
    expect(text).toContain('factorlab-data')
    expect(text).toContain('bbbbbbbbbbbb')
    expect(text).toContain('不会发送附件原文')
    expect(dialog.find('.confirm-message').text()).toBe('生成 60 个交易日')
    for (const raw of ['30.2', 'def build', 'return "base"']) expect(text).not.toContain(raw)

    await wrapper.get('[data-scope-toggle]').trigger('click')
    expect(dialog.attributes('open')).toBeUndefined()
    await flushPromises()
    expect(wrapper.find('.popup').exists()).toBe(false)
    expect(command).not.toHaveBeenCalled()
    expect(wrapper.get('#prompt').element).toHaveProperty('value', '生成 60 个交易日')

    const pending = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(pending.promise)
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(command).toHaveBeenCalledTimes(1)
    expect(vi.mocked(command).mock.calls[0][2]).toMatchObject({
      confirm_calls: true,
      model: { provider: 'CODEX', mode: 'cli', model: 'gpt-a', effort: 'high', revision: 'rev-codex' },
    })
    pending.resolve(previewPayload({ preview: draftPreview({ draft_id: 'r1' }) }))
    await settle()

    await setInput(wrapper, '第二轮真实模型')
    await wrapper.get('[data-scope-toggle]').trigger('click')
    await flushPromises()
    expect(wrapper.find('.confirm-scope').exists()).toBe(true)
    expect(command).toHaveBeenCalledTimes(1)
    expect(wrapper.get('.confirm-scope').text()).toContain('第二轮真实模型')
    expect(wrapper.get('.confirm-scope').text()).toContain('prices')
    expect(wrapper.get('.confirm-scope').text()).toContain('1.1')
    await wrapper.get('[data-scope-toggle]').trigger('click')
    await flushPromises()
    expect(command).toHaveBeenCalledTimes(1)
  })

  it('discloses sanitized CSV metadata only and does not leak raw attachment rows in confirmation', async () => {
    meta = makeMeta({ calls_enabled: true })
    const { wrapper } = await mountPage()
    await attachFiles(wrapper, [
      new File(['sid,close\n001,SECRET_ROW_VALUE\n002,99\n'], 'bars.csv'),
      new File(['ticker=sid\nsecret=mapping\n'], 'mapping.txt'),
    ])
    expect(wrapper.findAll('.file-chip').length).toBe(2)
    await setInput(wrapper, '使用本地 CSV')
    await wrapper.get('[data-scope-toggle]').trigger('click')
    await flushPromises()
    const text = wrapper.get('.confirm-scope').text()
    expect(text).toContain('bars.csv')
    expect(text).toContain('sid')
    expect(text).toContain('close')
    expect(text).toContain('2')
    expect(text).toContain('字段映射')
    expect(text).toContain('1 份')
    expect(text).not.toContain('SECRET_ROW_VALUE')
    expect(text).not.toContain('mapping=sid')
    expect(text).not.toContain('/Users')
    expect(text).not.toContain('prices · 1.0')
    await wrapper.get('[data-scope-toggle]').trigger('click')
    expect(command).not.toHaveBeenCalled()
  })

  it('keeps real choices unavailable when calls are disabled and explains why', async () => {
    const { wrapper } = await mountPage()
    await wrapper.get('.model-trigger').trigger('click')
    await flushPromises()
    const local = wrapper.get('[data-model-key="LOCAL_RECIPE::local-review"]')
    expect(local.attributes('disabled')).toBeUndefined()
    expect(wrapper.get('.pick-model').text()).toContain('内置离线规则')
    expect(wrapper.get('.pick-model').text()).toContain('不调用外部模型')
    await local.trigger('click')
    await flushPromises()
    expect(wrapper.get('.model-trigger').text()).toContain('local-review')
    await wrapper.get('.model-trigger').trigger('click')
    await flushPromises()
    await wrapper.get('[data-provider="CODEX"]').trigger('click')
    const disabledOption = wrapper.get('[data-model-key="CODEX::gpt-b"]')
    expect(disabledOption.attributes('disabled')).toBeDefined()
    expect(wrapper.get('.pick-model').text()).toContain('宿主未开启模型调用')
    await disabledOption.trigger('click')
    await flushPromises()
    expect(wrapper.get('.model-trigger').text()).toContain('local-review')
  })

  it('stops generation, registers cancel, restores input, ignores late replies and never saves implicitly', async () => {
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '停止这一轮')
    const pending = deferred<unknown>()
    vi.mocked(command).mockImplementation(async (resource, action) => {
      if (action === 'generate') return pending.promise
      if (action === 'cancel') return { ok: true, status: 'cancelled' }
      throw new Error('unexpected ' + action)
    })
    await wrapper.get('.send').trigger('click')
    await settle()
    const generateId = vi.mocked(command).mock.calls[0][3]
    expect(generateId).toMatch(UUID)
    await wrapper.get('.send.stop').trigger('click')
    await settle()
    expect(wrapper.find('.send.stop').exists()).toBe(false)
    expect(wrapper.get('.answer').text()).toContain('已停止生成')
    expect((wrapper.get('#prompt').element as HTMLTextAreaElement).value).toBe('停止这一轮')
    expect(wrapper.find('.working').exists()).toBe(false)
    const cancelCall = vi.mocked(command).mock.calls.find(([, action]) => action === 'cancel')
    expect(cancelCall).toBeTruthy()
    expect(cancelCall![0]).toBe('production')
    expect(cancelCall![1]).toBe('cancel')
    expect(cancelCall![2]).toEqual({ run_id: 'run-1', target: generateId })
    expect(cancelCall![3]).toMatch(UUID)

    pending.resolve(previewPayload())
    await settle()
    expect(wrapper.find('.summary-card').exists()).toBe(false)
    expect(wrapper.find('.draft-link').exists()).toBe(false)
    expect(wrapper.find('.save-info').exists()).toBe(false)
    expect(vi.mocked(command).mock.calls.some(([, action]) => action === 'save')).toBe(false)
    expect((wrapper.get('#prompt').element as HTMLTextAreaElement).value).toBe('停止这一轮')
  })

  it('reports cancel registration failures without resurrecting the cancelled turn', async () => {
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '停止并失败')
    const pending = deferred<unknown>()
    vi.mocked(command).mockImplementation(async (resource, action) => {
      if (action === 'generate') return pending.promise
      throw apiError('PRODUCTION_UNAVAILABLE')
    })
    await wrapper.get('.send').trigger('click')
    await settle()
    await wrapper.get('.send.stop').trigger('click')
    await settle()
    expect(wrapper.get('.page-alert').text()).toContain('PRODUCTION_UNAVAILABLE')
    pending.reject(apiError('PRODUCTION_UNSUPPORTED'))
    await settle()
    expect(wrapper.find('.summary-card').exists()).toBe(false)
  })
})

describe('errors, receipts and cross-version invalidation', () => {
  it('maps generate errors, unknown receipts, cancellation notices and malformed replies', async () => {
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '不支持的需求')
    vi.mocked(command).mockRejectedValueOnce(apiError('PRODUCTION_UNSUPPORTED'))
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.get('.answer.warning').text()).toContain('PRODUCTION_UNSUPPORTED')
    expect(wrapper.get('.answer.warning').text()).toContain('内置规则只支持')
    expect((wrapper.get('#prompt').element as HTMLTextAreaElement).value).toBe('不支持的需求')
    expect(wrapper.find('.summary-card').exists()).toBe(false)

    await setInput(wrapper, '丢回执')
    vi.mocked(command).mockRejectedValueOnce(new CommandNotice('unknown', 503))
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.get('.page-alert').text()).toContain('结果尚未确认')
    expect(wrapper.get('.page-alert').text()).toContain('操作记录')
    expect(wrapper.get('.page-alert').find('a[href="/records"]').exists()).toBe(true)
    expect(wrapper.get('.page-alert').find('a[href="/data"]').exists()).toBe(true)
    expect(wrapper.get('.page-alert').text()).toContain('503')
    expect((wrapper.get('#prompt').element as HTMLTextAreaElement).value).toBe('丢回执')
    await wrapper.get('.page-alert button').trigger('click')
    expect(wrapper.find('.page-alert').exists()).toBe(false)

    await setInput(wrapper, '拒绝提交')
    vi.mocked(command).mockRejectedValueOnce(new CommandNotice('cancelled'))
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.findAll('.answer.warning').at(-1)!.text()).toContain('本次未提交')
    expect((wrapper.get('#prompt').element as HTMLTextAreaElement).value).toBe('拒绝提交')

    await setInput(wrapper, '畸形响应')
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'ready', answer: '', preview: null })
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.findAll('.answer.warning').at(-1)!.text()).toContain('INVALID_RESPONSE')
    expect(wrapper.find('.summary-card').exists()).toBe(false)
    expect((wrapper.get('#prompt').element as HTMLTextAreaElement).value).toBe('畸形响应')

    await setInput(wrapper, '无稳定码错误')
    vi.mocked(command).mockRejectedValueOnce(new Error('plain failure'))
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.findAll('.answer.warning').at(-1)!.text()).toContain('INVALID_REQUEST')
    expect(wrapper.findAll('.answer.warning').at(-1)!.text()).toContain('plain failure')
    expect((wrapper.get('#prompt').element as HTMLTextAreaElement).value).toBe('无稳定码错误')

    await setInput(wrapper, '安全文本 <img src=x onerror=alert(1)>')
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'clarify', answer: '<img src=x onerror=alert(1)>' })
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.findAll('.answer').at(-1)!.text()).toContain('<img src=x onerror=alert(1)>')
    expect(wrapper.find('.answer img').exists()).toBe(false)

    await setInput(wrapper, '本地错误码回复')
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'clarify', answer: 'PRODUCTION_UNSUPPORTED' })
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.findAll('.answer').at(-1)!.text()).toContain('内置规则只支持')
  })

  it('refetches metadata and invalidates drafts on STALE_REVISION without resubmitting', async () => {
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '第一轮')
    const first = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(first.promise)
    await wrapper.get('.send').trigger('click')
    await settle()
    first.resolve(previewPayload())
    await settle()
    expect(wrapper.find('.summary-card').exists()).toBe(true)

    await setInput(wrapper, '冲突一轮')
    meta = makeMeta({ revision: 6 })
    vi.mocked(command).mockRejectedValueOnce(apiError('STALE_REVISION'))
    await wrapper.get('.send').trigger('click')
    await settle()
    await settle()
    expect(wrapper.get('.answer.warning').text()).toContain('STALE_REVISION')
    expect(wrapper.find('.summary-card').exists()).toBe(false)
    const productionCalls = vi.mocked(get).mock.calls.filter(([p]) => p === '/api/studio/production')
    expect(productionCalls.length).toBeGreaterThanOrEqual(2)
    expect(vi.mocked(command).mock.calls.filter(([, action]) => action === 'generate')).toHaveLength(2)

    await setInput(wrapper, '下一轮')
    const next = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(next.promise)
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(vi.mocked(command).mock.calls.at(-1)![2]).toMatchObject({ revision: 6, prior: '' })
    next.resolve(previewPayload())
    await settle()
  })
})

describe('save confirmation, receipts and data center return', () => {
  it('shows the exact selected baseline before saving a new copy and leaves a scratch draft unbound', async () => {
    const { wrapper } = await mountPage('/data/produce?mode=new')
    await chooseSource(wrapper, '当前行情')
    await setInput(wrapper, '基于所选版本复制一份')
    vi.mocked(command).mockResolvedValueOnce(previewPayload({ preview: draftPreview({ name: 'prices_copy', parent: A }) }))
    await wrapper.get('.send').trigger('click')
    await settle()
    await wrapper.get('.summary-card .btn.primary').trigger('click')
    expect(wrapper.get('.save-dialog .lead').text()).toContain('prices · 1.0')
    expect(wrapper.get('.save-info').text()).toContain('基准版本prices · 1.0')
    setLocale('en')
    await settle()
    expect(wrapper.get('.save-info').text()).toContain('Baselineprices · 1.0')
    await wrapper.get('.modal-close').trigger('click')
    setLocale('zh-CN')
    await settle()
    await chooseSource(wrapper, '从零新建')
    await setInput(wrapper, '生成 10 天的合成行情')
    const preview = draftPreview({ name: 'synthetic_daily', source: 'auto', parent: '', previous: null,
      checks: ['daily', 'events', 'manifest', 'independent', 'script'] })
    vi.mocked(command).mockResolvedValueOnce(previewPayload({ preview }))
    await wrapper.get('.send').trigger('click')
    await settle()
    await wrapper.get('.summary-card .btn.primary').trigger('click')
    expect(wrapper.get('.save-info').text()).toContain('基准版本无')
    expect(wrapper.get('.save-info').text()).not.toContain('prices · 1.0')
    expect(command).toHaveBeenCalledTimes(2)
  })

  it('describes definition-only external data in the visible Skill scope', async () => {
    const { wrapper } = await mountPage()
    await wrapper.get('.skill-chip').trigger('click')
    const dialog = wrapper.get('[role=dialog]')
    expect(dialog.text()).toContain('数据源定义')
    expect(dialog.text()).toContain('不会联网采集')
    setLocale('en')
    await settle()
    expect(dialog.text()).toContain('source definition')
    expect(dialog.text()).toContain('does not fetch')
    expect(command).not.toHaveBeenCalled()
  })
  async function prepareDraft(wrapper: Awaited<ReturnType<typeof mountPage>>['wrapper'], draft = draftPreview()) {
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '生成草稿')
    vi.mocked(command).mockResolvedValueOnce(previewPayload({ preview: draft }))
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.find('.summary-card').exists()).toBe(true)
  }

  it('confirms save with an explicit summary and returns to the exact new release after refetch', async () => {
    const { wrapper, router, client } = await mountPage()
    await prepareDraft(wrapper)
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    await wrapper.get('.summary-card .summary-actions .btn.primary').trigger('click')
    await flushPromises()
    const dialog = wrapper.get('.popup')
    expect(dialog.text()).toContain('保存为新版本')
    expect(dialog.text()).toContain('prices')
    expect(dialog.text()).toContain('1.1')
    expect(dialog.text()).toContain('65 个交易日')
    expect(dialog.text()).toContain('260 条行情')
    expect(dialog.text()).toContain('production/prices.py')
    expect(dialog.text()).toContain('校验通过')
    expect(dialog.text()).toContain('artifact.sqlite')
    expect(dialog.text()).toContain('旧版本及其研究引用保持不变')
    await dialog.findAll('button').find(b => b.text() === '取消')!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.popup').exists()).toBe(false)
    expect(vi.mocked(command).mock.calls.some(([, action]) => action === 'save')).toBe(false)

    await wrapper.get('.summary-card .summary-actions .btn.primary').trigger('click')
    await flushPromises()
    const pending = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(pending.promise)
    await wrapper.get('.popup').findAll('button').find(b => b.text().includes('确认保存'))!.trigger('click')
    await flushPromises()
    expect(wrapper.get('.popup').findAll('button').find(b => b.text().includes('确认保存'))!.attributes('disabled')).toBeDefined()
    const saveCall = vi.mocked(command).mock.calls.find(([, action]) => action === 'save')!
    expect(saveCall[0]).toBe('production')
    expect(saveCall[1]).toBe('save')
    expect(saveCall[2]).toEqual({ run_id: 'run-1', revision: 5, draft_id: 'draft-1', digest: '2'.repeat(64), confirm: true })
    expect(saveCall[3]).toMatch(UUID)
    pending.resolve({ ok: true, release: { name: 'prices', kind: 'dataset', version: '1.1', release_sha256: E, tables: ['bars', 'sessions'] }, revision: 6 })
    await settle()
    expect(router.currentRoute.value.path).toBe('/data')
    expect(router.currentRoute.value.query.release).toBe(E)
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['artifacts'] })
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['production'] })
    expect(vi.mocked(command).mock.calls.filter(([, action]) => action === 'save')).toHaveLength(1)
  })

  it('keeps save failures on the page, handles stale revisions and unknown receipts without auto retry', async () => {
    const { wrapper, router } = await mountPage()
    await prepareDraft(wrapper)
    await wrapper.get('.summary-card .summary-actions .btn.primary').trigger('click')
    await flushPromises()
    vi.mocked(command).mockRejectedValueOnce(apiError('PRODUCTION_SCOPE'))
    await wrapper.get('.popup').findAll('button').find(b => b.text().includes('确认保存'))!.trigger('click')
    await settle()
    expect(router.currentRoute.value.path).toBe('/data/produce')
    expect(wrapper.find('.popup').exists()).toBe(true)
    expect(wrapper.get('.save-error').text()).toContain('PRODUCTION_SCOPE')
    expect(wrapper.get('.save-error').text()).toContain('不在支持范围')
    expect(wrapper.find('.summary-card').exists()).toBe(true)

    vi.mocked(command).mockResolvedValueOnce({ ok: true })
    await wrapper.get('.popup').findAll('button').find(b => b.text().includes('确认保存'))!.trigger('click')
    await settle()
    expect(wrapper.get('.save-error').text()).toContain('INVALID_RESPONSE')
    expect(router.currentRoute.value.path).toBe('/data/produce')
    await wrapper.get('.modal-close').trigger('click')
    await flushPromises()

    await wrapper.get('.summary-card .summary-actions .btn.primary').trigger('click')
    await flushPromises()
    meta = makeMeta({ revision: 6 })
    vi.mocked(command).mockRejectedValueOnce(apiError('STALE_REVISION'))
    await wrapper.get('.popup').findAll('button').find(b => b.text().includes('确认保存'))!.trigger('click')
    await settle()
    await settle()
    expect(wrapper.find('.popup').exists()).toBe(false)
    expect(router.currentRoute.value.path).toBe('/data/produce')
    expect(wrapper.get('.page-alert').text()).toContain('STALE_REVISION')
    expect(wrapper.find('.summary-card').exists()).toBe(false)
    expect(wrapper.find('.old-draft').exists()).toBe(true)
    expect(vi.mocked(command).mock.calls.filter(([, action]) => action === 'save')).toHaveLength(3)
    expect(vi.mocked(get).mock.calls.filter(([p]) => p === '/api/studio/production').length).toBeGreaterThanOrEqual(2)

    // Regenerate after the conflict, then simulate a lost save receipt.
    await setInput(wrapper, '再生成')
    vi.mocked(command).mockResolvedValueOnce(previewPayload({ preview: draftPreview({ draft_id: 'draft-3' }) }))
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.find('.summary-card').exists()).toBe(true)
    await wrapper.get('.summary-card .summary-actions .btn.primary').trigger('click')
    await flushPromises()
    vi.mocked(command).mockRejectedValueOnce(new CommandNotice('unknown', 503))
    await wrapper.get('.popup').findAll('button').find(b => b.text().includes('确认保存'))!.trigger('click')
    await settle()
    expect(wrapper.find('.popup').exists()).toBe(false)
    expect(wrapper.get('.page-alert').text()).toContain('结果尚未确认')
    expect(wrapper.get('.page-alert').find('a[href="/records"]').exists()).toBe(true)
    expect(wrapper.find('.summary-card').exists()).toBe(true)
    expect(vi.mocked(command).mock.calls.filter(([, action]) => action === 'save')).toHaveLength(4)
  })

  it('invalidates a draft when save reports PRODUCTION_INVALID_DRAFT', async () => {
    const { wrapper } = await mountPage()
    await prepareDraft(wrapper)
    await wrapper.get('.summary-card .summary-actions .btn.primary').trigger('click')
    await flushPromises()
    vi.mocked(command).mockRejectedValueOnce(apiError('PRODUCTION_INVALID_DRAFT'))
    await wrapper.get('.popup').findAll('button').find(b => b.text().includes('确认保存'))!.trigger('click')
    await settle()
    expect(wrapper.find('.popup').exists()).toBe(false)
    expect(wrapper.get('.page-alert').text()).toContain('PRODUCTION_INVALID_DRAFT')
    expect(wrapper.find('.summary-card').exists()).toBe(false)
    expect(wrapper.find('.old-draft').exists()).toBe(true)
  })
  it('keeps the save dialog open when api.command declines submission after an unknown receipt', async () => {
    const { wrapper } = await mountPage()
    await prepareDraft(wrapper)
    await wrapper.get('.summary-card .summary-actions .btn.primary').trigger('click')
    await flushPromises()
    vi.mocked(command).mockRejectedValueOnce(new CommandNotice('cancelled'))
    await wrapper.get('.popup').findAll('button').find(b => b.text().includes('确认保存'))!.trigger('click')
    await settle()
    expect(wrapper.find('.popup').exists()).toBe(true)
    expect(wrapper.get('.save-error').text()).toContain('CANCELLED_NO_SUBMIT')
    expect(vi.mocked(command).mock.calls.filter(([, action]) => action === 'save')).toHaveLength(1)
  })
})

describe('help, locale, dialogs and reset', () => {
  it('preserves form, disclosure and help state across locale changes without extra commands', async () => {
    meta = makeMeta({ calls_enabled: true })
    const { wrapper } = await mountPage(`/data/produce?mode=new&release=${A}`, true)
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '保留的文本')
    await wrapper.get('[data-scope-toggle]').trigger('click')
    await flushPromises()
    expect(wrapper.find('.confirm-scope').exists()).toBe(true)
    await wrapper.get('.page-help').trigger('click')
    await flushPromises()
    expect(wrapper.find('dialog [data-doc-article="produce"]').exists()).toBe(true)
    closeHelp()
    await flushPromises()
    expect(wrapper.find('.confirm-scope').exists()).toBe(true)
    expect((wrapper.get('#prompt').element as HTMLTextAreaElement).value).toBe('保留的文本')
    expect(wrapper.get('.source-trigger').text()).toContain('合成行情')

    setLocale('en')
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('New market data')
    expect(wrapper.get('[data-scope-toggle]').text()).toContain('Hide scope')
    expect(wrapper.get('.confirm-scope').text()).toContain('保留的文本')
    expect(wrapper.get('.suggestions').text()).toContain('Generate sample market data')
    expect(command).not.toHaveBeenCalled()
    await wrapper.get('[data-scope-toggle]').trigger('click')
    await flushPromises()
    expect((wrapper.get('#prompt').element as HTMLTextAreaElement).value).toBe('保留的文本')
    await wrapper.get('.source-trigger').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.pick-panel .pick').map(b => b.text()).join(' ')).toContain('Sample market data')
    await wrapper.get('#prompt').trigger('keydown', { key: 'Escape' })
    await flushPromises()
    expect(command).not.toHaveBeenCalled()
  })

  it('keeps a ready draft and save confirmation across language switches and help', async () => {
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '生成草稿')
    vi.mocked(command).mockResolvedValueOnce(previewPayload())
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.find('.summary-card').exists()).toBe(true)
    setLocale('en')
    await flushPromises()
    expect(wrapper.get('.summary-card').text()).toContain('Checks passed')
    expect(wrapper.get('.summary-card').text()).toContain('Save as new version')
    await wrapper.get('.summary-card .summary-actions .btn.primary').trigger('click')
    await flushPromises()
    expect(wrapper.get('.popup').text()).toContain('Save as new version')
    setLocale('zh-CN')
    await flushPromises()
    expect(wrapper.get('.popup').text()).toContain('保存为新版本')
    expect(wrapper.get('.popup').text()).toContain('prices')
    await wrapper.get('.modal-close').trigger('click')
    await flushPromises()
    expect(wrapper.find('.summary-card').exists()).toBe(true)
    expect(command).toHaveBeenCalledTimes(1)
  })

  it('opens skill information, restores focus after dialogs, and resets the conversation explicitly', async () => {
    const { wrapper } = await mountPage()
    await wrapper.get('.skill-chip').trigger('click')
    await flushPromises()
    let dialog = wrapper.get('[role="dialog"]')
    expect(dialog.text()).toContain('factorlab-data')
    expect(dialog.text()).toContain('b'.repeat(64))
    expect(dialog.text()).toContain('默认加载')
    expect(dialog.text()).toContain('网页采集')
    await wrapper.get('#prompt').trigger('keydown', { key: 'Escape' }) // document-level escape fallback
    await flushPromises()
    if (wrapper.find('[role="dialog"]').exists()) {
      await wrapper.get('.modal-close').trigger('click')
      await flushPromises()
    }
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)

    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '重置前')
    vi.mocked(command).mockResolvedValueOnce(previewPayload())
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.find('.summary-card').exists()).toBe(true)
    const resetButton = wrapper.find('.reset-btn')
    expect(resetButton.exists()).toBe(true)
    const resetElement = resetButton.element as HTMLElement
    resetElement.focus()
    await resetButton.trigger('click')
    await flushPromises()
    dialog = wrapper.get('[role="dialog"]')
    expect(dialog.text()).toContain('重新开始对话')
    await dialog.findAll('button').find(b => b.text() === '取消')!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.summary-card').exists()).toBe(true)
    await wrapper.get('.reset-btn').trigger('click')
    await flushPromises()
    await wrapper.get('[role="dialog"]').findAll('button').find(b => b.text() === '重新开始')!.trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.user-line')).toHaveLength(0)
    expect(wrapper.find('.summary-card').exists()).toBe(false)
    expect(wrapper.get('.source-trigger').text()).toContain('从零新建')
    expect((wrapper.get('#prompt').element as HTMLTextAreaElement).value).toBe('')
    expect(wrapper.get('.model-trigger').text()).toContain('local-fast')

    vi.mocked(command).mockResolvedValueOnce(previewPayload())
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '重置后')
    const after = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(after.promise)
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(vi.mocked(command).mock.calls.at(-1)![2]).toMatchObject({ prior: '' })
    after.resolve(previewPayload())
    await settle()
  })

  it('closes pickers and dialogs with Escape and restores focus to the trigger', async () => {
    const { wrapper } = await mountPage()
    const source = wrapper.get('.source-trigger')
    ;(source.element as HTMLElement).focus()
    await source.trigger('click')
    await flushPromises()
    expect(wrapper.find('.pick-panel').exists()).toBe(true)
    await wrapper.get('.composer').trigger('keydown', { key: 'Escape' })
    await flushPromises()
    expect(wrapper.find('.pick-panel').exists()).toBe(false)
    expect(document.activeElement).toBe(source.element)

    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '对话框焦点')
    meta = makeMeta({ calls_enabled: true })
    const second = await mountPage()
    await chooseSource(second.wrapper, '合成行情')
    await setInput(second.wrapper, '确认范围')
    const summary = second.wrapper.get('[data-scope-toggle]')
    await summary.trigger('click')
    const panel = second.wrapper.get('.confirm-scope')
    ;(panel.element as HTMLElement).focus()
    expect(second.wrapper.get('[data-send-scope]').attributes('open')).toBeDefined()
    await panel.trigger('keydown', { key: 'Escape' })
    expect(second.wrapper.get('[data-send-scope]').attributes('open')).toBeUndefined()
    expect(document.activeElement).toBe(summary.element)
    expect(command).not.toHaveBeenCalled()
  })

  it('exposes the production guide locate target on the composer', async () => {
    const { wrapper } = await mountPage()
    expect(wrapper.find('[data-guide-target="produce"]').exists()).toBe(true)
    expect(wrapper.get('[data-guide-target="produce"]').find('#prompt').exists()).toBe(true)
  })
})

describe('additional guards, refresh reconciliation and keyboard edges', () => {
  it('falls back to a random UUID when crypto.randomUUID is unavailable', async () => {
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '无 crypto')
    const pending = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(pending.promise)
    const original = globalThis.crypto
    vi.stubGlobal('crypto', {})
    try {
      await wrapper.get('.send').trigger('click')
      await settle()
      expect(vi.mocked(command).mock.calls[0][3]).toMatch(UUID)
    } finally {
      vi.stubGlobal('crypto', original)
      vi.unstubAllGlobals()
    }
    pending.resolve(previewPayload())
    await settle()
  })

  it('reinitializes the page when the produce route query changes and ignores leaving to another route', async () => {
    const { wrapper, router } = await mountPage()
    const before = vi.mocked(get).mock.calls.filter(([path]) => path === '/api/studio/production').length
    await router.replace(`/data/produce?mode=edit&release=${A}`)
    await settle()
    expect(wrapper.get('h1').text()).toBe('AI 修改')
    expect(vi.mocked(get).mock.calls.filter(([path]) => path === '/api/studio/production').length).toBeGreaterThan(before)
    await router.push('/data')
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/data')
  })

  it('rejects malformed production metadata and malformed context previews with explicit errors', async () => {
    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === '/api/studio/production') return { run_id: 'only' } as never
      if (path === '/api/studio/preferences') return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
      if (path === '/api/studio/channels') return [] as never
      return [] as never
    })
    const badMeta = await mountPage()
    expect(badMeta.wrapper.get('[role="alert"]').text()).toContain('PRODUCTION_UNAVAILABLE')
    expect(badMeta.wrapper.find('.composer').exists()).toBe(false)

    meta = makeMeta()
    previews = { [A]: { draft_id: 'broken' } as never }
    installApi()
    const badContext = await mountPage()
    expect(badContext.wrapper.get('[role="alert"]').text()).toContain('INVALID_RESPONSE')
    expect(badContext.wrapper.find('.composer').exists()).toBe(false)
  })

  it('guards send without any available model option and oversized commands', async () => {
    meta = makeMeta({ local: { ...makeMeta().local, models: [] } })
    channels = []
    const noModel = await mountPage()
    expect(noModel.wrapper.get('.model-trigger').text()).toContain('选择模型')
    await chooseSource(noModel.wrapper, '合成行情')
    await setInput(noModel.wrapper, '没有模型可用')
    await noModel.wrapper.get('.send').trigger('click')
    await settle()
    expect(noModel.wrapper.get('.page-alert').text()).toContain('MODEL_UNAVAILABLE')
    expect(command).not.toHaveBeenCalled()

    meta = makeMeta()
    channels = realChannels
    installApi()
    vi.mocked(command).mockReset().mockRejectedValue(new Error('unexpected command'))
    const big = await mountPage()
    const chunk = 'x'.repeat(600 * 1024)
    await attachFiles(big.wrapper, [
      new File([chunk], 'sessions.csv'),
      new File([chunk], 'membership.csv'),
    ])
    expect(big.wrapper.findAll('.file-chip')).toHaveLength(2)
    await setInput(big.wrapper, '超过命令上限')
    await big.wrapper.get('.send').trigger('click')
    await settle()
    expect(big.wrapper.get('.page-alert').text()).toContain('TOO_LARGE')
    expect(command).not.toHaveBeenCalled()
  })

  it('sends only the latest explicit payload, never a stale disclosure snapshot', async () => {
    meta = makeMeta({ calls_enabled: true })
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '最初需求')
    await wrapper.get('[data-scope-toggle]').trigger('click')
    expect(wrapper.get('.confirm-message').text()).toBe('最初需求')
    await setInput(wrapper, '被修改的需求')
    expect(wrapper.get('.confirm-message').text()).toBe('被修改的需求')
    expect(command).not.toHaveBeenCalled()
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'clarify', answer: '已收到' })
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(command).toHaveBeenCalledTimes(1)
    expect(vi.mocked(command).mock.calls[0][2]).toMatchObject({ message: '被修改的需求', confirm_calls: true })
    expect(wrapper.find('.popup').exists()).toBe(false)
  })

  it('reports cancel registration failures for unknown and declined cancel requests', async () => {
    const first = await mountPage()
    await chooseSource(first.wrapper, '合成行情')
    await setInput(first.wrapper, '未知取消回执')
    vi.mocked(command).mockImplementation(async (_resource, action) => {
      if (action === 'generate') return new Promise(() => {})
      throw new CommandNotice('unknown', 503)
    })
    await first.wrapper.get('.send').trigger('click')
    await settle()
    await first.wrapper.get('.send.stop').trigger('click')
    await settle()
    expect(first.wrapper.get('.page-alert').text()).toContain('结果尚未确认')

    const second = await mountPage()
    await chooseSource(second.wrapper, '合成行情')
    await setInput(second.wrapper, '已有未知回执')
    vi.mocked(command).mockImplementation(async (_resource, action) => {
      if (action === 'generate') return new Promise(() => {})
      throw new CommandNotice('cancelled')
    })
    await second.wrapper.get('.send').trigger('click')
    await settle()
    await second.wrapper.get('.send.stop').trigger('click')
    await settle()
    expect(second.wrapper.find('.page-alert').exists()).toBe(false)
    expect(second.wrapper.get('.answer.warning').text()).toContain('已停止生成')
  })

  it('reconciles model selection across same-revision and changed-revision metadata refreshes', async () => {
    meta = makeMeta({ calls_enabled: true, revision: 5 })
    const { wrapper } = await mountPage()
    expect(wrapper.get('.model-trigger').text()).toContain('gpt-b')
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '真实模型冲突一')
    vi.mocked(command).mockRejectedValueOnce(apiError('STALE_REVISION'))
    await wrapper.get('.send').trigger('click')
    await settle()
    await settle()
    expect(wrapper.get('.model-trigger').text()).toContain('gpt-b')

    meta = makeMeta({ calls_enabled: false, revision: 6 })
    await setInput(wrapper, '真实模型冲突二')
    vi.mocked(command).mockRejectedValueOnce(apiError('STALE_REVISION'))
    await wrapper.get('.send').trigger('click')
    await settle()
    await settle()
    // A disappeared or disabled selection is kept as an explicit stale notice, never silently replaced.
    expect(wrapper.get('.model-trigger').text()).toContain('选择模型')
    expect(wrapper.get('[data-preference-notice]').text()).toContain('上次保存的模型选择已失效')
    await chooseModel(wrapper, 'local-fast')
    expect(wrapper.get('.model-trigger').text()).toContain('内置离线规则')
    expect(wrapper.get('.model-trigger').text()).toContain('local-fast')

    // Same revision but the selected channel becomes unavailable after a refresh.
    meta = makeMeta({ calls_enabled: true, revision: 7 })
    const third = await mountPage()
    await chooseSource(third.wrapper, '合成行情')
    meta = makeMeta({ calls_enabled: false, revision: 7 })
    await setInput(third.wrapper, '同修订失效')
    vi.mocked(command).mockRejectedValueOnce(apiError('STALE_REVISION'))
    await third.wrapper.get('.send').trigger('click')
    await settle()
    await settle()
    expect(third.wrapper.get('.model-trigger').text()).toContain('选择模型')
    expect(third.wrapper.get('[data-preference-notice]').text()).toContain('上次保存的模型选择已失效')
  })

  it('keeps the previous metadata when refreshing after a conflict fails', async () => {
    meta = makeMeta({ calls_enabled: true })
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '刷新失败')
    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === '/api/studio/production') throw apiError('PRODUCTION_UNAVAILABLE')
      if (path === '/api/studio/preferences') return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
      if (path === '/api/studio/channels') return channels as never
      return [] as never
    })
    vi.mocked(command).mockRejectedValueOnce(apiError('STALE_REVISION'))
    await wrapper.get('.send').trigger('click')
    await settle()
    await settle()
    expect(wrapper.get('.answer.warning').text()).toContain('STALE_REVISION')
    expect(wrapper.get('.model-trigger').text()).toContain('gpt-b')
  })

  it('traps focus inside modals and handles Escape on the document for open pickers', async () => {
    const { wrapper } = await mountPage()
    await wrapper.get('.skill-chip').trigger('click')
    await flushPromises()
    const popup = wrapper.get('.popup')
    const close = popup.get('.modal-close')
    await popup.trigger('keydown', { key: 'Tab' })
    expect(document.activeElement).toBe(close.element)
    await popup.trigger('keydown', { key: 'Tab', shiftKey: true })
    expect(document.activeElement).toBe(close.element)
    ;(document.activeElement as HTMLElement).blur()
    await popup.trigger('keydown', { key: 'Tab' })
    expect(document.activeElement).toBe(close.element)
    await popup.trigger('keydown', { key: 'a' })
    await wrapper.get('.modal-close').trigger('click')
    await flushPromises()

    const source = wrapper.get('.source-trigger')
    ;(source.element as HTMLElement).focus()
    await source.trigger('click')
    await flushPromises()
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', isComposing: true, bubbles: true }))
    await flushPromises()
    expect(wrapper.find('.pick-panel').exists()).toBe(true)
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await flushPromises()
    expect(wrapper.find('.pick-panel').exists()).toBe(false)
    expect(document.activeElement).toBe(source.element)
  })
})


const editingPath = '/data/produce?mode=edit&release='+A

describe('L1 metadata and receipt compatibility', () => {
  it('rejects broken release, model and strength fields even if a different option is valid', () => {
    const m=makeMeta()
    const broken=[{releases:[null]}, {releases:[{...m.releases[0],tables:[null]}]},
      {local:null}, {local:{...m.local,models:[null]}},
      {local:{...m.local,models:[{id:'',efforts:[]}]}},
      {local:{...m.local,models:[{id:'other',efforts:'high'}]}}]
    for(const row of broken) expect(()=>port.parseProductionMeta({...m,...row})).toThrow('PRODUCTION_UNAVAILABLE')
    const fallback=port.parseProductionMeta({...m,local:{...m.local,name:42,description:null}})
    expect(fallback.local.name).toBe('')
    expect(fallback.local.description).toBe('')
  })
  it('an invalid server shape cannot produce a publishable preview',()=>{
    for(const patch of [{previous:2},{files:[false]},{sample:[null]},{files:{}},{checks:''}]){
      expect(port.parseGenerateResult(previewPayload({preview:{...draftPreview(),...patch}}))).toBeNull()
    }
    const next=port.mergeCatalogReleases([{name:'x',version:'1',kind:'other',tables:[],release_sha256:Y}],meta)
    expect(next.map(item=>item.kind)).toEqual(['dataset','other'])
    expect(port.addedReleaseParent({...next[0],parent:undefined})).toBe('')
  })
  it('empty and disconnected channels are not silently selected',()=>{
    expect(port.applyModelChoice([],null,'missing')).toBeNull()
    const model=port.buildModelOptions(meta,[])[0]
    const details=port.choiceFromOption(model)
    expect(port.applyEffortChoice([],details,'high')).toEqual(details)
    const disabled={...model,available:false}
    expect(port.applyEffortChoice([disabled],details,'low')).toEqual(details)
    const raw={...realChannels[1],models:[]}
    const choices=port.buildModelOptions({...meta,calls_enabled:true,local:{...meta.local,models:[]}},[raw])
    expect(port.defaultModelChoice(choices)).toBeNull()
    const duplicates=port.buildModelOptions(meta,[{...realChannels[1],provider:meta.local.provider}])
    expect(duplicates.map(item=>item.model)).toEqual(['local-fast','local-review'])
  })
  it('old channel labels and attachment errors keep their fallbacks',()=>{
    const options=port.buildModelOptions({...meta,local:{...meta.local,mode:'',name:'',provider:''}},[])
    expect(options[0].channelName).toBe('LOCAL_RECIPE')
    expect(options[0].mode).toBe('local')
    expect(port.attachmentErrorPair('unknown_type')).toEqual(['unknown_type','unknown_type'])
    expect(port.sourcePair('future' as never)).toEqual(port.sourcePair(''))
    expect(port.sourceDescriptionPair('future' as never)).toEqual(port.sourceDescriptionPair(''))
    const malformed=[{name:4,content:''},{name:'bars.csv',content:1}]
    expect(port.validateAttachmentBatch([],malformed as never).errors.map(e=>e.code)).toEqual(['invalid_name','empty'])
  })
})

describe('Late responses and draft eligibility',()=>{
  it('rejects an expired source without routing to a newer price set',async()=>{
    previews[A]=apiError('PRODUCTION_SCOPE')
    const {wrapper}=await mountPage(editingPath)
    expect(wrapper.find('#prompt').exists()).toBe(false)
    expect(wrapper.find('[role="alert"]').exists()).toBe(true)
    expect(command).not.toHaveBeenCalled()
  })
  it.each(['pending discovery','late success','late error'])('does not initialize a deactivated route on %s',async scenario=>{
    const pending=deferred<any>()
    if(scenario==='pending discovery')vi.mocked(get).mockImplementationOnce(()=>pending.promise)
    else vi.mocked(get).mockImplementation(async path=>{
      if(path==='/api/studio/production') return meta as never
      if(path.endsWith('/preferences')) return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
      if(path.endsWith('/channels')) return [] as never
      if(path.endsWith('/'+A)) return pending.promise
      return draftPreview() as never
    })
    const {wrapper,router}=await mountPage(editingPath,true)
    await router.push('/data')
    await settle()
    if(scenario==='late error') pending.reject(apiError('PRODUCTION_SCOPE'))
    else pending.resolve(scenario==='pending discovery'?meta:contextPreview())
    await settle()
    expect(wrapper.find('.production-page').exists()).toBe(false)
    expect(command).not.toHaveBeenCalled()
  })
  it('preserves a valid draft across irrelevant query edits',async()=>{
    const {wrapper,router}=await mountPage(editingPath)
    await setInput(wrapper,'追加 5 个交易日')
    await router.replace(editingPath+'&topic=data')
    await settle()
    expect((wrapper.get('#prompt').element as HTMLTextAreaElement).value).toContain('追加')
    expect(command).not.toHaveBeenCalled()
  })
  it('closing a picker, choosing a different level and going back to default are reversible', async()=>{
    const {wrapper}=await mountPage(editingPath)
    await wrapper.get('.model-trigger').trigger('click')
    await wrapper.get('.model-trigger').trigger('click')
    expect(wrapper.find('.pick-panel').exists()).toBe(false)
    await chooseEffort(wrapper,'中等')
    await wrapper.get('.effort-trigger').trigger('click')
    expect(wrapper.get('.pick-effort .selected').text()).toContain('中等')
    await chooseEffort(wrapper,'默认')
    expect(wrapper.get('.effort-trigger').text()).toContain('默认')
    expect(command).not.toHaveBeenCalled()
  })
  it('a file read failure, drag without files and an empty chooser never change the base',async()=>{
    const {wrapper}=await mountPage(editingPath)
    const input=wrapper.get('input[type=file]')
    Object.defineProperty(input.element,'files',{value:null,configurable:true})
    await input.trigger('change')
    await wrapper.get('.composer').trigger('dragover')
    expect(wrapper.find('.drop-hint').exists()).toBe(true)
    await wrapper.get('.composer').trigger('drop')
    expect(wrapper.find('.drop-hint').exists()).toBe(false)
    const f=new File(['bad'],'bars.csv')
    Object.defineProperty(f,'arrayBuffer',{value:()=>Promise.reject(new Error('failed'))})
    await attachFiles(wrapper,[f])
    expect(wrapper.find('.file-chip').exists()).toBe(false)
    await attachFiles(wrapper,[new File(['sid\nA'],'bars.csv')])
    await wrapper.get('.remove-file').trigger('click')
    expect(wrapper.get('.source-trigger').text()).toContain('prices')
    expect(command).not.toHaveBeenCalled()
  })
  it.each([false,true])('resets an interrupted %s draft back to the correct source',async isEdit=>{
    const {wrapper}=await mountPage(isEdit?editingPath:undefined)
    if(!isEdit)await chooseSource(wrapper,'合成行情')
    vi.mocked(command).mockResolvedValueOnce(previewPayload())
    await setInput(wrapper,'生成合成行情')
    await wrapper.get('.send').trigger('click')
    await settle()
    await wrapper.get('.reset-btn').trigger('click')
    expect(wrapper.get('[role=dialog]').text()).toContain('清空')
    await wrapper.get('[role=dialog] footer .primary').trigger('click')
    await settle()
    expect(wrapper.find('.thread').exists()).toBe(false)
    expect(wrapper.get('.source-trigger').text()).toContain(isEdit?'prices':'从零新建')
    expect(command).toHaveBeenCalledTimes(1)
  })
  it('draft lacking public checks may be inspected but cannot be saved',async()=>{
    const {wrapper}=await mountPage(editingPath)
    vi.mocked(command).mockResolvedValueOnce(previewPayload({preview:draftPreview({checks:['daily'],script:''})}))
    await setInput(wrapper,'追加 5 个交易日')
    await wrapper.get('.send').trigger('click')
    await settle()
    const save=wrapper.get('.summary-actions .primary')
    expect(save.attributes('disabled')).toBeDefined()
    await wrapper.get('.summary-actions .btn:not(.primary)').trigger('click')
    expect(wrapper.get('[role=dialog]').text()).not.toContain('校验通过')
    expect(wrapper.get('[role=dialog] footer .primary').attributes('disabled')).toBeDefined()
    await wrapper.get('[role=dialog] footer .primary').trigger('click')
    expect(wrapper.find('.save-dialog').exists()).toBe(false)
    expect(wrapper.get('.answer').text()).not.toContain('保存为新版本')
    expect(command).toHaveBeenCalledTimes(1)
  })
  it.each(['late save','lost save','unknown','unknown response'])('handles %s after opening the save prompt',async scenario=>{
    const {wrapper,router}=await mountPage(editingPath,true)
    const answer=deferred<any>()
    vi.mocked(command).mockResolvedValueOnce(previewPayload()).mockImplementationOnce(()=>answer.promise)
    await setInput(wrapper,'重新生成产物')
    await wrapper.get('.send').trigger('click')
    await settle()
    await wrapper.get('.summary-actions .primary').trigger('click')
    await wrapper.get('[role=dialog] footer .primary').trigger('click')
    await settle()
    if(scenario.includes('save')){
      await router.replace('/data')
      await settle()
      if(scenario==='late save')answer.resolve({ok:true,revision:6,release:meta.releases[0]})
      else answer.reject(apiError('PRODUCTION_UNKNOWN'))
      await settle()
      expect(router.currentRoute.value.fullPath).toBe('/data')
    }else{
      answer.reject(scenario==='unknown'?apiError('PRODUCTION_UNKNOWN'):'unknown response')
      await settle()
      expect(wrapper.text()).toContain(scenario==='unknown'?'尚未确认':'unknown response')
    }
    expect(command).toHaveBeenCalledTimes(2)
  })
  it.each(['return','unmount','cancel','reset'])('discards stale success after %s',async scenario=>{
    const {wrapper,router}=await mountPage(editingPath,true)
    const work=deferred<any>()
    vi.mocked(command).mockImplementationOnce(()=>work.promise).mockRejectedValueOnce(apiError('PRODUCTION_UNKNOWN'))
    await setInput(wrapper,'追加 5 个交易日')
    await wrapper.get('.send').trigger('click')
    await settle()
    if(scenario==='return')await wrapper.get('.back-btn').trigger('click')
    if(scenario==='unmount')await router.replace('/data')
    if(scenario==='cancel') await wrapper.get('.stop').trigger('click')
    if(scenario==='reset'){
      expect(wrapper.find('.reset-btn').exists()).toBe(false)
      await wrapper.get('.stop').trigger('click')
      await settle()
      await wrapper.get('.reset-btn').trigger('click')
      await wrapper.get('[role=dialog] footer .primary').trigger('click')
    }
    await settle()
    work.resolve(previewPayload())
    await settle()
    expect(wrapper.find('.summary-card').exists()).toBe(false)
    expect(vi.mocked(command).mock.calls.some(c=>c[1]==='save')).toBe(false)
  })
})
