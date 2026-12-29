import { expect, it } from 'vitest'
import {
  agentCatalogLabel,
  agentChannelIssue,
  agentChannelUsable,
  agentChannels,
  agentCommand,
  agentDefaultEligible,
  agentDefaultsDraft,
  agentDefaultsEditable,
  agentDefaultsResetAllowed,
  agentDefaultTargetKey,
  agentDefaultsTargetKey,
  agentEnableTargetKey,
  agentEnabled,
  agentErrorMessage,
  agentPreferenceSelection,
  agentReceiptId,
  agentSourceLabel,
  agentSupported,
  defaultAgentView,
  defaultCreatorSelection,
  filterAgentChannels,
  groupAgentChannels,
  hasAgentData,
  isAgentDetected,
  normalizeAgent,
  planDefaultAction,
  planDefaultsAction,
  planEnableAction,
  profileAgentIssue,
  selectAgentChannel,
} from './agent-logic'
import type {
  AgentCatalog,
  AgentChannelLike,
  AgentCreatorDefault,
  AgentProfileLike,
  AgentSelection,
  AgentSource,
  AgentState,
} from './agent-logic'

function agent(overrides: Partial<AgentState> = {}): AgentState {
  return {
    command: '',
    orca_id: '',
    adapter: 'unbound',
    source: 'standard',
    catalog: 'builtin',
    supported: true,
    enabled: true,
    preferred: false,
    is_default: false,
    model: '',
    effort: '',
    stale: false,
    config_revision: 'rev-1',
    calls_enabled: false,
    ...overrides,
  }
}

function channel(provider: string, overrides: Partial<AgentChannelLike> = {}): AgentChannelLike {
  return {
    provider,
    name: provider,
    mode: 'cli',
    installed: true,
    models: [{ id: 'm1', efforts: ['low', 'high'] }],
    revision: 'ch-1',
    agent: agent(),
    ...overrides,
  }
}

it('test_agent_normalize_rejects_non_objects_and_fills_defaults', () => {
  for (const raw of [null, undefined, [], 'codex', 42, true]) {
    expect(normalizeAgent(raw)).toBeUndefined()
  }
  const state = normalizeAgent({})
  expect(state).toEqual({
    command: '',
    orca_id: '',
    adapter: 'unbound',
    source: 'missing',
    catalog: 'empty',
    supported: false,
    enabled: false,
    preferred: false,
    is_default: false,
    model: '',
    effort: '',
    stale: false,
    config_revision: '',
    calls_enabled: false,
  })
  expect(Object.keys(state as AgentState).sort()).toEqual([
    'adapter',
    'calls_enabled',
    'catalog',
    'command',
    'config_revision',
    'effort',
    'enabled',
    'is_default',
    'model',
    'orca_id',
    'preferred',
    'source',
    'stale',
    'supported',
  ])
})

it('test_agent_normalize_sanitizes_fields_and_strict_booleans', () => {
  expect(
    normalizeAgent({
      command: '  codex_1.0-beta  ',
      source: 'standard',
      catalog: 'merged',
      supported: true,
      enabled: true,
      preferred: true,
      is_default: true,
      model: ' gpt-5 ',
      effort: ' high ',
      stale: true,
      config_revision: ' rev-7 ',
      calls_enabled: true,
    }),
  ).toEqual({
    command: 'codex_1.0-beta',
    orca_id: '',
    adapter: 'unbound',
    source: 'standard',
    catalog: 'merged',
    supported: true,
    enabled: true,
    preferred: true,
    is_default: true,
    model: 'gpt-5',
    effort: 'high',
    stale: true,
    config_revision: 'rev-7',
    calls_enabled: true,
  })
  expect(
    normalizeAgent({
      command: 'codex',
      source: 'standard',
      catalog: 'cache',
      supported: 'true',
      enabled: 1,
      preferred: 'yes',
      is_default: {},
      model: 42,
      effort: ['high'],
      stale: 'false',
      config_revision: null,
      calls_enabled: 'true',
    }),
  ).toEqual({
    command: 'codex',
    orca_id: '',
    adapter: 'unbound',
    source: 'standard',
    catalog: 'cache',
    supported: false,
    enabled: false,
    preferred: false,
    is_default: false,
    model: '',
    effort: '',
    stale: false,
    config_revision: '',
    calls_enabled: false,
  })
})

it('test_agent_normalize_validates_source_and_catalog_enums', () => {
  const sources: AgentSource[] = ['path', 'standard', 'host', 'missing']
  for (const source of sources) {
    expect(normalizeAgent({ source })?.source).toBe(source)
  }
  const catalogs: AgentCatalog[] = ['cache', 'builtin', 'host', 'merged', 'empty']
  for (const catalog of catalogs) {
    expect(normalizeAgent({ catalog })?.catalog).toBe(catalog)
  }
  for (const bad of ['PATH', ' standard', 'hosted', '', 1, null, undefined]) {
    expect(normalizeAgent({ source: bad })?.source).toBe('missing')
  }
  for (const bad of ['Cache', 'cache ', 'global', '', 2, null, undefined]) {
    expect(normalizeAgent({ catalog: bad })?.catalog).toBe('empty')
  }
})

it('test_agent_normalize_cleans_command_and_string_fields', () => {
  const valid64 = 'a' + 'b'.repeat(63)
  expect(normalizeAgent({ command: ' codex ' })?.command).toBe('codex')
  expect(normalizeAgent({ command: valid64 })?.command).toBe(valid64)
  expect(normalizeAgent({ command: 'A1._-z' })?.command).toBe('A1._-z')
  expect(normalizeAgent({ command: '7' })?.command).toBe('7')
  const invalid = [
    '/usr/local/bin/codex',
    './codex',
    'codex/cli',
    'codex cli',
    'co\ndex',
    'codex\u0000',
    '-codex',
    '.codex',
    '_codex',
    'codex;rm',
    '',
    '   ',
    'a' + 'b'.repeat(64),
    42,
    null,
    ['codex'],
  ]
  for (const command of invalid) {
    expect(normalizeAgent({ command })?.command).toBe('')
  }
  expect(normalizeAgent({ model: '  m1  ' })?.model).toBe('m1')
  expect(normalizeAgent({ effort: '  high  ' })?.effort).toBe('high')
  expect(normalizeAgent({ config_revision: '  rev-2  ' })?.config_revision).toBe('rev-2')
  expect(normalizeAgent({ model: 42 })?.model).toBe('')
  expect(normalizeAgent({ effort: null })?.effort).toBe('')
  expect(normalizeAgent({ config_revision: ['x'] })?.config_revision).toBe('')
})

