import {
  AGENT_DEFAULT_MODEL,
  agentAdapterLabel,
  agentCatalogLabel,
  isAgentDefaultModel,
  orcaHandoffNotice,
} from './agent-display'

export { AGENT_DEFAULT_MODEL, agentAdapterLabel, agentCatalogLabel, isAgentDefaultModel }

export type AgentSource = 'path' | 'standard' | 'host' | 'missing'
export type AgentCatalog =
  | 'cache'
  | 'builtin'
  | 'host'
  | 'merged'
  | 'empty'
  | 'orca'
  | 'default'
  | 'invalid'
export type AgentAdapter = 'native' | 'orca' | 'bridge' | 'unbound'

export interface AgentState {
  preview?: true
  command: string
  orca_id: string
  adapter: AgentAdapter
  source: AgentSource
  catalog: AgentCatalog
  supported: boolean
  enabled: boolean
  preferred: boolean
  is_default: boolean
  model: string
  effort: string
  stale: boolean
  config_revision: string
  calls_enabled: boolean
}

export interface AgentModelLike {
  id: string
  efforts?: readonly string[]
}

export interface AgentChannelLike {
  provider: string
  name?: string
  mode?: string
  installed?: boolean
  models?: readonly AgentModelLike[]
  description?: string
  revision?: string
  agent?: AgentState
}

export interface AgentProfileLike {
  mode?: string
  provider?: string
  model?: unknown
  effort?: unknown
  revision?: unknown
}

export const REVISION_STALE_TEXT = '通道版本已变化（旧版本已失效）'

export interface AgentSelection {
  model: string
  effort: string
}

export interface AgentCreatorDefault {
  provider: string
  model: string
  effort: string
}

export interface AgentPlan {
  ok: boolean
  error: string
  payload: Record<string, string | boolean> | null
}

export interface AgentDefaultOption {
  value: string
  label: string
}

export interface AgentDefaultView<T extends AgentChannelLike = AgentChannelLike> {
  mode: 'auto' | 'explicit'
  value: string
  selected: T | undefined
  preferred: T | undefined
  issue: string
  options: AgentDefaultOption[]
}

