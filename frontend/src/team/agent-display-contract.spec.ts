import { expect, it } from 'vitest'
import {
  applyEffort,
  applyModel,
  autoProfileName,
  buildCommandSnippet,
  normalizeChannels,
  planBindings,
  reconcileRow,
  roleWayOptions,
  type Channel,
} from './settings-logic'
import {
  invalidatesProfile,
  profileChoiceLabels,
  profileName,
  profileQualifier,
  profileTargetKey,
  profileTargetLabel,
  reasonLabel,
  resultDescription,
} from './team'
import { normalizeAgent } from './agent-logic'
import { profileDisplay, parseChannels, explainReason } from '../research/wizard/studio21'

const DEFAULT_MODEL = '@agent-default'

function agent(overrides: Record<string, unknown> = {}) {
  return normalizeAgent({
    command: 'codex',
    source: 'path',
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
    orca_id: 'codex',
    adapter: 'orca',
    ...overrides,
  })!
}

function cliChannel(overrides: Partial<Channel> = {}): Channel {
  return {
    provider: 'CODEX',
    name: 'Codex',
    mode: 'cli',
    installed: true,
    auth: 'unknown',
    models: [{ id: DEFAULT_MODEL, efforts: [] }],
    revision: 'ch-1',
    description: '',
    agent: agent(),
    ...overrides,
  }
}

it('test_display_contract_normalizes_new_channel_agent_fields', () => {
  const parsed = normalizeChannels([
    {
      provider: 'MIMO',
      name: 'MiMo',
      mode: 'cli',
      installed: true,
      auth: 'unknown',
      revision: ' rev-1 ',
      description: 'Orca 同步目录',
      models: [
        { id: DEFAULT_MODEL, efforts: ['high'] },
        { id: 'anthropic/claude-sonnet-4:latest[1m]', efforts: [' low ', 'high'] },
      ],
      agent: {
        command: 'mimo',
        orca_id: 'mimo-code',
        adapter: 'bridge',
        source: 'host',
        catalog: 'orca',
        supported: true,
        enabled: true,
        preferred: false,
        is_default: false,
        model: '',
        effort: '',
        stale: false,
        config_revision: ' rev-cfg ',
        calls_enabled: false,
      },
    },
    {
      provider: 'LEGACY',
      name: 'Legacy',
      mode: 'cli',
      installed: true,
      auth: 'unknown',
      models: [{ id: 'm1', efforts: ['high'] }],
      revision: 'r2',
      description: '',
      agent: {
        command: 'legacy',
        source: 'path',
        catalog: 'merged',
        supported: true,
        enabled: true,
        preferred: false,
        is_default: false,
        model: '',
        effort: '',
        stale: false,
        config_revision: 'cfg',
        calls_enabled: false,
      },
    },
  ])
  expect(parsed).toHaveLength(2)
  const mimo = parsed[0]
  expect(mimo.agent?.orca_id).toBe('mimo-code')
  expect(mimo.agent?.adapter).toBe('bridge')
  expect(mimo.agent?.catalog).toBe('orca')
  expect(mimo.agent?.config_revision).toBe('rev-cfg')
  expect(mimo.models).toEqual([
    { id: DEFAULT_MODEL, efforts: [] },
    { id: 'anthropic/claude-sonnet-4:latest[1m]', efforts: ['low', 'high'] },
  ])
  const legacy = parsed[1]
  expect(legacy.agent?.orca_id).toBe('')
  expect(legacy.agent?.adapter).toBe('unbound')
  expect(legacy.agent?.catalog).toBe('merged')

  const fromStudio = parseChannels([
    {
      provider: 'cursor',
      name: 'Cursor',
      mode: 'cli',
      installed: true,
      auth: 'unknown',
      revision: 'rev',
      description: '',
      models: [{ id: DEFAULT_MODEL, efforts: ['high'] }],
      agent: {
        command: 'cursor-agent',
        orca_id: 'cursor',
        adapter: 'orca',
        source: 'host',
        catalog: 'default',
        supported: true,
        enabled: true,
        preferred: false,
        is_default: true,
        model: '',
        effort: '',
        stale: false,
        config_revision: 'cfg',
        calls_enabled: false,
      },
    },
  ])
  expect(fromStudio[0].agent?.orca_id).toBe('cursor')
  expect(fromStudio[0].agent?.adapter).toBe('orca')
  expect(fromStudio[0].agent?.catalog).toBe('default')
  expect(fromStudio[0].models).toEqual([{ id: DEFAULT_MODEL, efforts: [] }])
})