it('test_agent_has_agent_data_and_detection_predicates', () => {
  expect(hasAgentData(null)).toBe(false)
  expect(hasAgentData(undefined)).toBe(false)
  expect(hasAgentData({} as unknown as AgentChannelLike[])).toBe(false)
  expect(hasAgentData([])).toBe(false)
  expect(hasAgentData([{ provider: 'CODEX', mode: 'cli' }])).toBe(false)
  expect(hasAgentData([{ provider: 'CODEX', mode: 'cli' }, channel('CODEBUDDY')])).toBe(true)
  expect(hasAgentData([null as unknown as AgentChannelLike, channel('CODEX')])).toBe(true)

  expect(isAgentDetected(null)).toBe(false)
  expect(isAgentDetected(undefined)).toBe(false)
  expect(isAgentDetected({ provider: 'CODEX', mode: 'cli' })).toBe(false)
  expect(isAgentDetected(channel('CODEX', { installed: false }))).toBe(false)
  expect(isAgentDetected(channel('CODEX', { installed: 'true' as unknown as boolean }))).toBe(false)
  expect(isAgentDetected(channel('CODEX', { agent: agent({ source: 'missing' }) }))).toBe(false)
  expect(isAgentDetected(channel('CODEX', { agent: agent({ source: 'path' }) }))).toBe(true)
  expect(isAgentDetected(channel('CODEX', { agent: agent({ source: 'host' }) }))).toBe(true)

  expect(agentSupported(null)).toBe(false)
  expect(agentSupported({ provider: 'CODEX' })).toBe(false)
  expect(agentSupported(channel('CODEX', { agent: agent({ supported: false }) }))).toBe(false)
  expect(
    agentSupported(channel('CODEX', { agent: agent({ supported: 'true' as unknown as boolean }) })),
  ).toBe(false)
  expect(agentSupported(channel('CODEX'))).toBe(true)

  expect(agentEnabled(null)).toBe(false)
  expect(agentEnabled({ provider: 'CODEX' })).toBe(false)
  expect(agentEnabled(channel('CODEX', { agent: agent({ enabled: false }) }))).toBe(false)
  expect(agentEnabled(channel('CODEX'))).toBe(true)

  expect(agentDefaultEligible(null)).toBe(false)
  expect(agentDefaultEligible(channel('CODEX', { installed: false }))).toBe(false)
  expect(agentDefaultEligible(channel('CODEX', { agent: agent({ supported: false }) }))).toBe(false)
  expect(agentDefaultEligible(channel('CODEX', { agent: agent({ enabled: false }) }))).toBe(false)
  expect(agentDefaultEligible(channel('CODEX', { agent: agent({ stale: true }) }))).toBe(true)
})

it('test_agent_channel_usable_issue_and_reset_rules', () => {
  expect(agentDefaultsEditable(null)).toBe(false)
  expect(agentDefaultsEditable(channel('CODEX', { agent: agent({ enabled: false }) }))).toBe(false)
  expect(agentDefaultsEditable(channel('CODEX', { agent: agent({ stale: true }) }))).toBe(true)

  expect(agentChannelUsable(null)).toBe(false)
  expect(agentChannelUsable(channel('CODEX', { agent: agent({ supported: false }) }))).toBe(false)
  expect(agentChannelUsable(channel('CODEX', { models: undefined }))).toBe(false)
  expect(agentChannelUsable(channel('CODEX', { models: [] }))).toBe(false)
  expect(agentChannelUsable(channel('CODEX'))).toBe(true)

  expect(agentChannelIssue(null)).toBe('')
  expect(agentChannelIssue({ provider: 'CODEX' })).toBe('')
  expect(agentChannelIssue(channel('CODEX', { installed: false }))).toBe('未检测到')
  expect(agentChannelIssue(channel('CODEX', { agent: agent({ source: 'missing' }) }))).toBe(
    '未检测到',
  )
  expect(
    agentChannelIssue(
      channel('CODEX', { agent: agent({ supported: false, enabled: false }), models: [] }),
    ),
  ).toBe('不可安全调用')
  expect(agentChannelIssue(channel('CODEX', { agent: agent({ enabled: false }), models: [] }))).toBe(
    '已停用',
  )
  expect(agentChannelIssue(channel('CODEX', { models: [] }))).toBe('暂无可用模型')
  expect(agentChannelIssue(channel('CODEX', { models: undefined }))).toBe('暂无可用模型')
  expect(agentChannelIssue(channel('CODEX'))).toBe('')

  expect(agentDefaultsResetAllowed(null)).toBe(false)
  expect(agentDefaultsResetAllowed({ provider: 'CODEX' })).toBe(false)
  expect(
    agentDefaultsResetAllowed(channel('CODEX', { agent: agent({ enabled: false, model: 'm1' }) })),
  ).toBe(false)
  expect(agentDefaultsResetAllowed(channel('CODEX', { agent: agent({ model: 'm1' }) }))).toBe(true)
  expect(agentDefaultsResetAllowed(channel('CODEX', { agent: agent({ effort: 'high' }) }))).toBe(
    true,
  )
  expect(agentDefaultsResetAllowed(channel('CODEX', { agent: agent({ stale: true }) }))).toBe(true)
  expect(agentDefaultsResetAllowed(channel('CODEX', { agent: agent() }))).toBe(false)
  expect(
    agentDefaultsResetAllowed(
      channel('CODEX', {
        agent: agent({
          source: 'missing',
          supported: false,
          enabled: true,
          model: 'm1',
        }),
      }),
    ),
  ).toBe(true)
})

it('test_agent_profile_agent_issue_reports_channel_problems', () => {
  const profile: AgentProfileLike = { mode: 'cli', provider: 'CODEX' }
  expect(profileAgentIssue(null, [channel('CODEX')])).toBe('')
  expect(profileAgentIssue({ mode: 'manual', provider: 'CODEX' }, [channel('CODEX')])).toBe('')
  expect(profileAgentIssue({ provider: 'CODEX' }, [channel('CODEX')])).toBe('')
  expect(profileAgentIssue(profile, null)).toBe('')
  expect(profileAgentIssue(profile, undefined)).toBe('')
  expect(profileAgentIssue(profile, {} as unknown as AgentChannelLike[])).toBe('')
  expect(
    profileAgentIssue(profile, [null as unknown as AgentChannelLike, channel('CODEBUDDY')]),
  ).toBe('')
  expect(
    profileAgentIssue(profile, [
      channel('CODEX', { mode: 'command' }),
      channel('CODEX', { agent: undefined }),
    ]),
  ).toBe('')
  expect(profileAgentIssue(profile, [channel('CODEX', { installed: false })])).toBe('通道未检测到')
  expect(
    profileAgentIssue(profile, [channel('CODEX', { agent: agent({ source: 'missing' }) })]),
  ).toBe('通道未检测到')
  expect(
    profileAgentIssue(profile, [channel('CODEX', { agent: agent({ supported: false }) })]),
  ).toBe('通道不支持安全调用')
  expect(
    profileAgentIssue(profile, [channel('CODEX', { agent: agent({ enabled: false }) })]),
  ).toBe('通道已停用')
  expect(
    profileAgentIssue(profile, [channel('CODEX', { agent: agent({ stale: true }) })]),
  ).toBe('')
  expect(profileAgentIssue(profile, [channel('CODEBUDDY'), channel('CODEX')])).toBe('')
})

