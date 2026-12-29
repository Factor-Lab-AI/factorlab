import {
  AGENT_DEFAULT_MODEL,
  agentChannelIssue,
  agentErrorMessage,
  agentModels,
  isAgentDefaultModel,
  UNBOUND_ADAPTER_NOTICE,
  REVISION_STALE_TEXT,
  type AgentChannelLike,
} from './agent-logic'
import {
  ORCA_HANDOFF_NOTICE,
  concreteModelCount,
  hasOnlyDefaultModel,
} from './agent-display'
import {
  ROLE_DEFINITIONS,
  errorMessage,
  shortId,
  type RoleKey,
  type TeamProfile,
} from './team'
import { StudioError } from '../command-notice'
import type { Channel } from './settings-logic'

export interface BiText {
  zh: string
  en: string
}

export function bi(zh: string, en: string): BiText {
  return { zh, en }
}

export function sameBi(text: string): BiText {
  return { zh: text, en: text }
}

export const ROLE_EN: Record<RoleKey, { label: string; duty: string }> = {
  lead: {
    label: 'Lead',
    duty: 'Set the research hypothesis and goal, summarize stage conclusions and arrange handoffs',
  },
  researcher: { label: 'Researcher', duty: 'Propose candidate parameters or improvement ideas' },
  engineer: { label: 'Engineer', duty: 'Refine parameters and algorithm implementation in the same layer' },
  reviewer: { label: 'Reviewer', duty: 'Review proposals and approve or return them' },
  analyst: { label: 'Analyst', duty: 'From the second candidate on, review the previous result before proposing next steps' },
}

const ROLE_ZH_TO_KEY = new Map(ROLE_DEFINITIONS.map((item) => [item.label, item.key]))

export function roleLabelEn(key: RoleKey): string {
  return ROLE_EN[key]?.label ?? key
}

export function roleDutyEn(key: RoleKey): string {
  return ROLE_EN[key]?.duty ?? ''
}

export function roleLabelToEn(label: string): string {
  const key = ROLE_ZH_TO_KEY.get(label)
  return key ? roleLabelEn(key) : label
}

export const REASON_EN: Readonly<Record<string, string>> = {
  MANUAL: 'Manual handoff; no service connection needed',
  CONFIGURED: 'Configuration complete (checked only, not connected)',
  MODEL_AVAILABLE: 'Connected; model is available',
  MODEL_UNAVAILABLE: 'Connected, but the model is not in the service list',
  PROFILE_INVALID: 'Invalid configuration format',
  ENDPOINT_MISSING: 'Missing service URL environment variable',
  ENDPOINT_INVALID: 'Invalid service URL (HTTPS or local HTTP required, ending with /v1)',
  CREDENTIALS_MISSING: 'Missing service key environment variable',
  CREDENTIALS_INVALID: 'Invalid service key format',
  REDIRECT_BLOCKED: 'Service returned a redirect; blocked',
  HTTP_ERROR: 'Service returned an error status',
  TIMEOUT: 'Connection timed out',
  CONNECTION_FAILED: 'Unable to connect to service',
  INVALID_RESPONSE: 'Invalid service response format',
  RESPONSE_TOO_LARGE: 'Service response too large',
  READY: 'Ready',
  AUTH_MISSING: 'Missing login credentials',
  CHANNEL_REVISION_STALE: 'Model channel changed; refresh and retry',
  CHANNEL_UNSAFE: 'Model channel failed the safety check',
  CHANNEL_UNKNOWN: 'No matching model channel found',
  CHANNEL_NOT_INSTALLED: 'Model channel is not installed or not executable',
  CHANNEL_MODEL_UNAVAILABLE: 'Model is not in the channel model list',
  CHANNEL_EFFORT_UNAVAILABLE: 'Effort is not supported by the model',
  CHANNEL_ADAPTER_REQUIRED: 'No controlled execution adapter bound',
  CHANNEL_CATALOG_INVALID: 'Host-synced catalog is invalid',
  CHANNEL_TIMEOUT: 'Model channel call timed out',
  CHANNEL_OUTPUT_TOO_LARGE: 'Model channel output too large',
  CHANNEL_EXIT_FAILED: 'Model channel process exited unexpectedly',
  CHANNEL_OUTPUT_INVALID: 'Invalid model channel output format',
  CHANNEL_EMPTY_RESPONSE: 'Model channel returned no content',
  CHANNEL_PROMPT_INVALID: 'Invalid content sent to model channel',
  CHANNEL_RUN_FAILED: 'Failed to start model channel',
  PROBE_TIMEOUT: 'Connection check timed out',
  PROBE_FAILED: 'Connection check failed',
  PROBE_UNVERIFIED: 'Registry checked only; confirm with a trial call',
  TEST_PASSED: 'Trial call passed',
  TEST_FAILED: 'Trial call failed',
  TEST_INTERRUPTED: 'Trial call interrupted',
  MODEL_CALLS_DISABLED: 'Real model calls are disabled (explicitly disabled by the host or in demo mode)',
}

