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

const SAVED_SUMMARY = {
  pin: PIN, spec: COLLECTOR_SPEC, script_sha256: SHA,
  script_path: COLLECTOR_PREVIEW.script_path, collected: false, status: 'saved',
  last_attempt: null, latest: null, command: COLLECTOR_PREVIEW.command,
}
const SAVED_ENVELOPE = { ok: true, status: 'collector_saved', answer: 'COLLECTOR_SAVED', collector: SAVED_SUMMARY }

function savedEnvelope(collector: Record<string, unknown> = SAVED_SUMMARY) {
  return { ok: true, status: 'collector_saved', answer: 'COLLECTOR_SAVED', collector }
}

function makeMeta(): ProductionMeta {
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
  }
}

function apiError(code: string, message = code) {
  return Object.assign(new Error(message), { code, status: 422 })
}

function contextPreview(): Preview {
  return {
    draft_id: 'ctx-draft', digest: '1'.repeat(64), name: 'prices', version: '1.0',
    release_sha256: A, parent: '', days: 60, symbols: 4, rows: 240, previous: null,
    sample: [{ sid: 'A', bar_end: '2025-01-06T16:00:00Z', close: 30.2 }],
    script: 'def build():\n    return "base"\n', previous_script: '', module: 'prices',
    files: [{ name: 'artifact.sqlite', sha256: '9'.repeat(64), bytes: 1024 }],
    checks: ['daily', 'events', 'manifest', 'window', 'script'], source: 'current',
  }
}

function installApi() {
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    if (path === '/api/studio/production') return makeMeta() as never
    if (path === '/api/studio/preferences') return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
    if (path === '/api/studio/channels') return [] as never
    if (path === '/api/studio/production/' + A) return contextPreview() as never
    if (path.startsWith('/api/studio/collectors/')) throw apiError('PRODUCTION_UNKNOWN')
    throw new Error('unexpected GET ' + path)
  })
  vi.mocked(command).mockReset().mockRejectedValue(new Error('unexpected command'))
}

beforeEach(() => {
  setLocale('zh-CN')
  closeHelp()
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

async function mountPage(path = '/data/produce?mode=new') {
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

async function openCollectorPreview(wrapper: Awaited<ReturnType<typeof mountPage>>['wrapper']) {
  await wrapper.get('#prompt').setValue('用某数据网站采集一份指数')
  vi.mocked(command).mockResolvedValueOnce(readyEnvelope())
  await wrapper.get('.send').trigger('click')
  await settle()
  expect(wrapper.find('[data-collector-preview]').exists()).toBe(true)
}

describe('production page collector save state machine', () => {
  it('keeps the collector draft on SOURCE_CONFLICT for manual retry and never retries automatically', async () => {
    const { wrapper, router } = await mountPage()
    await openCollectorPreview(wrapper)
    await wrapper.get('[data-save-collector]').trigger('click')
    vi.mocked(command).mockRejectedValueOnce(apiError('SOURCE_CONFLICT'))
    const before = vi.mocked(command).mock.calls.length
    await wrapper.get('[data-confirm-collector]').trigger('click')
    await settle()
    await settle()
    expect(vi.mocked(command).mock.calls.length).toBe(before + 1)
    expect(wrapper.get('.save-dialog [role=alert]').text()).toContain('SOURCE_CONFLICT')
    expect(wrapper.get('.save-dialog [role=alert]').text()).toContain('来源已变更，请刷新后重试')
    expect(wrapper.find('[role=dialog]').exists()).toBe(true)
    expect(wrapper.find('[data-collector-preview]').exists()).toBe(true)

    // Manual retry sends the same strict payload once and routes to the collector catalog entry.
    vi.mocked(command).mockResolvedValueOnce(SAVED_ENVELOPE)
    await settle()
    expect(vi.mocked(command).mock.calls.length).toBe(before + 1)
    await wrapper.get('[data-confirm-collector]').trigger('click')
    await settle()
    expect(vi.mocked(command).mock.calls.length).toBe(before + 2)
    expect(vi.mocked(command).mock.calls[before + 1].slice(0, 3)).toEqual(['production', 'save_collector', {
      run_id: 'run-1', draft_id: DRAFT_ID, revision: 2, pin: PIN,
    }])
    expect(Object.keys(vi.mocked(command).mock.calls[before + 1][2] as Record<string, unknown>).sort()).toEqual(['draft_id', 'pin', 'revision', 'run_id'])
    expect(router.currentRoute.value.fullPath).toBe('/data?collector=' + PIN)
  })

  it('immediately invalidates the collector draft on STALE_REVISION and PRODUCTION_INVALID_DRAFT without auto retry', async () => {
    for (const code of ['STALE_REVISION', 'PRODUCTION_INVALID_DRAFT']) {
      installApi()
      const { wrapper, router } = await mountPage()
      await openCollectorPreview(wrapper)
      await wrapper.get('[data-save-collector]').trigger('click')
      vi.mocked(command).mockRejectedValueOnce(apiError(code))
      const before = vi.mocked(command).mock.calls.length
      await wrapper.get('[data-confirm-collector]').trigger('click')
      await settle()
      await settle()
      expect(vi.mocked(command).mock.calls.length).toBe(before + 1)
      expect(wrapper.find('[role=dialog]').exists()).toBe(false)
      expect(wrapper.find('[data-collector-preview]').exists()).toBe(false)
      expect(wrapper.find('[data-save-collector]').exists()).toBe(false)
      expect(wrapper.get('.page-alert').text()).toContain(code)
      expect(router.currentRoute.value.fullPath).toBe('/data/produce?mode=new')
      await wrapper.unmount()
    }
  })

  it('fails closed on malformed save responses without inheriting server detail or navigating', async () => {
    const { wrapper, router } = await mountPage()
    await openCollectorPreview(wrapper)
    await wrapper.get('[data-save-collector]').trigger('click')
    vi.mocked(command).mockResolvedValueOnce(savedEnvelope({ ...SAVED_SUMMARY, pin: '2'.repeat(64) }))
    await wrapper.get('[data-confirm-collector]').trigger('click')
    await settle()
    expect(wrapper.find('[role=dialog]').exists()).toBe(false)
    expect(wrapper.find('[data-collector-preview]').exists()).toBe(false)
    expect(wrapper.find('[data-save-collector]').exists()).toBe(false)
    expect(wrapper.get('.page-alert').text()).toContain('INVALID_RESPONSE')
    expect(wrapper.text()).not.toContain('2'.repeat(64))
    expect(router.currentRoute.value.fullPath).toBe('/data/produce?mode=new')

    await openCollectorPreview(wrapper)
    await wrapper.get('[data-save-collector]').trigger('click')
    vi.mocked(command).mockRejectedValueOnce(apiError('UNKNOWN_SERVER_CODE', 'secret server detail'))
    await wrapper.get('[data-confirm-collector]').trigger('click')
    await settle()
    expect(wrapper.find('[role=dialog]').exists()).toBe(false)
    expect(wrapper.find('[data-collector-preview]').exists()).toBe(false)
    expect(wrapper.get('.page-alert').text()).toContain('INVALID_RESPONSE')
    expect(wrapper.text()).not.toContain('secret server detail')
    expect(wrapper.text()).not.toContain('UNKNOWN_SERVER_CODE')
    expect(router.currentRoute.value.fullPath).toBe('/data/produce?mode=new')
  })
})
