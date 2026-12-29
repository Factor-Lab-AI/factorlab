import {expect, test} from 'vitest'
import {
  AGENT_DEFAULT_MODEL,
  agentAdapterLabel,
  agentCatalogLabel,
  agentModelChips,
  concreteModelCount,
  hasOnlyDefaultModel,
  isAgentDefaultModel,
  modelCandidateSummary,
  modelChipEffortLabel,
  modelDetailLabel,
  modelDisplayName,
  modelFollowLabel,
  modelOptionLabel,
  ORCA_HANDOFF_NOTICE,
  orcaHandoffNotice,
  profileEffortLabel,
  profileModelLabel,
  replaceAgentDefaultMarker,
} from './agent-display'

test('test_agent_display_agent_default_model_constant', () => {
  expect(AGENT_DEFAULT_MODEL).toBe('@agent-default')
})

test('test_agent_display_is_agent_default_model', () => {
  expect(isAgentDefaultModel('@agent-default')).toBe(true)
  expect(isAgentDefaultModel(' @agent-default ')).toBe(true)
  expect(isAgentDefaultModel('\t@agent-default\n')).toBe(true)
  expect(isAgentDefaultModel('@Agent-Default')).toBe(false)
  expect(isAgentDefaultModel('@AGENT-DEFAULT')).toBe(false)
  expect(isAgentDefaultModel('agent-default')).toBe(false)
  expect(isAgentDefaultModel('@agent-default-2')).toBe(false)
  expect(isAgentDefaultModel('')).toBe(false)
  expect(isAgentDefaultModel('   ')).toBe(false)
  expect(isAgentDefaultModel('gpt-4')).toBe(false)
  expect(isAgentDefaultModel(null)).toBe(false)
  expect(isAgentDefaultModel(undefined)).toBe(false)
  expect(isAgentDefaultModel(0)).toBe(false)
  expect(isAgentDefaultModel(123)).toBe(false)
  expect(isAgentDefaultModel({})).toBe(false)
  expect(isAgentDefaultModel([])).toBe(false)
})

test('test_agent_display_model_display_name', () => {
  expect(modelDisplayName('@agent-default')).toBe('智能体默认')
  expect(modelDisplayName(' @agent-default ')).toBe('智能体默认')
  expect(modelDisplayName(' gpt-4o ')).toBe('gpt-4o')
  expect(modelDisplayName('claude-sonnet')).toBe('claude-sonnet')
  expect(modelDisplayName('@AGENT-DEFAULT')).toBe('@AGENT-DEFAULT')
  expect(modelDisplayName('')).toBe('')
  expect(modelDisplayName('   ')).toBe('')
  expect(modelDisplayName(null)).toBe('')
  expect(modelDisplayName(undefined)).toBe('')
  expect(modelDisplayName(42)).toBe('')
  expect(modelDisplayName({})).toBe('')
})

test('test_agent_display_model_follow_label', () => {
  expect(modelFollowLabel('@agent-default')).toBe('跟随智能体默认')
  expect(modelFollowLabel(' @agent-default ')).toBe('跟随智能体默认')
  expect(modelFollowLabel('  claude-opus  ')).toBe('claude-opus')
  expect(modelFollowLabel('@AGENT-DEFAULT')).toBe('@AGENT-DEFAULT')
  expect(modelFollowLabel('')).toBe('')
  expect(modelFollowLabel(' \n ')).toBe('')
  expect(modelFollowLabel(null)).toBe('')
  expect(modelFollowLabel(undefined)).toBe('')
  expect(modelFollowLabel(7)).toBe('')
})

test('test_agent_display_model_detail_label', () => {
  expect(modelDetailLabel('@agent-default')).toBe('智能体默认（实际模型未知）')
  expect(modelDetailLabel(' @agent-default ')).toBe('智能体默认（实际模型未知）')
  expect(modelDetailLabel('  gpt-5  ')).toBe('gpt-5')
  expect(modelDetailLabel('@AGENT-DEFAULT')).toBe('@AGENT-DEFAULT')
  expect(modelDetailLabel('')).toBe('未知')
  expect(modelDetailLabel('   ')).toBe('未知')
  expect(modelDetailLabel(null)).toBe('未知')
  expect(modelDetailLabel(undefined)).toBe('未知')
  expect(modelDetailLabel(5)).toBe('未知')
})