it('test_agent_labels_and_command_display', () => {
  expect(agentSourceLabel('path')).toBe('启动 PATH')
  expect(agentSourceLabel('standard')).toBe('标准目录')
  expect(agentSourceLabel('host')).toBe('宿主覆盖')
  expect(agentSourceLabel('missing')).toBe('未找到')
  expect(agentSourceLabel('other')).toBe('未找到')
  expect(agentSourceLabel(null)).toBe('未找到')

  expect(agentCatalogLabel('cache')).toBe('本机缓存')
  expect(agentCatalogLabel('builtin')).toBe('内置候选')
  expect(agentCatalogLabel('host')).toBe('宿主登记')
  expect(agentCatalogLabel('merged')).toBe('合并目录')
  expect(agentCatalogLabel('empty')).toBe('暂无目录')
  expect(agentCatalogLabel('other')).toBe('暂无目录')
  expect(agentCatalogLabel(undefined)).toBe('暂无目录')

  expect(agentCommand(null)).toBe('')
  expect(agentCommand(undefined)).toBe('')
  expect(agentCommand({} as AgentChannelLike)).toBe('')
  expect(agentCommand({ provider: '  ' })).toBe('')
  expect(agentCommand({ provider: ' CodeBuddy ' })).toBe('codebuddy')
  expect(agentCommand({ provider: 'CODEX', agent: agent({ command: 'my-cli' }) })).toBe('my-cli')
  expect(
    agentCommand({ provider: 'CODEX', agent: agent({ command: '', source: 'missing' }) }),
  ).toBe('codex')
  expect(agentCommand({ provider: 'CODEX', agent: agent({ command: '  ' }) })).toBe('codex')
  expect(
    agentCommand({ provider: 'CODEX', agent: agent({ command: 42 as unknown as string }) }),
  ).toBe('codex')
  expect(
    agentCommand({ provider: 'CODEX', agent: { command: '  raw-cli  ' } as unknown as AgentState }),
  ).toBe('raw-cli')
})

it('test_agent_channels_filters_and_preserves_order', () => {
  expect(agentChannels(null)).toEqual([])
  expect(agentChannels(undefined)).toEqual([])
  expect(agentChannels({} as unknown as AgentChannelLike[])).toEqual([])
  const a = channel('A')
  const b = channel('B', { agent: undefined })
  const c = channel('C')
  const list = [null as unknown as AgentChannelLike, b, a, c]
  const result = agentChannels(list)
  expect(result).toEqual([a, c])
  expect(result).not.toBe(list)
})

it('test_agent_group_channels_sorts_detected_by_priority_and_keeps_stability', () => {
  const other1 = channel('OTHER1', { agent: agent({ supported: false, enabled: true }) })
  const rank2a = channel('R2A')
  const preferred = channel('PREF', { agent: agent({ preferred: true, supported: false, enabled: false }) })
  const rank2b = channel('R2B')
  const others2 = channel('OTHER2', { agent: agent({ supported: true, enabled: false }) })
  const selected = channel('DEF', { agent: agent({ is_default: true, preferred: true }) })
  const undetectedInstalled = channel('U1', { installed: false })
  const undetectedSource = channel('U2', { agent: agent({ source: 'missing' }) })
  const undetectedNoAgent = channel('U3', { agent: undefined })

  const result = groupAgentChannels([
    other1,
    undetectedInstalled,
    rank2a,
    preferred,
    undetectedSource,
    rank2b,
    others2,
    selected,
    undetectedNoAgent,
  ])
  expect(result.detected.map((item) => item.provider)).toEqual([
    'DEF',
    'PREF',
    'R2A',
    'R2B',
    'OTHER1',
    'OTHER2',
  ])
  expect(result.undetected.map((item) => item.provider)).toEqual(['U1', 'U2'])
  expect(groupAgentChannels(null)).toEqual({ detected: [], undetected: [] })
})

it('test_agent_filter_channels_matches_name_provider_and_command', () => {
  const named = channel('CODEX', { name: 'Codex Cli' })
  const noName = channel('CODEBUDDY', { name: undefined })
  const custom = channel('MYLOCAL', { name: '本机', agent: agent({ command: 'my-cli' }) })
  const noAgent = channel('HIDDEN', { agent: undefined })
  const list = [named, noAgent, noName, custom]
  expect(filterAgentChannels(list, '   ').map((item) => item.provider)).toEqual([
    'CODEX',
    'CODEBUDDY',
    'MYLOCAL',
  ])
  expect(filterAgentChannels(list, undefined).map((item) => item.provider)).toEqual([
    'CODEX',
    'CODEBUDDY',
    'MYLOCAL',
  ])
  expect(filterAgentChannels(list, 42).map((item) => item.provider)).toEqual([
    'CODEX',
    'CODEBUDDY',
    'MYLOCAL',
  ])
  expect(filterAgentChannels(null, 'codex')).toEqual([])
  expect(filterAgentChannels(list, 'CLI').map((item) => item.provider)).toEqual(['CODEX', 'MYLOCAL'])
  expect(filterAgentChannels(list, 'codebuddy').map((item) => item.provider)).toEqual(['CODEBUDDY'])
  expect(filterAgentChannels(list, 'codex').map((item) => item.provider)).toEqual(['CODEX'])
  expect(filterAgentChannels(list, 'my-cli').map((item) => item.provider)).toEqual(['MYLOCAL'])
  expect(filterAgentChannels(list, 'missing')).toEqual([])
})

it('test_agent_default_view_auto_and_eligible_options', () => {
  const empty = defaultAgentView(null)
  expect(empty).toEqual({
    mode: 'auto',
    value: '',
    selected: undefined,
    preferred: undefined,
    issue: '',
    options: [{ value: '', label: '自动（优先 Codex）' }],
  })

  const eligibleNamed = channel('CODEX', { name: 'Codex' })
  const eligibleUnnamed = channel('CODEBUDDY', { name: '' })
  const disabled = channel('CURSOR', { agent: agent({ enabled: false }) })
  const unsupported = channel('COPILOT', { agent: agent({ supported: false }) })
  const noModels = channel('EMPTY', { models: [] })
  const selected = channel('SELECTED', { agent: agent({ is_default: true }) })
  const view = defaultAgentView([
    selected,
    disabled,
    eligibleUnnamed,
    unsupported,
    noModels,
    eligibleNamed,
  ])
  expect(view.mode).toBe('auto')
  expect(view.value).toBe('')
  expect(view.issue).toBe('')
  expect(view.selected).toBe(selected)
  expect(view.preferred).toBeUndefined()
  expect(view.options).toEqual([
    { value: '', label: '自动（优先 Codex）' },
    { value: 'SELECTED', label: 'SELECTED · SELECTED' },
    { value: 'CODEBUDDY', label: 'CODEBUDDY · CODEBUDDY' },
    { value: 'CODEX', label: 'Codex · CODEX' },
  ])
})

it('test_agent_default_view_reports_preferred_issues_and_sentinel', () => {
  const cases: Array<{
    preferred: AgentChannelLike
    issue: string
    short: string
    eligible: boolean
  }> = [
    {
      preferred: channel('GONE', {
        installed: false,
        name: '',
        agent: agent({ preferred: true }),
      }),
      issue: '已指定的默认智能体缺失，请重新选择。',
      short: '缺失',
      eligible: false,
    },
    {
      preferred: channel('UNSAFE', {
        name: '',
        agent: agent({ preferred: true, supported: false, enabled: false }),
      }),
      issue: '已指定的默认智能体不支持安全调用，请重新选择。',
      short: '仅识别',
      eligible: false,
    },
    {
      preferred: channel('OFF', {
        name: '停用通道',
        agent: agent({ preferred: true, enabled: false }),
      }),
      issue: '已指定的默认智能体已停用，请重新选择。',
      short: '已停用',
      eligible: false,
    },
    {
      preferred: channel('OLD', {
        name: '',
        agent: agent({ preferred: true, stale: true }),
      }),
      issue: '已指定的默认智能体已过期，请重新选择。',
      short: '已过期',
      eligible: true,
    },
    {
      preferred: channel('IDLE', {
        name: '未生效通道',
        agent: agent({ preferred: true }),
      }),
      issue: '已指定的默认智能体未生效，请重新选择。',
      short: '未生效',
      eligible: true,
    },
  ]
  for (const item of cases) {
    const provider = item.preferred.provider
    const name = item.preferred.name || provider
    const label = `${name} · ${provider}`
    const view = defaultAgentView([item.preferred])
    expect(view.mode).toBe('explicit')
    expect(view.value).toBe('preferred:' + provider)
    expect(view.issue).toBe(item.issue)
    expect(view.selected).toBeUndefined()
    expect(view.preferred).toBe(item.preferred)
    expect(view.options).toEqual([
      { value: '', label: '自动（优先 Codex）' },
      { value: 'preferred:' + provider, label: `${label}（${item.short}）` },
      ...(item.eligible ? [{ value: provider, label }] : []),
    ])
  }
})

