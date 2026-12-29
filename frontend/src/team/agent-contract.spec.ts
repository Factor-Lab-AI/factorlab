import { expect, it } from 'vitest'
import {
  agentCatalogLabel,
  agentChannelIssue,
  agentChannelUsable,
  agentDefaultEligible,
  agentDefaultsDraft,
  agentDefaultsEditable,
  agentDefaultsResetAllowed,
  agentErrorMessage,
  agentPreferenceSelection,
  agentSourceLabel,
  defaultAgentView,
  defaultCreatorSelection,
  normalizeAgent,
  planDefaultAction,
  planDefaultsAction,
  profileAgentIssue,
  selectAgentChannel,
  type AgentChannelLike,
} from './agent-logic'

const DEFAULT_MODEL = '@agent-default'

function rawAgent(extra: Record<string, unknown> = {}): Record<string, unknown> {
  return {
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
    ...extra,
  }
}

function normChannel(
  provider: string,
  agentExtra: Record<string, unknown> = {},
  channelExtra: Record<string, unknown> = {},
) {
  return {
    provider,
    name: provider,
    mode: 'cli',
    installed: true,
    models: [{ id: 'm1', efforts: ['low', 'high'] }],
    revision: 'ch-1',
    ...channelExtra,
    agent: normalizeAgent(rawAgent({ command: provider.toLowerCase(), ...agentExtra }))!,
  } as AgentChannelLike
}

function rawChannel(
  provider: string,
  models: Array<{ id: string; efforts?: string[] }>,
  extra: Record<string, unknown> = {},
): AgentChannelLike {
  return {
    provider,
    name: provider,
    mode: 'cli',
    installed: true,
    models,
    revision: 'ch-1',
    ...extra,
  }
}

it('test_agent_contract_normalizes_orca_fields_and_legacy_rows', () => {
  const state = normalizeAgent({
    command: ' codex ',
    orca_id: '  mimo-code  ',
    adapter: 'orca',
    catalog: 'orca',
    source: 'host',
    supported: true,
    enabled: true,
    config_revision: ' rev-1 ',
  }) as unknown as Record<string, unknown>
  expect(state.orca_id).toBe('mimo-code')

  const valid = normalizeAgent({
    command: 'codex',
    orca_id: '  mimo-code  ',
    adapter: 'orca',
    catalog: 'orca',
    source: 'host',
    supported: true,
    enabled: true,
    config_revision: 'rev-1',
  }) as unknown as Record<string, unknown>
  expect(valid.orca_id).toBe('mimo-code')
  expect(valid.adapter).toBe('orca')
  expect(valid.catalog).toBe('orca')

  for (const catalog of ['orca', 'default', 'invalid']) {
    expect(
      (normalizeAgent({ catalog }) as unknown as Record<string, unknown>).catalog,
    ).toBe(catalog)
  }
  for (const adapter of ['native', 'orca', 'bridge', 'unbound']) {
    expect(
      (normalizeAgent({ adapter }) as unknown as Record<string, unknown>).adapter,
    ).toBe(adapter)
  }
  for (const bad of ['NATIVE', 'native ', '', 'unknown', 1, null, undefined]) {
    expect(
      (normalizeAgent({ adapter: bad }) as unknown as Record<string, unknown>).adapter,
    ).toBe('unbound')
  }
  for (const bad of ['Codex', 'cursor_agent', 'a/b', '-codex', '', 'x'.repeat(65), 7, null]) {
    expect(
      (normalizeAgent({ orca_id: bad }) as unknown as Record<string, unknown>).orca_id,
    ).toBe('')
  }

  const legacy = normalizeAgent({
    command: 'codex',
    source: 'path',
    catalog: 'merged',
    supported: true,
    enabled: true,
    preferred: false,
    is_default: true,
    model: 'gpt-5',
    effort: 'high',
    stale: false,
    config_revision: 'cfg',
    calls_enabled: false,
  }) as unknown as Record<string, unknown>
  expect(legacy.command).toBe('codex')
  expect(legacy.catalog).toBe('merged')
  expect(legacy.orca_id).toBe('')
  expect(legacy.adapter).toBe('unbound')
  expect(legacy.supported).toBe(true)
})

it('test_agent_contract_catalog_and_adapter_labels', () => {
  expect(agentCatalogLabel('orca')).toBe('Orca 同步目录')
  expect(agentCatalogLabel('builtin')).toBe('内置候选')
  expect(agentCatalogLabel('default')).toBe('按智能体自身默认')
  expect(agentCatalogLabel('invalid')).toBe('同步目录无效，请宿主重新同步')
  expect(agentCatalogLabel('cache')).toBe('本机缓存')
  expect(agentSourceLabel('host')).toBe('宿主覆盖')
})

