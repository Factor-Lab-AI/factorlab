// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import App from './App.vue'
import Home from './Home.vue'
import Records from './Records.vue'
import Catalog from './Catalog.vue'
import Settings from './Settings.vue'
import JobForm from './research/JobForm.vue'
import JobDetail from './research/JobDetail.vue'
import { defaultConfig, validateConfig, normalizeConfig, configSummary } from './research/logic'
import type { JobConfig, StudioOptions } from './research/types'

const api = vi.hoisted(() => ({ bootstrap: vi.fn(), get: vi.fn(), command: vi.fn() }))
vi.mock('./api', () => api)
vi.mock('element-plus/es/components/pagination/style/css', () => ({}))
enableAutoUnmount(afterEach)

const options: StudioOptions = {
  project: 'orchard', project_id: '7'.repeat(32), run_id: '1'.repeat(64), framework: '0.1.0',
  fills: 25, releases: {'dataset/grapes/1':'a', 'simulation/account/2': 'b'},
  catalog: {
    L2: [
      { id: 'slope', version: 'A', params: {window: 4}, choices: {window: [4, 8]} },
      { id: 'second', version: '3', params: {}, choices: {} },
    ],
    L3: [{ id: 'delta', version: 'B', params: {power: 1}, choices: {power: [1, 2, 3]} }],
    L4: [{ id: 'winner', version: 'C', params: {long: true}, choices: {long: [true, false]} }],
  },
}

const config = (kwargs: Partial<JobConfig> = {}): JobConfig =>
  ({...defaultConfig(), name: 'study', params: {plugin: 'slope'}, ...kwargs})
const context = {options, profiles: []}
const profile = {id:'pin', name:'reviewer', model:'manual', mode:'manual'}
const props = (kwargs = {}) => ({...context, initial: config(), profiles:[profile],
  optionsError:null, startBusy:false, templateBusy:false, notice:null, error:null, ...kwargs})

beforeEach(() => {
  vi.resetAllMocks()
  api.get.mockImplementation(async (url: string) => {
    if (url === '/api/studio/options') return options
    if (url.includes('table=nav')) return {items: [{at:'2025-01-02',nav:10},{at:'2025-01-03',nav:11}], total:2}
    if (url.includes('/api/artifacts?')) return {items:[
      {kind:'dataset',name:'grapes',version:'1',release_sha256:'a',tables:['bars']},
      {kind:'simulation',name:'account',version:'2',release_sha256:'b',tables:['nav']}]}
    if (url.includes('/api/artifacts/detail')) return {artifact:{inputs:[{name:'grapes',version:'1',release_sha256:'a'}], roots:[]}}
    if (url.includes('/api/artifacts/table')) return {columns:['close'],items:[{close:99}],total:1}
    return []
  })
})

async function page(component: typeof Home | typeof Catalog | typeof Settings | typeof App | typeof Records) {
  const router = createRouter({history:createMemoryHistory(), routes:[{path:'/',component:Home},
    ...['data','books','research','settings','records'].map(p=>({path:'/'+p,component:Home}))]})
  await router.push('/')
  const queryClient = new QueryClient({defaultOptions:{queries:{retry:false}}})
  const wrapper = mount(component, {global:{plugins:[router,createPinia(),[VueQueryPlugin,{queryClient}]]}})
  await flushPromises()
  return wrapper
}

