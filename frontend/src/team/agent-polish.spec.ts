// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import Settings from '../Settings.vue'
import TeamSection from '../research/wizard/TeamSection.vue'
import { command, get } from '../api'
import {
  agentChannelIssue,
  defaultAgentView,
  normalizeAgent,
  planDefaultAction,
  planDefaultsAction,
  profileAgentIssue,
  type AgentChannelLike,
} from './agent-logic'
import { resultDescription } from './team'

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

function cliRow(
  provider: string,
  name: string,
  agent: Record<string, unknown>,
  channel: Record<string, unknown> = {},
) {
  return {
    provider,
    name,
    mode: 'cli',
    installed: true,
    auth: 'unknown',
    models: [{ id: DEFAULT_MODEL, efforts: [] }],
    revision: rev('r'),
    description: '',
    ...channel,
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
      ...agent,
    },
  }
}

async function open(data: {
  channels?: unknown[]
  profiles?: unknown[]
  team?: Record<string, string>
  teams?: unknown[]
}) {
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return (data.channels ?? []) as never
    if (path === '/api/studio/profiles') return (data.profiles ?? []) as never
    if (path === '/api/studio/team') return (data.team ?? {}) as never
    if (path === '/api/studio/teams') return (data.teams ?? []) as never
    if (path === '/api/studio/templates') return [] as never
    return [] as never
  })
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
  return wrapper
}

it('test_polish_invalid_catalog_error_phrases_are_uniform', () => {
  const state = normalizeAgent({
    command: 'cursor-agent',
    orca_id: 'cursor',
    adapter: 'orca',
    source: 'host',
    catalog: 'invalid',
    supported: true,
    enabled: true,
    preferred: true,
    model: '',
    effort: '',
    stale: false,
    config_revision: 'cfg-1',
    calls_enabled: false,
  })!
  const channel: AgentChannelLike & { provider: string; revision: string } = {
    provider: 'CURSOR',
    name: 'Cursor',
    mode: 'cli',
    installed: true,
    models: [{ id: 'cursor-auto', efforts: [] }],
    revision: rev('c'),
    agent: state,
  }
  expect(agentChannelIssue(channel)).toBe('宿主同步目录无效（CHANNEL_CATALOG_INVALID）')
  expect(profileAgentIssue({ mode: 'cli', provider: 'CURSOR' }, [channel])).toBe(
    '宿主同步目录无效（CHANNEL_CATALOG_INVALID）',
  )
  expect(planDefaultAction([channel], 'CURSOR').error).toContain(
    '宿主同步目录无效（CHANNEL_CATALOG_INVALID）',
  )
  expect(planDefaultsAction(channel, 'cursor-auto', '').error).toContain(
    '宿主同步目录无效（CHANNEL_CATALOG_INVALID）',
  )
  expect(defaultAgentView([channel]).issue).toContain(
    '宿主同步目录无效（CHANNEL_CATALOG_INVALID）',
  )
  expect(resultDescription('CHANNEL_ADAPTER_REQUIRED')).toBe(
    '未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）',
  )
})

