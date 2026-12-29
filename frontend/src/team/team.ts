import { profileAgentIssue, REVISION_STALE_TEXT, type AgentChannelLike } from './agent-logic'
import {
  isAgentDefaultModel,
  profileEffortLabel,
  profileModelLabel,
  replaceAgentDefaultMarker,
} from './agent-display'

export type RoleKey = 'lead' | 'researcher' | 'engineer' | 'reviewer' | 'analyst'

export type Roles = Record<RoleKey, string>

export interface RoleDefinition {
  key: RoleKey
  label: string
  duty: string
}

export interface TeamProfile {
  id: string
  name?: string
  model?: string
  mode?: string
  provider?: string
  effort?: string
  revision?: string
}

export interface RoleOption {
  value: string
  label: string
}

export const ROLE_DEFINITIONS: readonly RoleDefinition[] = [
  {
    key: 'lead',
    label: '负责人',
    duty: '确定研究假设与目标，汇总阶段结论并安排交接',
  },
  {
    key: 'researcher',
    label: '研究员',
    duty: '提出候选参数或改进建议',
  },
  {
    key: 'engineer',
    label: '算法',
    duty: '细化同层参数与算法实现方案',
  },
  {
    key: 'reviewer',
    label: '审查',
    duty: '复核提议，给出通过或退回意见',
  },
  {
    key: 'analyst',
    label: '复盘',
    duty: '从第二个候选起先复盘前项结果，再提下一步',
  },
]

export const ROLE_KEYS: RoleKey[] = ROLE_DEFINITIONS.map((item) => item.key)

export const REASON_LABELS: Readonly<Record<string, string>> = {
  MANUAL: '人工交接，无需服务连接',
  CONFIGURED: '配置完整（仅检查配置，未实际连接）',
  MODEL_AVAILABLE: '连接成功，模型可用',
  MODEL_UNAVAILABLE: '已连接，但模型不在服务清单中',
  PROFILE_INVALID: '配置格式无效',
  ENDPOINT_MISSING: '缺少服务地址环境变量',
  ENDPOINT_INVALID: '服务地址无效（需 HTTPS 或本机 HTTP，且以 /v1 结尾）',
  CREDENTIALS_MISSING: '缺少服务密钥环境变量',
  CREDENTIALS_INVALID: '服务密钥格式无效',
  REDIRECT_BLOCKED: '服务返回重定向，已阻止',
  HTTP_ERROR: '服务返回错误状态',
  TIMEOUT: '连接超时',
  CONNECTION_FAILED: '无法连接服务',
  INVALID_RESPONSE: '服务响应格式无效',
  RESPONSE_TOO_LARGE: '服务响应过大',
  READY: '已就绪',
  AUTH_MISSING: '缺少登录凭据',
  CHANNEL_REVISION_STALE: '模型通道已更新，请刷新后重试',
  CHANNEL_UNSAFE: '模型通道未通过安全校验',
  CHANNEL_UNKNOWN: '未找到对应的模型通道',
  CHANNEL_NOT_INSTALLED: '模型通道未安装或不可执行',
  CHANNEL_MODEL_UNAVAILABLE: '模型不在通道模型清单中',
  CHANNEL_EFFORT_UNAVAILABLE: '强度不在模型支持列表中',
  CHANNEL_ADAPTER_REQUIRED: '未绑定受控执行入口',
  CHANNEL_CATALOG_INVALID: '宿主同步目录无效',
  CHANNEL_TIMEOUT: '模型通道调用超时',
  CHANNEL_OUTPUT_TOO_LARGE: '模型通道输出过大',
  CHANNEL_EXIT_FAILED: '模型通道进程异常退出',
  CHANNEL_OUTPUT_INVALID: '模型通道输出格式无效',
  CHANNEL_EMPTY_RESPONSE: '模型通道未返回内容',
  CHANNEL_PROMPT_INVALID: '发送给模型通道的内容无效',
  CHANNEL_RUN_FAILED: '模型通道启动失败',
  PROBE_TIMEOUT: '连接检查超时',
  PROBE_FAILED: '连接检查失败',
  PROBE_UNVERIFIED: '仅核对登记，需试调确认',
  TEST_PASSED: '试调成功',
  TEST_FAILED: '试调失败',
  TEST_INTERRUPTED: '试调被中断',
  MODEL_CALLS_DISABLED: '真实模型调用已关闭（宿主显式禁用或处于演示模式）',
}

