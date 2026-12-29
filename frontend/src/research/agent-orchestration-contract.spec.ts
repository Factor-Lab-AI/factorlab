// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import JobForm from './JobForm.vue'
import JobDetail from './JobDetail.vue'
import TeamSection from './wizard/TeamSection.vue'
import ProfileList from '../team/ProfileList.vue'
import { command, get } from '../api'
import { defaultConfig } from './logic'
import { defaultExploreDesign } from './wizard/design'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => vi.resetAllMocks())

const DEFAULT_MODEL = '@agent-default'
const ORCA_NOTICE =
  '普通宿主转交给 Orca 时会在独立工作区创建会话，可能使用智能体自身权限；组合 Agent 计一次框架调用，内部次数与费用可能未知。'

function channelRow(adapter: 'native' | 'orca' | 'bridge' | 'unbound', provider = 'CODEX'): Record<string, unknown> {
  return {
    provider,
    name: 'Codex',
    mode: 'cli',
    installed: true,
    auth: 'unknown',
    models: [{ id: DEFAULT_MODEL, efforts: [] }],
    revision: 'r',
    description: '',
    agent: {
      command: 'codex',
      orca_id: 'codex',
      adapter,
      source: 'host',
      catalog: 'default',
      supported: true,
      enabled: true,
      preferred: false,
      is_default: true,
      model: '',
      effort: '',
      stale: false,
      config_revision: 'cfg-1',
      calls_enabled: false,
    },
  }
}

function profile(id = 'p-orca') {
  return {
    id,
    name: 'Codex · @agent-default',
    model: DEFAULT_MODEL,
    mode: 'cli',
    provider: 'CODEX',
    effort: '',
    revision: 'r',
  }
}

const options = {
  project: 'studio',
  project_id: 'demo',
  run_id: 'r',
  framework: '1',
  fills: 28,
  releases: {},
  catalog: {
    L2: [{ id: 'p', version: '1', params: { lookback: 1 }, choices: { lookback: [1, 2, 3] } }],
    L3: [],
    L4: [],
  },
}

async function settle() {
  await flushPromises()
  await flushPromises()
  await flushPromises()
}

async function mountForm(adapter: 'native' | 'orca' | 'bridge' | 'unbound') {
  const agentRevision = ref(0)
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path.endsWith('/channels')) return [channelRow(adapter)] as never
    if (path.endsWith('/team')) return {} as never
    if (path.endsWith('/teams')) return [] as never
    return [] as never
  })
  const initial = {
    ...defaultConfig(),
    name: '一次研究',
    params: { plugin: 'p' },
    design: {
      ...defaultExploreDesign(),
      roles: { lead: 'p-orca', researcher: '', engineer: '', reviewer: '', analyst: '' },
    },
  }
  const wrapper = mount(JobForm, {
    global: { provide: { agentRevision } },
    props: {
      initial: initial as never,
      profiles: [profile()] as never,
      options: options as never,
      source: 'new',
      optionsError: null,
      startBusy: false,
      templateBusy: false,
      notice: null,
      error: null,
    },
  })
  await settle()
  return wrapper
}

it('test_research_contract_start_confirm_shows_orca_handoff_notice', async () => {
  const wrapper = await mountForm('orca')
  await wrapper.get('form').trigger('submit')
  await settle()
  expect(wrapper.find('.start-confirm').exists()).toBe(true)
  const text = wrapper.get('.start-confirm').text()
  expect(text).toContain(ORCA_NOTICE)
  expect(text).toContain('智能体默认（实际模型未知）')
  expect(text).toContain('强度 智能体自身决定')
  expect(text).not.toContain(DEFAULT_MODEL)
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()

  const unbound = await mountForm('unbound')
  await unbound.get('form').trigger('submit')
  await settle()
  const unboundText = unbound.get('.start-confirm').text()
  expect(unboundText).toContain('未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）')
  expect(unboundText).not.toContain(ORCA_NOTICE)
  unbound.unmount()
})

it('test_research_contract_trial_confirm_shows_notices_and_mapped_profile', async () => {
  const wrapper = mount(TeamSection, {
    props: {
      mode: 'explore',
      roles: { lead: 'p-orca', researcher: '', engineer: '', reviewer: '', analyst: '' },
      maxCalls: 8,
      profiles: [profile()],
      teamLoading: false,
      teamError: null,
      teamLoaded: true,
      roleLimits: {},
      channels: [channelRow('orca')],
      teamTemplates: [],
      teamTemplatesLoading: false,
      teamTemplatesError: null,
      selectedTeamTemplateId: '',
      appliedTeamTemplateId: '',
      profileChecks: {},
      busy: false,
    } as never,
  })
  const row = () => wrapper.findAll('.role-field')[0]
  expect(row().text()).toContain('智能体默认（实际模型未知）')
  expect(row().text()).toContain('强度 智能体自身决定')
  expect(row().text()).not.toContain(DEFAULT_MODEL)
  const button = (text: string) =>
    row()
      .findAll('button')
      .find((item) => item.text().trim() === text)!
  await button('真实试调').trigger('click')
  let panel = row().get('.test-confirm').text()
  expect(panel).toContain(ORCA_NOTICE)
  expect(panel).toContain('智能体默认（实际模型未知）')
  expect(panel).not.toContain(DEFAULT_MODEL)
  await button('取消').trigger('click')

  await wrapper.setProps({ channels: [channelRow('unbound')] } as never)
  await settle()
  await button('真实试调').trigger('click')
  panel = row().get('.test-confirm').text()
  expect(panel).toContain('未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）')
  expect(panel).not.toContain(ORCA_NOTICE)
  wrapper.unmount()
})