it('test_agent_default_view_keeps_valid_preferred_even_when_model_stale', () => {
  const staleModel = channel('CODEX', {
    name: 'Codex',
    agent: agent({ preferred: true, is_default: true, stale: true }),
  })
  const view = defaultAgentView([staleModel])
  expect(view.mode).toBe('explicit')
  expect(view.value).toBe('CODEX')
  expect(view.issue).toBe('')
  expect(view.preferred).toBe(staleModel)
  expect(view.selected).toBe(staleModel)
  expect(view.options).toEqual([
    { value: '', label: '自动（优先 Codex）' },
    { value: 'CODEX', label: 'Codex · CODEX' },
  ])

  const validPreferred = channel('CODEBUDDY', {
    name: 'CodeBuddy',
    agent: agent({ preferred: true, is_default: false }),
  })
  const selected = channel('CODEX', {
    name: 'Codex',
    agent: agent({ is_default: true, preferred: false }),
  })
  const distinct = defaultAgentView([validPreferred, selected])
  expect(distinct.mode).toBe('explicit')
  expect(distinct.value).toBe('preferred:CODEBUDDY')
  expect(distinct.issue).toBe('已指定的默认智能体未生效，请重新选择。')
  expect(distinct.preferred).toBe(validPreferred)
  expect(distinct.selected).toBe(selected)
  expect(distinct.options).toEqual([
    { value: '', label: '自动（优先 Codex）' },
    { value: 'preferred:CODEBUDDY', label: 'CodeBuddy · CODEBUDDY（未生效）' },
    { value: 'CODEBUDDY', label: 'CodeBuddy · CODEBUDDY' },
    { value: 'CODEX', label: 'Codex · CODEX' },
  ])
})

it('test_agent_defaults_draft_prefills_only_valid_non_stale_preferences', () => {
  expect(agentDefaultsDraft(null)).toEqual({ model: '', effort: '' })
  expect(agentDefaultsDraft({ provider: 'CODEX' })).toEqual({ model: '', effort: '' })
  expect(
    agentDefaultsDraft(channel('CODEX', { agent: agent({ model: '', effort: 'high' }) })),
  ).toEqual({ model: '', effort: '' })
  expect(
    agentDefaultsDraft(channel('CODEX', { agent: agent({ model: 'absent', effort: 'high' }) })),
  ).toEqual({ model: '', effort: '' })
  expect(
    agentDefaultsDraft(channel('CODEX', { models: undefined, agent: agent({ model: 'm1' }) })),
  ).toEqual({ model: '', effort: '' })
  const valid = channel('CODEX', {
    agent: agent({ model: 'm1', effort: 'high' }),
    models: [
      { id: 'm1', efforts: ['low', 'high'] },
      { id: 'm2' },
    ],
  })
  expect(agentDefaultsDraft(valid)).toEqual({ model: 'm1', effort: 'high' })
  expect(
    agentDefaultsDraft(
      channel('CODEX', {
        agent: agent({ model: 'm1', effort: 'low' }),
        models: [{ id: 'm1', efforts: ['low', 'high'] }],
      }),
    ),
  ).toEqual({ model: 'm1', effort: 'low' })
  expect(
    agentDefaultsDraft(
      channel('CODEX', {
        agent: agent({ model: 'm1', effort: '' }),
        models: [{ id: 'm1', efforts: ['low', 'high'] }],
      }),
    ),
  ).toEqual({ model: 'm1', effort: '' })
  expect(
    agentDefaultsDraft(
      channel('CODEX', {
        agent: agent({ model: 'm1', effort: 'max' }),
        models: [{ id: 'm1', efforts: ['low', 'high'] }],
      }),
    ),
  ).toEqual({ model: 'm1', effort: '' })
  expect(
    agentDefaultsDraft(
      channel('CODEX', {
        agent: agent({ model: 'm2', effort: 'high' }),
        models: [{ id: 'm2' }],
      }),
    ),
  ).toEqual({ model: 'm2', effort: '' })
  expect(
    agentDefaultsDraft(
      channel('CODEX', {
        agent: agent({ model: 'm2', effort: '' }),
        models: [{ id: 'm2' }],
      }),
    ),
  ).toEqual({ model: 'm2', effort: '' })
  expect(
    agentDefaultsDraft(
      channel('CODEX', {
        agent: agent({ stale: true, model: 'm1', effort: 'high' }),
        models: [{ id: 'm1', efforts: ['low', 'high'] }],
      }),
    ),
  ).toEqual({ model: '', effort: '' })
  expect(
    agentDefaultsDraft(
      channel('CODEX', {
        installed: false,
        agent: agent({
          source: 'missing',
          supported: false,
          enabled: false,
          model: 'm1',
          effort: 'high',
        }),
        models: [{ id: 'm1', efforts: ['low', 'high'] }],
      }),
    ),
  ).toEqual({ model: 'm1', effort: 'high' })
})

it('test_agent_preference_selection_requires_editable_non_stale', () => {
  const validModels = [{ id: 'm1', efforts: ['low', 'high'] }]
  expect(agentPreferenceSelection(null)).toEqual({ model: '', effort: '' })
  expect(agentPreferenceSelection({ provider: 'CODEX' })).toEqual({ model: '', effort: '' })
  expect(
    agentPreferenceSelection(
      channel('CODEX', {
        installed: false,
        agent: agent({ model: 'm1', effort: 'high' }),
        models: validModels,
      }),
    ),
  ).toEqual({ model: '', effort: '' })
  expect(
    agentPreferenceSelection(
      channel('CODEX', {
        agent: agent({ supported: false, model: 'm1', effort: 'high' }),
        models: validModels,
      }),
    ),
  ).toEqual({ model: '', effort: '' })
  expect(
    agentPreferenceSelection(
      channel('CODEX', {
        agent: agent({ enabled: false, model: 'm1', effort: 'high' }),
        models: validModels,
      }),
    ),
  ).toEqual({ model: '', effort: '' })
  expect(
    agentPreferenceSelection(
      channel('CODEX', {
        agent: agent({ stale: true, model: 'm1', effort: 'high' }),
        models: validModels,
      }),
    ),
  ).toEqual({ model: '', effort: '' })
  const editable = channel('CODEX', {
    agent: agent({ model: 'm1', effort: 'high' }),
    models: validModels,
  })
  expect(agentPreferenceSelection(editable)).toEqual({ model: 'm1', effort: 'high' })
  expect(
    agentPreferenceSelection(
      channel('CODEX', { agent: agent({ model: 'm1', effort: 'bad' }), models: validModels }),
    ),
  ).toEqual({ model: 'm1', effort: '' })
})