it('test_polish_team_section_check_status_uses_uniform_error_phrase', () => {
  const wrapper = mount(TeamSection, {
    props: {
      mode: 'explore',
      roles: { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' },
      maxCalls: 8,
      profiles: [
        {
          id: 'p1',
          name: '一号',
          model: 'gpt-5',
          mode: 'cli',
          provider: 'CODEX',
          effort: 'high',
          revision: 'r',
        },
      ],
      teamLoading: false,
      teamError: null,
      teamLoaded: true,
      roleLimits: {},
      channels: [
        {
          provider: 'CODEX',
          name: 'Codex CLI',
          mode: 'cli',
          installed: true,
          auth: 'unknown',
          models: [{ id: 'gpt-5', efforts: ['high'] }],
          revision: 'r',
          description: '',
        },
      ],
      teamTemplates: [],
      teamTemplatesLoading: false,
      teamTemplatesError: null,
      selectedTeamTemplateId: '',
      appliedTeamTemplateId: '',
      profileChecks: {
        'lead:p1': {
          kind: 'check',
          busy: false,
          ready: false,
          reason: 'CHANNEL_ADAPTER_REQUIRED',
        },
        'lead:p1:other': {
          kind: 'probe',
          busy: false,
          ready: false,
          reason: 'CHANNEL_CATALOG_INVALID',
        },
      },
      busy: false,
    } as never,
  })
  const text = wrapper.findAll('.role-field')[0].text()
  expect(text).toContain('静态检查未通过：未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）')
  wrapper.unmount()
})

it('test_polish_role_matrix_error_and_template_copy_keep_mapping', async () => {
  const invalid = cliRow(
    'CURSOR',
    'Cursor',
    { catalog: 'invalid', command: 'cursor-agent', orca_id: 'cursor' },
    { models: [{ id: 'cursor-auto', efforts: [] }], revision: rev('c') },
  )
  const wrapper = await open({
    channels: [invalid],
    team: { lead: 'channel:CURSOR' },
  })
  const roles = wrapper.get('.role-settings')
  expect(roles.text()).toContain('宿主同步目录无效（CHANNEL_CATALOG_INVALID）')
  wrapper.unmount()

  const profile = {
    id: 'savedprofile00001',
    name: 'Codex · @agent-default',
    model: DEFAULT_MODEL,
    mode: 'cli',
    provider: 'CODEX',
    effort: '',
    revision: rev('r'),
  }
  const valid = cliRow('CODEX', 'Codex', { catalog: 'default', is_default: true })
  const template = {
    id: 'team0000000001',
    name: '默认组',
    roles: { lead: profile.id, researcher: '', engineer: '', reviewer: '', analyst: '' },
    role_limits: {},
  }
  const calls: Array<{ resource: string; action: string; payload: Record<string, unknown> }> = []
  vi.mocked(command).mockImplementation(async (resource, action, payload) => {
    calls.push({ resource, action, payload: payload as Record<string, unknown> })
    return { ok: true, id: 'copiedTeam0001' } as never
  })
  const templateWrapper = await open({
    channels: [valid],
    profiles: [profile],
    teams: [template],
  })
  const templateSection = templateWrapper.get('.team-templates')
  expect(templateSection.text()).toContain('默认组')
  expect(templateSection.text()).toContain('默认组')
  const entry = templateSection.find('.team-template-entry')
  expect(entry.text()).toContain('负责人:Codex · 智能体默认')
  expect(entry.text()).not.toContain(DEFAULT_MODEL)
  await entry.findAll('button').find((item) => item.text().trim() === '复制')!.trigger('click')
  await settle()
  const copyInput = entry.get('input')
  await copyInput.setValue('默认组副本')
  await entry.findAll('button').find((item) => item.text().trim() === '保存副本')!.trigger('click')
  await settle()
  expect(calls.at(-1)).toEqual({
    resource: 'teams',
    action: 'save',
    payload: {
      name: '默认组副本',
      roles: { lead: profile.id, researcher: '', engineer: '', reviewer: '', analyst: '' },
      role_limits: {},
    },
  })
  templateWrapper.unmount()
})

it('test_polish_model_center_existing_hint_and_adjust_agent_default', async () => {
  const channel = cliRow(
    'MIMO',
    'MiMo Code',
    { catalog: 'default', is_default: true, command: 'mimo', orca_id: 'mimo-code' },
    { revision: rev('m') },
  )
  const saved = {
    id: 'saveddefault00001',
    name: 'MiMo Code · @agent-default',
    model: DEFAULT_MODEL,
    mode: 'cli',
    provider: 'MIMO',
    effort: '',
    revision: rev('m'),
  }
  const calls: Array<{ resource: string; action: string; payload: Record<string, unknown> }> = []
  vi.mocked(command).mockImplementation(async (resource, action, payload) => {
    calls.push({ resource, action, payload: payload as Record<string, unknown> })
    return { ok: true, id: 'created00001' } as never
  })
  const wrapper = await open({
    channels: [channel],
    profiles: [saved],
  })
  const creator = wrapper.get('.profile-creator')
  expect(creator.text()).toContain('已存在相同版本')
  expect(creator.text()).toContain('智能体默认')
  expect(creator.text()).not.toContain(DEFAULT_MODEL)
  await wrapper
    .get('.profile-list')
    .findAll('button')
    .find((item) => item.text().trim() === '调整')!
    .trigger('click')
  await settle()
  expect((creator.get('select[aria-label="渠道模型"]').element as HTMLSelectElement).value).toBe(
    DEFAULT_MODEL,
  )
  expect(
    (creator.get('select[aria-label="渠道模型强度"]').element as HTMLSelectElement).disabled,
  ).toBe(true)
  expect(
    (creator.get('input[aria-label="渠道模型名称"]').element as HTMLInputElement).value,
  ).toBe('MiMo Code · 智能体默认')
  expect(creator.text()).not.toContain(DEFAULT_MODEL)
  expect(creator.text()).toContain('智能体默认')
  const create = creator
    .findAll('button')
    .find((item) => item.text().trim() === '创建模型版本')!
  await create.trigger('click')
  await settle()
  expect(calls.at(-1)).toEqual({
    resource: 'profiles',
    action: 'save',
    payload: {
      name: 'MiMo Code · 智能体默认',
      mode: 'cli',
      provider: 'MIMO',
      model: DEFAULT_MODEL,
      effort: '',
      revision: rev('m'),
    },
  })
  wrapper.unmount()
})
