// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, mount } from '@vue/test-utils'
import {
  canPause, canResume, canStop, configSummary, defaultConfig, formatDateTime, formatScore,
  needsHandoff, newCommandId, normalizeConfig, parseJsonObject, progressPercent,
  scoreSeries, stateLabel, stateTone, trialOrder, validateConfig,
} from './logic'
import JobDetail from './JobDetail.vue'
import ScoreChart from './ScoreChart.vue'
import type { JobConfig, JobDetail as Job, JobState, Trial } from './types'

enableAutoUnmount(afterEach)

const config: JobConfig = {...defaultConfig(), name:'rank', params:{plugin:'rank'},profile_id:'local'}
const job: Job = {
  name:'rank',run_id:'r1',layer:'L2',state:'running',revision:3,config,
  completed:1,best_score:null,reason:'',created_at:'2025-01-02T08:00:00Z',trials:[],handoff:null,
}
const trial = (score:number|null, candidate = 1): Trial => ({score,generation:1,iteration:2,candidate})
const handoff = {handoff_id:'manual_1',context:{allowed:{window:[2,4]}}}

it('normalizes older incomplete templates without sharing nested objects', () => {
  expect(normalizeConfig(null,' fallback ')).toEqual({...defaultConfig(), name:'fallback'})
  const raw = {layer:'gone',dataset:'other', params:{keys:[0,1]}, seed:'03', budget:'-1',
    iterations:undefined, generations:NaN, patience:'', candidates:'not numeric', min_delta:Infinity}
  const result = normalizeConfig(raw,' first ')
  expect(result).toEqual({...defaultConfig(), name:'first', seed:3, params:raw.params})
  raw.params.keys.push(9)
  expect(result.params.keys).toEqual([0,1])
  expect(normalizeConfig({seed:1.1,min_delta:0.75, budget:' 5 '})).toMatchObject({seed:7,budget:5,min_delta:0.75})
  expect(configSummary(null)).toBe('')
  const errors = validateConfig({...config, name:' ', layer:'L8', dataset:'foreign',generations:0,
    iterations:1.5,candidates:-1,patience:-1,seed:1.2,min_delta:Infinity,profile_id:null} as unknown as JobConfig,
    {options:null,profiles:null})
  for (const label of ['名称','层级','当前项目','代数','迭代','候选数','耐心','种子','改善量','插件']) {
    expect(errors.some(e => e.includes(label))).toBe(true)
  }
})

it('preserves state-specific actions, missing data, formatting and idempotency keys', () => {
  const controls: [JobState, boolean, boolean, boolean, string][] = [
    ['queued',true,false,true,'info'], ['running',true,false,true,'ok'],
    ['waiting',true,false,true,'wait'], ['paused',false,true,true,'wait'],
    ['failed',false,false,false,'bad'], ['stopped',false,false,false,'neutral'],
    ['completed',false,false,false,'info'],
  ]
  for (const [state,pause,resume,stop,tone] of controls) {
    expect([canPause(state),canResume(state),canStop(state),stateTone(state)]).toEqual([pause,resume,stop,tone])
  }
  expect(stateTone('old' as JobState)).toBe('neutral')
  expect(stateLabel('removed')).toBe('removed')
  expect(needsHandoff('waiting',handoff)).toBe(true)
  expect(needsHandoff('waiting',undefined)).toBe(false)
  expect(needsHandoff('waiting',{...handoff,handoff_id:' '})).toBe(false)
  expect(progressPercent(2,0)).toBe(0)
  expect(progressPercent(NaN,5)).toBe(0)
  expect(progressPercent(12,5)).toBe(100)
  expect(formatDateTime(null)).toBe('')
  expect(formatDateTime('n/a')).toBe('n/a')
  expect(formatScore(NaN)).toBe('—')
  expect(newCommandId('ctl')).toMatch(/^ctl-/)
  vi.stubGlobal('crypto', {})
  try {
    const key = newCommandId('')
    expect(key).toMatch(/^ui-/)
    expect(newCommandId()).not.toEqual(key)
  } finally {
    vi.unstubAllGlobals()
  }
})

