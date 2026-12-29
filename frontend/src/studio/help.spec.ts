// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { defineComponent, ref } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { mount, enableAutoUnmount, flushPromises } from '@vue/test-utils'
import WorkspaceShell from './WorkspaceShell.vue'
import HelpContent from './HelpContent.vue'
import GuideButton from './GuideButton.vue'
import QuickGuide from './QuickGuide.vue'
import { setLocale } from './i18n'
import { closeHelp, currentTopic, normalizeTopic, openHelp, topics } from './guide'
import { articles } from './articles'
import { searchPages, searchTopics } from './navigation'

enableAutoUnmount(afterEach)
afterEach(()=>{closeHelp();setLocale('zh-CN');vi.restoreAllMocks()})
const Editor=defineComponent({
  components:{QuickGuide,GuideButton},
  setup(){return { topic:ref('roles'),draft:ref('abc 原样') }},
  template:'<div><button id="plan" @click="topic = \'budget\'">step</button><section data-guide-target="budget"><input id="cap" v-model="draft"></section><QuickGuide :topic="topic"/><GuideButton :topic="topic"/></div>'
})
async function open(path='/research?new=1') {
  const router=createRouter({history:createMemoryHistory(),routes:['/','/research','/settings','/books','/records','/data','/help']
    .map(url=>({path:url,component:url==='/help'?HelpContent:Editor}))})
  await router.push(path)
  const wrapper=mount(WorkspaceShell,{props:{project:'QA 渠道',live:true},slots:{default:'<RouterView/>'},attachTo:document.body,
    global:{plugins:[router]}})
  await flushPromises()
  return {wrapper,router}
}
function key(key:string,target:HTMLElement|Document=document) {
  target.dispatchEvent(new KeyboardEvent('keydown',{bubbles:true,key}))
}

it('opens the guide for the active configuration step and can change language inside it',async()=>{
  const {wrapper}=await open()
  await wrapper.get('#plan').trigger('click')
  await wrapper.get('.page-help').trigger('click')
  expect(wrapper.find('dialog [data-doc-article="budget"]').exists()).toBe(true)
  await wrapper.get('[data-help-language]').trigger('click')
  expect(wrapper.get('dialog').text()).toContain('trial budget')
  await wrapper.get('[data-full-guide]').trigger('click')
  expect(wrapper.get('[data-topic="budget"]').attributes('aria-current')).toBe('page')
  await wrapper.get('[data-guide-locate]').trigger('click')
  await flushPromises()
  expect(document.activeElement).toBe(wrapper.get('#cap').element)
  expect((wrapper.get('#cap').element as HTMLInputElement).value).toBe('abc 原样')
  key('?',document.activeElement as HTMLElement)
  await flushPromises()
  expect(wrapper.find('[role=dialog]').exists()).toBe(false)
  key('?')
  await flushPromises()
  expect(wrapper.find('dialog [data-doc-article="budget"]').exists()).toBe(true)
})

it('provides related articles, keyboard results and clear-search recovery',async()=>{
  const {wrapper}=await open('/settings')
  await wrapper.get('.quick-guide [data-open-guide]').trigger('click')
  await wrapper.get('.doc-related button').trigger('click')
  expect(wrapper.get('dialog [data-doc-article]').attributes('data-doc-article')).toBe('models')
  await wrapper.get('[data-full-guide]').trigger('click')
  const input=wrapper.get('[data-doc-search]')
  await input.setValue('no matches <script>')
  await wrapper.get('.docs-none button').trigger('click')
  expect(input.element).toBe(document.activeElement)
  await input.trigger('keydown',{key:'ArrowDown'})
  expect(document.activeElement).toBe(wrapper.get('[data-topic="start"]').element)
  key('ArrowUp',document.activeElement as HTMLElement)
  expect(document.activeElement).toBe(input.element)
  await input.trigger('keydown',{key:'ArrowUp'})
  expect(document.activeElement).toBe(wrapper.findAll('[data-topic]').at(-1)?.element)
  key('Escape')
  await flushPromises()
  expect(wrapper.find('[role=dialog]').exists()).toBe(false)
  openHelp('search');await flushPromises()
  await wrapper.get('[data-page-link="/help"]').trigger('click')
  expect(wrapper.find('.docs-library').exists()).toBe(true)
})

it('supports direct deep links without interpreting an untrusted topic as markup',async()=>{
  const {wrapper,router}=await open('/help?topic=costs')
  expect(wrapper.get('main [data-doc-article]').text()).toContain('0.01%')
  await wrapper.get('[data-topic="agents"]').trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.query.topic).toBe('agents')
  await wrapper.get('.doc-actions button').trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.path).toBe('/settings')
  await router.push('/help?topic=__proto__')
  await flushPromises()
  expect(wrapper.get('[data-doc-article]').attributes('data-doc-article')).toBe('start')
  await wrapper.get('.nav-mobile').trigger('click')
  expect(wrapper.classes()).toContain('menu-open')
  await wrapper.get('.menu-shade').trigger('click')
  expect(wrapper.classes()).not.toContain('menu-open')
  await wrapper.get('.nav-desktop').trigger('click')
  expect(wrapper.classes()).toContain('rail-small')
})
it('indexes both languages, honors raw codes, and covers every guide',()=>{
  for (const id of topics) {
    for (const title of articles[id].title) expect(searchTopics(title)).toContain(id)
    expect(articles[id].related.every(key=>topics.includes(key))).toBe(true)
    expect(articles[id].steps.length).toBeGreaterThanOrEqual(3)
  }
  expect(searchPages('DATA   center').map(p=>p.path)).toEqual(['/data'])
  expect(searchTopics(' MODEL_CALLS_DISABLED ')).toContain('agents')
  expect(searchTopics('滑点')[0]).toBe('costs')
  expect(normalizeTopic(['books'])).toBe('start')
  expect(currentTopic('/settings',{})).toBe('models')
  expect(currentTopic('/research',{id:'run'})).toBe('handoff')
  expect(currentTopic('/help',{topic:'records'})).toBe('records')
})

it('reveals a hidden section before scrolling and never runs an action to focus it',async()=>{
  const { wrapper }=await open()
  const target=wrapper.get('[data-guide-target="budget"]').element as HTMLElement
  target.style.display='none'
  const received=vi.fn(()=>{target.style.display=''})
  target.addEventListener('studio-reveal',received)
  openHelp('guide','budget')
  await flushPromises()
  await wrapper.get('[data-guide-locate]').trigger('click')
  await flushPromises()
  expect(received).toHaveBeenCalledTimes(1)
  expect(target.style.display).toBe('')
  expect(document.activeElement).toBe(wrapper.get('#cap').element)
})

