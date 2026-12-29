// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import Home from '../Home.vue'
import Catalog from '../Catalog.vue'
import Records from '../Records.vue'
import { get } from '../api'
import { setLocale } from './i18n'

vi.mock('../api',()=>({get:vi.fn()}))
vi.mock('element-plus/es/components/pagination/style/css',()=>({}))
enableAutoUnmount(afterEach)
const options={
 project:'Demo δ',run_id:'a'.repeat(64),framework:'test',catalog:{L2:[{id:'原始',version:'v4'}],L3:[],L4:[]},
 releases:{'dataset/d/1':'aaa','simulation/s/2':'bbb'}, fills:4
}
const releases=[
 {name:'pinned',kind:'dataset',version:'v1',tables:['bars','sessions'],release_sha256:'aaa'},
 {name:'sim',kind:'simulation',version:'v2',tables:['nav','fill'],release_sha256:'bbb'}
]
let curve:number[], peer:unknown, logs:Record<string,unknown>[]
const day=(index:number)=>'2025-03-'+String(index+1).padStart(2,'0')+'T13:30:00Z'
function benchmark(series:number[]) {
 return JSON.stringify({benchmark:'B',events:series.map((v,i)=>({at:day(i),benchmark:v}))})
}
beforeEach(()=>{
 setLocale('zh-CN')
 curve=[100,120,90,110];peer=benchmark([20,24,19,21])
 logs=[{seq:1,actor:'operator',action:'start',resource:'jobs',object_id:'研究-1',command_id:'cmd-x',request_sha:'x'.repeat(64),at:day(0)},
 {seq:2,actor:'owner',action:'save',resource:'profiles',object_id:'a',command_id:'cmd-m',request_sha:'y'.repeat(64),at:day(1)}]
 vi.mocked(get).mockReset().mockImplementation(async path=>{
   const u=new URL(path,'https://fixture.invalid')
   const q=u.searchParams
   if(u.pathname.endsWith('/options'))return options as never
   if(u.pathname.endsWith('/records'))return logs as never
   if(u.pathname.endsWith('/artifacts'))return {items:releases} as never
   if(u.pathname.endsWith('/detail'))return {artifact:{inputs:q.get('release_sha256')==='bbb'?[releases[0]]:[]}} as never
   if(u.pathname.endsWith('/jobs'))return [{state:'waiting',run_id:'r1',name:'原始名称',config:{layer:'L2',budget:3,candidates:3,generations:1,iterations:1},completed:1,created_at:day(0)}] as never
   if(!u.pathname.endsWith('/table'))return [] as never
   switch(q.get('table')){
     case 'nav':{
       const all=curve.map((nav,i)=>({at:day(i),nav,seq:i})).reverse()
       const offset=(Number(q.get('page')||1)-1)*3
       return {items:all.slice(offset,offset+3),total:all.length} as never
     }
     case 'replay':return {items:[{request:peer}],total:1} as never
     default:return {columns:['sid','raw'],items:[{sid:'x',raw:'数据内容'},{sid:'Y',raw:'nope'}],total:2} as never
   }
 })
})
afterEach(()=>setLocale('zh-CN'))
async function mountView(component:typeof Home|typeof Catalog|typeof Records,initial='/'){
 const router=createRouter({history:createMemoryHistory(),routes:['/','/research','/data','/settings','/records','/books'].map(path=>({path,component:Home}))})
 await router.push(initial)
 const client=new QueryClient({defaultOptions:{queries:{retry:false,gcTime:Infinity}}})
 const view=mount(component,{attachTo:document.body,global:{plugins:[router,[VueQueryPlugin,{queryClient:client}]]}})
 await flushPromises();await flushPromises()
 return {view,router,client}
}
it('pairs exact archive observations across pages and computes signed drawdown from the high',async()=>{
 const {view}=await mountView(Home)
 expect(view.text()).toContain('10.00%')
 expect(view.text()).toContain('-25.00%')
 expect(view.text()).toContain('+5.00%')
 expect(view.get('a[href="/research?state=waiting"]').text()).toContain('交接')
 expect(view.find('[data-replay-plot]').exists()).toBe(true)
 expect(view.get('a[href="/data?release=bbb"]').text()).toContain('sim')
 const tableQueries=vi.mocked(get).mock.calls.filter(([p])=>p.includes('/table?'))
 expect(tableQueries.every(([p])=>p.includes('release_sha256=bbb'))).toBe(true)
 const plot=view.get('[data-replay-plot]')
 await plot.trigger('keydown',{key:'Home'})
 expect(plot.attributes('aria-valuenow')).toBe('1')
 await plot.trigger('keydown',{key:'ArrowRight'})
 expect(plot.attributes('aria-valuetext')).toContain('20.00%')
 await plot.trigger('keydown',{key:'End'})
 expect(plot.attributes('aria-valuenow')).toBe('4')
 await plot.trigger('keydown',{key:'ArrowLeft'})
 expect(plot.attributes('aria-valuetext')).toContain('-10.00%')
 await view.get('[data-benchmark]').trigger('click')
 expect(view.find('[data-peer-line]').exists()).toBe(false)
 setLocale('en');await flushPromises()
 expect(view.text()).toContain('Max drawdown')
 expect(view.text()).toContain('原始名称')
 expect(view.text()).not.toContain('待交接')
})
it('rebases the last ten observations independently and omits a missing benchmark',async()=>{
 curve=[50,90,100,105,95,95,96,110,108,114,100,119]
 peer=benchmark([50,90,120,100])
 const {view}=await mountView(Home)
 expect(view.text()).toContain('138.00%')
 await view.get('[data-range="10"]').trigger('click')
 expect(view.text()).toContain('19.00%')
 expect(view.find('[data-peer-line]').exists()).toBe(false)
 expect(view.text()).toContain('基准')
 await view.get('[data-expand-chart]').trigger('click')
 expect(view.find('dialog[open]').exists()).toBe(true)
 await view.get('[data-close-chart]').trigger('click')
 expect(view.find('dialog[open]').exists()).toBe(false)
})
it.each([{nav:[]},{nav:[0,2]},{nav:[1,Infinity]}])('does not draw invalid NAV data $nav',async ({nav})=>{
 curve=nav
 const {view}=await mountView(Home)
 expect(view.find('[data-replay-plot]').exists()).toBe(false)
 expect(view.text()).toContain('暂无有效净值')
})
it('opens the requested release, filters current rows, and preserves raw payloads',async()=>{
 const {view}=await mountView(Catalog,'/data?release=bbb')
 expect(view.get('select[aria-label="版本"]').element).toHaveProperty('value','bbb')
 await view.get('[data-release="aaa"]').trigger('click')
 await flushPromises()
 expect(view.text()).toContain('pinned')
 setLocale('en');await flushPromises()
 await view.get('[data-row-filter]').setValue('X')
 expect(view.text()).toContain('数据内容')
 expect(view.text()).not.toContain('nope')
 expect(view.text()).toContain('Data center')
 await view.get('[data-row-filter]').setValue('no-matches')
  expect(view.text()).toContain('No matching')
})
it('updates release selection on tap without leaving a stale focus ring on the previous card',async()=>{
  const {view}=await mountView(Catalog,'/data?release=bbb')
  const cards=view.findAll('.release-card')
  ;(cards[1].element as HTMLElement).focus()
  expect(document.activeElement).toBe(cards[1].element)
  await cards[0].trigger('click')
  await flushPromises()
  expect(document.activeElement).not.toBe(cards[1].element)
  expect(view.get('select[aria-label="版本"]').element).toHaveProperty('value','aaa')
  expect(cards[0].classes()).toContain('on')
})
it('filters receipts by command or resource and retains the original object id',async()=>{
 const {view}=await mountView(Records)
 await view.get('[data-log-filter]').setValue('CMD-X')
 expect(view.findAll('tbody tr')).toHaveLength(1)
 setLocale('en');await flushPromises()
 expect(view.get('tbody').text()).toContain('研究-1')
 expect(view.get('tbody').text()).toContain('Start')
 await view.get('[data-log-filter]').setValue('')
 await view.get('[data-log-kind="settings"]').trigger('click')
 expect(view.findAll('tbody tr')).toHaveLength(1)
 expect(view.get('tbody').text()).toContain('cmd-m')
})