test('test_agent_display_model_option_label', () => {
  expect(modelOptionLabel('@agent-default')).toBe('跟随智能体默认（实际模型未知）')
  expect(modelOptionLabel('\t@agent-default\n')).toBe('跟随智能体默认（实际模型未知）')
  expect(modelOptionLabel('  o4-mini  ')).toBe('o4-mini')
  expect(modelOptionLabel('@AGENT-DEFAULT')).toBe('@AGENT-DEFAULT')
  expect(modelOptionLabel('')).toBe('')
  expect(modelOptionLabel('   ')).toBe('')
  expect(modelOptionLabel(null)).toBe('')
  expect(modelOptionLabel(undefined)).toBe('')
  expect(modelOptionLabel(false)).toBe('')
})

test('test_agent_display_model_chip_effort_label', () => {
  expect(modelChipEffortLabel('@agent-default', ['low', 'high'])).toBe('实际模型未知')
  expect(modelChipEffortLabel(' @agent-default ', 'high')).toBe('实际模型未知')
  expect(modelChipEffortLabel('@agent-default', undefined)).toBe('实际模型未知')
  expect(modelChipEffortLabel('gpt-5', [' low ', 'high', '', 42, null, '  '])).toBe('low / high')
  expect(modelChipEffortLabel('gpt-5', ['medium'])).toBe('medium')
  expect(modelChipEffortLabel('@AGENT-DEFAULT', ['low'])).toBe('low')
  expect(modelChipEffortLabel('gpt-5', [])).toBe('默认强度')
  expect(modelChipEffortLabel('gpt-5', ['', '   ', null, 3])).toBe('默认强度')
  expect(modelChipEffortLabel('gpt-5', undefined)).toBe('默认强度')
  expect(modelChipEffortLabel('gpt-5', null)).toBe('默认强度')
  expect(modelChipEffortLabel('gpt-5', 'high')).toBe('默认强度')
})

test('test_agent_display_profile_effort_label', () => {
  expect(profileEffortLabel('@agent-default', 'high')).toBe('智能体自身决定')
  expect(profileEffortLabel(' @agent-default ', ['low'])).toBe('智能体自身决定')
  expect(profileEffortLabel('@agent-default', undefined)).toBe('智能体自身决定')
  expect(profileEffortLabel('gpt-5', ' medium ')).toBe('medium')
  expect(profileEffortLabel('gpt-5', '')).toBe('')
  expect(profileEffortLabel('gpt-5', '   ')).toBe('')
  expect(profileEffortLabel('gpt-5', null)).toBe('')
  expect(profileEffortLabel('gpt-5', undefined)).toBe('')
  expect(profileEffortLabel('gpt-5', ['high'])).toBe('')
})

test('test_agent_display_profile_model_label', () => {
  expect(profileModelLabel('@agent-default')).toBe('智能体默认（实际模型未知）')
  expect(profileModelLabel(' @agent-default ')).toBe('智能体默认（实际模型未知）')
  expect(profileModelLabel('  claude  ')).toBe('claude')
  expect(profileModelLabel('@AGENT-DEFAULT')).toBe('@AGENT-DEFAULT')
  expect(profileModelLabel('')).toBe('未知')
  expect(profileModelLabel('  ')).toBe('未知')
  expect(profileModelLabel(null)).toBe('未知')
  expect(profileModelLabel(undefined)).toBe('未知')
  expect(profileModelLabel(9)).toBe('未知')
})

test('test_agent_display_replace_agent_default_marker', () => {
  expect(replaceAgentDefaultMarker('@agent-default')).toBe('智能体默认')
  expect(replaceAgentDefaultMarker('配置 @agent-default 已生成')).toBe('配置 智能体默认 已生成')
  expect(replaceAgentDefaultMarker('@agent-default / @agent-default')).toBe('智能体默认 / 智能体默认')
  expect(replaceAgentDefaultMarker('名称@agent-default')).toBe('名称智能体默认')
  expect(replaceAgentDefaultMarker('普通名称')).toBe('普通名称')
  expect(replaceAgentDefaultMarker('@Agent-Default')).toBe('@Agent-Default')
  expect(replaceAgentDefaultMarker('')).toBe('')
  expect(replaceAgentDefaultMarker(null)).toBe('')
  expect(replaceAgentDefaultMarker(undefined)).toBe('')
  expect(replaceAgentDefaultMarker(123)).toBe('')
})

