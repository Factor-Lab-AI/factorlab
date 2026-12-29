// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { command, get, putPreference } from '../api'
import { setLocale } from '../studio/i18n'
import { emptyRoles } from './wizard/design'
import Page from './Page.vue'
import { createChatPreferenceController } from '../studio/preference-chat'
import { validContext } from './hypothesis'
import type { Layer } from './types'

vi.mock('../api',()=>({command:vi.fn(),get:vi.fn(),putPreference:vi.fn()}))
enableAutoUnmount(afterEach)
afterEach(()=>{ vi.resetAllMocks(); setLocale('zh-CN') })
const pin='a'.repeat(64), run='1'.repeat(64), draftId='2'.repeat(64), seal='b'.repeat(64)
const original={id:'drift',version:'1',params:{lookback:3},choices:{lookback:[3,5]}}
const model={provider:'LAB',mode:'command',model:'synth',effort:'',revision:pin}
const channels=[{...model,name:'合成模型',installed:true,auth:'ready',models:[{id:'synth',efforts:['low','high']}]}]
const task='按三日收盘收益生成因子，比较 3 和 5 两个窗口'
const preview=(layer:Layer='L2')=>({
  layer,draft_id:draftId,digest:seal,metric:'mean_rank_ic',input_sha256:pin,skill_sha256:pin,
  plugin:{id:'hyp_0011223344556677',version:'1.0+001122334455',params:{lookback:3,direction:1},choices:{lookback:[3,5]}},
  summary:'收盘收益',spec:{version:1,operator:'price_return',metric:'mean_rank_ic',
    params:{lookback:3,direction:1},choices:{lookback:[3,5]}},
})
const ready=()=>({ok:true,status:'ready',preview:preview()})
async function open(enabled=true) {
  const options={run_id:run,project:'local',project_id:'2'.repeat(32),framework:'0.1.0',fills:1,
    releases:{},catalog:{L2:[original],L3:[],L4:[]},hypothesis_generation:enabled}
  vi.mocked(get).mockImplementation(async (path:string)=>{
    const k=path.replace('/api/studio/','')
    if (k.startsWith('jobs/'))return null as never
    if(k.startsWith('hypotheses?layer='))return {layer:k.slice(-2),run_id:run,calls_enabled:enabled,
      plugins:[],skill:{name:k.endsWith('L2')?'factorlab-factors':k.endsWith('L3')?'factorlab-models':'factorlab-strategies',sha256:pin}} as never
    if(k==='channels')return channels as never
    if(k==='team')return emptyRoles() as never
    if(k==='options')return options as never
    if(k==='preferences')return {schema:1,project_id:'test',revision:pin,chat:{}} as never
    return [] as never
  })
  vi.mocked(putPreference).mockResolvedValue({ok:true,id:seal,selection:{...model,local:false}})
  const router=createRouter({history:createMemoryHistory(),routes:[{path:'/research',component:Page}]})
  await router.push('/research?new=1')
  const w=mount(Page,{global:{plugins:[router,[VueQueryPlugin,{queryClient:new QueryClient({defaultOptions:{queries:{retry:false,gcTime:Infinity}}})}]]}})
  await flushPromises()
  return {w,router}
}
it('does not accept another layer’s Skill for a generated design',()=>{
  const skills={L2:'factorlab-factors',L3:'factorlab-models',L4:'factorlab-strategies'}
  for(const layer of Object.keys(skills) as Layer[]) {
    for(const name of Object.values(skills)) {
      expect(validContext({layer,run_id:run,calls_enabled:true,skill:{name,sha256:pin}},layer,run))
        .toBe(name===skills[layer])
    }
  }
})
it('starts from the hypothesis without picking an existing plugin and registers only at explicit start',async()=>{
  const {w,router}=await open()
  expect(w.find('[data-hypothesis-designer]').exists()).toBe(true)
  expect(w.find('select[aria-label="研究插件"]').exists()).toBe(false)
  expect(command).not.toHaveBeenCalled()
  await w.get('#design-hypothesis').setValue(task)
  vi.mocked(command).mockResolvedValueOnce(ready())
  await w.get('[data-design-generate]').trigger('click')
  await flushPromises()
  expect(vi.mocked(command).mock.calls[0].slice(0,3)).toEqual(['hypotheses','generate',{
    run_id:run,layer:'L2',hypothesis:task,prior:'',model,max_calls:1,confirm_calls:true,
  }])
  expect(w.get('[data-design-preview]').text()).toContain(preview().plugin.id)
  expect(w.get('[data-design-preview]').text()).toContain('lookback')
  expect(w.get('[data-summary=plugin]').text()).toContain('hyp_')
  expect(w.get('[data-design-preview]').text()).not.toContain('drift')
  await w.get('form.study-form').trigger('submit')
  expect(command).toHaveBeenCalledTimes(1)
  const confirm=w.get('.start-confirm')
  expect(confirm.text()).toContain('登记')
  expect(confirm.text()).toContain('2')
  await confirm.get('.confirm-actions button').trigger('click')
  expect(w.find('.start-confirm').exists()).toBe(false)
  await w.get('form.study-form').trigger('submit')
  vi.mocked(command).mockResolvedValueOnce({ok:true,run_id:'new-study'})
  await w.get('.confirm-actions .primary').trigger('click')
  await flushPromises()
  const [resource,action,payload]=vi.mocked(command).mock.calls[1]
  expect([resource,action]).toEqual(['hypotheses','start'])
  expect(payload).toMatchObject({run_id:run,confirm:true,digest:seal,draft_id:draftId,
    config:{budget:2,iterations:2,params:{plugin:preview().plugin.id},design:{hypothesis:task,roles:emptyRoles()}}})
  expect((payload as {config:object}).config).not.toHaveProperty('confirm_calls')
  expect(router.currentRoute.value.query.id).toBe('new-study')
})
it('binds revisions to their draft, dismisses stale confirmation, rejects malformed output and supports manual mode',async()=>{
  const {w}=await open()
  const input=w.get('#design-hypothesis')
  await input.setValue(task)
  vi.mocked(command).mockResolvedValueOnce(ready())
  await input.trigger('keydown',{key:'Enter',isComposing:true})
  await input.trigger('keydown',{key:'Enter',repeat:true})
  expect(command).not.toHaveBeenCalled()
  await input.trigger('keydown',{key:'Enter'})
  await flushPromises()
  await w.get('form').trigger('submit')
  expect(w.find('.start-confirm').exists()).toBe(true)
  await input.setValue('改成默认 5 日窗口')
  expect(w.find('.start-confirm').exists()).toBe(false)
  expect(w.find('[data-design-preview]').exists()).toBe(false)
  vi.mocked(command).mockResolvedValueOnce({ok:true,status:'ready',preview:{...preview(),layer:'L3'}})
  await w.get('[data-design-generate]').trigger('click')
  await flushPromises()
  expect(vi.mocked(command).mock.calls[1][2]).toMatchObject({prior:draftId})
  expect(w.get('[data-design-error]').text()).toContain('INVALID_RESPONSE')
  expect(w.find('[data-design-preview]').exists()).toBe(false)
  await w.get('[data-plugin-mode=manual]').trigger('click')
  expect(w.get('select[aria-label="研究插件"]').text()).toContain('drift')
  expect(command).toHaveBeenCalledTimes(2)
})
it('allows cancellation, discards late results and does not need a previously registered plugin in that layer',async()=>{
  const {w}=await open()
  await w.get('select[aria-label="研究层级"]').setValue('L3')
  await flushPromises()
  const message='预测未来开盘收益，拟合各训练折标签的均值'
  await w.get('#design-hypothesis').setValue(message)
  let finish!:(value:unknown)=>void
  vi.mocked(command).mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve})).mockResolvedValueOnce({ok:true,status:'cancelled'})
  await w.get('[data-design-generate]').trigger('click')
  expect(vi.mocked(command).mock.calls[0][2]).toMatchObject({layer:'L3',hypothesis:message})
  await w.get('[data-design-stop]').trigger('click')
  finish({ok:true,status:'ready',preview:preview('L3')})
  await flushPromises()
  expect(vi.mocked(command).mock.calls[1][2]).toEqual({run_id:run,target:vi.mocked(command).mock.calls[0][3]})
  expect(w.find('[data-design-preview]').exists()).toBe(false)
  expect((w.get('#design-hypothesis').element as HTMLTextAreaElement).value).toBe(message)
})
it('keeps manual research usable in the demo and never invokes a model on open or language switch',async()=>{
  const {w}=await open(false)
  expect(w.get('[data-plugin-mode=generate]').attributes('disabled')).toBeDefined()
  expect(w.get('select[aria-label="研究插件"]').text()).toContain('drift')
  setLocale('en')
  await flushPromises()
  expect(w.get('[data-plugin-mode=manual]').text()).toContain('Existing')
  expect(command).not.toHaveBeenCalled()
})

