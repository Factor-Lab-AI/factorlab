// @vitest-environment jsdom
import { expect, it, vi } from 'vitest'
import { flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import JobDetail from './JobDetail.vue'
import { defaultConfig } from './logic'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))

const profiles = [
  {
    id: 'p1',
    name: '模型一',
    model: 'gpt-5',
    mode: 'cli',
    provider: 'CODEX',
    effort: 'high',
    revision: 'r'.repeat(64),
  },
  { id: 'p2', name: '本地模型', model: 'local-m', mode: 'command', provider: 'LOCAL', effort: '' },
]

const modelCalls = [
  {
    id: 'c1',
    run_id: 'run-1',
    handoff_id: 'h1',
    role: 'lead',
    profile_id: 'p1',
    provider: 'CODEX',
    model: 'gpt-5',
    effort: 'high',
    mode: 'cli',
    state: 'success',
    error: '',
    started_at: '2025-01-02T08:30:00',
    elapsed_ms: 1500,
    cost_usd: 0.0123,
  },
  {
    id: 'c2',
    run_id: 'run-1',
    handoff_id: 'h1',
    role: 'researcher',
    profile_id: 'p2',
    provider: 'LOCAL',
    model: 'local-m',
    effort: '',
    mode: 'command',
    state: 'failed',
    error: 'TIMEOUT',
    started_at: '2025-01-02T08:31:00',
    elapsed_ms: null,
    cost_usd: null,
  },
  {
    id: 'c3',
    run_id: 'run-1',
    handoff_id: 'h1',
    role: 'reviewer',
    profile_id: 'p1',
    provider: 'CODEX',
    model: 'gpt-5',
    effort: 'high',
    mode: 'cli',
    state: 'interrupted',
    error: '',
    started_at: '2025-01-02T08:32:00',
    elapsed_ms: 0,
    cost_usd: 0,
  },
  {
    id: 'c4',
    run_id: 'run-1',
    handoff_id: 'h2',
    role: 'engineer',
    profile_id: 'p2',
    provider: 'LOCAL',
    model: 'local-m',
    effort: '',
    mode: 'command',
    state: 'running',
    error: '',
    started_at: '2025-01-02T08:33:00',
    elapsed_ms: null,
    cost_usd: null,
  },
]

const stages = [
  { index: 0, role: 'researcher', profile_id: 'manual', proposal: { lookback: 8, note: '先试' } },
  { index: 0, role: 'reviewer', profile_id: 'manual', proposal: { approve: true } },
  { index: 0, role: 'lead', profile_id: 'p1', proposal: { note: '继续' } },
]

function makeJob(overrides: Record<string, unknown> = {}) {
  return {
    run_id: 'run-1',
    name: '模型研究',
    layer: 'L2',
    state: 'completed',
    revision: 4,
    completed: 1,
    best_score: 0.2,
    created_at: '2025-01-02T08:00:00Z',
    reason: '',
    config: {
      ...defaultConfig(),
      name: '模型研究',
      params: { plugin: 'slope' },
      design: {
        version: 2,
        mode: 'explore',
        hypothesis: '',
        formula: '',
        roles: {
          lead: 'p1',
          researcher: 'p2',
          engineer: 'manual',
          reviewer: '',
          analyst: '',
        },
        max_calls: 8,
        role_limits: { lead: 3 },
      },
    },
    trials: [],
    handoff: null,
    ...overrides,
  }
}

function must(w: VueWrapper | DOMWrapper<Element>, selector: string) {
  const found = w.find(selector)
  expect(found.exists(), `missing selector ${selector}`).toBe(true)
  return found
}

