import { roleLabelEn } from '../../team/i18n-text'
import { REASON_LABELS } from '../../team/team'
import { t } from '../../studio/i18n'
import { modelLabel, effortLabel, profileLabel } from '../../studio/profile-text'
import { normalizeAgent, type AgentState } from '../../team/agent-logic'
import { isAgentDefaultModel } from '../../team/agent-display'

export type RoleKey5 = 'lead' | 'researcher' | 'engineer' | 'reviewer' | 'analyst'

const ROLE_KEYS: readonly RoleKey5[] = [
  'lead',
  'researcher',
  'engineer',
  'reviewer',
  'analyst',
]

const ROLE_META: Record<RoleKey5, { label: string }> = {
  lead: { label: '负责人' },
  researcher: { label: '研究员' },
  engineer: { label: '算法' },
  reviewer: { label: '审查' },
  analyst: { label: '上次复盘' },
}

export type RoleLimits = Partial<Record<RoleKey5, number>>
export type RoleLimitInputs = Partial<Record<RoleKey5, number | string>>
export type RoleCalls = Partial<Record<RoleKey5, number>>

export interface ChannelModelInfo {
  id: string
  efforts: string[]
}

export interface ChannelInfo {
  agent?: AgentState
  provider: string
  name: string
  mode: string
  installed: boolean
  auth: string
  models: ChannelModelInfo[]
  revision: string
  description: string
}

export interface TeamTemplateInfo {
  id: string
  name: string
  roles: Record<RoleKey5, string>
  role_limits: RoleLimits
}

export interface ModelCallInfo {
  id: string
  run_id: string
  handoff_id: string
  role: string
  profile_id: string
  provider: string
  model: string
  effort: string
  mode: string
  state: string
  error: string
  started_at: string
  elapsed_ms: number | null
  cost_usd: number | null
}

