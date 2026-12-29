// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { command, get } from '../api'
import JobDetail from './JobDetail.vue'
import Page from './Page.vue'
import { defaultConfig } from './logic'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))
afterEach(() => {
  vi.resetAllMocks()
})

const profiles = [
  {
    id: 'p1',
    name: '模型一',
    model: 'gpt-5',
    mode: 'cli',
    provider: 'CODEX',
    effort: 'high',
  },
  { id: 'p2', name: '模型二', model: 'local-m', mode: 'command', provider: 'LOCAL', effort: '' },
  { id: 'p3', name: '人工', model: 'manual', mode: 'manual' },
]

const modelProfiles = [
  {
    id: 'p1',
    name: '模型一',
    model: 'gpt-5',
    mode: 'cli',
    provider: 'CODEX',
    effort: 'high',
  },
  { id: 'p2', name: '模型二', model: 'local-m', mode: 'command', provider: 'LOCAL', effort: '' },
]

const modelCalls = [
  {
    id: 'c-old',
    run_id: 'run-r',
    handoff_id: 'h-old',
    role: 'lead',
    profile_id: 'p1',
    provider: 'CODEX',
    model: 'gpt-5',
    effort: 'high',
    mode: 'cli',
    state: 'failed',
    error: 'OLD',
    started_at: '2025-01-02T08:20:00',
    elapsed_ms: 100,
    cost_usd: 0.01,
  },
  {
    id: 'c1',
    run_id: 'run-r',
    handoff_id: 'h-cur',
    role: 'lead',
    profile_id: 'p1',
    provider: 'CODEX',
    model: 'gpt-5',
    effort: 'high',
    mode: 'cli',
    state: 'success',
    error: '',
    started_at: '2025-01-02T08:30:00',
    elapsed_ms: 1200,
    cost_usd: 0.0123,
  },
  {
    id: 'c2',
    run_id: 'run-r',
    handoff_id: 'h-cur',
    role: 'lead',
    profile_id: 'p1',
    provider: 'CODEX',
    model: 'gpt-5',
    effort: 'high',
    mode: 'cli',
    state: 'failed',
    error: 'TIMEOUT',
    started_at: '2025-01-02T08:31:00',
    elapsed_ms: 30000,
    cost_usd: 0.0123,
  },
  {
    id: 'c3',
    run_id: 'run-r',
    handoff_id: 'h-cur',
    role: 'lead',
    profile_id: 'p1',
    provider: 'CODEX',
    model: 'gpt-5',
    effort: 'high',
    mode: 'cli',
    state: 'interrupted',
    error: 'CANCELLED',
    started_at: '2025-01-02T08:32:00',
    elapsed_ms: 200,
    cost_usd: 0.02,
  },
]

function makeJob(overrides: Record<string, unknown> = {}) {
  return {
    run_id: 'run-r',
    name: '重试研究',
    layer: 'L2',
    state: 'waiting',
    revision: 7,
    completed: 1,
    best_score: 0.1,
    created_at: '2025-01-02T08:00:00Z',
    reason: 'MODEL_FAILED',
    config: {
      ...defaultConfig(),
      name: '重试研究',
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
        role_limits: { lead: 2 },
      },
    },
    trials: [],
    handoff: {
      handoff_id: 'h-cur',
      context: {
        role: 'lead',
        binding: { allowed: { note: { type: 'str' } } },
      },
    },
    bridge_status: 'manual_required',
    model_profiles: modelProfiles,
    model_calls: modelCalls,
    ...overrides,
  }
}

function must(w: VueWrapper | DOMWrapper<Element>, selector: string) {
  const found = w.find(selector)
  expect(found.exists(), `missing selector ${selector}`).toBe(true)
  return found
}

function buttonByText(w: VueWrapper | DOMWrapper<Element>, text: string) {
  const found = w.findAll('button').find((button) => button.text().trim() === text)
  expect(found, `missing button ${text}`).toBeDefined()
  return found as DOMWrapper<Element>
}