export function defaultRoles(): Roles {
  return { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' }
}

export function normalizeRoles(raw: unknown): Roles {
  const roles = defaultRoles()
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) return roles
  const record = raw as Record<string, unknown>
  for (const key of ROLE_KEYS) {
    const value = record[key]
    if (typeof value === 'string') roles[key] = value
  }
  return roles
}

export function shortId(id: unknown): string {
  return typeof id === 'string' ? id.slice(0, 10) : ''
}

export function profileName(profile: Pick<TeamProfile, 'id' | 'name'>): string {
  if (typeof profile.name === 'string') {
    const sanitized = replaceAgentDefaultMarker(profile.name)
    if (sanitized.trim() !== '') return sanitized
  }
  return `配置 ${shortId(profile.id)}`
}

export function profileModeLabel(profile: TeamProfile): string {
  if (profile.mode === 'manual') return '人工交接'
  const provider =
    typeof profile.provider === 'string' && profile.provider.trim() !== ''
      ? profile.provider.trim()
      : ''
  if (profile.mode === 'cli') return provider ? `${provider} · CLI` : 'CLI'
  if (profile.mode === 'command') return provider ? `${provider} · 本机命令` : '本机命令'
  if (provider !== '') return provider
  return '兼容服务'
}

function safeText(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

function profileVersionLabel(profile: TeamProfile): string {
  const short = shortId(safeText(profile.id))
  return `版本 ${short === '' ? '未知' : short}`
}

export function profileQualifier(profile: TeamProfile): string {
  const version = profileVersionLabel(profile)
  if (safeText(profile.mode) === 'manual') return `人工交接 · ${version}`
  const rawModel = safeText(profile.model)
  const model = rawModel === '' ? '' : profileModelLabel(rawModel)
  const effort =
    rawModel === ''
      ? safeText(profile.effort)
      : isAgentDefaultModel(rawModel)
        ? ''
        : profileEffortLabel(rawModel, profile.effort)
  const provider = safeText(profile.provider)
  const channel = provider !== '' ? provider : profileModeLabel(profile)
  const parts: string[] = []
  if (model !== '') parts.push(model)
  if (effort !== '') parts.push(effort)
  if (channel !== '') parts.push(channel)
  parts.push(version)
  return parts.join(' · ')
}

export function profileTargetLabel(profile: TeamProfile): string {
  const version = profileVersionLabel(profile)
  if (safeText(profile.mode) === 'manual') return `人工交接 · ${version}`
  const rawModel = safeText(profile.model)
  const model = rawModel === '' ? '未知' : profileModelLabel(rawModel)
  const effort =
    rawModel === ''
      ? safeText(profile.effort) || '默认（服务决定）'
      : profileEffortLabel(rawModel, profile.effort) || '默认（服务决定）'
  const provider = safeText(profile.provider)
  const channel = provider !== '' ? provider : profileModeLabel(profile)
  return [
    `模型 ${model}`,
    `强度 ${effort}`,
    `通道 ${channel}`,
    version,
  ].join(' · ')
}

export function profileChoiceLabels(
  profiles: readonly TeamProfile[],
): Map<string, string> {
  const counts = new Map<string, number>()
  const items: Array<{ id: string; name: string; profile: TeamProfile }> = []
  for (const profile of profiles) {
    if (!profile || typeof profile.id !== 'string' || profile.id === '') continue
    const name = profileName(profile)
    counts.set(name, (counts.get(name) ?? 0) + 1)
    items.push({ id: profile.id, name, profile })
  }
  const labels = new Map<string, string>()
  for (const item of items) {
    const count = counts.get(item.name) ?? 0
    labels.set(
      item.id,
      count > 1 ? `${item.name}（${profileQualifier(item.profile)}）` : item.name,
    )
  }
  return labels
}

export function profileTargetKey(profile: TeamProfile): string {
  return JSON.stringify([
    safeText(profile.id),
    safeText(profile.name),
    safeText(profile.mode),
    safeText(profile.provider),
    safeText(profile.model),
    safeText(profile.effort),
    safeText(profile.revision),
  ])
}

export function roleOptions(
  profiles: readonly TeamProfile[],
  current: string,
): RoleOption[] {
  const labels = profileChoiceLabels(profiles)
  const options: RoleOption[] = [
    { value: '', label: '脚本（默认）' },
    { value: 'manual', label: '人工交接' },
    ...profiles.map((profile) => ({
      value: profile.id,
      label: labels.get(profile.id) ?? profileName(profile),
    })),
  ]
  if (
    current !== '' &&
    current !== 'manual' &&
    !profiles.some((profile) => profile.id === current)
  ) {
    options.push({ value: current, label: `配置 ${shortId(current)}` })
  }
  return options
}

export function reasonLabel(reason: unknown): string {
  if (typeof reason !== 'string' || !/^[a-zA-Z][a-zA-Z0-9_]{0,80}$/.test(reason)) return '未知结果'
  return Object.hasOwn(REASON_LABELS, reason) ? REASON_LABELS[reason] : `未识别的结果（${reason}）`
}

export function resultDescription(reason: string): string {
  const label = reasonLabel(reason)
  return Object.hasOwn(REASON_LABELS, reason) ? `${label}（${reason}）` : label
}

export function resultTone(result: {ready?: boolean; reason?: string; error?: string}): string {
  if (result.reason === 'PROBE_UNVERIFIED') return 'muted'
  if (result.error || result.ready === false) return 'negative'
  return result.ready === true ? 'positive' : 'muted'
}

export function registrationIssue(
  profile: TeamProfile | null,
  channels?: readonly (AgentChannelLike & { provider: string; revision?: string })[] | null,
): string {
  if (!profile?.revision || !channels) return ''
  const channel = channels.find(item => item.provider === profile.provider)
  if (!channel) return '通道未登记'
  const profileRevision = typeof profile.revision === 'string' ? profile.revision.trim() : ''
  const channelRevision = typeof channel.revision === 'string' ? channel.revision.trim() : ''
  if (profileRevision !== '' && channelRevision !== '' && profileRevision !== channelRevision) {
    return REVISION_STALE_TEXT
  }
  return profileAgentIssue(profile, channels)
}

export function invalidatesProfile(action: string, result: {ready?: boolean; reason?: string}): boolean {
  return (action === 'check' && !result.ready) || [
    'CHANNEL_REVISION_STALE', 'CHANNEL_UNKNOWN', 'CHANNEL_UNSAFE', 'CHANNEL_NOT_INSTALLED',
    'CHANNEL_MODEL_UNAVAILABLE', 'CHANNEL_EFFORT_UNAVAILABLE', 'PROFILE_INVALID',
    'CHANNEL_ADAPTER_REQUIRED', 'CHANNEL_CATALOG_INVALID',
  ].includes(result.reason ?? '')
}

export function errorMessage(error: unknown): string {
  let message: string
  if (error instanceof Error) message = error.message || '请求失败'
  else if (typeof error === 'string') message = error || '请求失败'
  else message = error ? String(error) : '请求失败'
  for (const code of ['CHANNEL_ADAPTER_REQUIRED', 'CHANNEL_CATALOG_INVALID']) {
    if (message.includes(code)) return resultDescription(code)
  }
  return message
}

/** A save is complete only when later roles can refer to the returned version. */
export function savedId(receipt: {id?: unknown} | null | undefined): string {
  if (typeof receipt?.id !== 'string' || !receipt.id.trim()) {
    throw new Error('未返回版本标识，请刷新后核对保存结果。')
  }
  return receipt.id
}
