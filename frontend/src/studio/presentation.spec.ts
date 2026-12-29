// @vitest-environment jsdom
import { afterEach, it, expect, vi } from 'vitest'
import { flushPromises, mount, enableAutoUnmount } from '@vue/test-utils'
import { createRouter, createMemoryHistory } from 'vue-router'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { command, get } from '../api'
import { CommandNotice } from '../command-notice'
import { setLocale } from './i18n'
import { agentIssueEn } from '../team/i18n-text'
import { profileDisplay, versionNames } from '../research/wizard/studio21'
import ProfileList from '../team/ProfileList.vue'
import Settings from '../Settings.vue'
import Research from '../research/Page.vue'
import Books from '../books/Page.vue'

vi.mock('../api',()=>({command:vi.fn(),get:vi.fn()}))
enableAutoUnmount(afterEach)
afterEach(()=>{setLocale('zh-CN');vi.resetAllMocks()})
const profile={id:'q',provider:'LOCAL',mode:'compatible',name:'已停用 β',model:'demo-small',effort:'low'}

it('translates built-in channel states without changing custom text',()=>{
  for(const raw of ['通道未检测到','通道不支持安全调用','通道已停用','通道暂无可用模型','模型不在当前目录中','强度不在模型支持列表中']){
    expect(agentIssueEn(raw)).not.toMatch(/[\u4e00-\u9fff]/)
  }
  expect(agentIssueEn('project-key 未开放')).toBe('project-key 未开放')
  expect(agentIssueEn('toString')).toBe('toString')
})
it('preserves display names but translates the reserved agent marker',()=>{
  const item={...profile,model:'@agent-default',effort:'',mode:'cli'}
  expect(profileDisplay(item).summary).toContain('智能体默认')
  setLocale('en')
  expect(profileDisplay(item).name).toBe('已停用 β')
  expect(profileDisplay(item).summary).toMatch(/Agent default/i)
  expect(profileDisplay(item).summary).not.toMatch(/[\u4e00-\u9fff]/)
  expect(versionNames([{name:'CLI @agent-default',id:'a'}]).get('a')).toContain('Agent default')
})
it('re-renders an uncertain static check without a second command',async()=>{
  vi.mocked(command).mockRejectedValueOnce(new CommandNotice('unknown',503))
  const view=mount(ProfileList,{props:{profiles:[profile]}})
  await view.findAll('button').find(b=>b.text()==='静态检查')!.trigger('click')
  await flushPromises()
  expect(view.text()).toContain('结果尚未确认')
  setLocale('en');await flushPromises()
  expect(view.text()).toContain('activity log')
  expect(view.text()).toContain('已停用 β')
  expect(command).toHaveBeenCalledTimes(1)
})
const plan={strategy:'demo',strategy_sha:'f'.repeat(64),start:'2025-01-06T00:00:00Z',end_excl:'2025-01-09T00:00:00Z',symbols:['A'],benchmark:'A',fee_bps:2,slippage_bps:3,initial_cash:1000}
it.each([
  ['/settings',Settings,'form.handoff-form'],
  ['/research?new=1',Research,'form.study-form'],
  ['/books?new=1',Books,'form.form-panel'],
] as const)('keeps a lost receipt in the current UI language on %s',async(path,component,form)=>{
  const fixtures:Record<string,unknown>={plans:[plan],team:{lead:'',researcher:'',engineer:'',reviewer:'',analyst:''},
    options:{project:'test',run_id:'1'.repeat(64),catalog:{L2:[{id:'drift',version:'1',params:{window:3},choices:{window:[3]}}],L3:[],L4:[]}}}
  vi.mocked(get).mockImplementation(async p=>(fixtures[p.split('/').at(-1)!]??[]) as never)
  vi.mocked(command).mockRejectedValueOnce(new CommandNotice('unknown',503))
  const router=createRouter({history:createMemoryHistory(),routes:['/research','/settings','/books'].map(p=>({path:p,component}))})
  await router.push(path)
  const queryClient=new QueryClient({defaultOptions:{queries:{retry:false}}})
  const view=mount(component as typeof Research,{global:{plugins:[router,[VueQueryPlugin,{queryClient}]]}})
  await flushPromises();await flushPromises()
  await view.get(form).get('input').setValue('User π')
  await view.get(form).trigger('submit')
  await flushPromises()
  expect(view.text()).toContain('结果尚未确认')
  setLocale('en');await flushPromises()
  expect(view.text()).toContain('activity log')
  expect(view.text()).toContain('503')
  expect(command).toHaveBeenCalledTimes(1)
})

it('uses one role name in settings, research and stage review',async()=>{
  const {roleLabelEn}=await import('../team/i18n-text')
  const {roleTitle}=await import('../research/wizard/design')
  const stage=await import('../research/outcome/model')
  setLocale('en')
  for(const key of ['lead','researcher','engineer','reviewer','analyst'] as const) {
    expect(roleTitle(key)).toBe(roleLabelEn(key))
    expect(stage.roleLabel(key)).toBe(roleLabelEn(key))
  }
})