it('test_agent_select_channel_prefers_saved_then_reconciles_current', () => {
  const models = [
    { id: 'm1', efforts: ['low', 'high'] },
    { id: 'm2' },
  ]
  expect(selectAgentChannel(null, { model: 'm1', effort: 'high' })).toEqual({
    model: '',
    effort: '',
  })
  const withPref = channel('CODEX', {
    agent: agent({ model: 'm1', effort: 'high' }),
    models,
  })
  expect(selectAgentChannel(withPref, { model: 'm2', effort: '' })).toEqual({
    model: 'm1',
    effort: 'high',
  })

  const noPref = channel('CODEX', { agent: agent({ model: '', effort: '' }), models })
  expect(selectAgentChannel(noPref, { model: '', effort: 'high' })).toEqual({
    model: '',
    effort: '',
  })
  expect(selectAgentChannel(noPref, { model: 'absent', effort: 'high' })).toEqual({
    model: '',
    effort: '',
  })
  expect(selectAgentChannel(noPref, { model: 'm1', effort: 'high' })).toEqual({
    model: 'm1',
    effort: 'high',
  })
  expect(selectAgentChannel(noPref, { model: 'm1', effort: 'low' })).toEqual({
    model: 'm1',
    effort: 'low',
  })
  expect(selectAgentChannel(noPref, { model: 'm1', effort: '' })).toEqual({
    model: 'm1',
    effort: '',
  })
  expect(selectAgentChannel(noPref, { model: 'm1', effort: 'max' })).toEqual({
    model: 'm1',
    effort: '',
  })
  expect(selectAgentChannel(noPref, { model: 'm2', effort: 'high' })).toEqual({
    model: 'm2',
    effort: '',
  })
  expect(selectAgentChannel(noPref, { model: 'm2', effort: '' })).toEqual({
    model: 'm2',
    effort: '',
  })

  const stalePref = channel('CODEX', {
    agent: agent({ model: 'm1', effort: 'high', stale: true }),
    models,
  })
  expect(selectAgentChannel(stalePref, { model: 'm2', effort: '' })).toEqual({
    model: 'm2',
    effort: '',
  })

  const disabled = channel('CODEX', {
    agent: agent({ enabled: false, model: 'm1', effort: 'high' }),
    models,
  })
  expect(selectAgentChannel(disabled, { model: 'm1', effort: 'low' })).toEqual({
    model: 'm1',
    effort: 'low',
  })
})

it('test_agent_plan_default_action_auto_and_validation_order', () => {
  expect(planDefaultAction(null, undefined)).toEqual({
    ok: false,
    error: '缺少设置版本，请刷新后重试。',
    payload: null,
  })
  expect(planDefaultAction([], '  ')).toEqual({
    ok: false,
    error: '缺少设置版本，请刷新后重试。',
    payload: null,
  })
  const emptyRev = channel('EMPTY', { agent: agent({ config_revision: '' }) })
  const second = channel('CODEBUDDY', { agent: agent({ config_revision: 'rev-2' }) })
  expect(planDefaultAction([emptyRev, second], null)).toEqual({
    ok: true,
    error: '',
    payload: { provider: '', revision: '', expected_revision: 'rev-2' },
  })
  expect(planDefaultAction([emptyRev, { provider: 'NOAGENT' }], 42)).toEqual({
    ok: false,
    error: '缺少设置版本，请刷新后重试。',
    payload: null,
  })

  expect(planDefaultAction([channel('CODEX')], 'MISSING')).toEqual({
    ok: false,
    error: '未找到对应的智能体，请刷新后重试。',
    payload: null,
  })
  expect(planDefaultAction([{ provider: 'NOAGENT' }], 'NOAGENT')).toEqual({
    ok: false,
    error: '未找到对应的智能体，请刷新后重试。',
    payload: null,
  })
  expect(planDefaultAction([channel('CODEX', { installed: false })], 'CODEX')).toEqual({
    ok: false,
    error: '该智能体未检测到，不能设为默认。',
    payload: null,
  })
  expect(
    planDefaultAction(
      [channel('CODEX', { agent: agent({ supported: false, enabled: false }) })],
      'CODEX',
    ),
  ).toEqual({ ok: false, error: '该智能体不支持安全调用，不能设为默认。', payload: null })
  expect(
    planDefaultAction([channel('CODEX', { agent: agent({ enabled: false }) })], 'CODEX'),
  ).toEqual({ ok: false, error: '该智能体已停用，不能设为默认。', payload: null })
  expect(
    planDefaultAction(
      [channel('CODEX', { agent: agent({ config_revision: '  ' }) })],
      'CODEX',
    ),
  ).toEqual({ ok: false, error: '缺少设置版本，请刷新后重试。', payload: null })
  expect(planDefaultAction([channel('CODEX', { revision: undefined })], 'CODEX')).toEqual({
    ok: false,
    error: '缺少通道版本，请刷新后重试。',
    payload: null,
  })
  expect(planDefaultAction([channel('CODEX', { revision: '   ' })], 'CODEX')).toEqual({
    ok: false,
    error: '缺少通道版本，请刷新后重试。',
    payload: null,
  })
  const okChannel = channel('CODEX', {
    revision: 'ch-9',
    agent: agent({ config_revision: 'rev-9', stale: true }),
  })
  expect(planDefaultAction([okChannel], ' CODEX ')).toEqual({
    ok: true,
    error: '',
    payload: { provider: 'CODEX', revision: 'ch-9', expected_revision: 'rev-9' },
  })
})

it('test_agent_plan_enable_action_validates_and_allows_visibility', () => {
  expect(planEnableAction(null, 'true')).toEqual({
    ok: false,
    error: '启用状态无效。',
    payload: null,
  })
  expect(planEnableAction(channel('CODEX'), undefined)).toEqual({
    ok: false,
    error: '启用状态无效。',
    payload: null,
  })
  expect(planEnableAction(null, true)).toEqual({
    ok: false,
    error: '未找到对应的智能体，请刷新后重试。',
    payload: null,
  })
  expect(planEnableAction({ provider: 'CODEX' }, false)).toEqual({
    ok: false,
    error: '未找到对应的智能体，请刷新后重试。',
    payload: null,
  })
  expect(
    planEnableAction(channel('CODEX', { agent: agent({ config_revision: '' }) }), true),
  ).toEqual({ ok: false, error: '缺少设置版本，请刷新后重试。', payload: null })
  expect(planEnableAction(channel('CODEX', { revision: undefined }), true)).toEqual({
    ok: false,
    error: '缺少通道版本，请刷新后重试。',
    payload: null,
  })
  expect(planEnableAction(channel('CODEX', { revision: '  ' }), true)).toEqual({
    ok: false,
    error: '缺少通道版本，请刷新后重试。',
    payload: null,
  })
  const hidden = channel('CURSOR', {
    revision: 'ch-2',
    installed: false,
    agent: agent({
      source: 'missing',
      supported: false,
      enabled: false,
      config_revision: 'rev-2',
    }),
  })
  expect(planEnableAction(hidden, true)).toEqual({
    ok: true,
    error: '',
    payload: {
      provider: 'CURSOR',
      revision: 'ch-2',
      expected_revision: 'rev-2',
      enabled: true,
    },
  })
  expect(planEnableAction(hidden, false)).toEqual({
    ok: true,
    error: '',
    payload: {
      provider: 'CURSOR',
      revision: 'ch-2',
      expected_revision: 'rev-2',
      enabled: false,
    },
  })
})

