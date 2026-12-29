// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import Settings from '../Settings.vue'
import ModelCenter from './ModelCenter.vue'
import JobDetail from '../research/JobDetail.vue'
import { command, get } from '../api'
import {
  normalizeAgent,
  profileAdapter,
  profileConfirmNotices,
  UNBOUND_ADAPTER_NOTICE,
  type AgentChannelLike,
} from './agent-logic'
import { channelModelOptions, type Channel } from './settings-logic'
import { ORCA_HANDOFF_NOTICE } from './agent-display'
import { defaultConfig } from '../research/logic'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => vi.resetAllMocks())

const DEFAULT_MODEL = '@agent-default'
const rev = (letter: string) => letter.repeat(64)

async function settle() {
  await flushPromises()
  await flushPromises()
  await flushPromises()
}

function agentRow(
  provider: string,
  name: string,
  models: Array<{ id: string; efforts: string[] }>,
  agentOverrides: Record<string, unknown> = {},
  channelOverrides: Record<string, unknown> = {},
) {
  return {
    provider,
    name,
    mode: 'cli',
    installed: true,
    auth: 'unknown',
    models,
    revision: rev('a'),
    description: '',
    ...channelOverrides,
    agent: {
      command: provider.toLowerCase(),
      orca_id: provider.toLowerCase(),
      adapter: 'orca',
      source: 'host',
      catalog: 'orca',
      supported: true,
      enabled: true,
      preferred: false,
      is_default: false,
      model: '',
      effort: '',
      stale: false,
      config_revision: 'cfg-1',
      calls_enabled: false,
      ...agentOverrides,
    },
  }
}

function mountModelCenter(channelResult: unknown) {
  vi.mocked(get).mockImplementation(async (path: string) =>
    (path.endsWith('/channels') ? channelResult : []) as never,
  )
  vi.mocked(command).mockResolvedValue({ ok: true, id: 'x' } as never)
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  })
  return mount(ModelCenter, {
    props: { profiles: [], loading: false, error: '' },
    global: { plugins: [[VueQueryPlugin, { queryClient: client }]] },
  })
}

it('test_coverage_profile_adapter_maps_channels_without_mode', () => {
  const noMode = { provider: 'CODEX', agent: { adapter: 'orca' } } as unknown as AgentChannelLike
  expect(profileAdapter({ mode: 'cli', provider: 'CODEX', model: 'gpt-5' }, [noMode])).toBe(
    'orca',
  )
  expect(profileAdapter({ mode: 'cli', provider: 'CODEX', adapter: 'bridge' }, [noMode])).toBe(
    'bridge',
  )
  expect(profileAdapter({ mode: 'cli', provider: 'CODEX', adapter: 'bogus' }, [noMode])).toBe(
    'orca',
  )
  expect(profileAdapter({ mode: 'manual', provider: 'CODEX', adapter: 'bogus' }, [noMode])).toBe(
    '',
  )
  expect(profileAdapter(null, [noMode])).toBe('')
  expect(profileAdapter([], [noMode])).toBe('')
  expect(profileAdapter({ mode: 'cli', provider: '' }, [noMode])).toBe('')
  expect(profileAdapter({ mode: 'cli', provider: 'CODEX' }, null)).toBe('')
  expect(profileAdapter({ mode: 'cli', provider: 'CODEX' }, 'bad' as never)).toBe('')

  const channels = [
    null,
    { provider: 42, agent: { adapter: 'orca' } },
    { provider: 'OTHER', mode: 'cli', agent: { adapter: 'orca' } },
    { provider: 'CODEX', mode: 'command', agent: { adapter: 'orca' } },
    { provider: 'CODEX', mode: 'cli' },
    { provider: 'COPILOT', mode: 'cli', agent: { adapter: 'weird' } },
    { provider: 'MIRROR', mode: 'cli', agent: { adapter: 'native' } },
  ] as unknown as AgentChannelLike[]
  expect(profileAdapter({ mode: 'cli', provider: 'codex' }, channels)).toBe('')
  expect(profileAdapter({ mode: 'cli', provider: 'COPILOT' }, channels)).toBe('unbound')
  expect(profileAdapter({ mode: 'cli', provider: 'mirror' }, channels)).toBe('native')

  expect(profileConfirmNotices(null as never, null)).toEqual([])
  expect(profileConfirmNotices(undefined as never, null)).toEqual([])
  expect(profileConfirmNotices([], null)).toEqual([])
  expect(
    profileConfirmNotices(
      [
        { mode: 'cli', provider: 'CODEX' },
        { mode: 'cli', provider: 'CURSOR' },
        { mode: 'manual', provider: 'CODEX' },
      ],
      [
        { provider: 'CODEX', agent: { adapter: 'orca' } },
        { provider: 'CURSOR', agent: { adapter: 'unbound' } },
      ] as unknown as AgentChannelLike[],
    ),
  ).toEqual([ORCA_HANDOFF_NOTICE, UNBOUND_ADAPTER_NOTICE])
  expect(
    profileConfirmNotices([{ mode: 'cli', provider: 'CODEX', adapter: 'bridge' }], null),
  ).toEqual([])
})