it('shows current roles, model snapshot, call audit and stage history', () => {
  const wrapper = mount(JobDetail, {
    props: {
      job: makeJob({
        stages,
        model_profiles: profiles,
        model_calls: modelCalls,
      }) as never,
      profiles: profiles as never,
      loading: false,
      error: null,
      actionError: null,
      pendingKey: null,
    } as never,
  })
  const panel = must(wrapper, '.model-panel')
  expect(panel.text()).toContain('模型快照与调用审计')
  expect(panel.text()).toContain('共 4 次调用')
  expect(panel.text()).toContain('调用总上限 8 次')
  expect(panel.text()).toContain('负责人 3 次')
  const snapshot = must(wrapper, '.model-snapshot')
  expect(snapshot.text()).toContain('模型一')
  expect(snapshot.text()).toContain('渠道：CODEX')
  expect(snapshot.text()).toContain('模型：gpt-5')
  expect(snapshot.text()).toContain('强度：high')
  expect(snapshot.text()).toContain('版本：p1')
  expect(snapshot.text()).toContain('方式：cli')
  expect(snapshot.text()).toContain('本地模型')
  expect(snapshot.text()).toContain('渠道：LOCAL')
  expect(snapshot.text()).toContain('强度：默认')
  expect(snapshot.text()).toContain('通道版本：rrrrrrrrrr')

  const roles = must(wrapper, '.snapshot-roles')
  expect(roles.text()).toContain('负责人')
  expect(roles.text()).toContain('渠道 CODEX')
  expect(roles.text()).toContain('模型 gpt-5')
  expect(roles.text()).toContain('强度 high')
  expect(roles.text()).toContain('版本 p1')
  expect(roles.text()).toContain('算法')
  expect(roles.text()).toContain('人工交接')
  expect(roles.text()).toContain('研究员')
  expect(roles.text()).toContain('脚本（不调用模型）')
  expect(roles.findAll('.snapshot-role-row')).toHaveLength(5)

  const rows = wrapper.findAll('.call-row')
  expect(rows).toHaveLength(4)
  expect(rows[0].text()).toContain('负责人')
  expect(rows[0].text()).toContain('成功')
  expect(rows[0].text()).toContain('CODEX')
  expect(rows[0].text()).toContain('gpt-5')
  expect(rows[0].text()).toContain('high')
  expect(rows[0].text()).toContain('1500 ms')
  expect(rows[0].text()).toContain('$0.0123')
  expect(rows[0].text()).toContain('模型一')
  expect(rows[1].text()).toContain('研究员')
  expect(rows[1].text()).toContain('失败')
  expect(rows[1].text()).toContain('TIMEOUT')
  expect(rows[1].text()).toContain('未知（未记录）')
  expect(rows[2].text()).toContain('审查')
  expect(rows[2].text()).toContain('已中断')
  expect(rows[2].text()).toContain('0 ms')
  expect(rows[2].text()).toContain('$0.00')
  expect(rows[3].text()).toContain('算法')
  expect(rows[3].text()).toContain('运行中')
  expect(wrapper.findAll('.model-calls th').map((item) => item.text()).join(' ')).toContain(
    '调用费用',
  )

  const stagePanel = must(wrapper, '.stages-panel')
  expect(stagePanel.text()).toContain('阶段复盘')
  expect(stagePanel.text()).toContain('共 3 条')
  const stageRows = stagePanel.findAll('tbody tr')
  expect(stageRows).toHaveLength(3)
  expect(stageRows[0].text()).toContain('研究员')
  expect(stageRows[0].text()).toContain('人工')
  expect(stageRows[0].text()).toContain('lookback 8')
  expect(stageRows[0].text()).toContain('先试')
  expect(stageRows[1].text()).toContain('审查')
  expect(stageRows[1].text()).toContain('同意')
  expect(stageRows[2].text()).toContain('负责人')
  expect(stageRows[2].text()).toContain('继续')

  const legacy = mount(JobDetail, {
    props: {
      job: {
        ...makeJob(),
        config: { ...defaultConfig(), params: { plugin: 'slope' } },
        stages: undefined,
        model_profiles: undefined,
        model_calls: undefined,
      } as never,
      loading: false,
      error: null,
      actionError: null,
      pendingKey: null,
    } as never,
  })
  expect(legacy.find('.model-panel').exists()).toBe(false)
  expect(legacy.find('.stages-panel').exists()).toBe(false)

  const empty = mount(JobDetail, {
    props: {
      job: makeJob() as never,
      loading: false,
      error: null,
      actionError: null,
      pendingKey: null,
    } as never,
  })
  expect(empty.find('.model-panel').text()).toContain('尚无模型调用记录')
  expect(empty.find('.stages-panel').text()).toContain('尚无逐角色阶段记录')
})

async function settle() {
  await flushPromises()
}

function mountHandoff(context: Record<string, unknown>, overrides: Record<string, unknown> = {}) {
  return mount(JobDetail, {
    props: {
      job: makeJob({
        state: 'waiting',
        handoff: { handoff_id: 'h-cur', context },
        ...overrides,
      }) as never,
      profiles: profiles as never,
      loading: false,
      error: null,
      actionError: null,
      pendingKey: null,
    } as never,
  })
}