it('test_agent_contract_supported_config_requires_valid_catalog_and_models', () => {
  const invalid = normChannel('CURSOR', { catalog: 'invalid' }, {
    models: [{ id: 'm1', efforts: [] }],
  })
  expect(agentChannelIssue(invalid)).toContain('宿主同步目录无效')
  expect(agentChannelIssue(invalid)).toContain('CHANNEL_CATALOG_INVALID')
  expect(agentDefaultEligible(invalid)).toBe(false)
  expect(agentDefaultsEditable(invalid)).toBe(false)
  expect(agentChannelUsable(invalid)).toBe(false)
  expect(planDefaultAction([invalid], 'CURSOR').ok).toBe(false)
  expect(planDefaultAction([invalid], 'CURSOR').error).toContain('CHANNEL_CATALOG_INVALID')
  const save = planDefaultsAction(
    normChannel('CURSOR', { catalog: 'invalid' }, { models: [{ id: 'm1', efforts: [] }] }),
    'm1',
    '',
  )
  expect(save.ok).toBe(false)
  expect(save.error).toContain('CHANNEL_CATALOG_INVALID')
  expect(profileAgentIssue({ mode: 'cli', provider: 'CURSOR' }, [invalid])).toContain(
    'CHANNEL_CATALOG_INVALID',
  )

  const noModels = normChannel('COPILOT', { catalog: 'empty' }, { models: [] })
  expect(agentChannelIssue(noModels)).toBe('暂无可用模型')
  expect(agentDefaultEligible(noModels)).toBe(false)

  const unbound = normChannel(
    'CURSOR',
    { adapter: 'unbound', catalog: 'orca', command: 'cursor-agent' },
    { models: [{ id: 'cursor-auto', efforts: [] }] },
  )
  expect(agentChannelIssue(unbound)).toBe('')
  expect(agentDefaultEligible(unbound)).toBe(true)
  expect(agentDefaultsEditable(unbound)).toBe(true)
  expect(agentChannelUsable(unbound)).toBe(true)
  expect(planDefaultAction([unbound], 'CURSOR').ok).toBe(true)
  expect(profileAgentIssue({ mode: 'cli', provider: 'CURSOR' }, [unbound])).toBe('')

  const previewUnbound = normChannel(
    'COPILOT',
    { preview: true, adapter: 'unbound', supported: true },
    { models: [{ id: 'gpt-4.1', efforts: [] }] },
  )
  expect(agentChannelIssue(previewUnbound)).toBe('')
  expect(agentChannelUsable(previewUnbound)).toBe(true)

  const legacyUnsupported = rawChannel('OLD', [{ id: 'm1', efforts: ['high'] }], {
    agent: normalizeAgent(rawAgent({ supported: false, adapter: 'native', catalog: 'builtin' }))!,
  })
  expect(agentChannelIssue(legacyUnsupported)).toBe('不可安全调用')
  expect(agentDefaultEligible(legacyUnsupported)).toBe(false)
  expect(planDefaultAction([legacyUnsupported], 'OLD').error).toContain('不支持安全调用')
})

it('test_agent_contract_agent_default_marker_is_valid_option_not_named_model', () => {
  const defaultOnly = normChannel(
    'CODEX',
    {
      catalog: 'default',
      orca_id: 'codex',
      adapter: 'orca',
      model: '',
      effort: '',
      command: 'codex',
    },
    { models: [{ id: DEFAULT_MODEL, efforts: [] }] },
  )
  expect(agentChannelIssue(defaultOnly)).toBe('')
  expect(agentDefaultEligible(defaultOnly)).toBe(true)
  expect(agentDefaultsEditable(defaultOnly)).toBe(true)
  expect(agentChannelUsable(defaultOnly)).toBe(true)
  expect(planDefaultAction([defaultOnly], 'CODEX').ok).toBe(true)

  const token = (DEFAULT_MODEL.trim() ? DEFAULT_MODEL : '')
  expect(planDefaultsAction(defaultOnly, token, '')).toEqual({
    ok: true,
    error: '',
    payload: {
      provider: 'CODEX',
      revision: 'ch-1',
      expected_revision: 'cfg-1',
      model: DEFAULT_MODEL,
      effort: '',
    },
  })
  expect(planDefaultsAction(defaultOnly, DEFAULT_MODEL, 'high').ok).toBe(false)
  expect(planDefaultsAction(defaultOnly, '', '').ok).toBe(true)

  const saved = normChannel(
    'CODEX',
    {
      catalog: 'default',
      model: DEFAULT_MODEL,
      effort: '',
    },
    { models: [{ id: DEFAULT_MODEL, efforts: [] }] },
  )
  expect(agentDefaultsDraft(saved)).toEqual({ model: DEFAULT_MODEL, effort: '' })
  expect(agentPreferenceSelection(saved)).toEqual({ model: DEFAULT_MODEL, effort: '' })
  expect(agentDefaultsResetAllowed(saved)).toBe(true)

  const savedWithBadEffort = normChannel(
    'CODEX',
    { catalog: 'default', model: DEFAULT_MODEL, effort: 'high' },
    { models: [{ id: DEFAULT_MODEL, efforts: [] }] },
  )
  expect(agentDefaultsDraft(savedWithBadEffort)).toEqual({ model: DEFAULT_MODEL, effort: '' })

  const stale = normChannel(
    'CODEX',
    { catalog: 'default', model: DEFAULT_MODEL, effort: '', stale: true },
    { models: [{ id: DEFAULT_MODEL, efforts: [] }] },
  )
  expect(agentDefaultsDraft(stale)).toEqual({ model: '', effort: '' })

  const namedWithSpecial = normChannel(
    'CODEX',
    { catalog: 'orca' },
    {
      models: [
        { id: DEFAULT_MODEL, efforts: [] },
        { id: 'gpt-5', efforts: ['high'] },
      ],
    },
  )
  expect(planDefaultsAction(namedWithSpecial, DEFAULT_MODEL, '').ok).toBe(false)
  expect(planDefaultsAction(namedWithSpecial, 'gpt-5', 'high')).toEqual({
    ok: true,
    error: '',
    payload: {
      provider: 'CODEX',
      revision: 'ch-1',
      expected_revision: 'cfg-1',
      model: 'gpt-5',
      effort: 'high',
    },
  })
  expect(
    selectAgentChannel(namedWithSpecial, { model: DEFAULT_MODEL, effort: '' }),
  ).toEqual({ model: '', effort: '' })
})