export interface ProfileDisplayInfo {
  id: string
  name: string
  provider: string
  channelName: string
  model: string
  effort: string
  mode: string
  version: string
  summary: string
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function trimmedString(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

function uniqueTrimmedStrings(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  const out: string[] = []
  const seen = new Set<string>()
  for (const item of value) {
    if (typeof item !== 'string') continue
    const text = item.trim()
    if (text === '' || seen.has(text)) continue
    seen.add(text)
    out.push(text)
  }
  return out
}

function nonNegativeFinite(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null
}

export function parseChannels(raw: unknown): ChannelInfo[] {
  if (!Array.isArray(raw)) return []
  const out: ChannelInfo[] = []
  for (const entry of raw) {
    if (!isPlainObject(entry)) continue
    const providerText = trimmedString(entry.provider)
    if (providerText === '') continue
    const provider = providerText.toUpperCase()
    const name = trimmedString(entry.name) || provider
    const authValue = entry.auth
    const auth =
      authValue === 'ready' || authValue === 'missing' || authValue === 'unknown'
        ? authValue
        : 'unknown'
    const models: ChannelModelInfo[] = []
    if (Array.isArray(entry.models)) {
      for (const item of entry.models) {
        if (!isPlainObject(item)) continue
        const id = trimmedString(item.id)
        if (id === '') continue
        models.push({
          id,
          efforts: isAgentDefaultModel(id) ? [] : uniqueTrimmedStrings(item.efforts),
        })
      }
    }
    out.push({
      provider,
      name,
      ...(entry.mode === 'cli' && 'agent' in entry ? {agent: normalizeAgent(entry.agent) ?? normalizeAgent({})} : {}),
      mode: trimmedString(entry.mode),
      installed: entry.installed === true,
      auth,
      models,
      revision: trimmedString(entry.revision),
      description: trimmedString(entry.description),
    })
  }
  return out
}

export function parseTeamTemplates(raw: unknown): TeamTemplateInfo[] {
  if (!Array.isArray(raw)) return []
  const out: TeamTemplateInfo[] = []
  for (const entry of raw) {
    if (!isPlainObject(entry)) continue
    const id = trimmedString(entry.id)
    if (id === '') continue
    const name = trimmedString(entry.name) || id
    const rolesSource = isPlainObject(entry.roles) ? entry.roles : {}
    const roles: Record<RoleKey5, string> = {
      lead: '',
      researcher: '',
      engineer: '',
      reviewer: '',
      analyst: '',
    }
    for (const key of ROLE_KEYS) {
      roles[key] = trimmedString(rolesSource[key])
    }
    out.push({
      id,
      name,
      roles,
      role_limits: normalizeRoleLimits(entry.role_limits),
    })
  }
  return out
}

export function parseModelCalls(raw: unknown): ModelCallInfo[] {
  if (!Array.isArray(raw)) return []
  const out: ModelCallInfo[] = []
  for (const entry of raw) {
    if (!isPlainObject(entry)) continue
    const id = trimmedString(entry.id)
    if (id === '') continue
    out.push({
      id,
      run_id: trimmedString(entry.run_id),
      handoff_id: trimmedString(entry.handoff_id),
      role: trimmedString(entry.role),
      profile_id: trimmedString(entry.profile_id),
      provider: trimmedString(entry.provider),
      model: trimmedString(entry.model),
      effort: trimmedString(entry.effort),
      mode: trimmedString(entry.mode),
      state: trimmedString(entry.state),
      error: trimmedString(entry.error),
      started_at: trimmedString(entry.started_at),
      elapsed_ms: nonNegativeFinite(entry.elapsed_ms),
      cost_usd: nonNegativeFinite(entry.cost_usd),
    })
  }
  return out
}

export function parseRoleCalls(raw: unknown): RoleCalls {
  if (!isPlainObject(raw)) return {}
  const out: RoleCalls = {}
  for (const key of ROLE_KEYS) {
    const value = raw[key]
    if (typeof value === 'number' && Number.isInteger(value) && value >= 0) {
      out[key] = value
    }
  }
  return out
}

const ROLE_LIMIT_MAX = 10000

function isRoleLimitNumber(value: unknown): value is number {
  return (
    typeof value === 'number' &&
    Number.isInteger(value) &&
    value >= 0 &&
    value <= ROLE_LIMIT_MAX
  )
}

export function normalizeRoleLimits(raw: unknown): RoleLimits {
  if (!isPlainObject(raw)) return {}
  const out: RoleLimits = {}
  for (const key of ROLE_KEYS) {
    const value = raw[key]
    if (isRoleLimitNumber(value)) out[key] = value
  }
  return out
}

export function normalizeRoleLimitInputs(raw: unknown): RoleLimitInputs {
  if (!isPlainObject(raw)) return {}
  const out: RoleLimitInputs = {}
  for (const key of ROLE_KEYS) {
    const value = raw[key]
    if (typeof value === 'string') out[key] = value.trim()
    else if (typeof value === 'number' && Number.isFinite(value)) out[key] = value
  }
  return out
}

function parseRoleLimitInput(value: unknown): number | null {
  if (typeof value === 'number') {
    return isRoleLimitNumber(value) ? value : null
  }
  if (typeof value === 'string') {
    const text = value.trim()
    if (!/^\d+$/.test(text)) return null
    const parsed = Number(text)
    return parsed <= ROLE_LIMIT_MAX ? parsed : null
  }
  return null
}

export function validateRoleLimits(raw: unknown): string[] {
  if (!isPlainObject(raw)) return []
  const errors: string[] = []
  for (const key of ROLE_KEYS) {
    const value = raw[key]
    if (value === undefined || value === null) continue
    if (typeof value === 'string' && value.trim() === '') continue
    if (parseRoleLimitInput(value) === null) {
      errors.push(t(
        `「${ROLE_META[key].label}」调用上限必须是 0–10000 的整数`,
        `Call limit for "${roleLabelEn(key)}" must be an integer from 0 to 10000`,
      ))
    }
  }
  return errors
}

export function buildRoleLimitsPayload(raw: unknown): RoleLimits {
  if (!isPlainObject(raw)) return {}
  const out: RoleLimits = {}
  for (const key of ROLE_KEYS) {
    const parsed = parseRoleLimitInput(raw[key])
    if (parsed !== null) out[key] = parsed
  }
  return out
}

function emptyProfileDisplay(): ProfileDisplayInfo {
  return {
    id: '',
    name: '',
    provider: '',
    channelName: '',
    model: '',
    effort: '',
    mode: '',
    version: '',
    summary: '',
  }
}

export function profileDisplay(
  profile: unknown,
  channels?: readonly ChannelInfo[] | null,
): ProfileDisplayInfo {
  if (!isPlainObject(profile)) return emptyProfileDisplay()
  const id = trimmedString(profile.id)
  const provider = trimmedString(profile.provider)
  const rawModel = trimmedString(profile.model)
  const model = rawModel === '' ? '' : modelLabel(rawModel)
  const mode = trimmedString(profile.mode)
  const effortText = trimmedString(profile.effort)
  const effort =
    rawModel === ''
      ? effortText === '' ? t('默认', 'Default') : effortText
      : effortLabel(rawModel, effortText) || t('默认', 'Default')
  const name = profileLabel(trimmedString(profile.name)) || id
  let channelName = ''
  if (provider !== '' && Array.isArray(channels)) {
    const needle = provider.toLowerCase()
    for (const channel of channels) {
      if (!isPlainObject(channel)) continue
      if (trimmedString(channel.provider).toLowerCase() === needle) {
        channelName = trimmedString(channel.name)
        break
      }
    }
  }
  const version = shortId(id)
  const summary =
    mode === 'manual'
      ? t(
          `人工交接 · 版本 ${version || '未知'}`,
          `Manual handoff · version ${version || 'Unknown'}`,
        )
      : t(
          `渠道 ${provider || '未知'}${channelName && channelName !== provider ? `（${channelName}）` : ''} · 模型 ${model || '未知'} · 强度 ${effort} · 版本 ${version || '未知'}`,
          `Channel ${provider || 'Unknown'}${channelName && channelName !== provider ? ` (${channelName})` : ''} · Model ${model || 'Unknown'} · Effort ${effort} · Version ${version || 'Unknown'}`,
        )
  return { id, name, provider, channelName, model, effort, mode, version, summary }
}

export function isAutoProfile(profile: unknown): boolean {
  if (!isPlainObject(profile)) return false
  if (trimmedString(profile.id) === '') return false
  const mode = trimmedString(profile.mode)
  return mode === 'cli' || mode === 'command' || mode === 'compatible'
}

export function formatElapsedMs(ms: number | null | undefined): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) return t('未知', 'Unknown')
  return Number.isInteger(ms) ? `${ms} ms` : `${ms.toFixed(1)} ms`
}