it('assembles manual proposals from binding allowed enums, note and approve', async () => {
  const researcher = mountHandoff({
    role: 'researcher',
    binding: { allowed: { lookback: { type: 'int', enum: [5, 3, 8] }, note: { type: 'str' } } },
  })
  const form = must(researcher, '.proposal-form')
  expect(form.text()).toContain('lookback')
  expect(form.text()).toContain('交接说明')
  await form.trigger('submit')
  await settle()
  expect(researcher.get('[role="alert"]').text()).toContain('请至少选择一个参数')
  expect(researcher.emitted('reply')).toBeUndefined()
  await must(form, 'select[aria-label="lookback"]').setValue('2')
  await must(form, 'textarea[aria-label="交接说明"]').setValue('  继续  ')
  await form.trigger('submit')
  await settle()
  expect(researcher.emitted('reply')).toEqual([
    [
      {
        run_id: 'run-1',
        handoff_id: 'h-cur',
        proposal: { lookback: 8, note: '继续' },
      },
    ],
  ])

  const reviewer = mountHandoff({
    role: 'reviewer',
    binding: { allowed: { approve: { type: 'bool' }, note: { type: 'str' } } },
  })
  const reviewForm = must(reviewer, '.proposal-form')
  await reviewForm.trigger('submit')
  await settle()
  expect(reviewer.get('[role="alert"]').text()).toContain('请选择通过或退回')
  await must(reviewForm, 'select[aria-label="审查结论"]').setValue('false')
  await must(reviewForm, 'textarea[aria-label="交接说明"]').setValue('风险高')
  await reviewForm.trigger('submit')
  await settle()
  expect(reviewer.emitted('reply')?.[0]?.[0]).toMatchObject({
    proposal: { approve: false, note: '风险高' },
  })

  const lead = mountHandoff({
    role: 'lead',
    binding: { allowed: { note: { type: 'str' } } },
  })
  const leadForm = must(lead, '.proposal-form')
  await leadForm.trigger('submit')
  await settle()
  expect(lead.get('[role="alert"]').text()).toContain('请填写交接说明')
  await must(leadForm, 'textarea[aria-label="交接说明"]').setValue('先验证')
  await leadForm.trigger('submit')
  await settle()
  expect(lead.emitted('reply')?.[0]?.[0]).toMatchObject({ proposal: { note: '先验证' } })

  const fixed = mountHandoff({
    role: 'researcher',
    binding: { allowed: { note: { type: 'str' } } },
  })
  const fixedForm = must(fixed, '.proposal-form')
  await fixedForm.trigger('submit')
  await settle()
  expect(fixed.get('[role="alert"]').text()).toContain('请填写交接说明')
  await must(fixedForm, 'textarea[aria-label="交接说明"]').setValue('参数固定')
  await fixedForm.trigger('submit')
  await settle()
  expect(fixed.emitted('reply')?.[0]?.[0]).toMatchObject({ proposal: { note: '参数固定' } })

  const legacyStructured = mountHandoff({
    binding: { allowed: { window: { type: 'int', enum: [2, 4] } } },
  })
  const legacyForm = must(legacyStructured, '.proposal-form')
  await must(legacyForm, 'select[aria-label="window"]').setValue('1')
  await legacyForm.trigger('submit')
  await settle()
  expect(legacyStructured.emitted('reply')?.[0]?.[0]).toMatchObject({
    proposal: { window: 4 },
  })
})

it('shows privacy hint for lead and analyst handoff notes', () => {
  for (const role of ['lead', 'analyst']) {
    const wrapper = mountHandoff({
      role,
      binding: { allowed: { note: { type: 'str' } } },
    })
    const form = must(wrapper, '.proposal-form')
    expect(form.text()).toContain('方向说明会提供给后续模型')
    expect(form.text()).toContain('请勿填写敏感信息')
    expect(must(form, 'textarea[aria-label="交接说明"]').exists()).toBe(true)
  }
  for (const role of ['researcher', 'reviewer']) {
    const wrapper = mountHandoff({
      role,
      binding: { allowed: { approve: { type: 'bool' }, note: { type: 'str' } } },
    })
    const form = must(wrapper, '.proposal-form')
    expect(form.text()).toContain('交接说明')
    expect(form.text()).not.toContain('请勿填写敏感信息')
  }
})