async function settle() {
  await flushPromises()
  await flushPromises()
}

function mountDetail(job: Record<string, unknown>, overrides: Record<string, unknown> = {}) {
  return mount(JobDetail, {
    props: {
      job: job as never,
      profiles: profiles as never,
      loading: false,
      error: null,
      actionError: null,
      pendingKey: null,
      ...overrides,
    } as never,
  })
}

it('requires explicit confirmation for retry and switching model only for this handoff', async () => {
  const wrapper = mountDetail(makeJob())
  const retry = must(wrapper, '.model-retry')
  expect(retry.text()).toContain('原配置重试')
  expect(retry.text()).toContain('换模型')
  expect(retry.text()).toContain('转人工')
  expect(retry.text()).toContain('上次失败：CANCELLED')
  expect(wrapper.find('.proposal-form').exists()).toBe(true)
  expect(must(wrapper, '.handoff .manual-note').text()).toContain('自动模型不可用')

  await buttonByText(retry, '原配置重试').trigger('click')
  let confirm = must(wrapper, '.retry-confirm')
  expect(confirm.text()).toContain('原配置重试')
  expect(confirm.text()).toContain('可能产生费用')
  expect(confirm.text()).toContain('$0.02')
  expect(wrapper.emitted('retry-model')).toBeUndefined()
  await buttonByText(confirm, '取消').trigger('click')
  expect(wrapper.find('.retry-confirm').exists()).toBe(false)

  await buttonByText(retry, '原配置重试').trigger('click')
  await buttonByText(must(wrapper, '.retry-confirm'), '确认重试').trigger('click')
  await settle()
  expect(wrapper.emitted('retry-model')?.[0]?.[0]).toEqual({
    run_id: 'run-r',
    handoff_id: 'h-cur',
    expected_revision: 7,
    profile_id: 'p1',
    previous_id: 'c3',
  })

  await buttonByText(retry, '换模型').trigger('click')
  confirm = must(wrapper, '.retry-confirm')
  const select = must(confirm, '#retry-profile')
  expect(select.findAll('option').map((item) => (item.element as HTMLOptionElement).value)).toEqual([
    'p2',
  ])
  expect(confirm.text()).toContain('不改变后续分工')
  expect(confirm.text()).toContain('模型二')
  await select.setValue('p2')
  await buttonByText(confirm, '确认重试').trigger('click')
  await settle()
  expect(wrapper.emitted('retry-model')?.[1]?.[0]).toEqual({
    run_id: 'run-r',
    handoff_id: 'h-cur',
    expected_revision: 7,
    profile_id: 'p2',
    previous_id: 'c3',
  })

  await buttonByText(retry, '转人工').trigger('click')
  await settle()
  expect(must(wrapper, '.manual-hint').text()).toContain('人工')
  expect(wrapper.emitted('retry-model')).toHaveLength(2)
})

it('shows retry queued and pending states and keeps records when taking over manually', async () => {
  const wrapper = mountDetail(makeJob())
  expect(wrapper.findAll('.call-row')).toHaveLength(4)
  await wrapper.setProps({ job: makeJob({ bridge_status: 'requested' }) as never })
  await settle()
  expect(must(wrapper, '.retry-requested').text()).toContain('正在重试')
  expect(
    must(wrapper, '.model-retry')
      .findAll('button')
      .some((button) => button.text().trim() === '原配置重试'),
  ).toBe(false)
  await wrapper.setProps({ job: makeJob() as never, pendingKey: 'models:run-r' })
  await settle()
  expect(buttonByText(must(wrapper, '.model-retry'), '原配置重试').attributes('disabled')).toBeDefined()
  expect(wrapper.findAll('.call-row')).toHaveLength(4)
})