export function formatCostUsd(cost: number | null | undefined): string {
  if (typeof cost !== 'number' || !Number.isFinite(cost) || cost < 0) return t('未知（未记录）', 'Unknown (not recorded)')
  if (cost > 0 && cost < 0.000001) return '<$0.000001'
  if (cost >= 1e21) return `$${cost}`
  const [whole, fraction] = cost.toFixed(6).split('.')
  let digits = fraction.replace(/0+$/, '')
  if (digits.length < 2) digits = digits.padEnd(2, '0')
  return `$${whole}.${digits}`
}

export function callStateLabel(state: unknown): string {
  if (typeof state !== 'string') return t('未知', 'Unknown')
  const text = state.trim()
  if (text === '') return t('未知', 'Unknown')
  if (text === 'running') return t('运行中', 'Running')
  if (text === 'success') return t('成功', 'Success')
  if (text === 'failed') return t('失败', 'Failed')
  if (text === 'interrupted') return t('已中断', 'Interrupted')
  return text
}

export function lastRetryableCall(calls: unknown, handoffId: unknown): ModelCallInfo | null {
  if (typeof handoffId !== 'string') return null
  const target = handoffId.trim()
  if (target === '') return null
  const parsed = parseModelCalls(calls)
  for (let index = parsed.length - 1; index >= 0; index -= 1) {
    const call = parsed[index]
    if (call.handoff_id !== target) continue
    if (call.state === 'failed' || call.state === 'interrupted') return call
  }
  return null
}

const SHORT_ID_LENGTH = 10

export function shortId(value: unknown): string {
  const text = typeof value === 'string' ? value.trim() : ''
  if (text === '') return ''
  return text.length <= SHORT_ID_LENGTH ? text : text.slice(0, SHORT_ID_LENGTH)
}

export function versionNames(items: readonly { id:string; name:string }[]): Map<string,string> {
  const seen = new Set<string>()
  const duplicates = new Set<string>()
  for (const item of items) {
    if (seen.has(item.name)) duplicates.add(item.name)
    seen.add(item.name)
  }
  return new Map(items.map(({id,name}) => {
    const clean = profileLabel(name) || name
    return [id, duplicates.has(name) ? `${clean}${t(' · 版本 ', ' · Version ')}${shortId(id)}` : clean]
  }))
}

