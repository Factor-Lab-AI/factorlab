// @vitest-environment jsdom
import {ref} from 'vue'
import {afterEach, expect, it, vi} from 'vitest'
import {enableAutoUnmount, flushPromises, mount} from '@vue/test-utils'
import JobForm from './JobForm.vue'
import {command,get} from '../api'
import {defaultConfig} from './logic'
import {defaultExploreDesign} from './wizard/design'

vi.mock('../api',()=>({get:vi.fn(),command:vi.fn()}))
enableAutoUnmount(afterEach)
afterEach(()=>vi.resetAllMocks())
const profile={id:'configured',provider:'CODEX',mode:'cli',name:'内置配置',model:'selected',effort:'high',revision:'r'}
const row=(enabled:boolean)=>({provider:'CODEX',name:'Codex',mode:'cli',revision:'r',installed:true,
  models:[{id:'selected',efforts:['high']}],
  agent:{command:'codex',supported:true,enabled,source:'path',catalog:'host',preferred:false,is_default:enabled,
    calls_enabled:true,stale:false,model:'selected',effort:'high',config_revision:'abc'}})
const initial={...defaultConfig(),name:'一次研究',params:{plugin:'p'},design:defaultExploreDesign()}
const options={project:'studio',project_id:'demo',run_id:'r',framework:'1',fills:28,releases:{},
  catalog:{L2:[{id:'p',version:'1',params:{lookback:1},choices:{lookback:[1,2,3]}}],L3:[],L4:[]}}

async function mounted(load:()=>unknown) {
  const agentRevision=ref(0)
  vi.mocked(get).mockImplementation(async(url:string)=>{
    if (url.endsWith('/channels'))return await load() as never
    if (url.endsWith('/team'))return {lead:'configured',researcher:'',engineer:'',reviewer:'',analyst:''} as never
    return [] as never
  })
  const wrapper=mount(JobForm,{global:{provide:{agentRevision}},props:{
    initial:initial as never,options:options as never,profiles:[profile] as never,
    source:'new',optionsError:null,startBusy:false,templateBusy:false,notice:null,error:null
  }})
  await flushPromises()
  return {wrapper,agentRevision,lead:wrapper.get('#role-lead')}
}

it('invalidates a pending start and trial when a second tab disables the agent',async()=>{
  let enabled=true
  const {wrapper,agentRevision,lead}=await mounted(()=>[row(enabled)])
  const submit=async()=>{await wrapper.get('form').trigger('submit');await flushPromises()}
  const trial=()=>wrapper.findAll('.role-field')[0].findAll('button').find(b=>b.text().trim()==='真实试调')!
  await submit()
  expect(wrapper.find('.start-confirm').exists()).toBe(true)
  await trial().trigger('click')
  expect(wrapper.text()).toContain('确认试调')
  enabled=false
  agentRevision.value++
  await flushPromises()
  expect(wrapper.find('.start-confirm').exists()).toBe(false)
  expect(wrapper.text()).not.toContain('确认试调')
  expect(trial().attributes('disabled')).toBeDefined()
  expect(wrapper.get('#role-lead option[value="configured"]').attributes('disabled')).toBeDefined()
  expect((lead.element as HTMLSelectElement).value).toBe('configured')
  expect(wrapper.text()).toContain('停用')
  await submit()
  expect(wrapper.find('.start-confirm').exists()).toBe(false)
  expect(command).not.toHaveBeenCalled()
  await lead.setValue('manual')
  await submit()
  expect(wrapper.emitted('submit')?.length).toBe(1)
})

it('discards a late enabled result after a newer agent revision',async()=>{
  let resolve!:(rows:unknown[])=>void
  let counter=0
  const first=new Promise<unknown[]>(done=>{resolve=done})
  const {wrapper,agentRevision}=await mounted(()=>++counter===1?first:[row(false)])
  agentRevision.value++
  await flushPromises()
  resolve([row(true)])
  await flushPromises()
  expect(counter).toBe(2)
  expect(wrapper.text()).toContain('停用')
  expect(command).not.toHaveBeenCalled()
})


it('does not accept an automatic start while a replayed catalog update is still pending', async () => {
  let resolve!: (rows: unknown[]) => void
  const pending = new Promise<unknown[]>(done => { resolve = done })
  let next = false
  const {wrapper,agentRevision,lead} = await mounted(() => next ? pending : [row(true)])
  const start = wrapper.get('button[type="submit"]')
  expect(start.attributes('disabled')).toBeUndefined()
  next = true
  agentRevision.value++
  await flushPromises()
  expect(start.attributes('disabled')).toBeDefined()
  expect(wrapper.text()).toContain('核对模型通道')
  await lead.setValue('manual')
  expect(start.attributes('disabled')).toBeUndefined()
  await lead.setValue('configured')
  expect(start.attributes('disabled')).toBeDefined()
  resolve([row(true)])
  await flushPromises()
  expect(start.attributes('disabled')).toBeUndefined()
  expect(wrapper.find('.start-confirm').exists()).toBe(false)
  await wrapper.get('form').trigger('submit')
  expect(wrapper.find('.start-confirm').exists()).toBe(true)
  expect(wrapper.emitted('submit')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()
})