it('test_agent_plan_defaults_action_clears_and_validates_preferences', () => {
  const base = channel('CODEX', {
    revision: 'ch-1',
    models: [
      { id: 'm1', efforts: ['low', 'high'] },
      { id: 'm2' },
    ],
    agent: agent({ config_revision: 'rev-1' }),
  })
  expect(planDefaultsAction(null, 'm1', 'high')).toEqual({
    ok: false,
    error: '未找到对应的智能体，请刷新后重试。',
    payload: null,
  })
  expect(planDefaultsAction({ provider: 'CODEX' }, 'm1', 'high')).toEqual({
    ok: false,
    error: '未找到对应的智能体，请刷新后重试。',
    payload: null,
  })
  expect(
    planDefaultsAction(channel('CODEX', { agent: agent({ config_revision: '' }) }), 'm1', 'high'),
  ).toEqual({ ok: false, error: '缺少设置版本，请刷新后重试。', payload: null })
  expect(planDefaultsAction(channel('CODEX', { revision: undefined }), 'm1', 'high')).toEqual({
    ok: false,
    error: '缺少通道版本，请刷新后重试。',
    payload: null,
  })
  expect(
    planDefaultsAction(channel('CODEX', { agent: agent({ enabled: false }) }), 'm1', 'high'),
  ).toEqual({ ok: false, error: '该智能体已停用，请启用后再操作。', payload: null })
  expect(
    planDefaultsAction(channel('CODEX', { agent: agent({ enabled: false }) }), '', ''),
  ).toEqual({ ok: false, error: '该智能体已停用，请启用后再操作。', payload: null })

  const hiddenEnabled = channel('CURSOR', {
    installed: false,
    revision: 'ch-3',
    agent: agent({
      source: 'missing',
      supported: false,
      enabled: true,
      stale: true,
      config_revision: 'rev-3',
    }),
  })
  expect(planDefaultsAction(hiddenEnabled, '  ', null)).toEqual({
    ok: true,
    error: '',
    payload: {
      provider: 'CURSOR',
      revision: 'ch-3',
      expected_revision: 'rev-3',
      model: '',
      effort: '',
    },
  })
  expect(planDefaultsAction(base, '', 'high')).toEqual({
    ok: false,
    error: '请先选择模型。',
    payload: null,
  })
  expect(planDefaultsAction(base, 'm1', 'high')).toEqual({
    ok: true,
    error: '',
    payload: {
      provider: 'CODEX',
      revision: 'ch-1',
      expected_revision: 'rev-1',
      model: 'm1',
      effort: 'high',
    },
  })
  expect(planDefaultsAction(base, ' m1 ', ' low ')).toEqual({
    ok: true,
    error: '',
    payload: {
      provider: 'CODEX',
      revision: 'ch-1',
      expected_revision: 'rev-1',
      model: 'm1',
      effort: 'low',
    },
  })
  expect(planDefaultsAction(base, 'm1', '')).toEqual({
    ok: true,
    error: '',
    payload: {
      provider: 'CODEX',
      revision: 'ch-1',
      expected_revision: 'rev-1',
      model: 'm1',
      effort: '',
    },
  })
  expect(planDefaultsAction(base, 42, 'high')).toEqual({
    ok: false,
    error: '请先选择模型。',
    payload: null,
  })
  expect(planDefaultsAction(base, 'missing-model', 'high')).toEqual({
    ok: false,
    error: '模型不在当前目录中，请重新选择。',
    payload: null,
  })
  expect(planDefaultsAction(base, 'm1', 'max')).toEqual({
    ok: false,
    error: '强度不在模型支持列表中，请重新选择。',
    payload: null,
  })
  expect(planDefaultsAction(base, 'm2', 'high')).toEqual({
    ok: false,
    error: '强度不在模型支持列表中，请重新选择。',
    payload: null,
  })

  const undetected = channel('CODEX', {
    installed: false,
    models: [],
    agent: agent({ config_revision: 'rev-1' }),
  })
  expect(planDefaultsAction(undetected, 'm1', 'high')).toEqual({
    ok: false,
    error: '该智能体未检测到，不能保存模型偏好。',
    payload: null,
  })
  const unsupported = channel('CODEX', {
    models: [],
    agent: agent({ supported: false, config_revision: 'rev-1' }),
  })
  expect(planDefaultsAction(unsupported, 'm1', 'high')).toEqual({
    ok: false,
    error: '该智能体不支持安全调用，不能保存模型偏好。',
    payload: null,
  })
  const stale = channel('CODEX', {
    agent: agent({ stale: true, config_revision: 'rev-1' }),
    models: [{ id: 'm1', efforts: ['high'] }],
  })
  expect(planDefaultsAction(stale, 'm1', 'high')).toEqual({
    ok: true,
    error: '',
    payload: {
      provider: 'CODEX',
      revision: 'ch-1',
      expected_revision: 'rev-1',
      model: 'm1',
      effort: 'high',
    },
  })
})

it('test_agent_action_target_keys_serialize_draft_identity', () => {
  const ch: AgentChannelLike = { provider: 'CODEX', revision: 'rev-1' }
  expect(agentDefaultTargetKey(null, undefined)).toBe(JSON.stringify(['default', '', '']))
  expect(agentDefaultTargetKey({} as AgentChannelLike, 42)).toBe(
    JSON.stringify(['default', '', '']),
  )
  expect(agentDefaultTargetKey(ch, 'CODEX')).toBe(JSON.stringify(['default', 'CODEX', 'rev-1']))
  expect(agentDefaultTargetKey(null, ' CODEX ')).toBe(
    JSON.stringify(['default', ' CODEX ', '']),
  )

  expect(agentEnableTargetKey(null, undefined)).toBe(JSON.stringify(['enable', '', '', false]))
  expect(agentEnableTargetKey({} as AgentChannelLike, 'true')).toBe(
    JSON.stringify(['enable', '', '', false]),
  )
  expect(agentEnableTargetKey(ch, true)).toBe(JSON.stringify(['enable', 'CODEX', 'rev-1', true]))
  expect(agentEnableTargetKey(ch, false)).toBe(JSON.stringify(['enable', 'CODEX', 'rev-1', false]))

  expect(agentDefaultsTargetKey(null, null)).toBe(JSON.stringify(['defaults', '', '', '', '']))
  expect(agentDefaultsTargetKey({} as AgentChannelLike, undefined)).toBe(
    JSON.stringify(['defaults', '', '', '', '']),
  )
  expect(agentDefaultsTargetKey(ch, { model: 'm1', effort: 'high' })).toBe(
    JSON.stringify(['defaults', 'CODEX', 'rev-1', 'm1', 'high']),
  )
  expect(agentDefaultsTargetKey(ch, { model: 'm1' } as AgentSelection)).toBe(
    JSON.stringify(['defaults', 'CODEX', 'rev-1', 'm1', '']),
  )
  expect(agentDefaultsTargetKey(ch, { model: 1, effort: null } as unknown as AgentSelection)).toBe(
    JSON.stringify(['defaults', 'CODEX', 'rev-1', '', '']),
  )
})