const REASON_EXPLANATIONS: Record<string, string> = {
  ...REASON_LABELS,
  AGENT_DISABLED: '智能体已停用，请选择其他配置或转人工',
  CONFIGURED: '配置完整（未实际连接）',
  MODEL_UNAVAILABLE: '模型不可用',
  CLI_READY: 'CLI 可用',
  CLI_MISSING: '未找到可用的 CLI 或命令',
  CLI_NOT_FOUND: '未安装或不在 PATH 中',
  PROBE_UNVERIFIED: '尚未实际调用验证，暂不能确认可用',
  PROBE_FAILED: '连接检查未通过',
  TRIAL_OK: '试调成功',
  CHANNEL_EXIT_FAILED: '本机命令退出失败',
  CHANNEL_TIMEOUT: '本机命令调用超时',
  CHANNEL_NOT_INSTALLED: '本机命令或 CLI 未安装',
  CHANNEL_NOT_FOUND: '未找到已登记的本机命令或 CLI',
  CHANNEL_UNAVAILABLE: '通道当前不可用',
  CHANNEL_REVISION_STALE: '通道版本已变化，请选用新配置或转人工',
  CHANNEL_AUTH_MISSING: '通道未登录或缺少凭据',
  CHANNEL_AUTH_REQUIRED: '通道需要登录或授权',
  CHANNEL_PERMISSION_DENIED: '本机命令未登记或无执行权限',
  CHANNEL_BAD_OUTPUT: '通道返回内容不是有效提案 JSON',
  CHANNEL_INVALID_OUTPUT: '通道返回内容不是有效提案 JSON',
  CHANNEL_OUTPUT_TOO_LARGE: '通道返回内容过大',
  CHANNEL_SHELL_FORBIDDEN: '不允许通过 shell 执行',
  COMMAND_NOT_FOUND: '未找到已登记的本机命令',
  COMMAND_NOT_ALLOWED: '本机命令未登记或不允许执行',
  COMMAND_EXIT_FAILED: '本机命令退出失败',
  COMMAND_TIMEOUT: '本机命令调用超时',
  AUTH_MISSING: '缺少凭据或未登录',
  AUTH_REQUIRED: '需要登录或授权',
  NOT_LOGGED_IN: '通道未登录或登录已失效',
  UNVERIFIED: '尚未实际调用验证',
  MODEL_CALLS_DISABLED: '模型调用未开启',
  MODEL_CONFIRMATION_REQUIRED: '需要确认本次模型调用',
  CALL_LIMIT: '已达到调用上限',
  MODEL_FAILED: '模型调用失败',
  ENDPOINT_CHANGED: '服务地址已更改',
  STALE_REVISION: '任务修订已变化，请刷新后重试',
  STALE_ATTEMPT: '上次调用状态已变化，请刷新后重试',
  INVALID_REVIEW: '请明确选择通过或退回',
  INVALID_NOTE: '请填写交接说明',
  INVALID_PARAMS: '提案参数无效',
  HANDOFF_MISMATCH: '交接内容已变化',
}