it('renders one text input for every handoff note', () => {
  for (const role of ['researcher', 'engineer', 'reviewer', 'lead', 'analyst']) {
    const wrapper = mountHandoff({
      role,
      binding: { allowed: { note: { type: 'str' } } },
    })
    const form = must(wrapper, '.proposal-form')
    expect(form.findAll('#proposal-note')).toHaveLength(1)
    expect(form.get('#proposal-note').element.tagName).toBe('TEXTAREA')
    expect(form.find('.note-privacy').exists()).toBe(['lead', 'analyst'].includes(role))
  }
})

it('uses the same Unicode note limit for manual and automatic handoffs', async () => {
  const allowed = { note: { type: 'str' } }
  for (const role of ['lead', 'analyst', 'reviewer', 'engineer']) {
    const reviewer = role === 'reviewer'
    const binding = { allowed: reviewer ? { approve: { type: 'bool' }, ...allowed } : allowed }
    const view = mountHandoff({ role, binding })
    const field = view.get('#proposal-note')
    const exact = '🦉'.repeat(500)
    if (reviewer) await view.get('#proposal-approve').setValue('false')
    await field.setValue(exact + '字')
    await view.get('.proposal-form').trigger('submit')
    expect(view.emitted('reply')).toBeUndefined()
    expect(view.get('.proposal-form [role="alert"]').text()).toContain('不能超过 500 字')
    await field.setValue(exact)
    await view.get('.proposal-form').trigger('submit')
    expect(view.emitted('reply')?.[0]?.[0]).toMatchObject({ proposal: { note: exact } })
    expect(field.attributes('maxlength')).toBeUndefined()
    expect(view.get('.proposal-field:last-of-type, .proposal-form').text()).toContain('500 / 500')
    view.unmount()
  }
})

it('keeps unknown costs separate from zero and very small billed values', () => {
  const view = mountHandoff({ role: 'lead' }, {
    model_calls: [...modelCalls.slice(0, 3), { ...modelCalls[3], cost_usd: 0.0000001 }],
  })
  expect(view.get('.model-panel .section-head').text()).toContain('已记录费用 $0.0123')
  expect(view.get('.model-panel .section-head').text()).toContain('1 次费用未知')
  expect(view.findAll('.call-cost').map(cell => cell.text())).toEqual(
    ['$0.0123', '未知（未记录）', '$0.00', '<$0.000001'],
  )
  const allUnknown = mountHandoff({}, { model_calls: [modelCalls[1]] })
  expect(allUnknown.get('.model-panel .section-head').text()).toContain('1 次费用未知')
  expect(allUnknown.get('.model-panel .section-head').text()).not.toContain('$0.00')
  const huge = mountHandoff({}, { model_calls: [{ ...modelCalls[0], cost_usd: 1e21 }] })
  expect(huge.get('.call-cost').text()).toBe('$1e+21')
})


it('matches the planned trial count and template version across list and job detail', async () => {
  const {default: JobList} = await import('./JobList.vue')
  const current = makeJob()
  const config = {...current.config, budget:100}
  config.design.role_limits.lead=10
  const job = {...current,config,model_profiles:profiles,model_calls:modelCalls}
  const templates=['a'.repeat(64),'b'.repeat(64)].map(id=>({id,name:'同名研究',config}))
  const list=mount(JobList,{props:{
    jobs:[job] as never, jobsLoading:false,jobsError:null,templates:templates as never,
    templatesLoading:false,templatesError:null,pendingKey:null,
  }})
  const detail=mount(JobDetail,{props:{
    job:job as never,loading:false,error:null,actionError:null,pendingKey:null,
  }})
  for (const view of [list,detail]) {
    expect(view.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('100')
    expect(view.text()).toContain('1 / 1')
    expect(view.text()).toContain('预算 100')
  }
  expect(detail.get('.model-limits').text()).toContain('负责人 8 次')
  expect(detail.get('.model-limits').text()).not.toContain('负责人 10 次')
  const choices=list.findAll('.template-row')
  expect(choices[0].text()).toContain('版本 aaaaaaaaaa')
  expect(choices[1].text()).toContain('版本 bbbbbbbbbb')
  expect(choices[1].text()).toContain('调用总上限 8 次')
  await choices[1].get('button').trigger('click')
  expect(list.emitted('apply-template')).toEqual([[templates[1].id]])
  expect(list.emitted('action')).toBeUndefined()
  await detail.setProps({job:{...job,config:{...config,budget:2,candidates:3}} as never})
  expect(detail.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('50')
  detail.unmount()
  list.unmount()
})
