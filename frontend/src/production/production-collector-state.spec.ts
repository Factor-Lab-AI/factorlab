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

function installApi() {
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    if (path === '/api/studio/production') return meta as never
    if (path === '/api/studio/preferences') return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
    if (path === '/api/studio/channels') return [] as never
    if (path === '/api/studio/production/' + A) return contextPreview() as never
    throw new Error('unexpected GET ' + path)
  })
  vi.mocked(command).mockReset().mockRejectedValue(new Error('unexpected command'))
}

beforeEach(() => {
  setLocale('zh-CN')
  closeHelp()
  meta = makeMeta()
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

async function mountPage(path = '/data/produce?mode=new&release=' + A) {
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
  const wrapper = mount(ProductionPage, {
    attachTo: document.body,
    global: { plugins: [router, [VueQueryPlugin, { queryClient: client }] as never] },
  })
  await settle()
  expect(command).not.toHaveBeenCalled()
  return { wrapper, router }
}

async function sendMessage(wrapper: Awaited<ReturnType<typeof mountPage>>['wrapper'], text: string) {
  await wrapper.get('#prompt').setValue(text)
  await wrapper.get('.send').trigger('click')
  await settle()
}

describe('production page collector generate response routing', () => {
  it('fails closed on invalid or out-of-context collector responses without legacy fallback', async () => {
    const { wrapper } = await mountPage('/data/produce?mode=new')
    // Collector declared but a required field is invalid: must not become a legacy clarify/ready response.
    await wrapper.get('#prompt').setValue('帮我用某行业数据网站采集过去一周的指数收盘价')
    vi.mocked(command).mockResolvedValueOnce(readyEnvelope({ ...COLLECTOR_PREVIEW, pin: 'x' }))
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.find('[data-collector-preview]').exists()).toBe(false)
    expect(wrapper.find('.summary-card').exists()).toBe(false)
    expect(wrapper.get('.answer').text()).toContain('INVALID_RESPONSE')
    expect((wrapper.get('#prompt').element as HTMLTextAreaElement).value).toBe('帮我用某行业数据网站采集过去一周的指数收盘价')

    // Valid collector draft in the new-source auto context applies as collector_ready.
    await wrapper.get('#prompt').setValue('用某数据网站采集一份指数')
    vi.mocked(command).mockResolvedValueOnce(readyEnvelope())
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.find('[data-collector-preview]').exists()).toBe(true)
    expect(wrapper.find('.summary-card').exists()).toBe(false)
    // A new generate input change invalidates the previous collector draft.
    await wrapper.get('#prompt').setValue('重新描述一次')
    expect(wrapper.find('[data-save-collector]').exists()).toBe(false)

    // Collector keys present without kind: must fail closed, never fall back to legacy clarify.
    await wrapper.get('#prompt').setValue('再试一次')
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'clarify', answer: '请说明', pin: PIN, script_path: COLLECTOR_PREVIEW.script_path })
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.findAll('.answer').at(-1)!.text()).toContain('INVALID_RESPONSE')

    // Unknown kind: fail closed.
    await wrapper.get('#prompt').setValue('第三次')
    vi.mocked(command).mockResolvedValueOnce(readyEnvelope({ ...COLLECTOR_PREVIEW, kind: 'other' }))
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.findAll('.answer').at(-1)!.text()).toContain('INVALID_RESPONSE')

    expect(command).toHaveBeenCalledTimes(4)

    // Legacy clarify and ready responses keep working unchanged on the same page.
    await wrapper.get('#prompt').setValue('说明需求')
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'clarify', answer: '请说明交易日与证券范围' })
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.findAll('.answer').at(-1)!.text()).toContain('请说明交易日与证券范围')
    expect(command).toHaveBeenCalledTimes(5)
  })

  it('rejects valid collector responses outside the new-source context and keeps legacy source ready', async () => {
    const { wrapper } = await mountPage('/data/produce?mode=edit&release=' + A)
    vi.mocked(command).mockResolvedValueOnce(readyEnvelope())
    await sendMessage(wrapper, '用某数据网站采集一份指数')
    expect(wrapper.find('[data-collector-preview]').exists()).toBe(false)
    expect(wrapper.get('.answer').text()).toContain('INVALID_RESPONSE')
    expect((wrapper.get('#prompt').element as HTMLTextAreaElement).value).toBe('用某数据网站采集一份指数')
    expect(command).toHaveBeenCalledTimes(1)
  })
})