it('compares only successful trials while preserving absolute positions and ties', async () => {
  const trials=[trial(0.3),trial(null,2),trial(-0.1,3),trial(0.6,4),trial(null,5)]
  const series=scoreSeries(trials)
  expect([series.min, series.max, series.best]).toEqual([-0.1,0.6,0.6])
  expect(series.points.map(p=>p.index)).toEqual([0,2,3])
  expect(scoreSeries(null as unknown as Trial[]).best).toBeNull()
  expect(trialOrder(trials,true).map(r=>r.index)).toEqual([3,0,2,1,4])
  expect(trialOrder(trials,false).map(r=>r.index)).toEqual([4,3,2,1,0])
  const view=mount(ScoreChart,{props:{trials}})
  expect(view.findAll('circle')).toHaveLength(3)
  expect(view.get('circle.best').text()).toContain('0.6000')
  expect(view.get('polyline').attributes('points')?.split(' ')).toHaveLength(3)
  await view.setProps({trials:[trial(null)]})
  expect(view.find('svg').exists()).toBe(false)
})

function detail() {
  return mount(JobDetail,{props:{job,loading:false,pendingKey:'',error:null,actionError:null}})
}

it('presents load, recovery and control states with the exact expected revision', async () => {
  const view=detail()
  const click = async (text:string) => view.findAll('button').find(b => b.text()===text)!.trigger('click')
  await click('暂停')
  await view.setProps({job:{...job,state:'paused',revision:4}})
  await click('继续')
  await click('停止')
  await click('取消')
  expect(view.find('[role=alertdialog]').exists()).toBe(false)
  await click('停止')
  await click('确认停止')
  expect(view.emitted('action')).toEqual([
    [{run_id:'r1',action:'pause',expected_revision:3}],
    [{run_id:'r1',action:'resume',expected_revision:4}],
    [{run_id:'r1',action:'stop',expected_revision:4}],
  ])
  await view.setProps({job:null,loading:true})
  expect(view.text()).toContain('正在加载')
  await view.setProps({loading:false})
  expect(view.text()).toContain('未找到')
  await view.setProps({error:'失去连接'})
  await click('重试')
  expect(view.emitted('retry')).toHaveLength(1)
})

it('keeps malformed proposals local and resets the draft when the handoff changes', async () => {
  expect(parseJsonObject('  ','proposal')).toEqual({ok:true,value:{}})
  expect(parseJsonObject('null','proposal').ok).toBe(false)
  const view=detail()
  await view.setProps({job:{...job,state:'waiting'}})
  expect(view.text()).toContain('尚未收到')
  await view.setProps({job:{...job,handoff,state:'waiting'}})
  const send=async(text:string)=>{
    await view.get('textarea').setValue(text)
    await view.get('.handoff button').trigger('click')
  }
  await send('{')
  expect(view.get('[role=alert]').text()).toContain('合法 JSON')
  await send('[]')
  expect(view.get('[role=alert]').text()).toContain('JSON 对象')
  expect(view.emitted('reply')).toBeUndefined()
  await send('{"window":2}')
  expect(view.emitted('reply')).toEqual([[{run_id:'r1',handoff_id:'manual_1',proposal:{window:2}}]])
  await view.setProps({job:{...job,handoff:{...handoff,handoff_id:'manual_2'},state:'waiting'},
    pendingKey:'reply:r1'})
  expect((view.get('textarea').element as HTMLTextAreaElement).value).toBe('{}')
  expect(view.get('.handoff button').attributes('disabled')).toBeDefined()
  await view.setProps({job:{...job,handoff,state:'paused'},actionError:'暂停中'})
  expect(view.find('textarea').exists()).toBe(false)
  expect(view.get('[role=alert]').text()).toContain('暂停中')
  const trials=[{...trial(null),error:'NO_SCORE'},{...trial(0.2,2),artifact:'release123',label:'rank'}]
  await view.setProps({job:{...job,run_id:'r2',trials,state:'completed',best_score:0.2}})
  expect(view.text()).toContain('1 次失败')
  await view.get('[aria-pressed]').trigger('click')
  expect(view.get('tbody tr').text()).toContain('0.2000')
})