it('test_coverage_channel_model_options_handles_defensive_efforts', () => {
  expect(channelModelOptions(undefined)).toEqual([])
  const channel: Channel = {
    provider: 'CODEX',
    name: 'Codex',
    mode: 'cli',
    installed: true,
    auth: 'unknown',
    models: [{ id: 'm1', efforts: undefined as unknown as string[] }],
    revision: rev('c'),
    description: '',
    agent: normalizeAgent({
      command: 'codex',
      orca_id: 'codex',
      adapter: 'orca',
      source: 'host',
      catalog: 'orca',
      supported: true,
      enabled: true,
      preferred: false,
      is_default: false,
      model: '',
      effort: '',
      stale: false,
      config_revision: 'cfg-1',
      calls_enabled: false,
    }),
  }
  expect(channelModelOptions(channel)).toEqual([{ id: 'm1', efforts: [] }])
  const special: Channel = {
    ...channel,
    models: [{ id: DEFAULT_MODEL, efforts: ['high'] }],
  }
  expect(channelModelOptions(special)).toEqual([{ id: DEFAULT_MODEL, efforts: [] }])
})

it('test_coverage_model_center_use_agent_guards', async () => {
  let release: (value: unknown) => void = () => {}
  const disabled = agentRow('CODEX', 'Codex', [{ id: 'gpt-5', efforts: ['high'] }], {
    enabled: false,
  })
  const wrapper = mountModelCenter([disabled])
  await settle()
  const api = wrapper.vm as unknown as {
    useAgent: (provider: string, draft?: { model: string; effort: string }) => boolean
  }
  expect(api.useAgent('CODEX')).toBe(false)
  await nextTick()
  expect(wrapper.get('.profile-creator [role="alert"]').text()).toContain(
    '该智能体当前不可用于新建配置',
  )
  expect(api.useAgent('MISSING')).toBe(false)
  await nextTick()
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()

  const valid = agentRow('CODEX', 'Codex', [{ id: 'gpt-5', efforts: ['high'] }])
  const view = mountModelCenter([valid])
  await settle()
  vi.mocked(get).mockImplementation(() => new Promise((resolve) => { release = resolve }) as never)
  const refresh = view.findAll('button').find((item) => item.text().trim() === '刷新登记')!
  await refresh.trigger('click')
  await nextTick()
  const viewApi = view.vm as unknown as {
    useAgent: (provider: string, draft?: { model: string; effort: string }) => boolean
  }
  expect(viewApi.useAgent('CODEX')).toBe(false)
  await nextTick()
  expect(view.get('.profile-creator [role="alert"]').text()).toContain('模型通道正在刷新')
  release([valid])
  await settle()
  expect(viewApi.useAgent('CODEX')).toBe(true)
  expect(command).not.toHaveBeenCalled()
  view.unmount()
})