test('test_agent_display_agent_adapter_label', () => {
  expect(agentAdapterLabel('native')).toBe('原生 CLI')
  expect(agentAdapterLabel('orca')).toBe('宿主 Orca 适配')
  expect(agentAdapterLabel('bridge')).toBe('独立受控适配')
  expect(agentAdapterLabel('unbound')).toBe('需宿主绑定')
  expect(agentAdapterLabel('unknown')).toBe('需宿主绑定')
  expect(agentAdapterLabel('NATIVE')).toBe('需宿主绑定')
  expect(agentAdapterLabel('')).toBe('需宿主绑定')
  expect(agentAdapterLabel(null)).toBe('需宿主绑定')
  expect(agentAdapterLabel(undefined)).toBe('需宿主绑定')
})

test('test_agent_display_agent_catalog_label', () => {
  expect(agentCatalogLabel('cache')).toBe('本机缓存')
  expect(agentCatalogLabel('builtin')).toBe('内置候选')
  expect(agentCatalogLabel('host')).toBe('宿主登记')
  expect(agentCatalogLabel('merged')).toBe('合并目录')
  expect(agentCatalogLabel('orca')).toBe('Orca 同步目录')
  expect(agentCatalogLabel('default')).toBe('按智能体自身默认')
  expect(agentCatalogLabel('invalid')).toBe('同步目录无效，请宿主重新同步')
  expect(agentCatalogLabel('empty')).toBe('暂无目录')
  expect(agentCatalogLabel('unknown')).toBe('暂无目录')
  expect(agentCatalogLabel('')).toBe('暂无目录')
  expect(agentCatalogLabel(null)).toBe('暂无目录')
  expect(agentCatalogLabel(undefined)).toBe('暂无目录')
})

test('test_agent_display_concrete_model_count', () => {
  expect(concreteModelCount(null)).toBe(0)
  expect(concreteModelCount(undefined)).toBe(0)
  expect(concreteModelCount('models')).toBe(0)
  expect(concreteModelCount({id: 'a'})).toBe(0)
  expect(concreteModelCount([])).toBe(0)
  expect(concreteModelCount([{id: '@agent-default'}])).toBe(0)
  expect(concreteModelCount([{id: '@agent-default'}, {id: ' @agent-default '}])).toBe(0)
  expect(concreteModelCount([null, undefined, {}, {id: ''}, {id: '   '}, {id: 42}, 'a'])).toBe(0)
  expect(concreteModelCount([{id: 'm1'}, {id: 'm2'}, {id: '@agent-default'}])).toBe(2)
  expect(concreteModelCount([{id: 'm1'}, {id: 'm1'}, {id: ' m1 '}, {id: 'm2'}, null, {id: ''}])).toBe(2)
  expect(concreteModelCount([{id: '@AGENT-DEFAULT'}])).toBe(1)
})

test('test_agent_display_concrete_model_count_large_catalog', () => {
  const named = Array.from({length: 200}, (_, i) => ({id: `model-${i}`, efforts: ['low']}))
  const models = [{id: '@agent-default'}, ...named, {id: 'model-0'}, {id: 'model-1'}]
  expect(concreteModelCount(models)).toBe(200)
  expect(hasOnlyDefaultModel(models)).toBe(false)
  expect(modelCandidateSummary(models)).toBe('模型候选 · 共 200 个')
})

test('test_agent_display_has_only_default_model', () => {
  expect(hasOnlyDefaultModel([{id: '@agent-default'}])).toBe(true)
  expect(hasOnlyDefaultModel([{id: ' @agent-default '}])).toBe(true)
  expect(hasOnlyDefaultModel([{id: '@agent-default'}, {id: '@agent-default'}])).toBe(true)
  expect(hasOnlyDefaultModel([null, {id: ''}, {id: '@agent-default'}, {id: 5}])).toBe(true)
  expect(hasOnlyDefaultModel([{id: '@agent-default'}, {id: 'gpt-5'}])).toBe(false)
  expect(hasOnlyDefaultModel([{id: 'gpt-5'}])).toBe(false)
  expect(hasOnlyDefaultModel([{id: '@AGENT-DEFAULT'}])).toBe(false)
  expect(hasOnlyDefaultModel([])).toBe(false)
  expect(hasOnlyDefaultModel([{}, null])).toBe(false)
  expect(hasOnlyDefaultModel(null)).toBe(false)
  expect(hasOnlyDefaultModel(undefined)).toBe(false)
  expect(hasOnlyDefaultModel('@agent-default')).toBe(false)
})