const REASON_RE = /^[a-zA-Z][a-zA-Z0-9_]{0,80}$/

export function reasonLabelEn(reason: unknown): string {
  if (typeof reason !== 'string' || !REASON_RE.test(reason)) return 'Unknown result'
  return Object.hasOwn(REASON_EN, reason) ? REASON_EN[reason] : `Unrecognized result (${reason})`
}

export function resultDescriptionEn(reason: string): string {
  const label = reasonLabelEn(reason)
  return Object.hasOwn(REASON_EN, reason) ? `${label} (${reason})` : label
}

function safeText(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

export function profileNameEn(profile: Pick<TeamProfile, 'id' | 'name'>): string {
  if (typeof profile.name === 'string') {
    const sanitized = profile.name.replaceAll(AGENT_DEFAULT_MODEL, 'Agent default')
    if (sanitized.trim() !== '') return sanitized
  }
  return `Profile ${shortId(profile.id)}`
}

export function profileModeLabelEn(profile: TeamProfile): string {
  if (profile.mode === 'manual') return 'Manual handoff'
  const provider = safeText(profile.provider)
  if (profile.mode === 'cli') return provider ? `${provider} · CLI` : 'CLI'
  if (profile.mode === 'command') return provider ? `${provider} · Local command` : 'Local command'
  if (provider !== '') return provider
  return 'Compatible service'
}

function profileVersionLabelEn(profile: TeamProfile): string {
  const short = shortId(safeText(profile.id))
  return `Version ${short === '' ? 'unknown' : short}`
}

export function profileQualifierEn(profile: TeamProfile): string {
  const version = profileVersionLabelEn(profile)
  if (safeText(profile.mode) === 'manual') return `Manual handoff · ${version}`
  const rawModel = safeText(profile.model)
  const model = rawModel === '' ? '' : modelDetailLabelEn(rawModel)
  const effort =
    rawModel === ''
      ? safeText(profile.effort)
      : isAgentDefaultModel(rawModel)
        ? ''
        : safeText(profile.effort)
  const provider = safeText(profile.provider)
  const channel = provider !== '' ? provider : profileModeLabelEn(profile)
  const parts: string[] = []
  if (model !== '') parts.push(model)
  if (effort !== '') parts.push(effort)
  if (channel !== '') parts.push(channel)
  parts.push(version)
  return parts.join(' · ')
}

export function profileTargetLabelEn(profile: TeamProfile): string {
  const version = profileVersionLabelEn(profile)
  if (safeText(profile.mode) === 'manual') return `Manual handoff · ${version}`
  const rawModel = safeText(profile.model)
  const model = rawModel === '' ? 'Unknown' : modelDetailLabelEn(rawModel)
  const effort =
    rawModel === ''
      ? safeText(profile.effort) || 'Default (service decides)'
      : isAgentDefaultModel(rawModel)
        ? 'Agent decides'
        : safeText(profile.effort) || 'Default (service decides)'
  const provider = safeText(profile.provider)
  const channel = provider !== '' ? provider : profileModeLabelEn(profile)
  return [`Model ${model}`, `Effort ${effort}`, `Channel ${channel}`, version].join(' · ')
}

export function profileChoiceLabelsEn(profiles: readonly TeamProfile[]): Map<string, string> {
  const counts = new Map<string, number>()
  const items: Array<{ id: string; name: string; profile: TeamProfile }> = []
  for (const profile of profiles) {
    if (!profile || typeof profile.id !== 'string' || profile.id === '') continue
    const name = profileNameEn(profile)
    counts.set(name, (counts.get(name) ?? 0) + 1)
    items.push({ id: profile.id, name, profile })
  }
  const labels = new Map<string, string>()
  for (const item of items) {
    const count = counts.get(item.name) ?? 0
    labels.set(
      item.id,
      count > 1 ? `${item.name} (${profileQualifierEn(item.profile)})` : item.name,
    )
  }
  return labels
}

const CHANNEL_DESCRIPTION_EN: Readonly<Record<string, string>> = {
  '兼容服务 · 仅检查本机配置': 'Compatible service · checks local configuration only',
  '本机受信命令，经 stdin/stdout JSON 协议调用': 'Trusted local command called through the stdin/stdout JSON protocol',
  '使用宿主登记的受控执行入口。': 'Uses the controlled execution adapter registered by the host.',
  'Codex CLI 非交互只读调用（禁用 shell/MCP 工具）': 'Codex CLI non-interactive read-only calls (shell/MCP tools disabled)',
  'CodeBuddy CLI 非交互调用（禁用全部内置工具）': 'CodeBuddy CLI non-interactive calls (all built-in tools disabled)',
  'Cursor CLI 非交互问答模式（Ask）': 'Cursor CLI non-interactive question mode (Ask)',
  '可配置模型和分工，实际调用需宿主绑定受控适配。': 'Models and roles can be configured; real calls require the host to bind a controlled adapter.',
  '请先启用 Claude Code，再启用团队。': 'Enable Claude Code before enabling the team.',
}

/** Exact lookup for built-in host descriptions; unknown values are returned untouched. */
export function channelDescriptionEn(value: string): string {
  return Object.hasOwn(CHANNEL_DESCRIPTION_EN, value) ? CHANNEL_DESCRIPTION_EN[value] : value
}

export function autoProfileNameEn(channel: Channel, model: string, effort: string): string {
  const base = channel.name.trim() || channel.provider.trim() || 'Model'
  let name = `${base} · ${modelDisplayNameEn(model) || model}`
  if (!isAgentDefaultModel(model) && typeof effort === 'string' && effort !== '') {
    name += ` · ${effort}`
  }
  const trimmed = name.trim()
  return trimmed === '' ? 'Model profile' : trimmed.slice(0, 100)
}

export function channelModeLabelEn(mode: unknown): string {
  if (mode === 'cli') return 'CLI'
  if (mode === 'command') return 'Local command'
  return 'Compatible service'
}

export function channelAuthLabelEn(auth: unknown): string {
  if (auth === 'ready') return 'Ready'
  if (auth === 'missing') return 'Credentials missing'
  return 'Permission unknown'
}

const ADAPTER_REQUIRED_EN = 'No controlled execution adapter bound (CHANNEL_ADAPTER_REQUIRED)'
const CATALOG_INVALID_EN = 'Host-synced catalog invalid (CHANNEL_CATALOG_INVALID)'

const AGENT_ISSUE_EN: Readonly<Record<string, string>> = {
  '未检测到': 'Not detected',
  '不可安全调用': 'Unsafe to call',
  '已停用': 'Disabled',
  '暂无可用模型': 'No available models',
  '未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）': ADAPTER_REQUIRED_EN,
  '宿主同步目录无效（CHANNEL_CATALOG_INVALID）': CATALOG_INVALID_EN,
  [REVISION_STALE_TEXT]: 'Channel version changed (old version invalid)',
  '通道未登记': 'Channel not registered',
  '通道未检测到': 'Channel not detected',
  '通道不支持安全调用': 'Channel does not support safe calls',
  '通道已停用': 'Channel disabled',
  '通道暂无可用模型': 'No models available for this channel',
  '模型不在当前目录中': 'Model missing from current catalog',
  '强度不在模型支持列表中': 'Effort unsupported by this model',
}

export function agentIssueEn(issue: string): string {
  return Object.hasOwn(AGENT_ISSUE_EN, issue) ? AGENT_ISSUE_EN[issue] : issue
}

export function channelStatusLabelEn(channel: Channel): string {
  if (channel.agent) {
    const issue = agentChannelIssue(channel)
    if (issue !== '') return agentIssueEn(issue)
  }
  if (channel.mode === 'compatible' && channel.auth === 'missing') return 'Credentials missing'
  if (!channel.installed) return 'Not installed'
  const description = channel.description ?? ''
  if (description.includes('不可用') || description.includes('未验证安全')) {
    return 'Unsafe to call'
  }
  if (channel.auth === 'missing') return 'Credentials missing'
  return ''
}

export function channelOptionLabelEn(channel: Channel): string {
  return `${channel.name} · ${channelModeLabelEn(channel.mode)} · ${channel.provider}`
}

export function channelSelectLabelEn(channel: Channel): string {
  const status = channelStatusLabelEn(channel)
  return status === '' ? channelOptionLabelEn(channel) : `${channelOptionLabelEn(channel)} (${status})`
}

export function modelDisplayNameEn(value: unknown): string {
  if (isAgentDefaultModel(value)) return 'Agent default'
  return safeText(value)
}

export function modelDetailLabelEn(value: unknown): string {
  if (isAgentDefaultModel(value)) return 'Agent default (actual model unknown)'
  return safeText(value) || 'Unknown'
}

export function modelOptionLabelEn(value: unknown): string {
  if (isAgentDefaultModel(value)) return 'Follow agent default (actual model unknown)'
  return safeText(value)
}

export function modelChipEffortLabelEn(value: unknown, efforts: unknown): string {
  if (isAgentDefaultModel(value)) return 'Actual model unknown'
  if (Array.isArray(efforts)) {
    const labels = efforts
      .filter((effort): effort is string => typeof effort === 'string')
      .map((effort) => effort.trim())
      .filter(Boolean)
    if (labels.length > 0) return labels.join(' / ')
  }
  return 'Default effort'
}

export function profileEffortLabelEn(model: unknown, effort: unknown): string {
  if (isAgentDefaultModel(model)) return 'Agent decides'
  return safeText(effort)
}

export function agentAdapterLabelEn(adapter: unknown): string {
  switch (adapter) {
    case 'native':
      return 'Native CLI'
    case 'orca':
      return 'Host Orca adapter'
    case 'bridge':
      return 'Standalone controlled adapter'
    case 'unbound':
      return 'Host binding required'
    default:
      return 'Host binding required'
  }
}

export function agentCatalogLabelEn(catalog: unknown): string {
  switch (catalog) {
    case 'cache':
      return 'Local cache'
    case 'builtin':
      return 'Built-in candidates'
    case 'host':
      return 'Host registry'
    case 'merged':
      return 'Merged catalog'
    case 'orca':
      return 'Orca synced catalog'
    case 'default':
      return 'Agent own default'
    case 'invalid':
      return 'Invalid synced catalog; resync on host'
    case 'empty':
      return 'No catalog'
    default:
      return 'No catalog'
  }
}

export function agentSourceLabelEn(source: unknown): string {
  if (source === 'path') return 'Launch PATH'
  if (source === 'standard') return 'Standard directory'
  if (source === 'host') return 'Host override'
  return 'Not found'
}

export function modelCandidateSummaryEn(models: unknown, catalog?: unknown): string {
  if (concreteModelCount(models) > 0) return `Model candidates · ${concreteModelCount(models)}`
  if (hasOnlyDefaultModel(models) || catalog === 'default') {
    return 'Model candidates · Agent default, actual model unknown'
  }
  return 'Model candidates · 0'
}

export function agentDefaultOptionLabelEn(label: string): string {
  if (label === '自动（优先 Codex）') return 'Auto (prefer Codex)'
  const match = /^(.*)（(.+)）$/.exec(label)
  if (!match) return label
  const shortEn =
    {
      缺失: 'missing',
      仅识别: 'recognize only',
      已停用: 'disabled',
      目录无效: 'invalid catalog',
      暂无目录: 'no catalog',
      已过期: 'stale',
      未生效: 'inactive',
    }[match[2]] ?? match[2]
  return `${match[1]} (${shortEn})`
}

export function agentDefaultIssueEn(issue: string): string {
  if (issue === '') return ''
  const fixed: Record<string, string> = {
    '已指定的默认智能体缺失，请重新选择。': 'The preferred default agent is missing. Select another one.',
    '已指定的默认智能体不支持安全调用，请重新选择。':
      'The preferred default agent does not support safe calls. Select another one.',
    '已指定的默认智能体已停用，请重新选择。':
      'The preferred default agent is disabled. Select another one.',
    '已指定的默认智能体暂无可用模型，请重新选择。':
      'The preferred default agent has no available models. Select another one.',
    '已指定的默认智能体已过期，请重新选择。':
      'The preferred default agent is stale. Select another one.',
    '已指定的默认智能体未生效，请重新选择。':
      'The preferred default agent did not take effect. Select another one.',
  }
  if (fixed[issue]) return fixed[issue]
  if (issue.startsWith('已指定的默认智能体不可用：') && issue.endsWith('，请重新选择。')) {
    return `The preferred default agent is unavailable: ${CATALOG_INVALID_EN}. Select another one.`
  }
  return issue
}

export function confirmNoticeEn(notice: string): string {
  if (notice === ORCA_HANDOFF_NOTICE) {
    return 'Ordinary host handoff to Orca creates a session in an isolated workspace and may use the agent’s own permissions; a composite Agent counts as one framework call, while internal counts and costs may be unknown.'
  }
  if (notice === UNBOUND_ADAPTER_NOTICE) {
    return 'No controlled execution adapter bound (CHANNEL_ADAPTER_REQUIRED): the host must bind this agent before actual calls.'
  }
  return notice
}

const PLAN_ERROR_EN: Readonly<Record<string, string>> = {
  '缺少设置版本，请刷新后重试。': 'Settings revision missing. Refresh and retry.',
  '未找到对应的智能体，请刷新后重试。': 'Agent not found. Refresh and retry.',
  '该智能体未检测到，不能设为默认。': 'This agent was not detected and cannot be the default.',
  '该智能体不支持安全调用，不能设为默认。':
    'This agent does not support safe calls and cannot be the default.',
  '该智能体已停用，不能设为默认。': 'This agent is disabled and cannot be the default.',
  '该智能体暂无可用模型，不能设为默认。':
    'This agent has no available models and cannot be the default.',
  '缺少通道版本，请刷新后重试。': 'Channel revision missing. Refresh and retry.',
  '启用状态无效。': 'Invalid enabled state.',
  '该智能体已停用，请启用后再操作。': 'This agent is disabled. Enable it first.',
  '请先选择模型。': 'Select a model first.',
  '该智能体未检测到，不能保存模型偏好。':
    'This agent was not detected; model preferences cannot be saved.',
  '该智能体不支持安全调用，不能保存模型偏好。':
    'This agent does not support safe calls; model preferences cannot be saved.',
  '模型不在当前目录中，请重新选择。': 'The model is not in the current catalog. Select another one.',
  '强度不在模型支持列表中，请重新选择。':
    'The effort is not supported by this model. Select another one.',
  '缺少设置版本，请刷新后重试': 'Settings revision missing. Refresh and retry.',
  '设置无效，请刷新后重试。': 'Invalid settings. Refresh and retry.',
  '未返回设置版本，请刷新后核对保存结果。':
    'No settings revision returned. Refresh and verify the saved result.',
  '未返回版本标识，请刷新后核对保存结果。':
    'No version ID returned. Refresh and verify the saved result.',
  '请求失败': 'Request failed',
}

export function agentPlanErrorEn(message: string): string {
  if (PLAN_ERROR_EN[message]) return PLAN_ERROR_EN[message]
  if (message.startsWith('该智能体') && message.endsWith('，不能设为默认。')) {
    return `This agent has an invalid host-synced catalog (CHANNEL_CATALOG_INVALID) and cannot be the default.`
  }
  if (message.startsWith('该智能体') && message.endsWith('，不能保存模型偏好。')) {
    return 'This agent has an invalid host-synced catalog (CHANNEL_CATALOG_INVALID); model preferences cannot be saved.'
  }
  return agentErrorEn(message)
}

export function agentErrorEn(error: unknown): string {
  const zh = agentErrorMessage(error)
  if (zh.includes('AGENT_SETTINGS_STALE')) {
    return 'Agent settings were updated. Refresh and retry (AGENT_SETTINGS_STALE)'
  }
  if (zh.includes('AGENT_DISABLED')) {
    return 'This agent is disabled. Enable it first (AGENT_DISABLED)'
  }
  if (zh.includes('AGENT_INVALID')) {
    return 'Invalid agent settings. Refresh and verify (AGENT_INVALID)'
  }
  return translateErrorEn(zh)
}

export function rawError(error: unknown): string {
  if (error instanceof Error) return error.message || '请求失败'
  if (typeof error === 'string') return error || '请求失败'
  return error ? String(error) : '请求失败'
}

const ROLE_LIMIT_ERROR_EN = 'Must be an integer from 0 to 10000'

export function translateErrorEn(message: string): string {
  if (message === '需为 0 到 10000 的整数') return ROLE_LIMIT_ERROR_EN
  if (message === '请填写团队模板名称') return 'Enter a team template name'
  if (message === '请填写副本名称') return 'Enter a duplicate name'
  if (message === '请填写本机命令显示名称') return 'Enter a display name for the local command'
  if (message === '请选择模型通道') return 'Select a model channel'
  if (message === '请选择模型') return 'Select a model'
  if (message === '请选择可用的策略方案') return 'Select an available strategy plan'
  if (PLAN_ERROR_EN[message]) return PLAN_ERROR_EN[message]
  if (/^已保存角色默认/.test(message)) return message
  const limit = /^角色上限无效：(.*)$/.exec(message)
  if (limit) return `Invalid role limits: ${limit[1]}`
  const channel = /^「(.+?)」的模型通道不可用，请重新选择(?:（(.+)）)?$/.exec(message)
  if (channel) {
    const detail = channel[2] ? ` (${agentIssueEn(channel[2])})` : ''
    return `Model channel for "${roleLabelToEn(channel[1])}" is unavailable. Select another one.${detail}`
  }
  const model = /^请为「(.+?)」选择模型$/.exec(message)
  if (model) return `Select a model for "${roleLabelToEn(model[1])}"`
  const profile = /^「(.+?)」的模型配置不可用，请重新选择（(.+)）$/.exec(message)
  if (profile) {
    return `Profile for "${roleLabelToEn(profile[1])}" is unavailable. Select another one (${agentIssueEn(profile[2])})`
  }
  const joined = message.split('；')
  if (joined.length > 1) return joined.map((part) => translateErrorEn(part)).join('; ')
  const code = /（([A-Z][A-Z0-9_]+)）$/.exec(message)
  if (code && Object.hasOwn(REASON_EN, code[1])) {
    return `${REASON_EN[code[1]]} (${code[1]})`
  }
  if (Object.hasOwn(REASON_EN, message)) return REASON_EN[message]
  return message
}

export function errorPair(error: unknown): BiText {
  if (error instanceof StudioError) return bi(error.zh, error.en)
  return bi(errorMessage(error), errorEn(error))
}

export function errorEn(error: unknown): string {
  if (error instanceof StudioError) return error.en
  return translateErrorEn(rawError(error))
}

export function commandErrorEn(message: string): string {
  const fixed: Record<string, string> = {
    '服务别名需为大写字母开头的字母、数字或下划线（最多 32 位）':
      'Service alias must start with an uppercase letter and use only letters, digits or underscores (up to 32 characters)',
    '请填写本机命令显示名称': 'Enter a display name for the local command',
    '可执行文件需为绝对路径（以 / 开头，不以 / 结尾，且不含 ..）':
      'Executable must be an absolute path (starts with /, no trailing /, no ..)',
    '模型数量不能超过 64': 'At most 64 models are allowed',
    '至少填写一个模型标识': 'Enter at least one model ID',
    '调用参数仅支持 {model} 和 {effort} 占位符（最多 64 项、每项 256 字符，不含控制字符）':
      'Arguments support only {model} and {effort} placeholders (up to 64 items, 256 characters each, no control characters)',
    '超时秒数需为 1 到 600 之间的数字': 'Timeout must be a number between 1 and 600',
  }
  if (fixed[message]) return fixed[message]
  const reserved = /^服务别名 (.+) 为内置 CLI 保留，登记时会被跳过$/.exec(message)
  if (reserved) {
    return `Service alias ${reserved[1]} is reserved for a built-in CLI and will be skipped during registration`
  }
  const badId = /^模型标识格式无效：(.+)$/.exec(message)
  if (badId) return `Invalid model ID format: ${badId[1]}`
  const dupId = /^模型标识重复：(.+)$/.exec(message)
  if (dupId) return `Duplicate model ID: ${dupId[1]}`
  const tooMany = /^模型「(.+)」的强度超过 32 项$/.exec(message)
  if (tooMany) return `Model "${tooMany[1]}" has more than 32 effort levels`
  const badEffort = /^模型「(.+)」的强度格式无效：(.+)$/.exec(message)
  if (badEffort) return `Invalid effort format for model "${badEffort[1]}": ${badEffort[2]}`
  const dupEffort = /^模型「(.+)」的强度重复：(.+)$/.exec(message)
  if (dupEffort) return `Duplicate effort for model "${dupEffort[1]}": ${dupEffort[2]}`
  return message
}

export function roleOptionLabelEn(
  option: { value: string; label: string },
  profiles: readonly TeamProfile[],
  channels: readonly Channel[],
): string {
  if (option.value === '') return 'Script (default)'
  if (option.value === 'manual') return 'Manual handoff'
  if (option.value.startsWith('channel:')) {
    const provider = option.value.slice('channel:'.length)
    const channel = channels.find((item) => item.provider === provider)
    return channel ? channelSelectLabelEn(channel) : 'Unavailable model channel'
  }
  const labels = profileChoiceLabelsEn(profiles)
  const profile = profiles.find((item) => item.id === option.value)
  if (profile) {
    const base = labels.get(profile.id) ?? profileNameEn(profile)
    const issue = option.label.includes('（') && option.label.endsWith('）')
      ? option.label.slice(option.label.lastIndexOf('（') + 1, -1)
      : ''
    return issue !== '' && issue !== base ? `${base} (${agentIssueEn(issue)})` : base
  }
  if (option.label === '不可用的模型通道') return 'Unavailable model channel'
  return `Profile ${shortId(option.value)}`
}

export function profileLabelEn(
  id: string,
  profiles: readonly TeamProfile[],
  labelsEn: Map<string, string>,
): string {
  const label = labelsEn.get(id)
  if (label) return label
  const profile = profiles.find((item) => item.id === id)
  return profile ? profileNameEn(profile) : `Profile ${shortId(id)}`
}

export function templateSummaryPartEn(
  role: { key: RoleKey; label: string },
  value: string,
  limit: number | undefined,
  profiles: readonly TeamProfile[],
  labelsEn: Map<string, string>,
): string {
  const suffix = limit !== undefined ? ` ≤${limit}` : ''
  let label: string
  if (value === '') label = 'Script'
  else if (value === 'manual') label = 'Manual'
  else label = labelEnLookup(value, profiles, labelsEn)
  return `${roleLabelEn(role.key)}:${label}${suffix}`
}

function labelEnLookup(value: string, profiles: readonly TeamProfile[], labelsEn: Map<string, string>): string {
  if (labelsEn.has(value)) return labelsEn.get(value)!
  const profile = profiles.find((item) => item.id === value)
  return profile ? profileNameEn(profile) : `Profile ${shortId(value)}`
}

export function agentBriefEn(
  channel: AgentChannelLike,
  draft: { model: string; effort: string },
): string {
  const agent = channel.agent
  if (!agent) return ''
  if (agent.stale) return 'Saved preferences are stale. Expand to choose again.'
  if (agent.catalog === 'invalid') return 'Host-synced catalog invalid (CHANNEL_CATALOG_INVALID)'
  if (draft.model !== '') {
    return `Default model ${modelDetailLabelEn(draft.model)}${
      draft.effort === '' || isAgentDefaultModel(draft.model) ? '' : ` · ${draft.effort}`
    }`
  }
  if (!agent.supported) return `Command · ${agent.command || channel.provider}`
  if (!agent.enabled) return 'Disabled; saved preferences retained'
  return 'Default model not set'
}