it('test_display_contract_reconciles_agent_default_marker_and_skips_effort', () => {
  const defaultOnly = cliChannel()
  expect(reconcileRow(defaultOnly, { model: DEFAULT_MODEL, effort: 'high' })).toEqual({
    model: DEFAULT_MODEL,
    effort: '',
  })
  expect(reconcileRow(defaultOnly, { model: 'missing', effort: '' })).toEqual({
    model: '',
    effort: '',
  })
  expect(applyModel(defaultOnly, { model: 'old', effort: 'high' }, DEFAULT_MODEL)).toEqual({
    model: DEFAULT_MODEL,
    effort: '',
  })
  expect(applyEffort(defaultOnly, { model: DEFAULT_MODEL, effort: '' }, 'high')).toEqual({
    model: DEFAULT_MODEL,
    effort: '',
  })
  expect(applyEffort(defaultOnly, { model: DEFAULT_MODEL, effort: 'high' }, '')).toEqual({
    model: DEFAULT_MODEL,
    effort: '',
  })

  const namedWithSpecial = cliChannel({
    models: [
      { id: DEFAULT_MODEL, efforts: [] },
      { id: 'gpt-5', efforts: ['high'] },
    ],
  })
  expect(reconcileRow(namedWithSpecial, { model: DEFAULT_MODEL, effort: '' })).toEqual({
    model: '',
    effort: '',
  })
  expect(applyModel(namedWithSpecial, { model: '', effort: '' }, DEFAULT_MODEL)).toEqual({
    model: '',
    effort: '',
  })
  expect(applyModel(namedWithSpecial, { model: '', effort: '' }, 'gpt-5')).toEqual({
    model: 'gpt-5',
    effort: '',
  })
  expect(applyEffort(namedWithSpecial, { model: 'gpt-5', effort: '' }, 'high')).toEqual({
    model: 'gpt-5',
    effort: 'high',
  })
})

it('test_display_contract_names_profiles_and_resolves_bindings_for_agent_default', () => {
  const channel = cliChannel()
  expect(autoProfileName(channel, DEFAULT_MODEL, '')).toBe('Codex · 智能体默认')
  expect(autoProfileName(channel, DEFAULT_MODEL, 'high')).toBe('Codex · 智能体默认')
  expect(autoProfileName(channel, 'gpt-5', 'high')).toBe('Codex · gpt-5 · high')

  const plan = planBindings(
    { lead: '', researcher: 'channel:CODEX', engineer: '', reviewer: '', analyst: '' },
    {
      lead: { model: '', effort: '' },
      researcher: { model: DEFAULT_MODEL, effort: '' },
      engineer: { model: '', effort: '' },
      reviewer: { model: '', effort: '' },
      analyst: { model: '', effort: '' },
    },
    [channel],
    [],
  )
  expect(plan.ok).toBe(true)
  expect(plan.errors).toEqual([])
  expect(plan.pending).toHaveLength(1)
  expect(plan.pending[0].roles).toEqual(['researcher'])
  expect(plan.pending[0].payload).toEqual({
    name: 'Codex · 智能体默认',
    mode: 'cli',
    provider: 'CODEX',
    model: DEFAULT_MODEL,
    effort: '',
    revision: 'ch-1',
  })

  const missing = planBindings(
    { lead: '', researcher: 'channel:CODEX', engineer: '', reviewer: '', analyst: '' },
    {
      lead: { model: '', effort: '' },
      researcher: { model: '', effort: '' },
      engineer: { model: '', effort: '' },
      reviewer: { model: '', effort: '' },
      analyst: { model: '', effort: '' },
    },
    [channel],
    [],
  )
  expect(missing.ok).toBe(false)
  expect(missing.errors).toEqual(['请为「研究员」选择模型'])
})