it('test_agent_error_message_extracts_and_translates_codes', () => {
  expect(agentErrorMessage(new Error('AGENT_SETTINGS_STALE: stale'))).toBe(
    '智能体设置已更新，请刷新后重试（AGENT_SETTINGS_STALE）',
  )
  expect(agentErrorMessage('AGENT_DISABLED')).toBe('该智能体已停用，请启用后再操作（AGENT_DISABLED）')
  expect(agentErrorMessage('bad AGENT_INVALID payload')).toBe(
    '智能体设置无效，请刷新后核对（AGENT_INVALID）',
  )
  expect(agentErrorMessage('AGENT_SETTINGS_STALE AGENT_DISABLED AGENT_INVALID')).toBe(
    '智能体设置已更新，请刷新后重试（AGENT_SETTINGS_STALE）',
  )
  expect(agentErrorMessage('AGENT_DISABLED AGENT_INVALID')).toBe(
    '该智能体已停用，请启用后再操作（AGENT_DISABLED）',
  )
  expect(agentErrorMessage(new Error('普通错误'))).toBe('普通错误')
  expect(agentErrorMessage(new Error(''))).toBe('请求失败')
  expect(agentErrorMessage('普通错误')).toBe('普通错误')
  expect(agentErrorMessage('')).toBe('请求失败')
  expect(agentErrorMessage(42)).toBe('42')
  expect(agentErrorMessage(0)).toBe('请求失败')
  expect(agentErrorMessage(null)).toBe('请求失败')
  expect(agentErrorMessage(undefined)).toBe('请求失败')
})

it('test_agent_receipt_id_requires_success_and_non_blank_id', () => {
  const message = '未返回设置版本，请刷新后核对保存结果。'
  for (const bad of [
    null,
    undefined,
    'ok',
    42,
    [],
    { ok: true, id: '' },
    { ok: true, id: '   ' },
    { ok: true, id: 42 },
    { ok: false, id: 'rev-1' },
    { ok: false },
  ]) {
    expect(() => agentReceiptId(bad)).toThrow(message)
  }
  expect(agentReceiptId({ ok: true, id: 'rev-1' })).toBe('rev-1')
  expect(agentReceiptId({ id: ' rev-2 ' })).toBe(' rev-2 ')
})

it('test_agent_default_eligibility_requires_model_catalog', () => {
  expect(agentDefaultEligible(channel('CODEX', { models: [] }))).toBe(false)
  expect(agentDefaultEligible(channel('CODEX', { models: undefined }))).toBe(false)
  expect(agentDefaultEligible(channel('CODEX'))).toBe(true)
  expect(agentDefaultsEditable(channel('CODEX', { models: [] }))).toBe(false)
  expect(agentDefaultsEditable(channel('CODEX', { models: undefined }))).toBe(false)
  expect(agentDefaultsEditable(channel('CODEX'))).toBe(true)
  expect(agentChannelUsable(channel('CODEX', { models: [] }))).toBe(false)
  expect(agentChannelUsable(channel('CODEX', { models: undefined }))).toBe(false)
  expect(agentChannelUsable(channel('CODEX'))).toBe(true)
  expect(
    agentDefaultsResetAllowed(channel('CODEX', { models: [], agent: agent({ model: 'm1' }) })),
  ).toBe(true)
})

it('test_agent_default_view_requires_catalog_for_selected_and_preferred', () => {
  const emptySelected = channel('EMPTY', {
    name: '',
    models: [],
    agent: agent({ is_default: true, preferred: true }),
  })
  const view = defaultAgentView([emptySelected])
  expect(view.mode).toBe('explicit')
  expect(view.value).toBe('preferred:EMPTY')
  expect(view.issue).toBe('已指定的默认智能体暂无可用模型，请重新选择。')
  expect(view.preferred).toBe(emptySelected)
  expect(view.selected).toBeUndefined()
  expect(view.options).toEqual([
    { value: '', label: '自动（优先 Codex）' },
    { value: 'preferred:EMPTY', label: 'EMPTY · EMPTY（暂无目录）' },
  ])
})

it('test_agent_default_view_ignores_ineligible_selected', () => {
  const empty = channel('EMPTY', { models: [], agent: agent({ is_default: true }) })
  const disabled = channel('OFF', { agent: agent({ is_default: true, enabled: false }) })
  const unsupported = channel('UNSAFE', { agent: agent({ is_default: true, supported: false }) })
  const missing = channel('GONE', { installed: false, agent: agent({ is_default: true }) })
  const good = channel('GOOD', { name: 'Good', agent: agent({ is_default: true }) })
  for (const bad of [empty, disabled, unsupported, missing]) {
    const view = defaultAgentView([bad])
    expect(view.selected).toBeUndefined()
    expect(view.mode).toBe('auto')
    expect(view.value).toBe('')
    expect(view.issue).toBe('')
    expect(view.options).toEqual([{ value: '', label: '自动（优先 Codex）' }])
  }
  const mixed = defaultAgentView([empty, disabled, good])
  expect(mixed.selected).toBe(good)
  expect(mixed.options).toEqual([
    { value: '', label: '自动（优先 Codex）' },
    { value: 'GOOD', label: 'Good · GOOD' },
  ])
})

it('test_agent_default_view_prefers_catalog_issue_over_stale_and_excludes_empty', () => {
  const noModels = channel('NOCAT', {
    name: 'NoCat',
    models: undefined,
    agent: agent({ preferred: true, stale: true }),
  })
  const view = defaultAgentView([noModels])
  expect(view.issue).toBe('已指定的默认智能体暂无可用模型，请重新选择。')
  expect(view.mode).toBe('explicit')
  expect(view.value).toBe('preferred:NOCAT')
  expect(view.selected).toBeUndefined()
  expect(view.options).toEqual([
    { value: '', label: '自动（优先 Codex）' },
    { value: 'preferred:NOCAT', label: 'NoCat · NOCAT（暂无目录）' },
  ])

  const disabledEmpty = channel('OFFEMPTY', {
    name: '',
    models: [],
    agent: agent({ preferred: true, enabled: false }),
  })
  const disabledView = defaultAgentView([disabledEmpty])
  expect(disabledView.issue).toBe('已指定的默认智能体已停用，请重新选择。')
  expect(disabledView.value).toBe('preferred:OFFEMPTY')
  expect(disabledView.options).toEqual([
    { value: '', label: '自动（优先 Codex）' },
    { value: 'preferred:OFFEMPTY', label: 'OFFEMPTY · OFFEMPTY（已停用）' },
  ])

  const good = channel('GOOD', { name: 'Good' })
  const mixed = defaultAgentView([noModels, disabledEmpty, good])
  expect(mixed.selected).toBeUndefined()
  expect(mixed.options).toEqual([
    { value: '', label: '自动（优先 Codex）' },
    { value: 'preferred:NOCAT', label: 'NoCat · NOCAT（暂无目录）' },
    { value: 'GOOD', label: 'Good · GOOD' },
  ])
})