test('test_agent_display_model_candidate_summary', () => {
  expect(modelCandidateSummary([{id: 'm1'}, {id: 'm2'}, {id: '@agent-default'}])).toBe(
    '模型候选 · 共 2 个',
  )
  expect(modelCandidateSummary([{id: 'm1'}, {id: 'm1'}, {id: '@agent-default'}], 'default')).toBe(
    '模型候选 · 共 1 个',
  )
  expect(modelCandidateSummary([{id: '@agent-default'}])).toBe(
    '模型候选 · 跟随智能体默认，实际模型未知',
  )
  expect(modelCandidateSummary([{id: ' @agent-default '}], 'builtin')).toBe(
    '模型候选 · 跟随智能体默认，实际模型未知',
  )
  expect(modelCandidateSummary([], 'default')).toBe(
    '模型候选 · 跟随智能体默认，实际模型未知',
  )
  expect(modelCandidateSummary(undefined, 'default')).toBe(
    '模型候选 · 跟随智能体默认，实际模型未知',
  )
  expect(modelCandidateSummary([], 'builtin')).toBe('模型候选 · 共 0 个')
  expect(modelCandidateSummary([], undefined)).toBe('模型候选 · 共 0 个')
  expect(modelCandidateSummary([{id: ''}, {id: ' '}, null], 'orca')).toBe('模型候选 · 共 0 个')
})

test('test_agent_display_orca_handoff_notice', () => {
  expect(ORCA_HANDOFF_NOTICE).toBe(
    '普通宿主转交给 Orca 时会在独立工作区创建会话，可能使用智能体自身权限；组合 Agent 计一次框架调用，内部次数与费用可能未知。',
  )
  expect(orcaHandoffNotice(['orca'])).toBe(ORCA_HANDOFF_NOTICE)
  expect(orcaHandoffNotice(['native', 'orca', 'bridge'])).toBe(ORCA_HANDOFF_NOTICE)
  expect(orcaHandoffNotice(['native', 'bridge'])).toBe('')
  expect(orcaHandoffNotice([])).toBe('')
  expect(orcaHandoffNotice([null, undefined, 'ORCA', 'unbound'])).toBe('')
  expect(orcaHandoffNotice(undefined as unknown as readonly unknown[])).toBe('')
  expect(orcaHandoffNotice(null as unknown as readonly unknown[])).toBe('')
  expect(orcaHandoffNotice('orca' as unknown as readonly unknown[])).toBe('')
  expect(orcaHandoffNotice({0: 'orca'} as unknown as readonly unknown[])).toBe('')
})

test('test_agent_display_agent_model_chips_named_models', () => {
  const models = [
    {id: 'm1', efforts: [' low ', 'high']},
    {id: ' @agent-default ', efforts: ['high']},
    {id: 'm2', efforts: []},
  ]
  expect(agentModelChips(models)).toEqual([
    {id: 'm1', label: 'm1', detail: 'low / high'},
    {id: 'm2', label: 'm2', detail: '默认强度'},
  ])
  expect(agentModelChips([{id: 'gpt-5', efforts: ['medium']}])).toEqual([
    {id: 'gpt-5', label: 'gpt-5', detail: 'medium'},
  ])
})

test('test_agent_display_agent_model_chips_default_only', () => {
  expect(agentModelChips([{id: '@agent-default', efforts: ['high', 'low']}])).toEqual([
    {id: '@agent-default', label: '智能体默认', detail: '实际模型未知'},
  ])
  expect(agentModelChips([null, {id: ' @agent-default '}])).toEqual([
    {id: '@agent-default', label: '智能体默认', detail: '实际模型未知'},
  ])
})

test('test_agent_display_agent_model_chips_empty_or_invalid', () => {
  expect(agentModelChips([])).toEqual([])
  expect(agentModelChips(null)).toEqual([])
  expect(agentModelChips(undefined)).toEqual([])
  expect(agentModelChips('gpt-5')).toEqual([])
  expect(agentModelChips([null, undefined, {}, {id: ''}, {id: '   '}, {id: 42}])).toEqual([])
})

test('test_agent_display_agent_model_chips_large_catalog', () => {
  const named = Array.from({length: 200}, (_, i) => ({
    id: `model-${i}`,
    efforts: i === 0 ? ['high'] : [],
  }))
  const chips = agentModelChips([{id: '@agent-default'}, ...named])
  expect(chips).toHaveLength(200)
  expect(chips.map(chip => chip.id)).toEqual(named.map(model => model.id))
  expect(chips[0]).toEqual({id: 'model-0', label: 'model-0', detail: 'high'})
})