it('resizes only the suggested plan on pinning, without overwriting a hand-edited budget',async()=>{
  const {w}=await open()
  await w.get('#design-hypothesis').setValue(task)
  vi.mocked(command).mockResolvedValueOnce(ready())
  await w.get('[data-design-generate]').trigger('click')
  await flushPromises()
  const budget=w.get('input[aria-label="总试验预算"]')
  const rounds=w.get('input[aria-label="每代轮数"]')
  const fixed=w.get('select[aria-label="lookback"]')
  const values=()=>[rounds,budget].map(n=>(n.element as HTMLInputElement).value)
  expect(values()).toEqual(['2','2'])
  await fixed.setValue('5')
  expect(values()).toEqual(['1','1'])
  await fixed.setValue('')
  expect(values()).toEqual(['2','2'])
  await budget.setValue(1)
  await fixed.setValue('3')
  expect(values()).toEqual(['2','1'])
})

it('keeps the earlier definition inspectable and uses the new one for a revision',async()=>{
  const {w}=await open()
  const field=w.get('#design-hypothesis')
  await field.setValue(task)
  vi.mocked(command).mockResolvedValueOnce(ready())
  await w.get('[data-design-generate]').trigger('click')
  await flushPromises()
  const revision=ready()
  revision.preview.plugin.id='hyp_abcdabcdabcdabcd'
  revision.preview.plugin.version='1.0+abcdabcdabcd'
  revision.preview.plugin.params.lookback=5
  revision.preview.spec.params.lookback=5
  revision.preview.draft_id='f'.repeat(64)
  await field.setValue('默认窗口改为 5')
  vi.mocked(command).mockResolvedValueOnce(revision)
  await w.get('[data-design-generate]').trigger('click')
  await flushPromises()
  expect(w.get('[data-design-preview]').text()).toContain(revision.preview.plugin.id)
  const old=w.get('[data-design-history="'+preview().plugin.id+'"]')
  expect(JSON.parse(old.get('pre').text())).toEqual(preview().spec)
  expect(old.find('button').exists()).toBe(false)
})

