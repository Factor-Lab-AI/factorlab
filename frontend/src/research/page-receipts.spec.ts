// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { command, get } from '../api'
import Page from './Page.vue'
import { defaultConfig } from './logic'
import { defaultExploreDesign } from './wizard/design'

vi.mock('../api', () => ({ command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => vi.resetAllMocks())

async function openPage(path='/research') {
  const profile={id:'named',name:'共享模型',provider:'LAB',mode:'command',model:'local',effort:'low'}
  const design=defaultExploreDesign()
  design.roles.researcher=profile.id
  const config={...defaultConfig(),name:'运行甲',params:{plugin:'slope'},design}
  const job={name:config.name,run_id:'job-a',state:'waiting',revision:4,completed:0,
    config,trials:[],handoff:null,model_profiles:[profile]}
  const data:Record<string,unknown>={
    jobs:[job], 'jobs/job-a': job, 'jobs/new-task':{...job,run_id:'new-task'},
    templates:[{name:'同名',id:'t1',config},{name:'同名',id:'t2',config}],
    options:{project:'test',run_id:'a'.repeat(64),catalog:{L2:[{id:'slope',version:'v1',params:{lookback:3},choices:{lookback:[3,8]}}]}},
    profiles:[profile], team:design.roles, teams:[], channels:[],
  }
  vi.mocked(get).mockImplementation(async url => {
    const value=data[url.replace('/api/studio/','')]
    if (value instanceof Error) throw value
    return value
  })
  const router=createRouter({history:createMemoryHistory(),routes:[{path:'/research',component:Page}]})
  await router.push(path)
  await router.isReady()
  const client=new QueryClient({defaultOptions:{queries:{retry:false,gcTime:Infinity}}})
  const view=mount(Page,{global:{plugins:[router,[VueQueryPlugin,{queryClient:client}]]}})
  const settle=async()=>{await flushPromises();await flushPromises()}
  await settle()
  const click=async (text:string,index=0) => {
    const button=view.findAll('button').filter(b=>b.text().trim()===text)[index]
    expect(button,'找不到操作 '+text).toBeDefined()
    await button.trigger('click')
    await settle()
  }
  return {view,click,data,settle,client,router,job}
}

it('does not redirect an edited form when a different model job finishes starting', async () => {
  const {view,click,router,settle}=await openPage()
  let release!:(receipt:unknown)=>void
  vi.mocked(command).mockImplementationOnce(()=>new Promise(resolve=>{release=resolve}))
  await click('套用模板',1)
  expect(router.currentRoute.value.query.template).toBe('t2')
  await view.get('form').trigger('submit')
  await click('确认启动')
  expect(command).toHaveBeenCalledTimes(1)
  await click('返回列表')
  await click('新建 RSI 研究')
  await view.get('input[aria-label="任务名称"]').setValue('正在编辑的计划')
  release({ok:true,run_id:'new-task'})
  await settle()
  expect(router.currentRoute.value.query).toEqual({new:'1'})
  expect((view.get('input[aria-label="任务名称"]').element as HTMLInputElement).value).toBe('正在编辑的计划')
  expect(view.find('.start-confirm').exists()).toBe(false)
  expect(command).toHaveBeenCalledTimes(1)
})

it('never puts a previous template receipt on a clone or a newly opened copy', async () => {
  const {view,click,settle,router}=await openPage()
  await click('运行甲')
  await click('克隆')
  const original=router.currentRoute.value.fullPath
  let release!:(receipt:unknown)=>void
  vi.mocked(command).mockImplementationOnce(()=>new Promise(resolve=>{release=resolve}))
  await view.get('button[aria-label="保存模板"]').trigger('click')
  await click('返回列表')
  await click('运行甲')
  await click('克隆')
  expect(router.currentRoute.value.fullPath).toBe(original)
  release({ok:true,id:'old-version'})
  await settle()
  expect(view.text()).not.toContain('已保存')
  vi.mocked(command).mockResolvedValueOnce({ok:true,id:'test-version'})
  await view.get('button[aria-label="保存模板"]').trigger('click')
  await settle()
  expect(view.text()).toContain('版本 test-versi')
  expect(command).toHaveBeenCalledTimes(2)
  for(const call of vi.mocked(command).mock.calls) expect(JSON.stringify(call[2])).not.toContain('confirm_calls')
})

it('discards stale execution errors but retains controls and refreshes the actual task',async()=>{
  const {view,click,job,settle,data}=await openPage()
  let reject!:(err:Error)=>void
  vi.mocked(command).mockImplementationOnce(()=>new Promise((_,fail)=>{reject=fail}))
  await click('暂停')
  expect(command).toHaveBeenLastCalledWith('jobs','pause',{run_id:'job-a',expected_revision:4},expect.any(String))
  await click('运行甲')
  reject(new Error('已离开的操作'))
  await settle()
  expect(view.text()).not.toContain('已离开的操作')
  await click('返回列表')
  vi.mocked(command).mockResolvedValueOnce({ok:true})
  data.jobs=[{...job,state:'paused',revision:5}]
  await click('暂停')
  await click('继续')
  expect(command).toHaveBeenLastCalledWith('jobs','resume',{run_id:'job-a',expected_revision:5},expect.any(String))
  await click('停止')
  await click('取消')
  await click('停止')
  await click('确认停止')
  expect(command).toHaveBeenLastCalledWith('jobs','stop',{run_id:'job-a',expected_revision:5},expect.any(String))
})
