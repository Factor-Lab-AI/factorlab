// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount, type DOMWrapper } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import Page from './Page.vue'
import CreateForm from './CreateForm.vue'
import CommonCompare from './CommonCompare.vue'
import DetailPanel from './DetailPanel.vue'
import LineChart from './LineChart.vue'
import type { BookDetail, Plan } from './types'

const api = vi.hoisted(() => ({ get: vi.fn(), command: vi.fn() }))
vi.mock('../api', () => api)
enableAutoUnmount(afterEach)

const plan: Plan = {
  strategy: 'strategy/a/v1', strategy_sha: 'a'.repeat(64), symbols: ['X', 'Y'],
  start: '2025-01-02', end_excl: '2025-01-30', fee_bps: 4, slippage_bps: 2, benchmark: 'MKT',
}
const day = (n: number) => '2025-01-' + String(n).padStart(2, '0')

function account(id: string, changes: Partial<BookDetail> = {}): BookDetail {
  return {
    account_id: id, name: '账户' + id, state: 'running', revision: 7, mode: 'replay',
    strategy: plan.strategy, strategy_sha: plan.strategy_sha, seq: 3, event_count: 21,
    initial_cash: 1000, cash: 499, nav: 990, total_return: -.01, config: {...plan},
    nav_history: [1000, 1100, 990].map((nav, i) => ({at: day(i+2), nav, benchmark: [100,102,101][i]})),
    ...changes,
  }
}

let accounts: BookDetail[]
let client: QueryClient
beforeEach(() => {
  vi.resetAllMocks()
  client = new QueryClient({ defaultOptions: {queries: {retry:false, gcTime: Infinity}} })
  accounts = [account('A'),account('B', {state:'paused', mode:'daily', total_return:.02}),account('C',{state:'stopped',total_return:0})]
  api.get.mockImplementation(async (path: string) => {
    if (path === '/api/studio/plans') return [plan]
    if (path === '/api/studio/books') return accounts
    const book = accounts.find(row=>path === '/api/studio/books/'+encodeURIComponent(row.account_id))
    if (!book) throw new Error('NO_ACCOUNT')
    return book
  })
  api.command.mockResolvedValue({ok:true})
})
afterEach(()=>client.clear())
function plugin() {
  return {install(app: Parameters<typeof VueQueryPlugin.install>[0]) {
    app.use(VueQueryPlugin, {queryClient:client})
  }}
}
async function page(url='/books') {
  const router=createRouter({history:createMemoryHistory(), routes:[{path:'/books',component:Page}]})
  await router.push(url)
  await router.isReady()
  const view=mount(Page,{global:{plugins:[router,plugin()]}})
  await flushPromises()
  return view
}
async function click(view: Pick<DOMWrapper<Element>, 'findAll'>, text: string) {
  const button=view.findAll('button').find(btn=>btn.text()===text)
  if(!button) throw new Error('Missing button '+text)
  await button.trigger('click')
  await flushPromises()
}

it('clones custom costs, subperiod and symbols without copying balance or positions',async()=>{
  const custom={...plan, start:day(4), end_excl:day(23), symbols:['Y'], fee_bps:3, slippage_bps:6}
  accounts[1].config=custom
  const view=await page()
  await click(view.findAll('.book-item')[1],'复制')
  expect(view.get('h1').text()).toBe('复制模拟盘')
  await view.get('form').trigger('submit')
  await flushPromises()
  expect(api.command).toHaveBeenCalledWith('books','start',{
    ...custom, name:'账户B 副本', initial_cash:1000, mode:'daily',frequency:'1d',
  })
  expect(view.get('h1').text()).toBe('模拟盘')
})

it('creates a new account only after form validation and renders server failures for retry', async()=>{
  accounts=[]
  const view=await page()
  expect(view.text()).toContain('还没有模拟盘')
  await click(view.get('.empty-box'),'新建模拟盘')
  await view.get('[name="name"]').setValue(' paper ')
  await view.get('[name="initial_cash"]').setValue('0')
  await view.get('[name="symbols"]').setValue('BAD')
  await view.get('form').trigger('submit')
  expect(api.command).not.toHaveBeenCalled()
  expect(view.get('[role="alert"]').text()).toContain('标的不在方案范围内')
  for(const [field,value] of Object.entries({
    mode:'daily',initial_cash:'2000',start:day(4),end_excl:day(23),fee_bps:'5',slippage_bps:'0',symbols:'Y'
  })) await view.get('[name="'+field+'"]').setValue(value)
  expect(view.get('[name="benchmark"]').attributes()).toHaveProperty('disabled')
  api.command.mockRejectedValueOnce(new Error('VERSION_CONFLICT'))
  await view.get('form').trigger('submit')
  await flushPromises()
  expect(view.text()).toContain('VERSION_CONFLICT')
  accounts=[account('Q',{name:'paper'})]
  api.command.mockResolvedValueOnce({ok:true, account_id:'Q'})
  await view.get('form').trigger('submit')
  await flushPromises()
  expect(api.command).toHaveBeenLastCalledWith('books','start',{
    ...plan,mode:'daily',name:'paper',initial_cash:2000,start:day(4),end_excl:day(23),
    fee_bps:5,slippage_bps:0,symbols:['Y'],frequency:'1d'
  })
  expect(view.get('h1').text()).toBe('paper')
  expect(view.get('[role="status"]').text()).toContain('已启动')
  await click(view,'返回模拟盘')
  await click(view,'新建模拟盘')
  await click(view,'返回列表')
  expect(view.findAll('.book-item')).toHaveLength(1)
})

