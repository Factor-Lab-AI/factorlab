// @vitest-environment jsdom
import { expect, it } from 'vitest'
import {
  agentAdapterLabelEn,
  agentBriefEn,
  agentCatalogLabelEn,
  agentDefaultIssueEn,
  agentDefaultOptionLabelEn,
  agentErrorEn,
  agentPlanErrorEn,
  agentSourceLabelEn,
  channelAuthLabelEn,
  channelModeLabelEn,
  channelSelectLabelEn,
  channelStatusLabelEn,
  commandErrorEn,
  agentIssueEn,
  confirmNoticeEn,
  errorEn,
  modelCandidateSummaryEn,
  modelChipEffortLabelEn,
  modelDetailLabelEn,
  modelDisplayNameEn,
  modelOptionLabelEn,
  profileChoiceLabelsEn,
  profileEffortLabelEn,
  profileModeLabelEn,
  profileNameEn,
  profileQualifierEn,
  profileTargetLabelEn,
  reasonLabelEn,
  resultDescriptionEn,
  roleLabelEn,
  roleDutyEn,
  roleLabelToEn,
  roleOptionLabelEn,
  templateSummaryPartEn,
  translateErrorEn,
} from './i18n-text'
import { UNBOUND_ADAPTER_NOTICE } from './agent-logic'
import { ORCA_HANDOFF_NOTICE } from './agent-display'
import { REVISION_STALE_TEXT } from './agent-logic'
import type { Channel } from './settings-logic'
import type { TeamProfile } from './team'