it('test_coverage_agent_settings_model_search_edges', async () => {
  const models = Array.from({ length: 42 }, (_, index) => ({
    id: `codex-${index}`,
    efforts: index % 2 === 0 ? ['low', 'high'] : [],
  }))
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') {
      return [agentRow('CODEX', 'Codex', models)] as never
    }
    if (path === '/api/studio/profiles') return [] as never
    if (path === '/api/studio/team') return {} as never
    if (path === '/api/studio/teams') return [] as never
    if (path === '/api/studio/templates') return [] as never
    return [] as never
  })
  vi.mocked(command).mockResolvedValue({ ok: true, id: 'x' } as never)
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  })
  const wrapper = mount(Settings, {
    global: {
      plugins: [[VueQueryPlugin, { queryClient: client }]],
      stubs: { RouterLink: true },
    },
  })
  await settle()
  const agents = wrapper.get('.agent-settings')
  await agents.get('button[aria-label="展开 Codex"]').trigger('click')
  const detail = agents.get('#agent-detail-CODEX')
  const search = detail.get('input[aria-label="查找 Codex 模型"]')
  await search.setValue('zzz-nothing')
  expect(detail.text()).toContain('没有匹配的模型')
  expect(detail.text()).toContain('匹配 0 个')
  expect(detail.findAll('.model-chip')).toHaveLength(0)
  expect(detail.find('button[aria-label="展开 Codex 模型列表"]').exists()).toBe(false)
  await search.setValue('codex-1')
  expect(detail.findAll('.model-chip')).toHaveLength(11)
  expect(detail.get('.agent-model-chips').classes()).toContain('expanded')
  expect(detail.find('button[aria-label="展开 Codex 模型列表"]').exists()).toBe(false)
  await search.setValue('')
  expect(detail.findAll('.model-chip')).toHaveLength(2)
  expect(detail.find('button[aria-label="展开 Codex 模型列表"]').exists()).toBe(true)
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('test_coverage_job_detail_missing_profile_uses_call_target_checks_and_notice', async () => {
  const job = {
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
        roles: { lead: 'p1', researcher: '', engineer: 'manual', reviewer: '', analyst: '' },
        max_calls: 8,
        role_limits: {},
      },
    },
    trials: [],
    handoff: {
      handoff_id: 'h-cur',
      context: { role: 'lead', binding: { allowed: { note: { type: 'str' } } } },
    },
    bridge_status: 'manual_required',
    model_profiles: [],
    model_calls: [
      {
        id: 'c-failed',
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
        started_at: '2025-01-02T08:30:00',
        elapsed_ms: 100,
        cost_usd: 0.01,
      },
    ],
  }
  vi.mocked(command).mockResolvedValue({ ok: true } as never)
  const otherChannel = agentRow('OTHER', 'Other', [{ id: 'gpt-5', efforts: [] }])
  const blocked = mount(JobDetail, {
    props: {
      job: job as never,
      channels: [otherChannel] as never,
      profiles: null,
      loading: false,
      error: null,
      actionError: null,
      pendingKey: null,
    } as never,
  })
  expect(blocked.get('.model-retry').text()).toContain('通道未登记')
  const blockedRetry = blocked
    .findAll('button')
    .find((item) => item.text().trim() === '原配置重试')!
  expect(blockedRetry.attributes('disabled')).toBeDefined()
  blocked.unmount()

  const validChannel = agentRow('CODEX', 'Codex', [{ id: 'gpt-5', efforts: ['high'] }])
  const allowed = mount(JobDetail, {
    props: {
      job: job as never,
      channels: [validChannel] as never,
      profiles: null,
      loading: false,
      error: null,
      actionError: null,
      pendingKey: null,
    } as never,
  })
  const retry = allowed.get('.model-retry')
  const button = retry.findAll('button').find((item) => item.text().trim() === '原配置重试')!
  expect(button.attributes('disabled')).toBeUndefined()
  await button.trigger('click')
  expect(allowed.get('.retry-confirm').text()).toContain(ORCA_HANDOFF_NOTICE)
  expect(allowed.emitted('retry-model')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()
  allowed.unmount()
})