it('refreshes plans, applies defaults after switching and never submits a busy draft',async()=>{
  const view=mount(CreateForm,{props:{plans:[],draft:null,plansPending:true}})
  expect(view.text()).toContain('正在读取策略方案')
  await view.setProps({plansPending:false,plansError:'timeout'})
  await click(view,'重新读取')
  expect(view.emitted('reloadPlans')).toHaveLength(1)
  await view.setProps({plansError:''})
  expect(view.text()).toContain('暂无可用的策略方案')
  const many={...plan,strategy:'strategy/b/v1',symbols:Array.from({length:20},(_,i)=>'S'+i),benchmark:'INDEX'}
  await view.setProps({plans:[plan,many]})
  expect(view.get('[name="name"]').element).toHaveProperty('value',plan.strategy+' 模拟')
  await view.get('[name="plan"]').setValue('1')
  expect(view.get('[name="benchmark"]').element).toHaveProperty('value','INDEX')
  expect(view.get('.symbols').text()).toContain('+4')
  await view.setProps({pending:true})
  await view.get('form').trigger('submit')
  expect(view.emitted('submit')).toBeUndefined()
  await view.setProps({pending:false})
  await click(view,'取消')
  expect(view.emitted('cancel')).toHaveLength(1)
})

it('retains a frozen draft plan when absent from the new plan list',async()=>{
  const view=mount(CreateForm,{props:{plans:[],draft:{name:'旧盘',mode:'replay',initial_cash:750,plan}}})
  expect(view.get('select[name="plan"]').text()).toContain(plan.strategy)
  await view.get('form').trigger('submit')
  expect(view.emitted('submit')).toEqual([[{...plan,name:'旧盘',mode:'replay',frequency:'1d',initial_cash:750}]])
})

it('scopes lifecycle commands to a single account revision, supports cancellation and suppresses overlap',async()=>{
  const view=await page()
  const [first,second,stopped]=view.findAll('.book-item')
  expect(stopped.text()).not.toContain('暂停')
  await click(first,'停止')
  expect(first.find('[role="alertdialog"]').exists()).toBe(true)
  await click(first,'取消')
  expect(api.command).not.toHaveBeenCalled()
  let finish!: ()=>void
  api.command.mockImplementationOnce(()=>new Promise<void>(resolve=>{finish=resolve}))
  await click(first,'暂停')
  expect(first.text()).toContain('处理中')
  await click(second,'恢复')
  expect(api.command).toHaveBeenCalledTimes(1)
  expect(api.command).toHaveBeenCalledWith('books','pause',{account_id:'A',expected_revision:7})
  finish()
  await flushPromises()
  expect(view.get('[role="status"]').text()).toContain('账户A 已暂停')
  await click(second,'恢复')
  expect(api.command).toHaveBeenLastCalledWith('books','resume',{account_id:'B',expected_revision:7})
  await click(first,'停止')
  await click(first,'确认停止')
  expect(api.command).toHaveBeenLastCalledWith('books','stop',{account_id:'A',expected_revision:7})
  const readsBeforeConflict=api.get.mock.calls.length
  api.command.mockRejectedValueOnce(new Error('STALE_REVISION'))
  await click(second,'恢复')
  expect(view.get('[role="alert"]').text()).toContain('STALE_REVISION')
  expect(api.get.mock.calls.length).toBeGreaterThan(readsBeforeConflict)
  await click(view,'刷新')
  expect(api.get).toHaveBeenLastCalledWith('/api/studio/plans')
})

it('compares dated returns and marks only carried points',async()=>{
  accounts[1].nav_history=[{at:day(2),nav:500},{at:day(4),nav:550}]
  const view=await page()
  const picks=view.findAll('.pick')
  await picks[0].setValue(true)
  await picks[1].setValue(true)
  await flushPromises()
  expect(view.get('.window').text()).toContain(day(2))
  expect(view.findAll('.compare polyline')).toHaveLength(2)
  expect(view.get('.compare circle title').text()).toBe('沿用上一净值')
  expect(view.get('.carry-list').text()).toContain(day(3))
  expect(view.get('.legend').text()).toContain('-1.00%')
  expect(view.get('.legend').text()).toContain('10.00%')
  await picks[1].setValue(false)
  expect(view.get('.carry-note').text()).toContain('完全对齐')
  await click(view,'清空对比')
  expect(view.find('.compare svg').exists()).toBe(false)
})