describe('project-aware controls', () => {
  it('accepts only choices declared for the active plugin and layer', () => {
    expect(defaultConfig().dataset).toBe('project')
    expect(validateConfig(config(), context)).toEqual([])
    expect(configSummary(config())).toContain('slope')
    expect(validateConfig(config({candidates:2,budget:2}), context)).toEqual([])
    for (const change of [
      {name:''}, {name:'a'.repeat(95)}, {params:{}}, {layer:'L3' as const}, {params:{plugin:'missing'}},
      {params:{plugin:'slope',window:0}}, {params:{plugin:'slope',window:'4'}}, {params:{plugin:'slope',path:'../u'}},
      {candidates:3,budget:3}, {patience:10001}, {seed:.5}, {min_delta:-1}, {budget:0},
      {params:{plugin:'slope',window:4},candidates:2,budget:2}, {profile_id:'unknown'}
    ]) expect(validateConfig(config(change),context)).not.toEqual([])
    expect(validateConfig(config(), {profiles:null,options:null})).not.toEqual([])
    expect(normalizeConfig(config()).params).toEqual({plugin:'slope'})
  })

  it('waits for options, then initializes from the current project', async () => {
    const form = mount(JobForm,{props:props({options:null,initial:defaultConfig()})})
    expect(form.find('button[type=submit]').attributes('disabled')).toBeDefined()
    await form.setProps({optionsError:'暂时不可用'})
    expect(form.text()).toContain('暂时不可用')
    await form.setProps({options,optionsError:null})
    expect(form.text()).toContain('slope')
    expect(form.text()).not.toMatch(/标普|sp500|MOM_20/i)
    await form.get('input[aria-label="任务名称"]').setValue('new job')
    await form.get('select[aria-label="window"]').setValue('8')
    await form.get('form').trigger('submit')
    expect(form.emitted('submit')?.[0][0]).toMatchObject({name:'new job',dataset:'project',params:{plugin:'slope',window:8}})
    await form.get('select[aria-label="研究插件"]').setValue('second')
    expect(form.find('select[aria-label="window"]').exists()).toBe(false)
    await form.get('select[aria-label="研究层级"]').setValue('L4')
    await form.get('select[aria-label="long"]').setValue('false')
    await form.get('form').trigger('submit')
    expect(form.emitted('submit')?.[1][0]).toMatchObject({params:{plugin:'winner',long:false}})
    await form.get('select[aria-label="研究层级"]').setValue('L3')
    await form.get('select[aria-label="交接配置"]').setValue('pin')
    await form.get('button[aria-label="保存模板"]').trigger('click')
    expect(form.emitted('save-template')?.[0][0]).toMatchObject({name:'new job',config:{params:{plugin:'delta'},profile_id:'pin'}})
    await form.get('button[aria-label="取消"]').trigger('click')
    expect(form.emitted('cancel')).toBeTruthy()
  })

  it('preserves cloned fixed parameters and blocks invalid input or concurrent commands', async () => {
    const initial = config({params:{plugin:'slope',window:8}})
    const form = mount(JobForm,{props:props({initial})})
    expect((form.get('select[aria-label="window"]').element as HTMLSelectElement).value).toBe('8')
    await form.get('select[aria-label="window"]').setValue('')
    await form.get('form').trigger('submit')
    expect(form.emitted('submit')?.[0][0]).toMatchObject({params:{plugin:'slope'}})
    await form.setProps({startBusy:true})
    await form.get('form').trigger('submit')
    expect(form.emitted('submit')).toHaveLength(1)
    await form.setProps({startBusy:false,templateBusy:true})
    expect(form.get('button[aria-label="保存模板"]').attributes('disabled')).toBeDefined()
    await form.setProps({templateBusy:false,error:'重试'})
    await form.get('input[aria-label="任务名称"]').setValue(' ')
    await form.get('form').trigger('submit')
    expect(form.text()).toContain('任务名称不能为空')
    expect(form.text()).toContain('重试')
    expect(initial.params).toEqual({plugin:'slope',window:8})
  })
})

it('shows the real project and pinned replay without a fixed version', async () => {
  const home = await page(Home)
  expect(home.text()).toContain('orchard')
  expect(home.text()).toContain('10.00%')
  expect(home.text()).toContain('25 笔成交')
  expect(api.get).toHaveBeenCalledWith(expect.stringContaining('release_sha256=b'))
  expect(home.text()).not.toMatch(/标普|演示|合成样例/)
})

it('renders project data versions, plugins and browsable upstreams', async () => {
  const data = await page(Catalog)
  expect(data.text()).toContain('orchard')
  expect(data.text()).toContain('winner')
  expect(data.text()).toContain('99')
  await data.get('select[aria-label="版本"]').setValue('b')
  await flushPromises()
  expect(data.text()).toContain('account')
  await data.get('button').trigger('click')
  await flushPromises()
  expect(data.text()).not.toMatch(/标普|演示|合成样例/)
})

it('exposes project-scoped role settings and manual handoff profiles', async () => {
  const settings = await page(Settings)
  expect(settings.find('.role-settings').exists()).toBe(true)
  expect(settings.find('#model-center').exists()).toBe(true)
  expect(settings.find('option[value="compatible"]').exists()).toBe(true)
  const form = settings.get('form')
  await form.get('input').setValue('assistant')
  await form.trigger('submit')
  await flushPromises()
  expect(api.command).toHaveBeenCalledWith('profiles','save',expect.objectContaining({mode:'manual',name:'assistant'}))
})

