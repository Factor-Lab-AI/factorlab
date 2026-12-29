// @vitest-environment jsdom
import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest'
import { defineComponent, nextTick, ref } from 'vue'
import { createRouter, createMemoryHistory } from 'vue-router'
import { createPinia } from 'pinia'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import App from '../App.vue'
import { lastIncident } from './browser-log'
import { command, get } from '../api'

vi.mock('../api', () => ({ command: vi.fn(), get: vi.fn(), bootstrap: vi.fn() }))
class Stream {
  static connected = 0
  static current: Stream
  onerror?: () => void
  onopen?: () => void
  onmessage?: (e: {data: string}) => void
  close = vi.fn()
  constructor() { Stream.connected++; Stream.current = this }
}

const Form = defineComponent({
  setup() { return { draft: ref('') } },
  template: '<input id="draft" v-model="draft" aria-label="draft">'
})
enableAutoUnmount(afterEach)
beforeEach(() => {
  vi.stubGlobal('EventSource', Stream)
  Stream.connected = 0
  localStorage.clear()
  vi.mocked(get).mockImplementation(async path => (
    path.endsWith('options') ? { project:'石榴 α',run_id:'p1' } :
      path.endsWith('jobs') ? [{state:'waiting',run_id:'a'}] : []
  ) as never)
})
afterEach(() => {
  lastIncident.value=null
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})
async function render() {
  const router = createRouter({ history: createMemoryHistory(), routes:
    ['/', '/research', '/settings', '/data', '/records', '/books', '/help'].map(path => ({ path, component:Form })) })
  await router.push('/research?new=1')
  const shell = mount(App, { attachTo:document.body, global:{ plugins:[router,createPinia(),
    [VueQueryPlugin,{ queryClient:new QueryClient({defaultOptions:{queries:{retry:false}}}) }]] } })
  await flushPromises()
  return { shell, router }
}
describe('Studio workspace', () => {
  it('opens a specific incident in project diagnostics without repeating the command', async () => {
    const {shell,router}=await render()
    const traceId='b1'.repeat(16)
    lastIncident.value={code:'CHANNEL_OUTPUT_PARSE_FAILED',traceId}
    await nextTick()
    const link=shell.get('[data-incident]')
    expect(link.text()).toContain('CHANNEL_OUTPUT_PARSE_FAILED')
    expect(link.attributes('title')).toContain(traceId)
    await link.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.fullPath).toBe('/records?trace_id='+traceId)
    expect(command).not.toHaveBeenCalled()
  })
  it('switches UI locale while retaining project, draft and one event stream',async()=>{
    const {shell}=await render()
    Stream.current.onopen?.()
    const field=shell.get('#draft')
    await field.setValue('中文 profile_code')
    expect(shell.text()).toContain('本地服务在线')
    expect(shell.find('[data-locale]').exists()).toBe(true)
    await shell.get('[data-locale]').trigger('click')
    expect(shell.text()).toContain('Models & roles')
    expect(shell.text()).toContain('石榴 α')
    expect(document.documentElement.lang).toBe('en')
    expect(localStorage.getItem('factorlab.studio.locale')).toBe('en')
    expect(shell.get('#draft').element).toBe(field.element)
    expect((field.element as HTMLInputElement).value).toBe('中文 profile_code')
    expect(Stream.connected).toBe(1)
    expect(command).not.toHaveBeenCalled()
    await shell.get('[data-locale]').trigger('click')
    expect(document.documentElement.lang).toBe('zh-CN')
  })
  it('opens searchable bilingual help in place and restores focus on Escape',async()=>{
    const {shell,router}=await render()
    await shell.get('#draft').setValue('draft α')
    const opener=shell.get('[data-help-center]')
    ;(opener.element as HTMLElement).focus()
    await opener.trigger('click')
    await flushPromises()
    expect(shell.find('[role="dialog"]').exists()).toBe(true)
    await shell.get('[data-doc-search]').setValue('  SLIPPage  ')
    await shell.get('[data-topic="costs"]').trigger('click')
    expect(shell.get('[data-doc-article]').text()).toContain('0.01%')
    await shell.get('[data-doc-search]').setValue('nonexistent<svg>')
    expect(shell.get('[role="dialog"]').text()).toContain('没有找到')
    await shell.get('[data-doc-search]').setValue('预算')
    await shell.get('[data-topic="budget"]').trigger('click')
    expect(shell.get('[data-doc-article]').text()).toContain('组合')
    document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))
    await nextTick();await flushPromises()
    expect(document.activeElement).toBe(opener.element)
    expect(router.currentRoute.value.fullPath).toBe('/research?new=1')
    expect((shell.get('#draft').element as HTMLInputElement).value).toBe('draft α')
    expect(command).not.toHaveBeenCalled()
    expect(Stream.connected).toBe(1)
  })
  it('restricts command search to navigation and articles and ignores IME',async()=>{
    const {shell,router}=await render()
    const press=(key:string,extras:KeyboardEventInit={})=>document.dispatchEvent(new KeyboardEvent('keydown',{key,bubbles:true,...extras}))
    press('k',{ctrlKey:true,isComposing:true});await nextTick()
    expect(shell.find('[role=dialog]').exists()).toBe(false)
    press('k',{metaKey:true});await flushPromises()
    const q=shell.get('[data-doc-search]')
    await q.setValue('budget')
    await q.trigger('keydown',{key:'Enter',isComposing:true})
    expect(shell.find('[data-doc-article]').exists()).toBe(false)
    await q.trigger('keydown',{key:'Enter'})
    expect(shell.get('[data-doc-article]').text()).toContain('预算')
    press('Escape');await flushPromises()
    press('k',{ctrlKey:true});await flushPromises()
    await shell.get('[data-doc-search]').setValue('data center')
    await shell.get('[data-page-link="/data"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/data')
    expect(command).not.toHaveBeenCalled()
  })
})