it('test_display_contract_role_options_include_unbound_and_exclude_invalid_catalog', () => {
  const unbound = cliChannel({
    provider: 'CURSOR',
    name: 'Cursor',
    agent: agent({ command: 'cursor-agent', orca_id: 'cursor', adapter: 'unbound' }),
    models: [{ id: 'cursor-auto', efforts: [] }],
    revision: 'ch-c',
  })
  const invalid = cliChannel({
    provider: 'COPILOT',
    name: 'Copilot',
    agent: agent({ command: 'copilot', orca_id: 'copilot', catalog: 'invalid' }),
    models: [{ id: 'gpt-4.1', efforts: [] }],
    revision: 'ch-p',
  })
  expect(roleWayOptions([], [unbound, invalid], '')).toEqual([
    { value: '', label: '脚本（默认）' },
    { value: 'manual', label: '人工交接' },
    { value: 'channel:CURSOR', label: 'Cursor · CLI · CURSOR' },
  ])
  expect(roleWayOptions([], [unbound, invalid], 'channel:COPILOT')).toEqual([
    { value: '', label: '脚本（默认）' },
    { value: 'manual', label: '人工交接' },
    { value: 'channel:CURSOR', label: 'Cursor · CLI · CURSOR' },
    {
      value: 'channel:COPILOT',
      label: 'Copilot · CLI · COPILOT（宿主同步目录无效（CHANNEL_CATALOG_INVALID））',
    },
  ])
})

it('test_display_contract_accepts_bracketed_model_suffix_in_command_snippet', () => {
  const result = buildCommandSnippet({
    provider: 'MYLOCAL',
    name: '本机',
    executable: '/bin/run',
    args: '--model {model} --effort {effort}',
    models: [
      { id: 'anthropic/claude-sonnet-4:latest[1m]', efforts: 'high' },
      { id: 'openai/gpt-5[1m]', efforts: '' },
    ],
    timeout_s: '60',
  })
  expect(result.ok).toBe(true)
  expect(result.errors).toEqual([])
  expect(JSON.parse(result.file).commands[0].models).toEqual([
    { id: 'anthropic/claude-sonnet-4:latest[1m]', efforts: ['high'] },
    { id: 'openai/gpt-5[1m]', efforts: [] },
  ])
})

