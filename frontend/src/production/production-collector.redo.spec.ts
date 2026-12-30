// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent } from 'vue'
import ProductionPage from './ProductionPage.vue'
import { get, command } from '../api'
import { closeHelp } from '../studio/guide'
import { setLocale } from '../studio/i18n'
import type { Preview, ProductionMeta } from './types'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn() }))
vi.mock('element-plus/es/components/pagination/style/css', () => ({}))
enableAutoUnmount(afterEach)

const A = 'a'.repeat(64)
const PIN = '1'.repeat(64)
const DRAFT_ID = 'e'.repeat(64)
const SHA = '7'.repeat(64)

const COLLECTOR_SPEC = {
  version: 1 as const,
  title: 'Some Provider Index',
  provider: 'some-provider',
  description: 'Daily index snapshot from a general provider',
  dependencies: ['requests==2.31.0'],
  table: 'index_daily',
  columns: [{ name: 'day', type: 'TEXT' as const }, { name: 'value', type: 'REAL' as const }],
  keys: ['day'],
  time_column: 'day',
  expected_rows: 7,
}

const COLLECTOR_PREVIEW = {
  kind: 'collector' as const,
  draft_id: DRAFT_ID,
  revision: 2,
  pin: PIN,
  spec: COLLECTOR_SPEC,
  script: 'def collect():\n    return []\n',
  script_sha256: SHA,
  script_path: `production/collectors/${PIN}/collect.py`,
  command: `.venv/bin/python -I -m factorlab collect ${PIN}`,
}

function readyEnvelope(preview: Record<string, unknown> = COLLECTOR_PREVIEW) {
  return { ok: true, status: 'collector_ready', answer: 'COLLECTOR_READY', preview }
}

function savedEnvelope(collector: Record<string, unknown>) {
  return { ok: true, status: 'collector_saved', answer: 'COLLECTOR_SAVED', collector }
}

function makeMeta(over: Partial<ProductionMeta> = {}): ProductionMeta {
  return {
    run_id: 'run-1',
    skill: { name: 'factorlab-data', sha256: 'b'.repeat(64) },
    calls_enabled: false,
    base: A,
    current: A,
    revision: 5,
    releases: [],
    local: {
      provider: 'LOCAL_RECIPE', name: 'local', mode: 'local', installed: true, auth: 'ready',
      models: [{ id: 'local-fast', efforts: ['low', 'medium'] }],
      revision: 'local-rev-1', description: 'offline rules',
    },
    ...over,
  }
}

function apiError(code: string, message = code) {
  return Object.assign(new Error(message), { code, status: 422 })
}

function contextPreview(over: Partial<Preview> = {}): Preview {
  return {
    draft_id: 'ctx-draft', digest: '1'.repeat(64), name: 'prices', version: '1.0',
    release_sha256: A, parent: '', days: 60, symbols: 4, rows: 240, previous: null,
    sample: [{ sid: 'A', bar_end: '2025-01-06T16:00:00Z', close: 30.2 }],
    script: 'def build():\n    return "base"\n', previous_script: '', module: 'prices',
    files: [{ name: 'artifact.sqlite', sha256: '9'.repeat(64), bytes: 1024 }],
    checks: ['daily', 'events', 'manifest', 'window', 'script'], source: 'current', ...over,
  }
}

let meta: ProductionMeta
let previews: Record<string, Preview | Error>

