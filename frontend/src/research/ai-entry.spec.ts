// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent } from 'vue'
import Page from './Page.vue'
import { defaultConfig } from './logic'
import { get } from '../api'
import { setLocale } from '../studio/i18n'

vi.mock('../api', () => ({ command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => {
  setLocale('zh-CN')
  vi.resetAllMocks()
})

async function settle() {
  await flushPromises()
  await flushPromises()
}

async function open(path: string, jobLayer = 'L3') {
  const config = { ...defaultConfig(), name: '已有模型研究', layer: 'L3' as const, params: { plugin: 'ridge' } }
  const job = {
    run_id: 'job-a', name: config.name, layer: jobLayer, state: 'completed', revision: 2,
    config, completed: 1, best_score: 0.5, reason: '', created_at: '2025-01-02T00:00:00Z', trials: [], handoff: null,
  }
  const data: Record<string, unknown> = {
    jobs: [job],
    'jobs/job-a': job,
    templates: [],
    profiles: [],
    options: {
      project: 'test', project_id: 'p'.repeat(32), run_id: 'r'.repeat(64), framework: '0.1.0', fills: 0,
      releases: {}, catalog: { L2: [], L3: [{ id: 'ridge', version: 'v1', params: {}, choices: { alpha: [0.1, 1] } }], L4: [] },
    },
    team: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' },
    teams: [], channels: [],
  }
  vi.mocked(get).mockImplementation(async (url: string) => data[url.replace('/api/studio/', '')] as never)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/research', component: Page },
      { path: '/research/compose', component: defineComponent({ template: '<div/>' }) },
    ],
  })
  await router.push(path)
  await router.isReady()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const view = mount(Page, { global: { plugins: [router, [VueQueryPlugin, { queryClient: client }]] } })
  await settle()
  return { view, router }
}

function button(view: ReturnType<typeof mount>, text: string) {
  const found = view.findAll('button').find(item => item.text().trim() === text)
  expect(found, `missing button ${text}`).toBeDefined()
  return found!
}

it('opens the L2 AI new research compose page from the research list', async () => {
  const { view, router } = await open('/research')
  const ai = button(view, 'AI 新建研究')
  expect(button(view, '新建 RSI 研究').exists()).toBe(true)
  await ai.trigger('click')
  await settle()
  expect(router.currentRoute.value.path).toBe('/research/compose')
  expect(router.currentRoute.value.query).toEqual({ layer: 'L2' })
})

it('opens AI edit from a research detail with the original layer and source', async () => {
  const { view, router } = await open('/research?id=job-a')
  await button(view, 'AI 修改').trigger('click')
  await settle()
  expect(router.currentRoute.value.path).toBe('/research/compose')
  expect(router.currentRoute.value.query).toEqual({ layer: 'L3', source: 'job-a' })
})

it('does not navigate to AI edit when the study layer is outside L2-L4', async () => {
  const { view, router } = await open('/research?id=job-a', 'L5')
  await button(view, 'AI 修改').trigger('click')
  await settle()
  expect(router.currentRoute.value.fullPath).toBe('/research?id=job-a')
})

it('keeps the manual create and clone entries and translates the AI entries', async () => {
  const { view, router } = await open('/research')
  setLocale('en')
  await settle()
  expect(button(view, 'AI new research').exists()).toBe(true)
  expect(button(view, 'New RSI research').exists()).toBe(true)
  await button(view, 'New RSI research').trigger('click')
  await settle()
  expect(router.currentRoute.value.query).toEqual({ new: '1' })
  await router.push('/research?id=job-a')
  await settle()
  expect(button(view, 'AI edit').exists()).toBe(true)
  await button(view, 'Clone').trigger('click')
  await settle()
  expect(router.currentRoute.value.query).toEqual({ new: '1', clone: 'job-a' })
})