const AGENT_SOURCES: readonly string[] = ['path', 'standard', 'host', 'missing']
const AGENT_CATALOGS: readonly string[] = [
  'cache',
  'builtin',
  'host',
  'merged',
  'empty',
  'orca',
  'default',
  'invalid',
]
const AGENT_ADAPTERS: readonly string[] = ['native', 'orca', 'bridge', 'unbound']
const COMMAND_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/
const ORCA_ID_RE = /^[a-z0-9]+(?:-[a-z0-9]+)*$/

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function rawText(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function isAgentSource(value: unknown): value is AgentSource {
  return typeof value === 'string' && AGENT_SOURCES.includes(value)
}

function isAgentCatalog(value: unknown): value is AgentCatalog {
  return typeof value === 'string' && AGENT_CATALOGS.includes(value)
}

function isAgentAdapter(value: unknown): value is AgentAdapter {
  return typeof value === 'string' && AGENT_ADAPTERS.includes(value)
}

const ADAPTER_REQUIRED_TEXT = '未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）'
const CATALOG_INVALID_TEXT = '宿主同步目录无效（CHANNEL_CATALOG_INVALID）'

export function normalizeAgent(raw: unknown): AgentState | undefined {
  if (!isRecord(raw)) return undefined
  const command = rawText(raw.command).trim()
  const source: AgentSource = isAgentSource(raw.source) ? raw.source : 'missing'
  const catalog: AgentCatalog = isAgentCatalog(raw.catalog) ? raw.catalog : 'empty'
  const adapter: AgentAdapter = isAgentAdapter(raw.adapter) ? raw.adapter : 'unbound'
  const orcaIdText = rawText(raw.orca_id).trim()
  const orcaId =
    orcaIdText.length <= 64 && ORCA_ID_RE.test(orcaIdText) ? orcaIdText : ''
  return {
    command: COMMAND_RE.test(command) ? command : '',
    ...(raw.preview === true ? {preview: true} : {}),
    orca_id: orcaId,
    adapter,
    source,
    catalog,
    supported: raw.supported === true,
    enabled: raw.enabled === true,
    preferred: raw.preferred === true,
    is_default: raw.is_default === true,
    model: rawText(raw.model).trim(),
    effort: rawText(raw.effort).trim(),
    stale: raw.stale === true,
    config_revision: rawText(raw.config_revision).trim(),
    calls_enabled: raw.calls_enabled === true,
  }
}

export function hasAgentData(channels: readonly AgentChannelLike[] | null | undefined): boolean {
  if (!Array.isArray(channels)) return false
  return channels.some((channel) => Boolean(channel?.agent))
}

export function isAgentDetected(channel: AgentChannelLike | null | undefined): boolean {
  if (!channel?.agent) return false
  return channel.installed === true && channel.agent.source !== 'missing'
}

export function agentSupported(channel: AgentChannelLike | null | undefined): boolean {
  return channel?.agent?.supported === true
}

export function agentEnabled(channel: AgentChannelLike | null | undefined): boolean {
  return channel?.agent?.enabled === true
}

/**
 * Selectable models for an agent row. A named catalog always wins over the
 * reserved own-default marker; the marker is only offered when no named model
 * exists, and it never carries efforts.
 */
export function agentModels(
  channel: AgentChannelLike | null | undefined,
): AgentModelLike[] {
  const raw = channel && Array.isArray(channel.models) ? channel.models : []
  const valid = raw.filter(
    (item): item is AgentModelLike =>
      isRecord(item) && typeof item.id === 'string' && item.id.trim() !== '',
  )
  const named = valid.filter((item) => !isAgentDefaultModel(item.id))
  if (named.length > 0) return named
  const special = valid.find((item) => isAgentDefaultModel(item.id))
  return special ? [{ id: AGENT_DEFAULT_MODEL, efforts: [] }] : []
}

export function agentCatalogInvalid(channel: AgentChannelLike | null | undefined): boolean {
  return channel?.agent?.catalog === 'invalid'
}

export function agentDefaultEligible(channel: AgentChannelLike | null | undefined): boolean {
  return (
    isAgentDetected(channel) &&
    agentSupported(channel) &&
    agentEnabled(channel) &&
    !agentCatalogInvalid(channel) &&
    agentModels(channel).length > 0
  )
}

export function agentDefaultsEditable(channel: AgentChannelLike | null | undefined): boolean {
  return agentDefaultEligible(channel)
}

export function agentChannelUsable(channel: AgentChannelLike | null | undefined): boolean {
  return agentDefaultEligible(channel)
}

export function agentChannelIssue(channel: AgentChannelLike | null | undefined): string {
  if (!channel?.agent) return ''
  if (!isAgentDetected(channel)) return '未检测到'
  if (!agentSupported(channel)) return '不可安全调用'
  if (!agentEnabled(channel)) return '已停用'
  if (agentCatalogInvalid(channel)) return CATALOG_INVALID_TEXT
  if (agentModels(channel).length === 0) return '暂无可用模型'
  return ''
}

export function agentDefaultsResetAllowed(channel: AgentChannelLike | null | undefined): boolean {
  if (!channel?.agent || !agentEnabled(channel)) return false
  return channel.agent.model !== '' || channel.agent.effort !== '' || channel.agent.stale === true
}

export function profileAgentIssue(
  profile: AgentProfileLike | null | undefined,
  channels: readonly AgentChannelLike[] | null | undefined,
): string {
  if (!profile || profile.mode !== 'cli' || !Array.isArray(channels)) return ''
  const channel = channels.find((item) => {
    if (!item) return false
    const mode = rawText(item.mode).trim()
    return (
      item.provider === profile.provider &&
      (mode === 'cli' || mode === '') &&
      Boolean(item.agent)
    )
  })
  if (!channel) return ''
  const profileRevision = rawText(profile.revision).trim()
  const channelRevision = rawText(channel.revision).trim()
  if (profileRevision !== '' && channelRevision !== '' && profileRevision !== channelRevision) {
    return REVISION_STALE_TEXT
  }
  if (!isAgentDetected(channel)) return '通道未检测到'
  if (!agentSupported(channel)) return '通道不支持安全调用'
  if (!agentEnabled(channel)) return '通道已停用'
  if (agentCatalogInvalid(channel)) return CATALOG_INVALID_TEXT
  const options = agentModels(channel)
  if (options.length === 0) return '通道暂无可用模型'
  const profileModel = rawText(profile.model).trim()
  if (profileModel !== '') {
    const found = options.find((item) => item.id === profileModel)
    if (!found) return '模型不在当前目录中'
    const profileEffort = rawText(profile.effort).trim()
    if (isAgentDefaultModel(found.id)) {
      if (profileEffort !== '') return '强度不在模型支持列表中'
    } else if (profileEffort !== '') {
      const efforts = Array.isArray(found.efforts) ? found.efforts : []
      if (!efforts.includes(profileEffort)) return '强度不在模型支持列表中'
    }
  }
  return ''
}

export function agentSourceLabel(source: unknown): string {
  if (source === 'path') return '启动 PATH'
  if (source === 'standard') return '标准目录'
  if (source === 'host') return '宿主覆盖'
  return '未找到'
}

export function agentCommand(channel: AgentChannelLike | null | undefined): string {
  const command = rawText(channel?.agent?.command).trim()
  if (command !== '') return command
  return rawText(channel?.provider).trim().toLowerCase()
}

function agentSortRank(channel: AgentChannelLike): number {
  const agentState = channel.agent!
  if (agentState.is_default === true) return 0
  if (agentState.preferred === true) return 1
  if (agentState.supported === true && agentState.enabled === true) return 2
  return 3
}

export function agentChannels<T extends AgentChannelLike>(
  channels: readonly T[] | null | undefined,
): T[] {
  if (!Array.isArray(channels)) return []
  const list: readonly T[] = channels
  return list.filter((item) => Boolean(item?.agent))
}

export function groupAgentChannels<T extends AgentChannelLike>(
  channels: readonly T[] | null | undefined,
): { detected: T[]; undetected: T[] } {
  const list = agentChannels(channels)
  const detected: T[] = []
  const undetected: T[] = []
  for (const item of list) {
    if (isAgentDetected(item)) detected.push(item)
    else undetected.push(item)
  }
  const ranked = detected
    .map((item, index) => ({ item, index, rank: agentSortRank(item) }))
    .sort((a, b) => a.rank - b.rank || a.index - b.index)
  return { detected: ranked.map((entry) => entry.item), undetected }
}

export function filterAgentChannels<T extends AgentChannelLike>(
  channels: readonly T[] | null | undefined,
  query: unknown,
): T[] {
  const list = agentChannels(channels)
  const needle = typeof query === 'string' ? query.trim().toLowerCase() : ''
  if (needle === '') return list
  return list.filter((item) => {
    const fields = [item.name, item.provider, agentCommand(item), item.agent?.orca_id]
    return fields.some(
      (value) => typeof value === 'string' && value.toLowerCase().includes(needle),
    )
  })
}

export function defaultAgentView<T extends AgentChannelLike>(
  channels: readonly T[] | null | undefined,
): AgentDefaultView<T> {
  const list = agentChannels(channels)
  const preferred = list.find((item) => item.agent!.preferred === true)
  const selected = list.find(
    (item) => item.agent!.is_default === true && agentDefaultEligible(item),
  )
  const options: AgentDefaultOption[] = [{ value: '', label: '自动（优先 Codex）' }]
  let mode: 'auto' | 'explicit' = 'auto'
  let value = ''
  let issue = ''
  if (preferred) {
    const preferredAgent = preferred.agent!
    let short = ''
    if (!isAgentDetected(preferred)) {
      issue = '已指定的默认智能体缺失，请重新选择。'
      short = '缺失'
    } else if (!agentSupported(preferred)) {
      issue = '已指定的默认智能体不支持安全调用，请重新选择。'
      short = '仅识别'
    } else if (!agentEnabled(preferred)) {
      issue = '已指定的默认智能体已停用，请重新选择。'
      short = '已停用'
    } else if (agentCatalogInvalid(preferred)) {
      issue = `已指定的默认智能体不可用：${CATALOG_INVALID_TEXT}，请重新选择。`
      short = '目录无效'
    } else if (agentModels(preferred).length === 0) {
      issue = '已指定的默认智能体暂无可用模型，请重新选择。'
      short = '暂无目录'
    } else if (preferredAgent.is_default !== true) {
      if (preferredAgent.stale === true) {
        issue = '已指定的默认智能体已过期，请重新选择。'
        short = '已过期'
      } else {
        issue = '已指定的默认智能体未生效，请重新选择。'
        short = '未生效'
      }
    }
    if (issue !== '') {
      options.push({
        value: 'preferred:' + preferred.provider,
        label: `${preferred.name || preferred.provider} · ${preferred.provider}（${short}）`,
      })
      mode = 'explicit'
      value = 'preferred:' + preferred.provider
    } else {
      mode = 'explicit'
      value = preferred.provider
    }
  }
  for (const item of list) {
    if (!agentDefaultEligible(item)) continue
    options.push({
      value: item.provider,
      label: `${item.name || item.provider} · ${item.provider}`,
    })
  }
  return { mode, value, selected, preferred, issue, options }
}

function modelEfforts(model: AgentModelLike): readonly string[] {
  if (isAgentDefaultModel(model.id)) return []
  const efforts = model.efforts
  return Array.isArray(efforts) ? efforts : []
}

export function agentDefaultsDraft(
  channel: AgentChannelLike | null | undefined,
): AgentSelection {
  if (!channel?.agent || channel.agent.stale === true) return { model: '', effort: '' }
  const agentState = channel.agent
  if (agentState.model === '') return { model: '', effort: '' }
  const found = agentModels(channel).find((item) => item.id === agentState.model)
  if (!found) return { model: '', effort: '' }
  if (isAgentDefaultModel(found.id)) return { model: found.id, effort: '' }
  const efforts = modelEfforts(found)
  const effort = agentState.effort
  return {
    model: found.id,
    effort: effort === '' || efforts.includes(effort) ? effort : '',
  }
}

export function agentPreferenceSelection(
  channel: AgentChannelLike | null | undefined,
): AgentSelection {
  if (!agentDefaultsEditable(channel)) return { model: '', effort: '' }
  if (channel!.agent!.stale === true) return { model: '', effort: '' }
  return agentDefaultsDraft(channel)
}

export function defaultCreatorSelection(
  channels: readonly AgentChannelLike[] | null | undefined,
): AgentCreatorDefault {
  const selected = defaultAgentView(channels).selected
  if (!selected) return { provider: '', model: '', effort: '' }
  const pref = agentPreferenceSelection(selected)
  if (pref.model !== '') {
    return { provider: selected.provider, model: pref.model, effort: pref.effort }
  }
  if (selected.agent?.stale === true) {
    return { provider: selected.provider, model: '', effort: '' }
  }
  const options = agentModels(selected)
  if (options.length === 1 && isAgentDefaultModel(options[0].id)) {
    return { provider: selected.provider, model: AGENT_DEFAULT_MODEL, effort: '' }
  }
  return { provider: selected.provider, model: pref.model, effort: pref.effort }
}

export function selectAgentChannel(
  channel: AgentChannelLike | null | undefined,
  current: AgentSelection,
): AgentSelection {
  if (!channel) return { model: '', effort: '' }
  const pref = agentPreferenceSelection(channel)
  if (pref.model !== '') return pref
  const options = agentModels(channel)
  if (options.length === 1 && isAgentDefaultModel(options[0].id)) {
    return { model: AGENT_DEFAULT_MODEL, effort: '' }
  }
  const modelId = current.model
  const found = options.find((item) => item.id === modelId)
  if (modelId === '' || !found) return { model: '', effort: '' }
  if (isAgentDefaultModel(found.id)) return { model: found.id, effort: '' }
  const effort = current.effort
  const efforts = modelEfforts(found)
  return {
    model: found.id,
    effort: effort === '' || efforts.includes(effort) ? effort : '',
  }
}

function success(payload: Record<string, string | boolean>): AgentPlan {
  return { ok: true, error: '', payload }
}

function fail(error: string): AgentPlan {
  return { ok: false, error, payload: null }
}

export function planDefaultAction(
  channels: readonly AgentChannelLike[] | null | undefined,
  provider: unknown,
): AgentPlan {
  const requested = rawText(provider).trim()
  const list = agentChannels(channels)
  if (requested === '') {
    const first = list.find(
      (channel) => rawText(channel.agent!.config_revision).trim() !== '',
    )
    if (!first) return fail('缺少设置版本，请刷新后重试。')
    return success({
      provider: '',
      revision: '',
      expected_revision: first.agent!.config_revision,
    })
  }
  const channel = list.find((item) => item.provider === requested)
  if (!channel) return fail('未找到对应的智能体，请刷新后重试。')
  if (!isAgentDetected(channel)) return fail('该智能体未检测到，不能设为默认。')
  if (!agentSupported(channel)) return fail('该智能体不支持安全调用，不能设为默认。')
  if (!agentEnabled(channel)) return fail('该智能体已停用，不能设为默认。')
  if (agentCatalogInvalid(channel)) {
    return fail(`该智能体${CATALOG_INVALID_TEXT}，不能设为默认。`)
  }
  if (agentModels(channel).length === 0) {
    return fail('该智能体暂无可用模型，不能设为默认。')
  }
  const expectedRevision = rawText(channel.agent!.config_revision)
  if (expectedRevision.trim() === '') return fail('缺少设置版本，请刷新后重试。')
  const revision = rawText(channel.revision)
  if (revision.trim() === '') return fail('缺少通道版本，请刷新后重试。')
  return success({
    provider: channel.provider,
    revision,
    expected_revision: expectedRevision,
  })
}

export function planEnableAction(
  channel: AgentChannelLike | null | undefined,
  enabled: unknown,
): AgentPlan {
  if (typeof enabled !== 'boolean') return fail('启用状态无效。')
  const agentState = channel?.agent
  if (!channel || !agentState) return fail('未找到对应的智能体，请刷新后重试。')
  const expectedRevision = rawText(agentState.config_revision)
  if (expectedRevision.trim() === '') return fail('缺少设置版本，请刷新后重试。')
  const revision = rawText(channel.revision)
  if (revision.trim() === '') return fail('缺少通道版本，请刷新后重试。')
  return success({
    provider: channel.provider,
    revision,
    expected_revision: expectedRevision,
    enabled,
  })
}

export function planDefaultsAction(
  channel: AgentChannelLike | null | undefined,
  model: unknown,
  effort: unknown,
): AgentPlan {
  const modelText = rawText(model).trim()
  const effortText = rawText(effort).trim()
  const agentState = channel?.agent
  if (!channel || !agentState) return fail('未找到对应的智能体，请刷新后重试。')
  const expectedRevision = rawText(agentState.config_revision)
  if (expectedRevision.trim() === '') return fail('缺少设置版本，请刷新后重试。')
  const revision = rawText(channel.revision)
  if (revision.trim() === '') return fail('缺少通道版本，请刷新后重试。')
  if (!agentEnabled(channel)) return fail('该智能体已停用，请启用后再操作。')
  const base = {
    provider: channel.provider,
    revision,
    expected_revision: expectedRevision,
  }
  if (modelText === '' && effortText === '') {
    return success({ ...base, model: '', effort: '' })
  }
  if (modelText === '') return fail('请先选择模型。')
  if (!isAgentDetected(channel)) return fail('该智能体未检测到，不能保存模型偏好。')
  if (!agentSupported(channel)) return fail('该智能体不支持安全调用，不能保存模型偏好。')
  if (agentCatalogInvalid(channel)) {
    return fail(`该智能体${CATALOG_INVALID_TEXT}，不能保存模型偏好。`)
  }
  const found = agentModels(channel).find((item) => item.id === modelText)
  if (!found) return fail('模型不在当前目录中，请重新选择。')
  if (isAgentDefaultModel(found.id)) {
    if (effortText !== '') return fail('强度不在模型支持列表中，请重新选择。')
    return success({ ...base, model: modelText, effort: '' })
  }
  if (effortText !== '' && !modelEfforts(found).includes(effortText)) {
    return fail('强度不在模型支持列表中，请重新选择。')
  }
  return success({ ...base, model: modelText, effort: effortText })
}

export function agentDefaultTargetKey(
  channel: AgentChannelLike | null | undefined,
  provider: unknown,
): string {
  return JSON.stringify([
    'default',
    typeof provider === 'string' ? provider : '',
    channel?.revision ?? '',
  ])
}

export function agentEnableTargetKey(
  channel: AgentChannelLike | null | undefined,
  enabled: unknown,
): string {
  return JSON.stringify([
    'enable',
    channel?.provider ?? '',
    channel?.revision ?? '',
    enabled === true,
  ])
}

export function agentDefaultsTargetKey(
  channel: AgentChannelLike | null | undefined,
  draft: AgentSelection | null | undefined,
): string {
  const model = draft && typeof draft.model === 'string' ? draft.model : ''
  const effort = draft && typeof draft.effort === 'string' ? draft.effort : ''
  return JSON.stringify([
    'defaults',
    channel?.provider ?? '',
    channel?.revision ?? '',
    model,
    effort,
  ])
}

export function agentErrorMessage(error: unknown): string {
  const message =
    error instanceof Error
      ? error.message || '请求失败'
      : typeof error === 'string'
        ? error || '请求失败'
        : error
          ? String(error)
          : '请求失败'
  if (message.includes('AGENT_SETTINGS_STALE')) {
    return '智能体设置已更新，请刷新后重试（AGENT_SETTINGS_STALE）'
  }
  if (message.includes('AGENT_DISABLED')) {
    return '该智能体已停用，请启用后再操作（AGENT_DISABLED）'
  }
  if (message.includes('AGENT_INVALID')) {
    return '智能体设置无效，请刷新后核对（AGENT_INVALID）'
  }
  if (message.includes('CHANNEL_ADAPTER_REQUIRED')) return ADAPTER_REQUIRED_TEXT
  if (message.includes('CHANNEL_CATALOG_INVALID')) return CATALOG_INVALID_TEXT
  return message
}

const RECEIPT_ERROR = '未返回设置版本，请刷新后核对保存结果。'

export const UNBOUND_ADAPTER_NOTICE =
  '未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）：该智能体需要宿主绑定后才可实际调用。'

export function profileAdapter(
  profile: unknown,
  channels?: readonly AgentChannelLike[] | null,
): AgentAdapter | '' {
  if (!isRecord(profile)) return ''
  const explicit = rawText(profile.adapter).trim()
  if (isAgentAdapter(explicit)) return explicit
  if (rawText(profile.mode).trim() !== 'cli') return ''
  const provider = rawText(profile.provider).trim().toLowerCase()
  if (provider === '' || !Array.isArray(channels)) return ''
  for (const channel of channels) {
    if (!channel || typeof channel.provider !== 'string') continue
    if (channel.provider.trim().toLowerCase() !== provider) continue
    const channelMode = rawText(channel.mode).trim()
    if (channelMode !== '' && channelMode !== 'cli') continue
    const agent = channel.agent
    if (!agent) continue
    return isAgentAdapter(agent.adapter) ? agent.adapter : 'unbound'
  }
  return ''
}

export function profileConfirmNotices(
  profiles: readonly unknown[],
  channels?: readonly AgentChannelLike[] | null,
): string[] {
  const list = Array.isArray(profiles) ? profiles : []
  const adapters = list
    .map((profile) => profileAdapter(profile, channels))
    .filter((adapter): adapter is AgentAdapter => adapter !== '')
  const notices: string[] = []
  const orca = orcaHandoffNotice(adapters)
  if (orca !== '') notices.push(orca)
  if (adapters.includes('unbound')) notices.push(UNBOUND_ADAPTER_NOTICE)
  return notices
}

export function agentReceiptId(receipt: unknown): string {
  if (typeof receipt !== 'object' || receipt === null || Array.isArray(receipt)) {
    throw new Error(RECEIPT_ERROR)
  }
  const record = receipt as { ok?: unknown; id?: unknown }
  if (record.ok === false) throw new Error(RECEIPT_ERROR)
  if (typeof record.id !== 'string' || record.id.trim() === '') {
    throw new Error(RECEIPT_ERROR)
  }
  return record.id
}
