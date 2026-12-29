// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount, type VueWrapper, type DOMWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import Page from './Page.vue'
import { command, get } from '../api'
import { setLocale } from '../studio/i18n'

vi.mock('../api', () => ({ command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => {
  setLocale('zh-CN')
  vi.resetAllMocks()
})

const options = {
  project: 'orchard',
  project_id: '7'.repeat(32),
  run_id: '1'.repeat(64),
  framework: '0.1.0',
  fills: 25,
  releases: {},
  catalog: { L2: [{ id: 'slope', version: 'A', params: { window: 4 }, choices: { window: [4, 8] } }], L3: [], L4: [] },
}

function must(w: VueWrapper | DOMWrapper<Element>, selector: string) {
  const found = w.find(selector)
  expect(found.exists(), `missing selector ${selector}`).toBe(true)
  return found
}

async function settle() {
  await flushPromises()
  await nextTick()
  await flushPromises()
}

it('renders the saved-template receipt reactively across locale switches while keeping the template name intact', async () => {
  const data: Record<string, unknown> = {
    jobs: [],
    templates: [],
    profiles: [],
    options,
    team: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' },
    channels: [],
    teams: [],
  }
  vi.mocked(get).mockImplementation(async (url: string) => {
    const key = url.replace('/api/studio/', '')
    const value = data[key]
    if (value === undefined) throw new Error(`未找到 ${key}`)
    return value as never
  })
  vi.mocked(command).mockReset().mockResolvedValue({ ok: true, id: '0123456789abcdef' } as never)
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/research', component: Page }] })
  await router.push('/research?new=1')
  await router.isReady()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const view = mount(Page, { global: { plugins: [router, [VueQueryPlugin, { queryClient: client }]] } })
  await settle()
  await settle()

  const templateName = '年度动量研究 α'
  await must(view, 'input[aria-label="任务名称"]').setValue(templateName)
  await view.get('button[aria-label="保存模板"]').trigger('click')
  await settle()
  await settle()
  expect(view.text()).toContain(`模板「${templateName}」已保存（版本 0123456789）`)
  expect(must(view, '.positive').text()).toBe(`模板「${templateName}」已保存（版本 0123456789）`)

  setLocale('en')
  await settle()
  expect(must(view, '.positive').text()).toBe(`Template "${templateName}" saved (version 0123456789)`)
  expect(view.text()).not.toContain('已保存')
  expect((must(view, 'input[aria-label="Research name"]').element as HTMLInputElement).value).toBe(templateName)

  setLocale('zh-CN')
  await settle()
  expect(must(view, '.positive').text()).toBe(`模板「${templateName}」已保存（版本 0123456789）`)
  expect((must(view, 'input[aria-label="任务名称"]').element as HTMLInputElement).value).toBe(templateName)
  expect(vi.mocked(command).mock.calls.filter((call) => call[0] === 'templates' && call[1] === 'save')).toHaveLength(1)
})
