// @vitest-environment jsdom
import {afterEach, beforeEach, expect, it, vi} from 'vitest'
import {flushPromises, mount, enableAutoUnmount} from '@vue/test-utils'
import {createPinia} from 'pinia'
import {createMemoryHistory, createRouter} from 'vue-router'
import {QueryClient, VueQueryPlugin} from '@tanstack/vue-query'
import App from './App.vue'
import Records from './Records.vue'
import {get} from './api'

vi.mock('./api', () => ({get:vi.fn(), command:vi.fn(), bootstrap:vi.fn()}))
enableAutoUnmount(afterEach)
class Events {
  static last:Events
  constructor(){ Events.last = this }
  onmessage?:(event:{data:string})=>void
  onopen?:()=>void
  close(){}
}
beforeEach(() => {
  vi.stubGlobal('EventSource',Events)
  vi.mocked(get).mockImplementation(async (url:string) => {
    if(url.endsWith('/options'))return {project:'demo'} as never
    return ['enable','default','defaults'].map((action,i)=>({
      seq:i,request_sha:"sha",command_id:'command-'+i,actor:'local',resource:'agents',action,object_id:'CODEX',at:'2026-12-26'
    })) as never
  })
})
afterEach(()=>{vi.resetAllMocks();vi.unstubAllGlobals()})

it('refreshes agent choices and active jobs when another tab changes agent settings',async()=>{
  const client=new QueryClient()
  const invalidate=vi.spyOn(client,'invalidateQueries')
  const router=createRouter({history:createMemoryHistory(),routes:[{path:'/',component:Records}]})
  await router.push('/')
  const wrapper=mount(App,{global:{plugins:[router,createPinia(),[VueQueryPlugin,{queryClient:client}]]}})
  await flushPromises()
  const events=Events.last
  events.onopen?.()
  await flushPromises()
  invalidate.mockClear()
  events.onmessage?.({data:'agents'})
  await flushPromises()
  expect(invalidate).toHaveBeenCalledWith({queryKey:['channels']})
  expect(invalidate).toHaveBeenCalledWith({queryKey:['jobs']})
  expect(invalidate).toHaveBeenCalledWith({queryKey:['preferences']})
  expect(wrapper.text()).toContain('智能体 · 启停')
  expect(wrapper.text()).toContain('智能体 · 默认智能体')
  expect(wrapper.text()).toContain('智能体 · 模型偏好')
  expect(wrapper.findAll('tbody a[href="/settings"]')).toHaveLength(3)
  invalidate.mockClear()
  events.onmessage?.({data:'team'})
  await flushPromises()
  expect(invalidate).toHaveBeenCalledWith({queryKey:['team']})
  expect(invalidate).toHaveBeenCalledWith({queryKey:['preferences']})
  events.onopen?.()
  await flushPromises()
  expect(invalidate).toHaveBeenCalledWith()
})
