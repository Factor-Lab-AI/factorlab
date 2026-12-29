// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent } from 'vue'
import Records from './Records.vue'
import { get } from './api'
import { closeHelp } from './studio/guide'
import { setLocale } from './studio/i18n'

vi.mock('./api', () => ({ get: vi.fn() }))
enableAutoUnmount(afterEach)

const START_KEY = 'cmd-start-abcdef1234567890'
const rows = [
  {
    seq: 1, actor: 'owner', action: 'generate', resource: 'assistant', object_id: 'draft-9001',
    command_id: 'cmd-generate-000000000001', request_sha: 'a'.repeat(64), at: '2025-03-01T13:30:00Z',
  },
  {
    seq: 2, actor: 'owner', action: 'cancel', resource: 'assistant', object_id: 'draft-9001',
    command_id: 'cmd-cancel-000000000002', request_sha: 'b'.repeat(64), at: '2025-03-01T13:31:00Z',
  },
  {
    seq: 3, actor: 'owner', action: 'confirm', resource: 'assistant', object_id: START_KEY,
    command_id: 'cmd-confirm-000000000003', request_sha: 'c'.repeat(64), at: '2025-03-01T13:32:00Z',
  },
  {
    seq: 4, actor: 'owner', action: 'start', resource: 'jobs', object_id: 'run-new',
    command_id: START_KEY, request_sha: 'd'.repeat(64), at: '2025-03-01T13:32:01Z',
  },
  {
    seq: 5, actor: 'owner', action: 'start', resource: 'books', object_id: 'acc-new',
    command_id: 'cmd-start-books1234567890', request_sha: 'e'.repeat(64), at: '2025-03-01T13:33:00Z',
  },
]

beforeEach(() => {
  vi.mocked(get).mockReset().mockResolvedValue(rows as never)
})
afterEach(() => {
  closeHelp()
  setLocale('zh-CN')
  vi.restoreAllMocks()
})

async function open() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: ['/', '/research', '/books', '/records', '/settings'].map(path => ({
      path, component: defineComponent({ template: '<div/>' }),
    })),
  })
  await router.push('/records')
  await router.isReady()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const view = mount(Records, { global: { plugins: [router, [VueQueryPlugin, { queryClient: client }]] } })
  await flushPromises()
  await flushPromises()
  return view
}

it('labels assistant receipts in both languages and keeps their object ids searchable', async () => {
  const view = await open()
  const row = (seq: number) => view.findAll('tbody tr')[seq - 1]
  expect(row(1).text()).toContain('对话助手 · 生成草稿')
  expect(row(2).text()).toContain('对话助手 · 停止生成')
  expect(row(3).text()).toContain('对话助手 · 确认启动')
  expect(row(3).get('td:nth-child(5)').text()).toBe(START_KEY)
  expect(row(3).find('a').exists()).toBe(false)
  expect(row(4).text()).toContain('研究 · 启动')
  expect(row(4).get('a').attributes('href')).toContain('run-new')
  const filter = view.get('[data-log-filter]')
  await filter.setValue('cmd-start-abcdef')
  expect(view.findAll('tbody tr')).toHaveLength(2)
  expect(view.text()).toContain('确认启动')
  expect(view.text()).toContain('研究 · 启动')
  await filter.setValue('cmd-confirm-0000')
  expect(view.findAll('tbody tr')).toHaveLength(1)
  await filter.setValue('')
  setLocale('en')
  await flushPromises()
  expect(row(1).text()).toContain('Chat assistant · Generate draft')
  expect(row(2).text()).toContain('Chat assistant · Stop generation')
  expect(row(3).text()).toContain('Chat assistant · Confirm start')
})