it('targets the actual idempotent invocation on cancellation after a lost receipt',async()=>{
  const {w}=await open()
  await w.get('#design-hypothesis').setValue(task)
  vi.mocked(command).mockImplementationOnce((_r,_a,_p,_id,actual)=>{
    actual?.('original-request-id')
    return new Promise(()=>{})
  }).mockResolvedValueOnce({ok:true,status:'cancelled'})
  await w.get('[data-design-generate]').trigger('click')
  await w.get('[data-design-stop]').trigger('click')
  expect(vi.mocked(command).mock.calls[1][2]).toEqual({run_id:run,target:'original-request-id'})
})

it('waits for the previous editor to finish its L2 selection before reading it in the designer',async()=>{
  let ack!:(value:unknown)=>void
  const prev=createChatPreferenceController('L2',{
    load:async()=>null,
    put:()=>new Promise(resolve=>{ack=resolve}),
  })
  prev.apply({schema:1,project_id:'test',revision:pin,chat:{}},[],()=>null)
  prev.pick({...model,local:false})
  prev.dispose()
  const {w}=await open()
  expect(get).not.toHaveBeenCalledWith('/api/studio/preferences')
  expect(w.get('[data-design-generate]').attributes('disabled')).toBeDefined()
  ack({id:'new-revision'})
  await flushPromises()
  expect(get).toHaveBeenCalledWith('/api/studio/preferences')
  expect(command).not.toHaveBeenCalled()
})