it('test_agent_contract_default_only_channel_prefills_agent_default', () => {
  const defaultOnly = normChannel(
    'CODEX',
    {
      is_default: true,
      catalog: 'default',
      model: '',
      effort: '',
    },
    { models: [{ id: DEFAULT_MODEL, efforts: [] }] },
  )
  expect(selectAgentChannel(defaultOnly, { model: '', effort: '' })).toEqual({
    model: DEFAULT_MODEL,
    effort: '',
  })
  expect(selectAgentChannel(defaultOnly, { model: 'anything', effort: 'high' })).toEqual({
    model: DEFAULT_MODEL,
    effort: '',
  })
  expect(defaultCreatorSelection([defaultOnly])).toEqual({
    provider: 'CODEX',
    model: DEFAULT_MODEL,
    effort: '',
  })

  const stale = normChannel(
    'CODEX',
    {
      is_default: true,
      catalog: 'default',
      model: DEFAULT_MODEL,
      stale: true,
    },
    { models: [{ id: DEFAULT_MODEL, efforts: [] }] },
  )
  expect(defaultCreatorSelection([stale])).toEqual({
    provider: 'CODEX',
    model: '',
    effort: '',
  })

  const named = normChannel('CODEX', { is_default: true }, {
    models: [{ id: 'gpt-5', efforts: ['high'] }],
  })
  expect(selectAgentChannel(named, { model: '', effort: '' })).toEqual({ model: '', effort: '' })
  expect(defaultCreatorSelection([named])).toEqual({
    provider: 'CODEX',
    model: '',
    effort: '',
  })
})

it('test_agent_contract_default_view_handles_invalid_catalog_and_agent_default', () => {
  const invalid = normChannel(
    'CURSOR',
    { preferred: true, catalog: 'invalid' },
    { models: [{ id: 'm1', efforts: [] }] },
  )
  const invalidView = defaultAgentView([invalid])
  expect(invalidView.mode).toBe('explicit')
  expect(invalidView.value).toBe('preferred:CURSOR')
  expect(invalidView.selected).toBeUndefined()
  expect(invalidView.issue).toContain('CHANNEL_CATALOG_INVALID')
  expect(invalidView.options.map((item) => item.value)).toEqual(['', 'preferred:CURSOR'])

  const defaultOnly = normChannel(
    'CODEX',
    { is_default: true, preferred: true, catalog: 'default' },
    { models: [{ id: DEFAULT_MODEL, efforts: [] }] },
  )
  const view = defaultAgentView([defaultOnly])
  expect(view.selected).toBe(defaultOnly)
  expect(view.issue).toBe('')
  expect(view.options.map((item) => item.value)).toEqual(['', 'CODEX'])
})

it('test_agent_contract_error_message_translates_channel_adapter_and_catalog_codes', () => {
  expect(agentErrorMessage('CHANNEL_ADAPTER_REQUIRED')).toBe(
    '未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）',
  )
  expect(agentErrorMessage('请求失败 · CHANNEL_CATALOG_INVALID')).toBe(
    '宿主同步目录无效（CHANNEL_CATALOG_INVALID）',
  )
  expect(agentErrorMessage(new Error('未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）'))).toBe(
    '未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）',
  )
})