it('disables switching model when no other automatic profile exists', () => {
  const wrapper = mountDetail(makeJob(), {
    profiles: [profiles[0], profiles[2]],
  })
  const retry = must(wrapper, '.model-retry')
  expect(buttonByText(retry, '换模型').attributes('disabled')).toBeDefined()
  expect(retry.text()).toContain('没有其他可用自动模型配置')
})

it('page submits models retry with exact protocol, refreshes detail and surfaces errors without resend', async () => {
  const initialJob = makeJob({
    model_calls: [modelCalls[1], modelCalls[2], modelCalls[0]],
    bridge_status: 'manual_required',
  })
  const requestedJob = makeJob({
    model_calls: [modelCalls[1], modelCalls[2]],
    bridge_status: 'requested',
  })
  const data: Record<string, unknown> = {
    jobs: [initialJob],
    templates: [],
    profiles,
    options: {
      project: 'orchard',
      project_id: '7'.repeat(32),
      run_id: '1'.repeat(64),
      framework: '0.1.0',
      fills: 25,
      releases: {},
      catalog: { L2: [], L3: [], L4: [] },
    },
    'jobs/run-r': initialJob,
  }
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    const key = path.replace('/api/studio/', '')
    const value = data[key]
    if (value === undefined) throw new Error(`未找到 ${key}`)
    return value as never
  })
  vi.mocked(command).mockReset().mockResolvedValue({ ok: true, queued: true } as never)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/research', component: Page }],
  })
  await router.push('/research?id=run-r')
  await router.isReady()
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  })
  const wrapper = mount(Page, {
    global: { plugins: [router, [VueQueryPlugin, { queryClient: client }]] },
  })
  await vi.waitFor(() => expect(wrapper.find('.model-panel').exists()).toBe(true))
  expect(wrapper.find('.proposal-form').exists()).toBe(true)
  await buttonByText(must(wrapper, '.model-retry'), '原配置重试').trigger('click')
  data['jobs/run-r'] = requestedJob
  data.jobs = [requestedJob]
  await buttonByText(must(wrapper, '.retry-confirm'), '确认重试').trigger('click')
  await vi.waitFor(() =>
    expect(command).toHaveBeenCalledWith(
      'models',
      'retry',
      {
        run_id: 'run-r',
        handoff_id: 'h-cur',
        expected_revision: 7,
        profile_id: 'p1',
        previous_id: 'c2',
      },
      expect.any(String),
    ),
  )
  await vi.waitFor(() => expect(wrapper.find('.retry-requested').exists()).toBe(true))
  expect(wrapper.get('.retry-requested').text()).toContain('正在重试')
  const detailGets = vi
    .mocked(get)
    .mock.calls.filter((call) => call[0] === '/api/studio/jobs/run-r')
  expect(detailGets.length).toBeGreaterThanOrEqual(2)

  const failed = await (async () => {
    data['jobs/run-r'] = initialJob
    data.jobs = [initialJob]
    vi.mocked(command).mockReset().mockRejectedValueOnce(new Error('MODEL_CALLS_DISABLED'))
    const router2 = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/research', component: Page }],
    })
    await router2.push('/research?id=run-r')
    await router2.isReady()
    const client2 = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: Infinity } },
    })
    const view = mount(Page, {
      global: { plugins: [router2, [VueQueryPlugin, { queryClient: client2 }]] },
    })
    await vi.waitFor(() => expect(view.find('.model-panel').exists()).toBe(true))
    await buttonByText(must(view, '.model-retry'), '原配置重试').trigger('click')
    await buttonByText(must(view, '.retry-confirm'), '确认重试').trigger('click')
    await vi.waitFor(() => expect(view.text()).toContain('MODEL_CALLS_DISABLED'))
    expect(vi.mocked(command)).toHaveBeenCalledTimes(1)
    view.unmount()
  })()
  void failed
  wrapper.unmount()
})