it('distinguishes incomparable windows, data errors and long carried periods',async()=>{
  accounts[1].nav_history=[{at:day(9),nav:500},{at:day(24),nav:540}]
  accounts[2].nav_history=[]
  const view=mount(CommonCompare,{props:{ids:['A','B']},global:{plugins:[plugin()]}})
  await flushPromises()
  expect(view.text()).toContain('尚无共同的时间区间')
  await view.setProps({ids:['C','missing']})
  await flushPromises()
  expect(view.text()).toContain('暂无可用净值')
  expect(view.get('[role="alert"]').text()).toContain('NO_ACCOUNT')
  accounts.push(account('D',{nav_history:Array.from({length:16},(_,i)=>({at:day(i+9),nav:500+i}))}))
  await view.setProps({ids:['B','D']})
  await flushPromises()
  expect(view.get('.carry-list').text()).toContain('等 14 点')
})

it('shows an independently calculated drawdown, benchmark, inventories, order reasons and fill IDs',async()=>{
  accounts[0]=account('A',{
    positions:{X:{quantity:5,last_price:100,market_value:500,stale:true},Y:{quantity:1,last_price:1,market_value:1}},
    orders:[
      {order_id:'o1',sid:'X',side:'buy',quantity:5,filled_quantity:5,target_id:'d1'},
      {order_id:'o2',sid:'X',side:'S',quantity:2,cancelled_quantity:2,reason:'HALTED'},
      {seq:4,side:'adjustment'}
    ],
    fills:[
      {fill_id:'f1',order_id:'o1',sid:'X',side:'B',quantity:5,fill_price:100,fee:1,slippage:.25,target_id:'d1',row_trace:{complete:true}},
      {seq:3},
    ],
  })
  const view=await page()
  await click(view,'账户A')
  expect(view.get('.cards').text()).toContain('$501.00')
  const summary=view.get('.summary-line').text()
  expect(summary).toContain('-1.00%')
  expect(summary).toContain('10.00%')
  expect(view.get('.summary-line .positive').text()).toContain('1.00%')
  expect(view.get('.chart polyline[stroke-dasharray]').attributes('stroke-dasharray')).toBe('5 4')
  const tabs=view.findAll('[role="tab"]')
  await tabs[1].trigger('click')
  expect(view.get('tbody').text()).toContain('陈旧价格')
  expect(view.get('tbody').text()).toContain('正常')
  await tabs[2].trigger('click')
  for(const value of ['买入','卖出','HALTED','adjustment','d1']) expect(view.get('tbody').text()).toContain(value)
  await tabs[3].trigger('click')
  for(const value of ['o1','100.00','$1.00','$0.25','无附加追溯']) expect(view.get('tbody').text()).toContain(value)
  expect(view.get('details').text()).toContain('d1')
  expect(view.get('details').text()).toContain('row_trace')
  await tabs[0].trigger('click')
  expect(view.find('.summary-line').exists()).toBe(true)
  const readsBeforeConflict=api.get.mock.calls.length
  api.command.mockRejectedValueOnce(new Error('STALE_REVISION'))
  await click(view,'暂停')
  expect(view.get('[role="alert"]').text()).toContain('STALE_REVISION')
  expect(api.get.mock.calls.length).toBeGreaterThan(readsBeforeConflict)
  await click(view,'停止')
  await click(view,'取消')
  expect(api.command).toHaveBeenCalledTimes(1)
  await click(view,'停止')
  await click(view,'确认停止')
  expect(api.command).toHaveBeenLastCalledWith('books','stop',{account_id:'A',expected_revision:7})
  await click(view,'复制')
  expect(view.get('[name="name"]').element).toHaveProperty('value','账户A 副本')
})