const codexChannel = {
  provider: 'CODEX',
  name: 'Codex',
  mode: 'cli',
  installed: true,
  auth: 'unknown',
  models: [{ id: 'gpt-6', efforts: ['high'] }],
  revision: 'r',
  description: '',
  agent: {
    command: 'codex',
    orca_id: 'codex',
    adapter: 'orca',
    source: 'host',
    catalog: 'orca',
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
} as unknown as Channel

const demoChannel = {
  provider: 'DEMO',
  name: 'Demo',
  mode: 'compatible',
  installed: false,
  auth: 'missing',
  models: [],
  revision: 'r',
  description: '不可用',
} as unknown as Channel

const profiles: TeamProfile[] = [
  { id: 'abcdefghij12', name: 'Friendly', model: '@agent-default', mode: 'cli', provider: 'CODEX' },
  { id: 'klmnopqrst34', name: 'Friendly', model: 'qwen', mode: 'compatible', provider: 'LOCAL', effort: 'high' },
  { id: 'zzzzzzzzzz99', name: '', mode: 'manual' },
]

it('maps reasons, role labels and profile labels to English', () => {
  expect(reasonLabelEn('MODEL_CALLS_DISABLED')).toBe(
    'Real model calls are disabled (explicitly disabled by the host or in demo mode)',
  )
  expect(reasonLabelEn('MODEL_CALLS_DISABLED')).not.toContain('FACTORLAB_ENABLE_MODEL_CALLS')
  expect(reasonLabelEn('NEW_CODE')).toBe('Unrecognized result (NEW_CODE)')
  expect(reasonLabelEn('bad value')).toBe('Unknown result')
  expect(resultDescriptionEn('READY')).toBe('Ready (READY)')
  expect(resultDescriptionEn('NEW_CODE')).toBe('Unrecognized result (NEW_CODE)')
  expect(roleLabelEn('lead')).toBe('Lead')
  expect(roleDutyEn('researcher')).toContain('candidate')
  expect(roleLabelToEn('负责人')).toBe('Lead')
  expect(roleLabelToEn('Unknown')).toBe('Unknown')
  expect(profileNameEn(profiles[0])).toBe('Friendly')
  expect(profileNameEn(profiles[2])).toBe('Profile zzzzzzzzzz')
  expect(profileModeLabelEn({ id: 'x', mode: 'manual' })).toBe('Manual handoff')
  expect(profileModeLabelEn({ id: 'x', mode: 'cli', provider: 'CODEX' })).toBe('CODEX · CLI')
  expect(profileModeLabelEn({ id: 'x', mode: 'command' })).toBe('Local command')
  expect(profileModeLabelEn({ id: 'x', mode: 'compatible', provider: 'LOCAL' })).toBe('LOCAL')
  expect(profileModeLabelEn({ id: 'x', mode: 'compatible' })).toBe('Compatible service')
  expect(profileQualifierEn(profiles[0])).toContain('Agent default (actual model unknown)')
  expect(profileQualifierEn(profiles[1])).toContain('high')
  expect(profileQualifierEn(profiles[2])).toBe('Manual handoff · Version zzzzzzzzzz')
  expect(profileTargetLabelEn(profiles[0])).toContain('Effort Agent decides')
  expect(profileTargetLabelEn(profiles[1])).toContain('Model qwen')
  expect(profileTargetLabelEn(profiles[2])).toContain('Manual handoff')
  expect(profileTargetLabelEn({ id: 'x', model: '', effort: '', mode: 'cli' })).toContain('Model Unknown')
  const labels = profileChoiceLabelsEn(profiles)
  expect(labels.get('abcdefghij12')).toContain('Friendly (')
  expect(labels.get('klmnopqrst34')).toContain('Friendly (')
})

it('maps channel, model and agent labels to English', () => {
  expect(channelModeLabelEn('cli')).toBe('CLI')
  expect(channelModeLabelEn('command')).toBe('Local command')
  expect(channelModeLabelEn('compatible')).toBe('Compatible service')
  expect(channelAuthLabelEn('ready')).toBe('Ready')
  expect(channelAuthLabelEn('missing')).toBe('Credentials missing')
  expect(channelAuthLabelEn('unknown')).toBe('Permission unknown')
  expect(channelSelectLabelEn(codexChannel)).toBe('Codex · CLI · CODEX')
  expect(channelSelectLabelEn(demoChannel)).toBe('Demo · Compatible service · DEMO (Credentials missing)')
  expect(channelStatusLabelEn({ ...demoChannel, installed: true, auth: 'unknown' } as Channel)).toBe('Unsafe to call')
  expect(channelStatusLabelEn({ ...demoChannel, installed: false, auth: 'ready', description: '' } as Channel)).toBe('Not installed')
  expect(channelStatusLabelEn({ ...demoChannel, installed: true, auth: 'missing', description: '' } as Channel)).toBe('Credentials missing')
  expect(channelStatusLabelEn({ ...codexChannel, agent: { ...codexChannel.agent!, enabled: false } } as Channel)).toBe('Disabled')
  expect(agentIssueEn('未检测到')).toBe('Not detected')
  expect(agentIssueEn(REVISION_STALE_TEXT)).toContain('Channel version changed')
  expect(agentIssueEn('自定义原因')).toBe('自定义原因')
  expect(modelDisplayNameEn('@agent-default')).toBe('Agent default')
  expect(modelDisplayNameEn('gpt-6')).toBe('gpt-6')
  expect(modelDetailLabelEn('@agent-default')).toContain('actual model unknown')
  expect(modelDetailLabelEn('')).toBe('Unknown')
  expect(modelOptionLabelEn('@agent-default')).toContain('Follow agent default')
  expect(modelOptionLabelEn('qwen')).toBe('qwen')
  expect(modelChipEffortLabelEn('@agent-default', [])).toBe('Actual model unknown')
  expect(modelChipEffortLabelEn('m', ['high', 'low'])).toBe('high / low')
  expect(modelChipEffortLabelEn('m', [])).toBe('Default effort')
  expect(profileEffortLabelEn('@agent-default', '')).toBe('Agent decides')
  expect(profileEffortLabelEn('m', 'low')).toBe('low')
  expect(agentAdapterLabelEn('native')).toBe('Native CLI')
  expect(agentAdapterLabelEn('orca')).toBe('Host Orca adapter')
  expect(agentAdapterLabelEn('bridge')).toBe('Standalone controlled adapter')
  expect(agentAdapterLabelEn('weird')).toBe('Host binding required')
  expect(agentCatalogLabelEn('cache')).toBe('Local cache')
  expect(agentCatalogLabelEn('builtin')).toBe('Built-in candidates')
  expect(agentCatalogLabelEn('host')).toBe('Host registry')
  expect(agentCatalogLabelEn('merged')).toBe('Merged catalog')
  expect(agentCatalogLabelEn('orca')).toBe('Orca synced catalog')
  expect(agentCatalogLabelEn('default')).toBe('Agent own default')
  expect(agentCatalogLabelEn('invalid')).toContain('Invalid synced catalog')
  expect(agentCatalogLabelEn('other')).toBe('No catalog')
  expect(agentSourceLabelEn('path')).toBe('Launch PATH')
  expect(agentSourceLabelEn('standard')).toBe('Standard directory')
  expect(agentSourceLabelEn('host')).toBe('Host override')
  expect(agentSourceLabelEn('missing')).toBe('Not found')
  expect(modelCandidateSummaryEn([{ id: 'a' }, { id: 'b' }])).toBe('Model candidates · 2')
  expect(modelCandidateSummaryEn([{ id: '@agent-default' }])).toBe(
    'Model candidates · Agent default, actual model unknown',
  )
  expect(modelCandidateSummaryEn([])).toBe('Model candidates · 0')
})

it('maps agent option, issue and notice copy to English', () => {
  expect(agentDefaultOptionLabelEn('自动（优先 Codex）')).toBe('Auto (prefer Codex)')
  expect(agentDefaultOptionLabelEn('Codex · CODEX（已停用）')).toBe('Codex · CODEX (disabled)')
  expect(agentDefaultOptionLabelEn('Codex · CODEX')).toBe('Codex · CODEX')
  expect(agentDefaultIssueEn('')).toBe('')
  expect(agentDefaultIssueEn('已指定的默认智能体已过期，请重新选择。')).toContain('stale')
  expect(agentDefaultIssueEn('已指定的默认智能体不可用：宿主同步目录无效（CHANNEL_CATALOG_INVALID），请重新选择。')).toContain('CHANNEL_CATALOG_INVALID')
  expect(agentDefaultIssueEn('其他问题')).toBe('其他问题')
  expect(confirmNoticeEn(ORCA_HANDOFF_NOTICE)).toContain('Orca')
  expect(confirmNoticeEn(UNBOUND_ADAPTER_NOTICE)).toContain('CHANNEL_ADAPTER_REQUIRED')
  expect(confirmNoticeEn('custom')).toBe('custom')
  expect(agentBriefEn(codexChannel, { model: '', effort: '' })).toBe('Default model not set')
  expect(agentBriefEn(codexChannel, { model: '@agent-default', effort: '' })).toContain('Agent default')
  expect(agentBriefEn(codexChannel, { model: 'gpt-6', effort: 'high' })).toContain('high')
  expect(
    agentBriefEn(
      { ...codexChannel, agent: { ...codexChannel.agent!, stale: true } } as Channel,
      { model: '', effort: '' },
    ),
  ).toContain('stale')
  expect(
    agentBriefEn(
      { ...codexChannel, agent: { ...codexChannel.agent!, catalog: 'invalid' } } as Channel,
      { model: '', effort: '' },
    ),
  ).toContain('CHANNEL_CATALOG_INVALID')
  expect(
    agentBriefEn(
      { ...codexChannel, agent: { ...codexChannel.agent!, supported: false } } as Channel,
      { model: '', effort: '' },
    ),
  ).toBe('Command · codex')
  expect(
    agentBriefEn(
      { ...codexChannel, agent: { ...codexChannel.agent!, enabled: false } } as Channel,
      { model: '', effort: '' },
    ),
  ).toContain('Disabled')
})

it('translates plan, agent and binding errors into English', () => {
  expect(agentPlanErrorEn('缺少设置版本，请刷新后重试。')).toContain('Settings revision missing')
  expect(agentPlanErrorEn('该智能体已停用，不能设为默认。')).toContain('disabled')
  expect(agentPlanErrorEn('该智能体宿主同步目录无效（CHANNEL_CATALOG_INVALID），不能设为默认。')).toContain('cannot be the default')
  expect(agentPlanErrorEn('该智能体宿主同步目录无效（CHANNEL_CATALOG_INVALID），不能保存模型偏好。')).toContain('model preferences cannot be saved')
  expect(agentPlanErrorEn('模型不在当前目录中，请重新选择。')).toContain('not in the current catalog')
  expect(agentPlanErrorEn('custom plan failure')).toBe('custom plan failure')
  expect(agentErrorEn(new Error('AGENT_SETTINGS_STALE'))).toContain('AGENT_SETTINGS_STALE')
  expect(agentErrorEn('AGENT_DISABLED')).toContain('AGENT_DISABLED')
  expect(agentErrorEn('AGENT_INVALID')).toContain('AGENT_INVALID')
  expect(agentErrorEn('CHANNEL_ADAPTER_REQUIRED')).toContain('CHANNEL_ADAPTER_REQUIRED')
  expect(agentErrorEn('请求失败')).toBe('Request failed')
  expect(agentErrorEn(null)).toBe('Request failed')
  expect(translateErrorEn('需为 0 到 10000 的整数')).toContain('integer')
  expect(translateErrorEn('请填写团队模板名称')).toBe('Enter a team template name')
  expect(translateErrorEn('请填写副本名称')).toBe('Enter a duplicate name')
  expect(translateErrorEn('请填写本机命令显示名称')).toContain('display name')
  expect(translateErrorEn('请选择模型通道')).toBe('Select a model channel')
  expect(translateErrorEn('请选择模型')).toBe('Select a model')
  expect(translateErrorEn('请选择可用的策略方案')).toBe('Select an available strategy plan')
  expect(translateErrorEn('角色上限无效：需为 0 到 10000 的整数')).toContain('Invalid role limits')
  expect(translateErrorEn('「研究员」的模型通道不可用，请重新选择（已停用）')).toContain('"Researcher"')
  expect(translateErrorEn('「负责人」的模型通道不可用，请重新选择')).toContain('"Lead"')
  expect(translateErrorEn('请为「算法」选择模型')).toBe('Select a model for "Engineer"')
  expect(translateErrorEn('「审查」的模型配置不可用，请重新选择（未检测到）')).toContain('"Reviewer"')
  expect(translateErrorEn('「复盘」的模型通道不可用，请重新选择；请为「负责人」选择模型')).toContain('; ')
  expect(translateErrorEn('未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）')).toContain('No controlled execution adapter bound')
  expect(translateErrorEn('MODEL_CALLS_DISABLED')).toContain('Real model calls are disabled')
  expect(translateErrorEn('VERSION_CONFLICT')).toBe('VERSION_CONFLICT')
  expect(errorEn(new Error('boom'))).toBe('boom')
  expect(errorEn('')).toBe('Request failed')
})

it('translates custom command validation messages into English', () => {
  expect(commandErrorEn('服务别名需为大写字母开头的字母、数字或下划线（最多 32 位）')).toContain('Service alias')
  expect(commandErrorEn('请填写本机命令显示名称')).toContain('display name')
  expect(commandErrorEn('可执行文件需为绝对路径（以 / 开头，不以 / 结尾，且不含 ..）')).toContain('absolute path')
  expect(commandErrorEn('模型数量不能超过 64')).toContain('64')
  expect(commandErrorEn('至少填写一个模型标识')).toContain('at least one model ID')
  expect(commandErrorEn('调用参数仅支持 {model} 和 {effort} 占位符（最多 64 项、每项 256 字符，不含控制字符）')).toContain('{model}')
  expect(commandErrorEn('超时秒数需为 1 到 600 之间的数字')).toContain('Timeout')
  expect(commandErrorEn('服务别名 LOCALUP 为内置 CLI 保留，登记时会被跳过')).toContain('LOCALUP')
  expect(commandErrorEn('模型标识格式无效：bad id')).toContain('bad id')
  expect(commandErrorEn('模型标识重复：qwen')).toContain('Duplicate model ID')
  expect(commandErrorEn('模型「qwen」的强度超过 32 项')).toContain('32 effort levels')
  expect(commandErrorEn('模型「qwen」的强度格式无效：bad!')).toContain('bad!')
  expect(commandErrorEn('模型「qwen」的强度重复：low')).toContain('Duplicate effort')
  expect(commandErrorEn('其他错误')).toBe('其他错误')
})

it('maps role options and template summaries to English', () => {
  expect(roleOptionLabelEn({ value: '', label: '脚本（默认）' }, profiles, [codexChannel])).toBe('Script (default)')
  expect(roleOptionLabelEn({ value: 'manual', label: '人工交接' }, profiles, [codexChannel])).toBe('Manual handoff')
  expect(roleOptionLabelEn({ value: 'channel:CODEX', label: '' }, profiles, [codexChannel])).toBe('Codex · CLI · CODEX')
  expect(roleOptionLabelEn({ value: 'channel:OTHER', label: '' }, profiles, [codexChannel])).toBe('Unavailable model channel')
  expect(roleOptionLabelEn({ value: 'abcdefghij12', label: 'Friendly (old)' }, profiles, [codexChannel])).toContain('Friendly')
  expect(roleOptionLabelEn({ value: 'abcdefghij12', label: 'Friendly' }, profiles, [codexChannel])).toContain('Friendly')
  expect(roleOptionLabelEn({ value: 'missing-id', label: '不可用的模型通道' }, profiles, [codexChannel])).toBe('Unavailable model channel')
  expect(roleOptionLabelEn({ value: 'other-id', label: '配置 other' }, profiles, [codexChannel])).toBe('Profile other-id')
  expect(
    templateSummaryPartEn(
      { key: 'lead', label: '负责人' },
      'abcdefghij12',
      undefined,
      profiles,
      profileChoiceLabelsEn(profiles),
    ),
  ).toContain('Lead:')
  expect(
    templateSummaryPartEn({ key: 'reviewer', label: '审查' }, 'manual', 80, profiles, new Map()),
  ).toBe('Reviewer:Manual ≤80')
  expect(
    templateSummaryPartEn({ key: 'engineer', label: '算法' }, '', undefined, profiles, new Map()),
  ).toBe('Engineer:Script')
  expect(
    templateSummaryPartEn({ key: 'analyst', label: '复盘' }, 'unknown', undefined, profiles, new Map()),
  ).toBe('Analyst:Profile unknown')
})