function installApi() {
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    if (path === '/api/studio/production') return meta as never
    if (path === '/api/studio/preferences') return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
    if (path === '/api/studio/channels') return [] as never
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
  previews = { [A]: contextPreview() }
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

async function mountPage(path = `/data/produce?mode=new&release=${A}`) {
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
  const wrapper = mount(ProductionPage, { attachTo: document.body, global: { plugins: [router, [VueQueryPlugin, { queryClient: client }] as never] } })
  await settle()
  return { wrapper, router }
}

function setInput(wrapper: Awaited<ReturnType<typeof mountPage>>['wrapper'], value: string) {
  return wrapper.get('#prompt').setValue(value)
}

describe('collector draft generation and save (production/generate kind=collector)', () => {
  it('previews a collector draft from scratch, confirms only its save, and opens its own catalog entry', async () => {
    const { wrapper, router } = await mountPage('/data/produce?mode=new')
    const message = '帮我用某行业数据网站采集过去一周的指数收盘价'
    await setInput(wrapper, message)
    vi.mocked(command).mockResolvedValueOnce(readyEnvelope())
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(vi.mocked(command).mock.calls[0][2]).toMatchObject({ message, source: 'auto', release: '', files: [], prior: '' })
    expect(wrapper.find('.summary-card').exists()).toBe(false)
    const cardNode = wrapper.find('[data-collector-preview]')
    expect(cardNode.exists()).toBe(true)
    const card = wrapper.get('[data-collector-preview]')
    for (const label of ['Some Provider Index', 'some-provider', 'requests==2.31.0', 'index_daily', 'def collect']) {
      expect(card.text()).toContain(label)
    }
    await card.get('[data-save-collector]').trigger('click')
    expect(wrapper.get('[role=dialog]').text()).toContain('不会联网')
    await wrapper.get('.modal-close').trigger('click')
    expect(command).toHaveBeenCalledTimes(1)
    await card.get('[data-save-collector]').trigger('click')
    const savedSummary = {
      pin: PIN, spec: COLLECTOR_SPEC, script_sha256: SHA,
      script_path: COLLECTOR_PREVIEW.script_path, collected: false, status: 'saved',
      last_attempt: null, latest: null, command: COLLECTOR_PREVIEW.command,
    }
    vi.mocked(command).mockResolvedValueOnce(savedEnvelope(savedSummary))
    await wrapper.get('[data-confirm-collector]').trigger('click')
    await settle()
    expect(vi.mocked(command).mock.calls[1].slice(0, 3)).toEqual(['production', 'save_collector', {
      run_id: 'run-1', draft_id: DRAFT_ID, revision: COLLECTOR_PREVIEW.revision, pin: PIN,
    }])
    expect(router.currentRoute.value.fullPath).toBe('/data?collector=' + PIN)
  })

  it('rejects a collector draft outside the new-source context, invalidates it after edits, and surfaces collector-specific save errors', async () => {
    const editingPath = `/data/produce?mode=edit&release=${A}`
    const outOfContext = await mountPage(editingPath)
    await setInput(outOfContext.wrapper, '用某数据网站采集一份指数')
    vi.mocked(command).mockResolvedValueOnce(readyEnvelope())
    await outOfContext.wrapper.get('.send').trigger('click')
    await settle()
    expect(outOfContext.wrapper.find('[data-collector-preview]').exists()).toBe(false)
    expect(outOfContext.wrapper.get('.answer').text()).toContain('INVALID_RESPONSE')

    const { wrapper } = await mountPage('/data/produce?mode=new')
    await setInput(wrapper, '用某数据网站采集一份指数')
    vi.mocked(command).mockResolvedValueOnce(readyEnvelope())
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.find('[data-save-collector]').exists()).toBe(true)
    await setInput(wrapper, '改一下描述')
    expect(wrapper.find('[data-save-collector]').exists()).toBe(false)

    await setInput(wrapper, '重新描述一次')
    vi.mocked(command).mockResolvedValueOnce(readyEnvelope())
    await wrapper.get('.send').trigger('click')
    await settle()
    await wrapper.get('[data-save-collector]').trigger('click')
    vi.mocked(command).mockRejectedValueOnce(apiError('SOURCE_CONFLICT'))
    await wrapper.get('[data-confirm-collector]').trigger('click')
    await settle()
    expect(wrapper.get('.save-dialog [role=alert]').text()).toContain('来源已变更，请刷新后重试')
  })

  it('invalidates a collector draft on STALE_REVISION, shows a controlled error, and never auto-retries', async () => {
    const { wrapper, router } = await mountPage('/data/produce?mode=new')
    await setInput(wrapper, '用某数据网站采集一份指数')
    vi.mocked(command).mockResolvedValueOnce(readyEnvelope())
    await wrapper.get('.send').trigger('click')
    await settle()
    await wrapper.get('[data-save-collector]').trigger('click')
    vi.mocked(command).mockRejectedValueOnce(apiError('STALE_REVISION'))
    const callsBeforeSave = vi.mocked(command).mock.calls.length
    await wrapper.get('[data-confirm-collector]').trigger('click')
    await settle()
    await settle()
    expect(vi.mocked(command).mock.calls.length).toBe(callsBeforeSave + 1)
    expect(wrapper.find('[role=dialog]').exists()).toBe(false)
    expect(wrapper.find('[data-collector-preview]').exists()).toBe(false)
    expect(wrapper.find('[data-save-collector]').exists()).toBe(false)
    expect(wrapper.get('.page-alert').text()).toContain('STALE_REVISION')
    expect(router.currentRoute.value.path).toBe('/data/produce')
  })

  it('invalidates a collector draft on PRODUCTION_INVALID_DRAFT without auto-saving', async () => {
    const { wrapper, router } = await mountPage('/data/produce?mode=new')
    await setInput(wrapper, '用某数据网站采集一份指数')
    vi.mocked(command).mockResolvedValueOnce(readyEnvelope())
    await wrapper.get('.send').trigger('click')
    await settle()
    await wrapper.get('[data-save-collector]').trigger('click')
    vi.mocked(command).mockRejectedValueOnce(apiError('PRODUCTION_INVALID_DRAFT'))
    const callsBeforeSave = vi.mocked(command).mock.calls.length
    await wrapper.get('[data-confirm-collector]').trigger('click')
    await settle()
    await settle()
    expect(vi.mocked(command).mock.calls.length).toBe(callsBeforeSave + 1)
    expect(wrapper.find('[role=dialog]').exists()).toBe(false)
    expect(wrapper.find('[data-collector-preview]').exists()).toBe(false)
    expect(wrapper.get('.page-alert').text()).toContain('PRODUCTION_INVALID_DRAFT')
    expect(router.currentRoute.value.path).toBe('/data/produce')
  })
})
