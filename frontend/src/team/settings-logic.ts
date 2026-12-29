import {
  ROLE_DEFINITIONS,
  ROLE_KEYS,
  normalizeRoles,
  profileChoiceLabels,
  profileName,
  shortId,
  type RoleKey,
  type Roles,
  type RoleOption,
  type TeamProfile,
} from './team'
import {
  agentChannelIssue,
  agentModels,
  isAgentDefaultModel,
  normalizeAgent,
  profileAgentIssue,
  type AgentState,
} from './agent-logic'
import { modelDisplayName } from './agent-display'

export type ChannelMode = 'cli' | 'command' | 'compatible'
export type ChannelAuth = 'unknown' | 'ready' | 'missing'

export interface ChannelModel {
  id: string
  efforts: string[]
}

export interface Channel {
  provider: string
  name: string
  mode: ChannelMode
  installed: boolean
  auth: ChannelAuth
  models: ChannelModel[]
  revision: string
  description: string
  agent?: AgentState
}

export interface TeamTemplate {
  id: string
  name: string
  roles: Roles
  role_limits: Partial<Record<RoleKey, number>>
}

export type RoleLimitInputs = Record<RoleKey, string>

export interface RowSelection {
  model: string
  effort: string
}

export type RowSelections = Record<RoleKey, RowSelection>

export interface CommandFormModel {
  id: string
  efforts: string
}

export interface CommandFormState {
  provider: string
  name: string
  executable: string
  args: string
  models: CommandFormModel[]
  timeout_s: string | number
}

export interface CommandSnippet {
  ok: boolean
  errors: string[]
  file: string
}

export interface ParsedLimits {
  ok: boolean
  limits: Partial<Record<RoleKey, number>>
  errors: Partial<Record<RoleKey, string>>
}

export interface ProfilePayload {
  name: string
  mode: ChannelMode
  provider: string
  model: string
  effort: string
  revision: string
}

export interface PendingProfile {
  key: string
  payload: ProfilePayload
  roles: RoleKey[]
}

export interface BindingPlan {
  ok: boolean
  errors: string[]
  resolved: Roles
  pending: PendingProfile[]
}

export interface HandoffProfileFields {
  name: string
  mode: string
  provider: string
  model: string
}

export interface HandoffProfilePayload {
  name: string
  mode: 'manual' | 'compatible'
  provider: string
  model: string
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function normalizeEfforts(raw: unknown): string[] {
  if (!Array.isArray(raw)) return []
  const seen = new Set<string>()
  const efforts: string[] = []
  for (const item of raw) {
    if (typeof item !== 'string') continue
    const value = item.trim()
    if (value === '' || seen.has(value)) continue
    seen.add(value)
    efforts.push(value)
  }
  return efforts
}

function normalizeChannelModels(raw: unknown): ChannelModel[] {
  if (!Array.isArray(raw)) return []
  const models: ChannelModel[] = []
  for (const item of raw) {
    if (!isRecord(item)) continue
    if (typeof item.id !== 'string') continue
    const id = item.id.trim()
    if (id === '') continue
    models.push({
      id,
      efforts: isAgentDefaultModel(id) ? [] : normalizeEfforts(item.efforts),
    })
  }
  return models
}

export function normalizeChannels(raw: unknown): Channel[] {
  if (!Array.isArray(raw)) return []
  const channels: Channel[] = []
  for (const item of raw) {
    if (!isRecord(item)) continue
    const provider = typeof item.provider === 'string' ? item.provider.trim() : ''
    if (provider === '') continue
    const mode = item.mode
    if (mode !== 'cli' && mode !== 'command' && mode !== 'compatible') continue
    const name = typeof item.name === 'string' ? item.name.trim() : ''
    const channel: Channel = {
      provider,
      name: name === '' ? provider : name,
      mode,
      installed: Boolean(item.installed),
      auth:
        item.auth === 'unknown' || item.auth === 'ready' || item.auth === 'missing'
          ? item.auth
          : 'unknown',
      models: normalizeChannelModels(item.models),
      revision: typeof item.revision === 'string' ? item.revision : '',
      description: typeof item.description === 'string' ? item.description : '',
    }
    if (mode === 'cli') {
      const agent = normalizeAgent(item.agent)
      if (agent) channel.agent = agent
    }
    channels.push(channel)
  }
  return channels
}

export function normalizeTeams(raw: unknown): TeamTemplate[] {
  if (!Array.isArray(raw)) return []
  const teams: TeamTemplate[] = []
  for (const item of raw) {
    if (!isRecord(item)) continue
    const id = typeof item.id === 'string' ? item.id.trim() : ''
    if (id === '') continue
    const name = typeof item.name === 'string' ? item.name.trim() : ''
    teams.push({
      id,
      name: name === '' ? `团队 ${id.slice(0, 10)}` : name,
      roles: normalizeRoles(item.roles),
      role_limits: normalizeRoleLimits(item.role_limits),
    })
  }
  return teams
}

export function channelModeLabel(mode: unknown): string {
  if (mode === 'cli') return 'CLI'
  if (mode === 'command') return '本机命令'
  return '兼容服务'
}

export function channelAuthLabel(auth: unknown): string {
  if (auth === 'ready') return '已就绪'
  if (auth === 'missing') return '缺少凭据'
  return '权限未知'
}

function isRoleLimitNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 && value <= 10000
}