it('test_agent_plan_default_action_requires_model_catalog', () => {
  expect(
    planDefaultAction(
      [channel('CODEX', { models: [], agent: agent({ config_revision: 'rev-1' }) })],
      'CODEX',
    ),
  ).toEqual({ ok: false, error: '该智能体暂无可用模型，不能设为默认。', payload: null })
  expect(
    planDefaultAction(
      [channel('CODEX', { models: undefined, agent: agent({ config_revision: 'rev-1' }) })],
      'CODEX',
    ),
  ).toEqual({ ok: false, error: '该智能体暂无可用模型，不能设为默认。', payload: null })
  expect(planDefaultAction([channel('CODEX', { models: [], installed: false })], 'CODEX')).toEqual({
    ok: false,
    error: '该智能体未检测到，不能设为默认。',
    payload: null,
  })
  expect(
    planDefaultAction(
      [channel('CODEX', { models: [], agent: agent({ supported: false }) })],
      'CODEX',
    ),
  ).toEqual({ ok: false, error: '该智能体不支持安全调用，不能设为默认。', payload: null })
  expect(
    planDefaultAction([channel('CODEX', { models: [], agent: agent({ enabled: false }) })], 'CODEX'),
  ).toEqual({ ok: false, error: '该智能体已停用，不能设为默认。', payload: null })
  expect(
    planDefaultAction(
      [channel('CODEX', { models: [], agent: agent({ config_revision: '' }) })],
      'CODEX',
    ),
  ).toEqual({ ok: false, error: '该智能体暂无可用模型，不能设为默认。', payload: null })
  expect(
    planDefaultAction(
      [
        channel('CODEX', {
          models: [],
          revision: undefined,
          agent: agent({ config_revision: 'rev-1' }),
        }),
      ],
      'CODEX',
    ),
  ).toEqual({ ok: false, error: '该智能体暂无可用模型，不能设为默认。', payload: null })
  expect(
    planDefaultAction(
      [channel('EMPTY', { models: [], agent: agent({ config_revision: 'rev-auto' }) })],
      '  ',
    ),
  ).toEqual({
    ok: true,
    error: '',
    payload: { provider: '', revision: '', expected_revision: 'rev-auto' },
  })
})

it('test_agent_plan_defaults_action_keeps_clear_without_catalog', () => {
  const empty = channel('EMPTY', {
    revision: 'ch-1',
    installed: false,
    models: [],
    agent: agent({
      source: 'missing',
      supported: false,
      enabled: true,
      stale: true,
      config_revision: 'rev-1',
    }),
  })
  expect(planDefaultsAction(empty, '', '')).toEqual({
    ok: true,
    error: '',
    payload: {
      provider: 'EMPTY',
      revision: 'ch-1',
      expected_revision: 'rev-1',
      model: '',
      effort: '',
    },
  })
  expect(planDefaultsAction(empty, 'm1', 'high')).toEqual({
    ok: false,
    error: '该智能体未检测到，不能保存模型偏好。',
    payload: null,
  })
  const detectedEmpty = channel('EMPTY2', {
    revision: 'ch-2',
    models: [],
    agent: agent({ config_revision: 'rev-2' }),
  })
  expect(planDefaultsAction(detectedEmpty, 'm1', '')).toEqual({
    ok: false,
    error: '模型不在当前目录中，请重新选择。',
    payload: null,
  })
})

it('test_agent_default_creator_selection_resolves_valid_default', () => {
  const noDefault = channel('CODEX', {
    models: [{ id: 'm1', efforts: ['low', 'high'] }],
    agent: agent({ model: 'm1', effort: 'high' }),
  })
  expect(defaultCreatorSelection(null)).toEqual({ provider: '', model: '', effort: '' })
  expect(defaultCreatorSelection(undefined)).toEqual({ provider: '', model: '', effort: '' })
  expect(defaultCreatorSelection([])).toEqual({ provider: '', model: '', effort: '' })
  expect(defaultCreatorSelection([{ provider: 'CODEX', mode: 'cli' }])).toEqual({
    provider: '',
    model: '',
    effort: '',
  })
  expect(defaultCreatorSelection([noDefault])).toEqual({ provider: '', model: '', effort: '' })

  const valid = channel('CODEX', {
    name: 'Codex',
    models: [{ id: 'm1', efforts: ['low', 'high'] }],
    agent: agent({ is_default: true, model: 'm1', effort: 'high' }),
  })
  const expected: AgentCreatorDefault = { provider: 'CODEX', model: 'm1', effort: 'high' }
  expect(defaultCreatorSelection([valid])).toEqual(expected)
})

it('test_agent_default_creator_selection_handles_stale_and_empty_preferences', () => {
  const models = [{ id: 'm1', efforts: ['low', 'high'] }]
  const unset = channel('CODEX', {
    models,
    agent: agent({ is_default: true, model: '', effort: '' }),
  })
  expect(defaultCreatorSelection([unset])).toEqual({ provider: 'CODEX', model: '', effort: '' })

  const stale = channel('CODEX', {
    models,
    agent: agent({ is_default: true, model: 'm1', effort: 'high', stale: true }),
  })
  expect(defaultCreatorSelection([stale])).toEqual({ provider: 'CODEX', model: '', effort: '' })

  const noEffort = channel('CODEBUDDY', {
    models: [{ id: 'm1', efforts: ['high'] }],
    agent: agent({ is_default: true, model: 'm1', effort: '' }),
  })
  expect(defaultCreatorSelection([noEffort])).toEqual({
    provider: 'CODEBUDDY',
    model: 'm1',
    effort: '',
  })

  const badEffort = channel('CODEBUDDY', {
    models,
    agent: agent({ is_default: true, model: 'm1', effort: 'max' }),
  })
  expect(defaultCreatorSelection([badEffort])).toEqual({
    provider: 'CODEBUDDY',
    model: 'm1',
    effort: '',
  })

  const badModel = channel('CODEBUDDY', {
    models,
    agent: agent({ is_default: true, model: 'missing', effort: 'high' }),
  })
  expect(defaultCreatorSelection([badModel])).toEqual({
    provider: 'CODEBUDDY',
    model: '',
    effort: '',
  })
})

it('test_agent_default_creator_selection_rejects_ineligible_is_default', () => {
  const cases = [
    channel('EMPTY', {
      models: [],
      agent: agent({ is_default: true, model: 'm1', effort: 'high' }),
    }),
    channel('NOMODELS', {
      models: undefined,
      agent: agent({ is_default: true, model: 'm1', effort: 'high' }),
    }),
    channel('OFF', {
      agent: agent({ is_default: true, enabled: false, model: 'm1', effort: 'high' }),
    }),
    channel('UNSAFE', {
      agent: agent({ is_default: true, supported: false, model: 'm1', effort: 'high' }),
    }),
    channel('GONE', {
      installed: false,
      agent: agent({ is_default: true, source: 'missing', model: 'm1', effort: 'high' }),
    }),
  ]
  for (const item of cases) {
    expect(defaultCreatorSelection([item])).toEqual({ provider: '', model: '', effort: '' })
  }
  const good = channel('GOOD', {
    models: [{ id: 'm1', efforts: ['high'] }],
    agent: agent({ is_default: true, model: 'm1', effort: 'high' }),
  })
  expect(defaultCreatorSelection([cases[0], good])).toEqual({
    provider: 'GOOD',
    model: 'm1',
    effort: 'high',
  })
})
