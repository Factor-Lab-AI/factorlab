// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent } from 'vue'
import Page from './Page.vue'
import DetailPanel from './DetailPanel.vue'
import type { BookDetail, Plan } from './types'
import { setLocale } from '../studio/i18n'

const api = vi.hoisted(() => ({ get: vi.fn(), command: vi.fn() }))
vi.mock('../api', () => api)
enableAutoUnmount(afterEach)

const plan: Plan = {
  strategy: 'strategy/a/v1', strategy_sha: 'a'.repeat(64), symbols: ['X', 'Y'],
  start: '2025-01-02', end_excl: '2025-01-30', fee_bps: 4, slippage_bps: 2, benchmark: 'MKT',
}

function account(id: string, changes: Partial<BookDetail> = {}): BookDetail {
  return {
    account_id: id, name: '账户' + id, state: 'running', revision: 7, mode: 'replay',
    strategy: plan.strategy, strategy_sha: plan.strategy_sha, seq: 3, event_count: 21,
    initial_cash: 1000, cash: 499, nav: 990, total_return: -0.01, config: { ...plan },
    nav_history: [{ at: '2025-01-02', nav: 1000, benchmark: 100 }],
    ...changes,
  }
}

let client: QueryClient
let books: BookDetail[]
beforeEach(() => {
  vi.resetAllMocks()
  client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  books = [account('A')]
  api.get.mockImplementation(async (path: string) => {
    if (path === '/api/studio/plans') return [plan]
    if (path === '/api/studio/books') return books
    const book = books.find(row => path === '/api/studio/books/' + encodeURIComponent(row.account_id))
    if (!book) throw new Error('NO_ACCOUNT')
    return book
  })
  api.command.mockResolvedValue({ ok: true })
})
afterEach(() => {
  setLocale('zh-CN')
  client.clear()
})

async function settle() {
  await flushPromises()
  await flushPromises()
}

async function open(path: string) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/books', component: Page },
      { path: '/books/compose', component: defineComponent({ template: '<div/>' }) },
    ],
  })
  await router.push(path)
  await router.isReady()
  const view = mount(Page, {
    global: { plugins: [router, { install(app) { app.use(VueQueryPlugin, { queryClient: client }) } }] },
  })
  await settle()
  return { view, router }
}

function button(view: ReturnType<typeof mount>, text: string) {
  const found = view.findAll('button').find(item => item.text().trim() === text)
  expect(found, `missing button ${text}`).toBeDefined()
  return found!
}

it('opens the L5 AI new simulation compose page from the books list', async () => {
  const { view, router } = await open('/books')
  expect(button(view, '新建模拟盘').exists()).toBe(true)
  await button(view, 'AI 新建模拟盘').trigger('click')
  await settle()
  expect(router.currentRoute.value.path).toBe('/books/compose')
  expect(router.currentRoute.value.query).toEqual({ layer: 'L5' })
})

it('opens AI edit from a simulation detail with account source and L5 layer', async () => {
  const { view, router } = await open('/books?id=A')
  await button(view, 'AI 修改').trigger('click')
  await settle()
  expect(router.currentRoute.value.path).toBe('/books/compose')
  expect(router.currentRoute.value.query).toEqual({ layer: 'L5', source: 'A' })
})

it('keeps manual creation and translates the AI simulation entries', async () => {
  const { view, router } = await open('/books')
  setLocale('en')
  await settle()
  expect(button(view, 'AI new simulation').exists()).toBe(true)
  await button(view, 'New simulation').trigger('click')
  await settle()
  expect(router.currentRoute.value.query).toEqual({ new: '1' })
})

it('emits ai edit from the detail panel and blocks it while busy', async () => {
  const view = mount(DetailPanel, {
    props: { id: 'A', busy: false },
    global: { plugins: [[VueQueryPlugin, { queryClient: client }]] },
  })
  await settle()
  const edit = button(view, 'AI 修改')
  await edit.trigger('click')
  expect(view.emitted('ai-edit')).toHaveLength(1)
  await view.setProps({ busy: true })
  expect(button(view, 'AI 修改').attributes()).toHaveProperty('disabled')
})