it('keeps long command identifiers readable without growing each activity row', async()=>{
 logs[0].command_id='jobs-start-'+('0123456789'.repeat(5))
 const {view}=await mountView(Records)
 const cell=view.get('tbody tr').findAll('td')[5]
 expect(cell.find('summary').exists()).toBe(true)
 expect(cell.get('summary').text().length).toBeLessThan(25)
 expect(cell.get('code').text()).toBe(logs[0].command_id)
 await view.get('[data-log-filter]').setValue(logs[0].command_id)
 expect(view.findAll('tbody tr')).toHaveLength(1)
})

it('only offers a shorter range when the archive has enough points',async()=>{
 const {view}=await mountView(Home)
 expect(view.get('[data-range="20"]').attributes('disabled')).toBeDefined()
 expect(view.get('[data-range="10"]').attributes('disabled')).toBeDefined()
 expect(view.get('[data-range="0"]').attributes('aria-pressed')).toBe('true')
 expect(view.findAll('[data-replay-plot]')).toHaveLength(1)
 const plot=view.get('[data-replay-plot]')
 vi.spyOn(plot.element,'getBoundingClientRect').mockReturnValue(new DOMRect(100,0,450,160))
 await plot.trigger('pointermove',{clientX:120,pointerType:'mouse'})
 expect(plot.get('.readout').classes()).toContain('on-right')
 await plot.trigger('pointerdown',{clientX:552,pointerType:'touch'})
 expect(plot.get('.readout').classes()).toContain('on-left')
 await plot.trigger('pointerleave',{pointerType:'touch'})
 expect(plot.find('.readout').exists()).toBe(true)
 await plot.trigger('keydown',{key:'Escape'})
 expect(plot.find('.readout').exists()).toBe(false)
})