it('test_display_contract_maps_agent_default_in_profile_labels_and_display', () => {
  expect(profileName({ id: 'p1', name: 'Codex · @agent-default' })).toBe(
    'Codex · 智能体默认',
  )
  expect(
    profileQualifier({
      id: 'abcdefghij',
      name: 'x',
      mode: 'cli',
      provider: 'CODEX',
      model: DEFAULT_MODEL,
      effort: 'high',
    }),
  ).toBe('智能体默认（实际模型未知） · CODEX · 版本 abcdefghij')
  expect(
    profileTargetLabel({
      id: 'abcdefghij',
      mode: 'cli',
      provider: 'CODEX',
      model: DEFAULT_MODEL,
      effort: '',
    }),
  ).toBe('模型 智能体默认（实际模型未知） · 强度 智能体自身决定 · 通道 CODEX · 版本 abcdefghij')

  const labels = profileChoiceLabels([
    {
      id: 'aaaaaaaaaa',
      name: 'Codex · @agent-default',
      mode: 'cli',
      provider: 'CODEX',
      model: DEFAULT_MODEL,
      effort: '',
    },
    {
      id: 'bbbbbbbbbb',
      name: 'Codex · @agent-default',
      mode: 'cli',
      provider: 'CODEX',
      model: 'gpt-5',
      effort: 'high',
    },
  ])
  expect(labels.get('aaaaaaaaaa')).toBe(
    'Codex · 智能体默认（智能体默认（实际模型未知） · CODEX · 版本 aaaaaaaaaa）',
  )
  expect(labels.get('bbbbbbbbbb')).toBe(
    'Codex · 智能体默认（gpt-5 · high · CODEX · 版本 bbbbbbbbbb）',
  )
  for (const label of labels.values()) expect(label).not.toContain('@agent-default')

  expect(
    profileTargetKey({
      id: 'p1',
      mode: 'cli',
      provider: 'CODEX',
      model: DEFAULT_MODEL,
      effort: '',
    }),
  ).not.toBe(
    profileTargetKey({
      id: 'p1',
      mode: 'cli',
      provider: 'CODEX',
      model: '智能体默认',
      effort: '',
    }),
  )

  const channels = [
    {
      provider: 'CODEX',
      name: 'Codex CLI',
      mode: 'cli',
      installed: true,
      auth: 'unknown',
      models: [],
      revision: 'r1',
      description: '',
    },
  ]
  expect(
    profileDisplay(
      {
        id: 'p1',
        name: 'Codex · @agent-default',
        provider: 'CODEX',
        model: DEFAULT_MODEL,
        effort: 'high',
        mode: 'cli',
      },
      channels,
    ),
  ).toEqual({
    id: 'p1',
    name: 'Codex · 智能体默认',
    provider: 'CODEX',
    channelName: 'Codex CLI',
    model: '智能体默认（实际模型未知）',
    effort: '智能体自身决定',
    mode: 'cli',
    version: 'p1',
    summary:
      '渠道 CODEX（Codex CLI） · 模型 智能体默认（实际模型未知） · 强度 智能体自身决定 · 版本 p1',
  })
})

it('test_display_contract_labels_new_channel_error_codes', () => {
  expect(reasonLabel('CHANNEL_ADAPTER_REQUIRED')).toBe('未绑定受控执行入口')
  expect(reasonLabel('CHANNEL_CATALOG_INVALID')).toBe('宿主同步目录无效')
  expect(resultDescription('CHANNEL_ADAPTER_REQUIRED')).toBe(
    '未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）',
  )
  expect(resultDescription('CHANNEL_CATALOG_INVALID')).toBe(
    '宿主同步目录无效（CHANNEL_CATALOG_INVALID）',
  )
  expect(explainReason('CHANNEL_ADAPTER_REQUIRED')).toBe(
    '未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）',
  )
  expect(explainReason('请求失败 · CHANNEL_CATALOG_INVALID')).toBe(
    '宿主同步目录无效（CHANNEL_CATALOG_INVALID）',
  )
  expect(explainReason('CHANNEL_CATALOG_INVALID: detail')).toBe(
    '宿主同步目录无效（CHANNEL_CATALOG_INVALID）',
  )
  expect(invalidatesProfile('test', { ready: false, reason: 'CHANNEL_ADAPTER_REQUIRED' })).toBe(
    true,
  )
  expect(invalidatesProfile('test', { ready: false, reason: 'CHANNEL_CATALOG_INVALID' })).toBe(
    true,
  )
})


it('only exports server-supported context selectors', () => {
  for (const id of ['name[]', 'broken[1m]tail', 'name[1m][2m]', 'wrong[abc]', 'x'.repeat(126) + '[1m]']) {
    const result = buildCommandSnippet({
      provider: 'MYLOCAL', name: '本地', executable: '/opt/relay',
      args: '--model {model}', models: [{id, efforts: ''}], timeout_s: '30',
    })
    expect(result.ok).toBe(false)
  }
})