const REASON_EXPLANATIONS_EN: Record<string, string> = {
  MANUAL: 'Manual handoff; no service connection required',
  CONFIGURED: 'Configuration complete (not connected)',
  MODEL_AVAILABLE: 'Connected; model available',
  MODEL_UNAVAILABLE: 'Model unavailable',
  PROFILE_INVALID: 'Invalid profile format',
  ENDPOINT_MISSING: 'Service endpoint environment variable is missing',
  ENDPOINT_INVALID: 'Invalid service endpoint (HTTPS or local HTTP ending in /v1)',
  CREDENTIALS_MISSING: 'Service key environment variable is missing',
  CREDENTIALS_INVALID: 'Invalid service key format',
  REDIRECT_BLOCKED: 'Service redirect blocked',
  HTTP_ERROR: 'Service returned an error status',
  TIMEOUT: 'Connection timed out',
  CONNECTION_FAILED: 'Could not connect to the service',
  INVALID_RESPONSE: 'Invalid service response format',
  RESPONSE_TOO_LARGE: 'Service response is too large',
  READY: 'Ready',
  AUTH_MISSING: 'Missing credentials or not signed in',
  AUTH_REQUIRED: 'Sign-in or authorization required',
  NOT_LOGGED_IN: 'Channel not signed in or session expired',
  CHANNEL_REVISION_STALE: 'Channel version changed; choose a new profile or use a manual handoff',
  CHANNEL_UNSAFE: 'Channel failed the safety check',
  CHANNEL_UNKNOWN: 'Channel not found',
  CHANNEL_NOT_INSTALLED: 'Channel is not installed or not executable',
  CHANNEL_MODEL_UNAVAILABLE: 'Model is not in the channel model list',
  CHANNEL_EFFORT_UNAVAILABLE: 'Effort is not supported by the model',
  CHANNEL_ADAPTER_REQUIRED: 'No controlled execution channel bound',
  CHANNEL_CATALOG_INVALID: 'Host sync catalog is invalid',
  CHANNEL_TIMEOUT: 'Local command timed out',
  CHANNEL_OUTPUT_TOO_LARGE: 'Channel output is too large',
  CHANNEL_EXIT_FAILED: 'Local command exited with failure',
  CHANNEL_OUTPUT_INVALID: 'Invalid channel output format',
  CHANNEL_EMPTY_RESPONSE: 'Channel returned no content',
  CHANNEL_PROMPT_INVALID: 'Invalid prompt content sent to the channel',
  CHANNEL_RUN_FAILED: 'Channel failed to start',
  PROBE_TIMEOUT: 'Connection check timed out',
  PROBE_FAILED: 'Connection check failed',
  PROBE_UNVERIFIED: 'Not yet verified by a live call; availability is unconfirmed',
  TEST_PASSED: 'Live test passed',
  TEST_FAILED: 'Live test failed',
  TEST_INTERRUPTED: 'Live test interrupted',
  MODEL_CALLS_DISABLED: 'Model calls are disabled',
  AGENT_DISABLED: 'Agent is disabled; choose another profile or use a manual handoff',
  CLI_READY: 'CLI ready',
  CLI_MISSING: 'No usable CLI or command found',
  CLI_NOT_FOUND: 'Not installed or not in PATH',
  TRIAL_OK: 'Live test succeeded',
  CHANNEL_AUTH_MISSING: 'Channel not signed in or credentials missing',
  CHANNEL_AUTH_REQUIRED: 'Channel requires sign-in or authorization',
  CHANNEL_PERMISSION_DENIED: 'Local command is not registered or not executable',
  CHANNEL_BAD_OUTPUT: 'Channel response is not valid proposal JSON',
  CHANNEL_INVALID_OUTPUT: 'Channel response is not valid proposal JSON',
  CHANNEL_SHELL_FORBIDDEN: 'Executing through a shell is not allowed',
  COMMAND_NOT_FOUND: 'Registered local command not found',
  COMMAND_NOT_ALLOWED: 'Local command is not registered or not allowed',
  COMMAND_EXIT_FAILED: 'Local command exited with failure',
  COMMAND_TIMEOUT: 'Local command timed out',
  UNVERIFIED: 'Not yet verified by a live call',
  MODEL_CONFIRMATION_REQUIRED: 'Confirmation is required for this model call',
  CALL_LIMIT: 'Call limit reached',
  MODEL_FAILED: 'Model call failed',
  ENDPOINT_CHANGED: 'Service endpoint changed',
  STALE_REVISION: 'Research revision changed; refresh and try again',
  STALE_ATTEMPT: 'Previous call state changed; refresh and try again',
  INVALID_REVIEW: 'Choose approve or decline explicitly',
  INVALID_NOTE: 'Please fill in the handoff note',
  INVALID_PARAMS: 'Proposal parameters are invalid',
  HANDOFF_MISMATCH: 'Handoff content changed',
}

export function reasonExplanation(code: unknown): string {
  const text = typeof code === 'string' ? code.trim() : ''
  if (text === '') return ''
  if (Object.prototype.hasOwnProperty.call(REASON_EXPLANATIONS, text)) {
    return t(REASON_EXPLANATIONS[text], REASON_EXPLANATIONS_EN[text] ?? REASON_EXPLANATIONS[text])
  }
  const upper = text.toUpperCase()
  if (Object.prototype.hasOwnProperty.call(REASON_EXPLANATIONS, upper)) {
    return t(REASON_EXPLANATIONS[upper], REASON_EXPLANATIONS_EN[upper] ?? REASON_EXPLANATIONS[upper])
  }
  return ''
}

export function explainReason(value: unknown): string {
  const text = typeof value === 'string' ? value.trim() : ''
  if (text === '') return ''
  const open = t('（', ' (')
  const close = t('）', ')')
  const direct = reasonExplanation(text)
  if (direct) return `${direct}${open}${text}${close}`
  const responseCode = text.match(/ · ([A-Z][A-Z0-9_]{2,})$/)?.[1]
  if (responseCode && Object.hasOwn(REASON_LABELS, responseCode)) {
    return `${reasonExplanation(responseCode)}${open}${responseCode}${close}`
  }
  const match = text.match(/^([A-Z][A-Z0-9_]{2,})(?:\s*[:：]\s*(.*))?$/)
  if (match) {
    const label = reasonExplanation(match[1])
    if (label) {
      if (match[1].startsWith('CHANNEL_') && !/^exit \d+$/.test(match[2])) {
        return `${label}${open}${match[1]}${close}`
      }
      return `${label}${open}${match[1]}${close}${match[2] ? t('：', ': ') + match[2] : ''}`
    }
  }
  return text
}