export function normalizeRoleLimits(raw: unknown): Partial<Record<RoleKey, number>> {
  const limits: Partial<Record<RoleKey, number>> = {}
  if (!isRecord(raw)) return limits
  for (const key of ROLE_KEYS) {
    const value = raw[key]
    if (isRoleLimitNumber(value)) limits[key] = value
  }
  return limits
}

export function defaultRoleLimits(): RoleLimitInputs {
  return { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' }
}

export function roleLimitsInputs(raw: unknown): RoleLimitInputs {
  const inputs: RoleLimitInputs = {
    lead: '',
    researcher: '',
    engineer: '',
    reviewer: '',
    analyst: '',
  }
  if (!isRecord(raw)) return inputs
  for (const key of ROLE_KEYS) {
    const value = raw[key]
    if (isRoleLimitNumber(value)) inputs[key] = String(value)
  }
  return inputs
}

const ROLE_LIMIT_ERROR = '需为 0 到 10000 的整数'

export function parseRoleLimit(value: unknown): { ok: boolean; value: number | null; error?: string } {
  if (typeof value === 'string') {
    const text = value.trim()
    if (text === '') return { ok: true, value: null }
    if (/^\d+$/.test(text)) {
      const parsed = Number(text)
      if (parsed <= 10000) return { ok: true, value: parsed }
    }
    return { ok: false, value: null, error: ROLE_LIMIT_ERROR }
  }
  if (isRoleLimitNumber(value)) return { ok: true, value }
  return { ok: false, value: null, error: ROLE_LIMIT_ERROR }
}

export function parseRoleLimits(inputs: RoleLimitInputs): ParsedLimits {
  const limits: Partial<Record<RoleKey, number>> = {}
  const errors: Partial<Record<RoleKey, string>> = {}
  for (const key of ROLE_KEYS) {
    const parsed = parseRoleLimit(inputs[key])
    if (!parsed.ok) {
      errors[key] = parsed.error!
    } else if (parsed.value !== null) {
      limits[key] = parsed.value
    }
  }
  return { ok: Object.keys(errors).length === 0, limits, errors }
}

export function defaultCommandForm(): CommandFormState {
  return {
    provider: 'MYLOCAL',
    name: '本机',
    executable: '',
    args: '--model {model} --effort {effort}',
    models: [{ id: 'qwen', efforts: 'low,high' }],
    timeout_s: '60',
  }
}

const PROVIDER_RE = /^[A-Z][A-Z0-9_]{0,31}$/
const MODEL_ID_RE = /^(?=.{1,128}$)[A-Za-z0-9][A-Za-z0-9._:/-]*(?:\[\d{1,3}[mk]\])?$/
const EFFORT_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$/
const RESERVED_CHANNEL_PROVIDERS = [
  'CODEX',
  'CODEBUDDY',
  'CLAUDE',
  'GEMINI',
  'CURSOR',
  'COPILOT',
  'OPENCODE',
  'GOOSE',
  'AIDER',
  'QWEN',
] as const

function hasControlChar(text: string): boolean {
  return [...text].some((char) => {
    const code = char.codePointAt(0) ?? 0
    return code < 32 || code === 127
  })
}

function splitEfforts(raw: unknown): string[] {
  if (typeof raw !== 'string') return []
  return raw
    .split(/[\s,]+/)
    .map((part) => part.trim())
    .filter((part) => part !== '')
}

function splitArgs(raw: unknown): string[] {
  if (typeof raw !== 'string') return []
  return raw.split(/\s+/).filter((item) => item !== '')
}

export function buildCommandSnippet(form: CommandFormState): CommandSnippet {
  const errors: string[] = []
  const provider = typeof form.provider === 'string' ? form.provider.trim().toUpperCase() : ''
  if (!PROVIDER_RE.test(provider)) {
    errors.push('服务别名需为大写字母开头的字母、数字或下划线（最多 32 位）')
  } else if ((RESERVED_CHANNEL_PROVIDERS as readonly string[]).includes(provider)) {
    errors.push(`服务别名 ${provider} 为内置 CLI 保留，登记时会被跳过`)
  }
  const name = typeof form.name === 'string' ? form.name.trim() : ''
  if (name === '' || name.length > 100 || hasControlChar(name)) {
    errors.push('请填写本机命令显示名称')
  }
  const executable = typeof form.executable === 'string' ? form.executable.trim() : ''
  if (
    executable.length < 2 ||
    executable.length > 1024 ||
    !executable.startsWith('/') ||
    executable.endsWith('/') ||
    executable.split('/').includes('..') ||
    hasControlChar(executable)
  ) {
    errors.push('可执行文件需为绝对路径（以 / 开头，不以 / 结尾，且不含 ..）')
  }
  const rawModels: unknown[] = Array.isArray(form.models) ? form.models : []
  const models: Array<{ id: string; efforts: string[] }> = []
  let modelsInvalid = rawModels.length === 0
  if (rawModels.length > 64) {
    errors.push('模型数量不能超过 64')
  }
  const seenModels = new Set<string>()
  for (const item of rawModels) {
    const record: Record<string, unknown> = isRecord(item) ? item : {}
    const id = typeof record.id === 'string' ? record.id.trim() : ''
    if (id === '') modelsInvalid = true
    if (id !== '') {
      if (!MODEL_ID_RE.test(id) || id.includes('..')) {
        errors.push(`模型标识格式无效：${id}`)
      } else if (seenModels.has(id)) {
        errors.push(`模型标识重复：${id}`)
      }
      seenModels.add(id)
    }
    const effortTokens = splitEfforts(record.efforts)
    const label = id || '?'
    const efforts: string[] = []
    const seenEfforts = new Set<string>()
    if (effortTokens.length > 32) {
      errors.push(`模型「${label}」的强度超过 32 项`)
    }
    for (const effort of effortTokens) {
      if (!EFFORT_RE.test(effort)) {
        errors.push(`模型「${label}」的强度格式无效：${effort}`)
      } else if (seenEfforts.has(effort)) {
        errors.push(`模型「${label}」的强度重复：${effort}`)
      } else {
        seenEfforts.add(effort)
        efforts.push(effort)
      }
    }
    models.push({ id, efforts })
  }
  if (modelsInvalid) errors.push('至少填写一个模型标识')
  const args = splitArgs(form.args)
  const argsInvalid =
    args.length > 64 ||
    args.some((token) => {
      if (token.length > 256 || hasControlChar(token)) return true
      const remainder = token.replaceAll('{model}', '').replaceAll('{effort}', '')
      return remainder.includes('{') || remainder.includes('}')
    })
  if (argsInvalid) {
    errors.push('调用参数仅支持 {model} 和 {effort} 占位符（最多 64 项、每项 256 字符，不含控制字符）')
  }
  const timeoutText =
    typeof form.timeout_s === 'string' || typeof form.timeout_s === 'number'
      ? String(form.timeout_s).trim()
      : ''
  const timeoutValue = Number(timeoutText)
  if (
    !/^\d+(?:\.\d+)?$/.test(timeoutText) ||
    !Number.isFinite(timeoutValue) ||
    timeoutValue < 1 ||
    timeoutValue > 600
  ) {
    errors.push('超时秒数需为 1 到 600 之间的数字')
  }
  if (errors.length > 0) return { ok: false, errors, file: '' }
  const file = JSON.stringify(
    {
      commands: [
        {
          provider,
          name,
          executable,
          args,
          models,
          timeout_s: timeoutValue,
        },
      ],
    },
    null,
    2,
  )
  return { ok: true, errors, file }
}

export function channelValue(provider: string): string {
  return 'channel:' + String(provider ?? '').trim()
}

export function isChannelValue(value: unknown): boolean {
  return (
    typeof value === 'string' &&
    value.startsWith('channel:') &&
    value.length > 'channel:'.length
  )
}

export function channelProvider(value: unknown): string {
  return isChannelValue(value) ? String(value).slice('channel:'.length) : ''
}

export function defaultRowSelections(): RowSelections {
  return {
    lead: { model: '', effort: '' },
    researcher: { model: '', effort: '' },
    engineer: { model: '', effort: '' },
    reviewer: { model: '', effort: '' },
    analyst: { model: '', effort: '' },
  }
}

export function channelModelOptions(channel: Channel | undefined): ChannelModel[] {
  if (!channel) return []
  if (!channel.agent) return channel.models
  return agentModels(channel).map((item) => ({
    id: item.id,
    efforts: isAgentDefaultModel(item.id)
      ? []
      : Array.isArray(item.efforts)
        ? item.efforts.filter((effort): effort is string => typeof effort === 'string')
        : [],
  }))
}

export function reconcileRow(channel: Channel | undefined, selection: RowSelection): RowSelection {
  if (!channel) return { model: '', effort: '' }
  const model = channelModelOptions(channel).find((item) => item.id === selection.model)
  if (!model) return { model: '', effort: '' }
  if (isAgentDefaultModel(model.id)) return { model: model.id, effort: '' }
  const effort =
    selection.effort === '' || model.efforts.includes(selection.effort) ? selection.effort : ''
  return { model: selection.model, effort }
}

export function applyModel(channel: Channel | undefined, selection: RowSelection, model: string): RowSelection {
  if (!channel || model === '') return { model: '', effort: '' }
  const found = channelModelOptions(channel).find((item) => item.id === model)
  if (!found) return { model: '', effort: '' }
  if (isAgentDefaultModel(found.id)) return { model: found.id, effort: '' }
  const effort =
    selection.effort !== '' && !isAgentDefaultModel(selection.model) && found.efforts.includes(selection.effort)
      ? selection.effort
      : ''
  return { model, effort }
}

export function applyEffort(channel: Channel | undefined, selection: RowSelection, effort: string): RowSelection {
  if (!channel || selection.model === '') return { model: '', effort: '' }
  const found = channelModelOptions(channel).find((item) => item.id === selection.model)
  if (!found) return { model: '', effort: '' }
  if (isAgentDefaultModel(found.id)) return { model: found.id, effort: '' }
  const nextEffort = effort === '' || found.efforts.includes(effort) ? effort : ''
  return { model: selection.model, effort: nextEffort }
}

function safeRowSelection(selection: unknown): RowSelection {
  const record = isRecord(selection) ? selection : {}
  return {
    model: typeof record.model === 'string' ? record.model : '',
    effort: typeof record.effort === 'string' ? record.effort : '',
  }
}

export function sanitizeLinkage(
  channels: readonly Channel[],
  roles: Roles,
  selections: RowSelections,
): { roles: Roles; selections: RowSelections } {
  const normalized = normalizeRoles(roles)
  const nextRoles: Roles = { ...normalized }
  const nextSelections: RowSelections = defaultRowSelections()
  for (const role of ROLE_KEYS) {
    const value = normalized[role]
    if (!isChannelValue(value)) {
      nextSelections[role] = { model: '', effort: '' }
      continue
    }
    const provider = channelProvider(value)
    const channel = channels.find((item) => item.provider === provider)
    if (!channel || (channel.agent && agentChannelIssue(channel) !== '')) {
      nextRoles[role] = value
      nextSelections[role] = safeRowSelection(selections[role])
      continue
    }
    nextRoles[role] = channelValue(channel.provider)
    nextSelections[role] = reconcileRow(channel, safeRowSelection(selections[role]))
  }
  return { roles: nextRoles, selections: nextSelections }
}

export function profileSavePayload(form: HandoffProfileFields): HandoffProfilePayload {
  const source: Record<string, unknown> = isRecord(form) ? form : {}
  const name = typeof source.name === 'string' ? source.name.trim() : ''
  if (source.mode === 'compatible') {
    const provider =
      typeof source.provider === 'string' ? source.provider.trim().toUpperCase() : ''
    const model = typeof source.model === 'string' ? source.model.trim() : ''
    return { name, mode: 'compatible', provider, model }
  }
  return { name, mode: 'manual', provider: 'LOCAL', model: 'custom' }
}

export function missingChannelRoles(
  roles: Roles,
  channels: readonly Channel[],
): RoleKey[] {
  const normalized = normalizeRoles(roles)
  const list: readonly Channel[] = Array.isArray(channels) ? channels : []
  return ROLE_KEYS.filter((role) => {
    const value = normalized[role]
    if (!isChannelValue(value)) return false
    const provider = channelProvider(value)
    const channel = list.find((item) => item?.provider === provider)
    return !channel || (channel.agent !== undefined && agentChannelIssue(channel) !== '')
  })
}

export function matchExistingProfile(
  profiles: readonly TeamProfile[],
  channel: Channel,
  model: string,
  effort: string,
): TeamProfile | undefined {
  return profiles.find(
    (profile) =>
      profile.mode === channel.mode &&
      profile.provider === channel.provider &&
      profile.model === model &&
      (profile.effort ?? '') === effort &&
      profile.revision === channel.revision,
  )
}

export function autoProfileName(channel: Channel, model: string, effort: string): string {
  const base = channel.name.trim() || channel.provider.trim() || '模型'
  let name = `${base} · ${modelDisplayName(model) || model}`
  if (!isAgentDefaultModel(model) && typeof effort === 'string' && effort !== '') {
    name += ` · ${effort}`
  }
  const trimmed = name.trim()
  return trimmed === '' ? '模型配置' : trimmed.slice(0, 100)
}

export function channelOptionLabel(channel: Channel): string {
  return `${channel.name} · ${channelModeLabel(channel.mode)} · ${channel.provider}`
}

export function channelStatusLabel(channel: Channel): string {
  if (channel.agent) {
    const issue = agentChannelIssue(channel)
    if (issue !== '') return issue
  }
  if (channel.mode === 'compatible' && channel.auth === 'missing') return '缺少凭据'
  if (!channel.installed) return '未安装'
  const description = channel.description ?? ''
  if (description.includes('不可用') || description.includes('未验证安全')) {
    return '不可安全调用'
  }
  if (channel.auth === 'missing') return '缺少凭据'
  return ''
}

export function channelSelectLabel(channel: Channel): string {
  const status = channelStatusLabel(channel)
  return status === '' ? channelOptionLabel(channel) : `${channelOptionLabel(channel)}（${status}）`
}

export function roleWayOptions(
  profiles: readonly TeamProfile[],
  channels: readonly Channel[],
  current: string,
): RoleOption[] {
  const labels = profileChoiceLabels(profiles)
  const options: RoleOption[] = [
    { value: '', label: '脚本（默认）' },
    { value: 'manual', label: '人工交接' },
    ...channels
      .filter((channel) => !(channel.agent && agentChannelIssue(channel) !== ''))
      .map((channel) => ({
        value: channelValue(channel.provider),
        label: channelSelectLabel(channel),
      })),
    ...profiles.map((profile) => {
      const issue = profileAgentIssue(profile, channels)
      const label = labels.get(profile.id) ?? profileName(profile)
      return { value: profile.id, label: issue === '' ? label : `${label}（${issue}）` }
    }),
  ]
  const currentValue = typeof current === 'string' ? current : ''
  if (
    currentValue !== '' &&
    currentValue !== 'manual' &&
    !isChannelValue(currentValue) &&
    !profiles.some((profile) => profile.id === currentValue)
  ) {
    options.push({ value: currentValue, label: `配置 ${shortId(currentValue)}` })
  } else if (isChannelValue(currentValue)) {
    const existing = channels.find(
      (channel) => channel.provider === channelProvider(currentValue),
    )
    if (!existing) {
      options.push({ value: currentValue, label: '不可用的模型通道' })
    } else if (existing.agent && agentChannelIssue(existing) !== '') {
      options.push({ value: currentValue, label: channelSelectLabel(existing) })
    }
  }
  return options
}

const ROLE_LABELS = Object.fromEntries(
  ROLE_DEFINITIONS.map((item) => [item.key, item.label]),
) as Record<RoleKey, string>

export function planBindings(
  roles: Roles,
  selections: RowSelections,
  channels: readonly Channel[],
  profiles: readonly TeamProfile[],
): BindingPlan {
  const base = normalizeRoles(roles)
  const resolved: Roles = { ...base }
  const errors: string[] = []
  const pending: PendingProfile[] = []
  const profileMap = new Map(profiles.map((profile) => [profile.id, profile]))
  for (const role of ROLE_KEYS) {
    const value = base[role]
    if (isChannelValue(value)) {
      const label = ROLE_LABELS[role]
      const channel = channels.find((item) => item.provider === channelProvider(value))
      if (!channel || (channel.agent && agentChannelIssue(channel) !== '')) {
        const detail = channel?.agent && agentChannelIssue(channel) !== ''
          ? `（${agentChannelIssue(channel)}）`
          : ''
        errors.push(`「${label}」的模型通道不可用，请重新选择${detail}`)
        continue
      }
      const row = reconcileRow(channel, selections[role] ?? { model: '', effort: '' })
      if (row.model === '') {
        errors.push(`请为「${label}」选择模型`)
        continue
      }
      const existing = matchExistingProfile(profiles, channel, row.model, row.effort)
      if (existing) {
        resolved[role] = existing.id
        continue
      }
      const key = `${channel.mode}\u0000${channel.provider}\u0000${row.model}\u0000${row.effort}\u0000${channel.revision}`
      const group = pending.find((item) => item.key === key)
      if (group) {
        group.roles.push(role)
        continue
      }
      pending.push({
        key,
        payload: {
          name: autoProfileName(channel, row.model, row.effort),
          mode: channel.mode,
          provider: channel.provider,
          model: row.model,
          effort: row.effort,
          revision: channel.revision,
        },
        roles: [role],
      })
      continue
    }
    if (value === '' || value === 'manual') continue
    const profile = profileMap.get(value)
    const profileIssue = profile ? profileAgentIssue(profile, channels) : ''
    if (profile && profileIssue !== '') {
      errors.push(`「${ROLE_LABELS[role]}」的模型配置不可用，请重新选择（${profileIssue}）`)
    }
  }
  return { ok: errors.length === 0, errors, resolved, pending }
}

export { ROLE_DEFINITIONS, ROLE_KEYS, profileName, shortId }