it('links the project and connection from the main shell', async () => {
  class Events {
    static latest: Events
    constructor() { Events.latest=this }
    onopen?: () => void
    onmessage?: (e: {data: string}) => void
    close() {}
  }
  vi.stubGlobal('EventSource',Events)
  const shell = await page(App)
  Events.latest.onopen?.()
  Events.latest.onmessage?.({data:'jobs'})
  await flushPromises()
  expect(shell.get('aside').text()).toContain('orchard')
  expect(shell.text()).not.toContain('旧版管理台')
  expect(shell.text()).toContain('本地服务在线')
  shell.unmount()
  vi.unstubAllGlobals()
})

it('trial details describe the actual metric and pinned inputs', async () => {
  const trial = {score:0.26, generation:1, iteration:1, candidate:1, metrics:{metric:'mean_rank_ic',params:{window:8}}}
  const task = {name:'study',run_id:'abc',config:config(), completed:1, state:'completed' as const, trials:[trial],
    best_score:0.26,revision:2, layer:'L2' as const, reason:'COMPLETED',created_at:'2025-08-01',handoff:null}
  const wrapper = mount(JobDetail,{props:{job:task,loading:false,pendingKey:'',error:null,actionError:null}})
  expect(wrapper.text()).toContain('搜索窗口')
  await wrapper.get('button[aria-expanded]').trigger('click')
  expect(wrapper.text()).toContain('mean_rank_ic')
  expect(wrapper.text()).toContain('window')
})

it('routes model receipts to the current settings or research task', async () => {
  const resources = [
    ['team', 'save', '角色配置 · 保存', '/settings'],
    ['team', 'check', '角色配置 · 静态检查', '/settings'],
    ['team', 'probe', '角色配置 · 测试连接', '/settings'],
    ['team', 'test', '角色配置 · 试调', '/settings'],
    ['teams', 'save', '团队模板 · 保存', '/settings'],
    ['models', 'retry', '模型交接 · 重试', '/research?id=run-5'],
    ['profiles', 'save', '模型 · 保存', '/settings'],
    ['templates', 'save', '研究模板 · 保存', '/settings'],
    ['jobs', 'reply', '研究 · 交接回复', '/research?id=run-8'],
    ['books', 'start', '模拟盘 · 启动', '/books?id=run-9'],
    ['other', 'archive', 'other · archive', ''],
  ]
  api.get.mockResolvedValueOnce(resources.map(([resource, action], i) => ({
    resource, action, at:'2026-01-01T00:00:00Z', actor:'operator', command_id:'c-'+i,
    seq:i, request_sha:'e'.repeat(64),object_id:'run-'+i,
  })))
  const audit = await page(Records)
  const rows = audit.findAll('tbody tr')
  expect(rows).toHaveLength(resources.length)
  expect(rows.map(row => row.findAll('td')[3].text())).toEqual(resources.map(item => item[2]))
  expect(audit.get('h2').text()).toContain('操作回执')
  rows.forEach((row, i) => {
    if (resources[i][3]) expect(row.get('a').attributes('href')).toBe(resources[i][3])
    else expect(row.find('a').exists()).toBe(false)
  })
  await audit.get('button').trigger('click')
  await flushPromises()
  expect(audit.text()).toContain('暂无回执')
  api.get.mockRejectedValueOnce(new Error('not ready'))
  await audit.get('button').trigger('click')
  await flushPromises()
  expect(audit.text()).toContain('读取失败')
})

it('puts waiting handoffs first on the dashboard and restores the settings shortcut', async () => {
  const original = Array.from({length: 7}, (_, i) => ({
    name:'研究'+i, run_id:'r-'+i, state: i === 6 ? 'waiting' : 'completed',
  }))
  api.get.mockResolvedValueOnce(original)
  const home = await page(Home)
  const links = home.findAll('a[href^="/research?id="]')
  expect(links).toHaveLength(5)
  expect(links[0].attributes('href')).toBe('/research?id=r-6')
  expect(links[0].text()).toContain('待交接')
  expect(original[0].run_id).toBe('r-0')
  expect(home.get('a[href="/settings"]').text()).toContain('模型与角色')
  expect(home.get('a[href="/settings"]').text()).toContain('连接、分工与模板')
})

it('refreshes job details after a retry event from another tab', async () => {
  class Events {
    static latest: Events
    constructor() { Events.latest=this }
    onmessage?: (e: {data: string}) => void
    close() {}
  }
  vi.stubGlobal('EventSource',Events)
  const shell=await page(App)
  const jobsCount = () => api.get.mock.calls.filter(c => c[0]==='/api/studio/jobs').length
  const before = jobsCount()
  Events.latest.onmessage?.({data:'models'})
  await flushPromises()
  expect(jobsCount()).toBe(before + 1)
  shell.unmount()
  vi.unstubAllGlobals()
})