it('test_research_contract_profile_list_maps_versions_and_codes', async () => {
  vi.mocked(command)
    .mockResolvedValueOnce({ ok: true, ready: false, reason: 'CHANNEL_ADAPTER_REQUIRED' } as never)
    .mockResolvedValueOnce({ ok: true, ready: false, reason: 'CHANNEL_CATALOG_INVALID' } as never)
  const wrapper = mount(ProfileList, {
    props: {
      profiles: [profile()],
      channels: [channelRow('orca')] as never,
    },
  })
  const text = wrapper.text()
  expect(text).toContain('Codex · 智能体默认')
  expect(text).toContain('智能体默认（实际模型未知）')
  expect(text).toContain('强度 智能体自身决定')
  expect(text).not.toContain(DEFAULT_MODEL)
  const trial = wrapper
    .findAll('button')
    .find((item) => item.text().trim() === '试调')!
  await trial.trigger('click')
  await settle()
  const confirm = wrapper.get('.trial-confirm').text()
  expect(confirm).toContain(ORCA_NOTICE)
  expect(confirm).toContain('模型 智能体默认（实际模型未知）')
  expect(confirm).toContain('强度 智能体自身决定')
  expect(confirm).not.toContain(DEFAULT_MODEL)

  const check = wrapper
    .findAll('button')
    .find((item) => item.text().trim() === '静态检查')!
  await check.trigger('click')
  await settle()
  expect(wrapper.text()).toContain('未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）')
  await check.trigger('click')
  await settle()
  expect(wrapper.text()).toContain('宿主同步目录无效（CHANNEL_CATALOG_INVALID）')
  wrapper.unmount()

  const unbound = mount(ProfileList, {
    props: {
      profiles: [profile()],
      channels: [channelRow('unbound')] as never,
    },
  })
  await unbound
    .findAll('button')
    .find((item) => item.text().trim() === '试调')!
    .trigger('click')
  await settle()
  expect(unbound.get('.trial-confirm').text()).toContain(
    '未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）',
  )
  unbound.unmount()
})

it('test_research_contract_job_detail_maps_agent_default_and_new_codes', async () => {
  const job = {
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
        roles: { lead: 'p-orca', researcher: '', engineer: '', reviewer: '', analyst: '' },
        max_calls: 8,
        role_limits: {},
      },
    },
    trials: [],
    handoff: null,
    model_profiles: [profile()],
    model_calls: [
      {
        id: 'c1',
        run_id: 'run-1',
        handoff_id: 'h1',
        role: 'lead',
        profile_id: 'p-orca',
        provider: 'CODEX',
        model: DEFAULT_MODEL,
        effort: '',
        mode: 'cli',
        state: 'success',
        error: '',
        started_at: '2025-01-02T08:30:00',
        elapsed_ms: 1500,
        cost_usd: 0.01,
      },
    ],
  }
  const wrapper = mount(JobDetail, {
    props: {
      job: job as never,
      channels: [channelRow('orca')] as never,
      profiles: [profile()] as never,
      loading: false,
      error: null,
      actionError: null,
      pendingKey: null,
    } as never,
  })
  const panel = wrapper.get('.model-panel')
  expect(panel.text()).toContain('模型：智能体默认（实际模型未知）')
  expect(panel.text()).toContain('强度：智能体自身决定')
  expect(panel.text()).toContain('模型：智能体默认（实际模型未知）')
  const html = wrapper.html()
  expect(panel.text()).not.toContain(DEFAULT_MODEL)
  expect(html).toContain('Codex · 智能体默认')
  expect(panel.text()).toContain('模型 智能体默认（实际模型未知）')

  await wrapper.setProps({ actionError: 'CHANNEL_ADAPTER_REQUIRED' } as never)
  expect(wrapper.get('.banner.error').text()).toBe(
    '未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）',
  )
  await wrapper.setProps({ actionError: 'CHANNEL_CATALOG_INVALID: /private/secret' } as never)
  expect(wrapper.get('.banner.error').text()).toBe(
    '宿主同步目录无效（CHANNEL_CATALOG_INVALID）',
  )
  wrapper.unmount()
})
