// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { defineComponent } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import WorkspaceShell from './WorkspaceShell.vue'
import { closeHelp } from './guide'
import { setLocale, t } from './i18n'

enableAutoUnmount(afterEach)
afterEach(() => {
  closeHelp()
  setLocale('zh-CN')
  vi.restoreAllMocks()
})

async function open(path: string) {
  const page = defineComponent({ template: '<div data-guide-target="compose">page</div>' })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: ['/research', '/books', '/research/compose', '/books/compose', '/help', '/', '/data', '/settings', '/records']
      .map(url => ({ path: url, component: page })),
  })
  await router.push(path)
  await router.isReady()
  const wrapper = mount(WorkspaceShell, {
    props: { project: 'Demo', live: true },
    slots: { default: '<RouterView/>' },
    global: { plugins: [router] },
  })
  await flushPromises()
  return { wrapper, router }
}

it('titles research compose routes, links back to research and keeps the chat frame', async () => {
  const { wrapper } = await open('/research/compose?layer=L2')
  expect(wrapper.get('strong.crumb').text()).toBe('AI 新建研究')
  expect(document.title).toBe('FactorLab · AI 新建研究')
  expect(wrapper.get('.frame').classes()).toContain('produce-frame')
  expect(wrapper.get('.crumb-link').text()).toBe('RSI 研究')
  expect(wrapper.get('.crumb-link').attributes('href')).toBe('/research')
})

it('titles research AI edit with the original source and switches language in place', async () => {
  const { wrapper } = await open('/research/compose?layer=L3&source=run-1')
  expect(wrapper.get('strong.crumb').text()).toBe('AI 修改研究')
  setLocale('en')
  await flushPromises()
  expect(wrapper.get('strong.crumb').text()).toBe('AI edit research')
  expect(document.title).toBe('FactorLab · AI edit research')
  expect(wrapper.get('.crumb-link').text()).toBe('RSI research')
})

it('titles books compose routes and links back to simulations', async () => {
  const first = await open('/books/compose?layer=L5')
  expect(first.wrapper.get('strong.crumb').text()).toBe('AI 新建模拟盘')
  expect(first.wrapper.get('.crumb-link').text()).toBe('模拟盘')
  expect(first.wrapper.get('.crumb-link').attributes('href')).toBe('/books')
  first.wrapper.unmount()
  const second = await open('/books/compose?layer=L5&source=acc-1')
  expect(second.wrapper.get('strong.crumb').text()).toBe('AI 修改模拟盘')
  setLocale('en')
  await flushPromises()
  expect(second.wrapper.get('strong.crumb').text()).toBe('AI edit simulation')
  expect(t('模拟盘', 'Simulation')).toBe('Simulation')
  expect(second.wrapper.get('.crumb-link').text()).toBe('Simulation')
})

it('maps page help on compose routes to the compose guide', async () => {
  const research = await open('/research/compose?layer=L2')
  await research.wrapper.get('.page-help').trigger('click')
  await flushPromises()
  expect(research.wrapper.find('dialog [data-doc-article="compose"]').exists()).toBe(true)
  closeHelp()
  const books = await open('/books/compose?layer=L5')
  await books.wrapper.get('.page-help').trigger('click')
  await flushPromises()
  expect(books.wrapper.find('dialog [data-doc-article="compose"]').exists()).toBe(true)
})

it('does not apply the chat frame to ordinary pages', async () => {
  const { wrapper } = await open('/research')
  expect(wrapper.get('.frame').classes()).not.toContain('produce-frame')
})

it.each([
  ['/research/compose?layer=L2', '/research'],
  ['/research/compose?layer=L3&source=run-1', '/research'],
  ['/books/compose?layer=L5', '/books'],
  ['/books/compose?layer=L5&source=acct-1', '/books'],
])('marks exactly the owning section as current on %s', async (path, section) => {
  const { wrapper } = await open(path)
  const active = wrapper.findAll('nav a.nav-item.router-link-active')
  expect(active.map(item => item.attributes('href'))).toEqual([section])
  expect(active[0].attributes('aria-current')).toBe('page')
})