it('keeps manual takeover available when the host declines calls on recovery', async () => {
  const wrapper = mountDetail(makeJob({ bridge_reason: 'MODEL_CALLS_DISABLED' }))
  expect(must(wrapper, '.handoff .manual-note').text()).toContain('模型调用未开启')
  expect(wrapper.find('.model-retry').exists()).toBe(false)
  expect(wrapper.find('.proposal-form').exists()).toBe(true)
  await wrapper.setProps({ job: makeJob({ bridge_reason: 'MODEL_CONFIRMATION_REQUIRED' }) as never })
  expect(must(wrapper, '.handoff .manual-note').text()).toContain('授权')
  expect(wrapper.find('.model-retry').exists()).toBe(false)
})

it('keeps retry confirmation for an unchanged refresh only', async () => {
  const wrapper = mountDetail(makeJob())
  await buttonByText(wrapper, '换模型').trigger('click')
  await wrapper.setProps({ job: makeJob() as never })
  expect(wrapper.find('.retry-confirm').exists()).toBe(true)
  await wrapper.setProps({ job: makeJob({ revision: 8 }) as never })
  expect(wrapper.find('.retry-confirm').exists()).toBe(false)
  await buttonByText(wrapper, '换模型').trigger('click')
  await wrapper.setProps({ profiles: [profiles[0], { ...profiles[1], id: 'p4' }] as never })
  expect(wrapper.find('.retry-confirm').exists()).toBe(false)
  expect(wrapper.emitted('retry-model')).toBeUndefined()
})

it('labels every field in a stacked call record on small screens', () => {
  const wrapper = mountDetail(makeJob())
  const row = must(wrapper, '.model-calls .call-row')
  expect(row.findAll('td').map(cell => cell.attributes('data-label'))).toEqual([
    '角色与配置', '状态', '模型信息', '开始时间', '耗时', '调用费用', '失败信息',
  ])
})

it('explains a spent call budget and never offers an unusable retry', () => {
  const wrapper = mountDetail(makeJob({ bridge_reason: 'CALL_LIMIT' }))
  expect(wrapper.get('.manual-note').text()).toContain('已达到调用上限')
  expect(wrapper.find('.model-retry').exists()).toBe(false)
  expect(wrapper.find('.proposal-form').exists()).toBe(true)
})

it('preserves the call audit when alternate profiles cannot load', async () => {
  vi.mocked(get).mockRejectedValueOnce(new Error('读取失败'))
  const empty = modelCalls.map(call => ({ ...call, error: '' }))
  const wrapper = mountDetail(makeJob({ model_calls: empty }), { profiles: undefined })
  await settle()
  expect(wrapper.get('.model-retry').text()).toContain('读取模型配置失败')
  expect(wrapper.findAll('.call-row')).toHaveLength(empty.length)
  expect(wrapper.emitted('retry-model')).toBeUndefined()
})

it('keeps manual reply and retry actions consistent with the live handoff', async () => {
  const first = { ...modelCalls[1], state:'running', cost_usd:null }
  const view = mountDetail(makeJob({ bridge_status:'requested', model_calls:[first] }))
  expect(view.find('.proposal-form').exists()).toBe(false)
  expect(view.get('.handoff').text()).toContain('正在调用模型')
  expect(view.text()).not.toContain('重试已排队')
  expect(view.text()).not.toContain('等待负责人人工交接')
  expect(view.text()).not.toContain('手动交接')

  await view.setProps({ job: makeJob({ bridge_status:'requested', model_calls:[modelCalls[2], first] }) as never })
  expect(view.get('.retry-requested').text()).toContain('正在重试')
  expect(view.find('.proposal-form').exists()).toBe(false)

  await view.setProps({ job: makeJob({ state:'paused' }) as never })
  expect(view.find('.retry-actions').exists()).toBe(false)
  expect(view.find('.proposal-form').exists()).toBe(false)
  expect(view.get('.handoff').text()).toContain('已暂停')

  await view.setProps({ job: makeJob({ model_calls:[modelCalls[2], modelCalls[1]] }) as never })
  expect(view.find('.retry-actions').exists()).toBe(false)
  await view.setProps({ job: makeJob() as never })
  expect(view.find('.proposal-form').exists()).toBe(true)
  await buttonByText(view, '原配置重试').trigger('click')
  await view.setProps({ job:makeJob({ state:'paused' }) as never })
  expect(view.find('.retry-confirm').exists()).toBe(false)
  expect(view.emitted('retry-model')).toBeUndefined()
})

