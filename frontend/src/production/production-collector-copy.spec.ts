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

describe('production page collector copy', () => {
  it('describes arbitrary-source collectors with local run and keeps legacy download wording scoped', async () => {
    const { wrapper } = await mountPage()
    await wrapper.get('.skill-chip').trigger('click')
    await settle()
    const zh = wrapper.get('[role="dialog"]').text()
    expect(zh).toContain('任意数据来源')
    expect(zh).toContain('production/collectors/<id>/collect.py')
    expect(zh).toContain('factorlab collect')
    expect(zh).not.toContain('脚本由本地模板生成')
    expect(zh).not.toContain('模型只能返回受控')
    expect(zh).not.toContain('新建 yfinance 数据源时')
    await wrapper.get('.modal-close').trigger('click')
    await settle()

    await wrapper.get('#prompt').setValue('用某数据网站采集一份指数')
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'collector_ready', answer: 'COLLECTOR_READY', preview: COLLECTOR_PREVIEW })
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(wrapper.get('.answer').text()).toContain('由你在本机终端运行')
    await wrapper.get('[data-save-collector]').trigger('click')
    await settle()
    const lead = wrapper.get('.save-dialog .lead').text()
    expect(lead).toContain('不会联网采集')
    expect(lead).toContain('由你在本机终端自行运行')
    await wrapper.get('.modal-close').trigger('click')
    await settle()

    setLocale('en')
    await settle()
    await wrapper.get('.skill-chip').trigger('click')
    await settle()
    const en = wrapper.get('[role="dialog"]').text()
    expect(en).toContain('any data source')
    expect(en).toContain('production/collectors/<id>/collect.py')
    expect(en).toContain('factorlab collect')
    expect(en).not.toContain('Local templates generate the scripts')
    expect(en).not.toContain('Models can only return')
    expect(en).not.toContain('For a yfinance source')
    await wrapper.get('.modal-close').trigger('click')
    await settle()
    await wrapper.get('[data-save-collector]').trigger('click')
    await settle()
    expect(wrapper.get('.save-dialog .lead').text()).toContain('run the printed command yourself in a local terminal')
  })
})