it('refreshes inaccessible detail and resets both tab and confirmation on account switch',async()=>{
  const view=mount(DetailPanel,{props:{id:'missing'},global:{plugins:[plugin()]}})
  await flushPromises()
  expect(view.get('[role="alert"]').text()).toContain('NO_ACCOUNT')
  accounts.push(account('missing',{state:'paused',mode:undefined,config:{mode:'daily'},nav_history:[],nav:null,total_return:null,event_count:undefined}))
  await click(view,'重试')
  expect(view.text()).toContain('暂无净值记录')
  await click(view,'恢复')
  expect(view.emitted('action')).toEqual([['resume',accounts.at(-1)]])
  for(const [i,noData] of ['当前没有持仓','暂无订单记录','暂无成交记录'].entries()){
    await view.findAll('[role="tab"]')[i+1].trigger('click')
    expect(view.get('[role="tabpanel"]').text()).toContain(noData)
  }
  await click(view,'停止')
  expect(view.find('[role="alertdialog"]').exists()).toBe(true)
  accounts.push(account('single',{mode:undefined,config:undefined,total_return:.01,nav_history:[{at:day(4),nav:1000}]}))
  await view.setProps({id:'single',busy:true})
  await flushPromises()
  expect(view.find('[role="alertdialog"]').exists()).toBe(false)
  expect(view.get('[role="tabpanel"]').text()).toContain('未包含基准数据')
  expect(view.get('.chart circle').attributes('cx')).toBe('384')
  expect(view.text()).toContain('处理中')
})

it('retries failed inventory and plan fetches and drops missing selected accounts',async()=>{
  api.get.mockRejectedValueOnce(new Error('LIST_OFFLINE')).mockRejectedValueOnce(new Error('PLAN_OFFLINE'))
  const view=await page()
  expect(view.get('[role="alert"]').text()).toContain('LIST_OFFLINE')
  await click(view,'重试')
  expect(view.findAll('.book-item')).toHaveLength(3)
  await view.get('.pick').setValue(true)
  accounts=accounts.slice(1)
  await client.invalidateQueries({queryKey:['books']})
  await flushPromises()
  expect(view.find('.compare svg').exists()).toBe(false)
  await click(view,'新建模拟盘')
  expect(view.get('[role="alert"]').text()).toContain('PLAN_OFFLINE')
  await click(view,'重新读取')
  expect(view.get('select[name="plan"]').text()).toContain(plan.strategy)
})

it('handles sparse summary and repeated query keys on deep links',async()=>{
  accounts=[account('A',{mode:undefined,event_count:undefined,config:{mode:'daily'}}),
    account('B',{mode:undefined,config:undefined,seq:undefined,total_return:null})]
  const view=await page('/books?id=A&id=B')
  expect(view.get('h1').text()).toBe('账户A')
  await click(view,'返回模拟盘')
  expect(view.findAll('.book-item')).toHaveLength(2)
  await click(view,'详情')
  expect(view.get('h1').text()).toBe('账户A')
})

it('uses money ticks and omits out-of-range carried markers on a one-point chart',async()=>{
  const view=mount(LineChart,{props:{axis:[],series:[],unit:'money'}})
  expect(view.text()).toContain('暂无可用曲线')
  await view.setProps({axis:[day(5)],series:[{name:'USD',values:[1000],color:'#000',markerIndices:[-1,0,1]}]})
  expect(view.get('.grid').text()).toContain('$1,000')
  expect(view.findAll('circle title')).toHaveLength(1)
  expect(view.find('.zero').exists()).toBe(false)
  expect(view.get('polyline').attributes('points')).toBe('384.0,113.0')
})

it('标注故障与重试进度且不干扰其他账本',async()=>{
  Object.assign(accounts[0],{tick_error:'RETRY_PENDING'})
  Object.assign(accounts[1],{state:'error',fault:{code:'DAILY_LEDGER_REGRESSION'}})
  const view=await page()
  const rows=view.findAll('.book-item')
  expect(rows[0].text()).toContain('等待重试')
  expect(rows[1].text()).toContain('DAILY_LEDGER_REGRESSION')
  expect(rows[2].text()).not.toContain('等待重试')
})

it('retries the original pending control after reload while leaving other accounts available', async()=>{
  accounts[0].pending_control={action:'pause',command_id:'prior',expected_revision:6}
  const view=await page()
  const [first,second]=view.findAll('.book-item')
  expect(first.text()).toContain('等待确认')
  expect(first.text()).not.toContain('停止')
  expect(second.text()).toContain('恢复')
  await click(first,'重试暂停')
  expect(api.command).toHaveBeenCalledWith('books','pause',{account_id:'A',expected_revision:6},'prior')
})

it('requires confirmation before retrying a pending stop', async()=>{
  accounts[0].pending_control={action:'stop',command_id:'prior',expected_revision:7}
  const view=await page()
  await click(view,'重试停止')
  expect(api.command).not.toHaveBeenCalled()
  await click(view,'确认停止')
  expect(api.command).toHaveBeenCalledWith('books','stop',{account_id:'A',expected_revision:7},'prior')
})

it('recovers an interrupted resume in the account detail with its original key', async()=>{
  accounts[1].pending_control={action:'resume',command_id:'from-detail',expected_revision:7}
  const view=await page('/books?id=B')
  expect(view.text()).toContain('等待确认')
  await click(view,'重试恢复')
  expect(api.command).toHaveBeenCalledWith('books','resume',{account_id:'B',expected_revision:7},'from-detail')
})