it('uses the latest failed attempt as the retry display when a replacement is absent from the loaded list', async () => {
  const alt={ ...modelCalls[2], profile_id:'different-profile', provider:'ALT', model:'other', effort:'low' }
  const wrapper=mountDetail(makeJob({model_calls:[alt]}),{profiles:null})
  await buttonByText(wrapper, '原配置重试').trigger('click')
  const confirm = wrapper.get('.retry-target')
  for (const value of ['渠道 ALT','模型 other','强度 low','版本 different-']) {
    expect(confirm.text()).toContain(value)
  }
  await buttonByText(wrapper, '确认重试').trigger('click')
  expect(wrapper.emitted('retry-model')?.[0]?.[0]).toMatchObject({
    handoff_id:'h-cur', previous_id:alt.id, profile_id:'different-profile',
  })
})


it('describes channel rejection for retry actions without copying diagnostics', async () => {
  const wrapper = mountDetail(makeJob(), { actionError: '请核对任务参数和版本 · CHANNEL_EFFORT_UNAVAILABLE' })
  const warning = () => wrapper.get('.banner.error').text()
  expect(warning()).toBe('强度不在模型支持列表中（CHANNEL_EFFORT_UNAVAILABLE）')
  await wrapper.setProps({actionError:'CHANNEL_OUTPUT_INVALID: /private/secret'})
  expect(warning()).toBe('模型通道输出格式无效（CHANNEL_OUTPUT_INVALID）')
  await wrapper.setProps({actionError:'任务已变更 · STALE_REVISION'})
  expect(warning()).toBe('任务已变更 · STALE_REVISION')
  wrapper.unmount()
})

it('withdraws outstanding retry permission when a CLI is turned off and still offers a replacement',async()=>{
  const channel=(enabled:boolean)=>({provider:'CODEX',name:'Codex',mode:'cli',revision:'r',installed:true,
    models:[{id:'gpt-5',efforts:['high']}],
    agent:{command:'codex',source:'path',supported:true,enabled,config_revision:'c',catalog:'cache'}})
  const original={...profiles[0],revision:'r'}
  const choices=[original,{...original,id:'p4'},profiles[1]]
  const wrapper=mountDetail(makeJob(),{profiles:choices,channels:[channel(true)]})
  const originalButton=()=>buttonByText(wrapper,'原配置重试')
  await originalButton().trigger('click')
  expect(wrapper.find('.retry-confirm').exists()).toBe(true)
  await wrapper.setProps({channels:[channel(false)]} as never)
  expect(wrapper.find('.retry-confirm').exists()).toBe(false)
  expect(originalButton().attributes('disabled')).toBeDefined()
  expect(wrapper.get('.model-retry').text()).toContain('已停用')
  await originalButton().trigger('click')
  expect(wrapper.find('.retry-confirm').exists()).toBe(false)
  await wrapper.setProps({job:makeJob({bridge_reason:'AGENT_DISABLED'})} as never)
  await buttonByText(wrapper,'换模型').trigger('click')
  expect(wrapper.get('#retry-profile').findAll('option').map(o=>o.attributes('value'))).toEqual(['p2'])
  await buttonByText(wrapper,'确认重试').trigger('click')
  expect(wrapper.emitted('retry-model')?.[0]?.[0]).toMatchObject({profile_id:'p2'})
  await wrapper.setProps({channels:null} as never)
  expect(originalButton().attributes('disabled')).toBeDefined()
  expect(wrapper.get('.model-retry').text()).toContain('暂时无法核对')
  wrapper.unmount()
})
