// Pure logic for the L1 production chat page (Plan A).
// No DOM access, network, storage or script execution in this module.
import { agentModels } from '../team/agent-logic'
import { normalizeChannels } from '../team/settings-logic'
import type { Release } from '../studio/releases'
import { PREVIEW_CHECK_CODES, SOURCE_KEYS } from './types'
import type {
  Attachment,
  GeneratePayload,
  GenerateResult,
  ModelChoice,
  ModelOption,
  Preview,
  PreviewCounts,
  PreviewFile,
  ProductionMeta,
  ProductionRelease,
  SaveResult,
  SourceKey,
  RunMode,
  SavedSource,
  SourcePlan,
  SuggestionItem,
} from './types'

export const MAX_MESSAGE = 2400
export { PREVIEW_CHECK_CODES, SOURCE_KEYS }
export const ATTACHMENT_LIMITS = {
  maxFiles: 5,
  maxCsvBytes: 768 * 1024,
  maxNoteBytes: 4 * 1024,
  maxCommandBytes: 1024 * 1024,
} as const

const CSV_NAMES = new Set(['sessions.csv', 'membership.csv', 'bars.csv', 'reports.csv'])
const SAFE_FIELD = /^[A-Za-z_][A-Za-z0-9_]*$/

type Pair = readonly [string, string]
const pair = (zh: string, en: string): Pair => [zh, en]

const CODE_TEXT: Record<string, Pair> = {
  INVALID_COMMAND: pair('请求格式或动作无效。', 'The request format or action is invalid.'),
  STALE_REVISION: pair('版本已发生变化。请重新生成草稿后再保存。', 'The version has changed. Generate a new draft before saving.'),
  PRODUCTION_INPUT_INVALID: pair('输入格式无效，请检查文本与附件内容。', 'The input is invalid. Check the message and attachments.'),
  PRODUCTION_FILES_REQUIRED: pair('还需要 CSV 文件：sessions.csv、membership.csv、bars.csv。', 'CSV files are required: sessions.csv, membership.csv and bars.csv.'),
  PRODUCTION_SCOPE: pair('当前操作不在支持范围内，或数据语义与基线不一致。请刷新并核对当前项目。', 'This operation is outside the supported scope or conflicts with the baseline. Refresh and check the current project.'),
  PRODUCTION_UNKNOWN: pair('调用结果尚未确认。请先核对操作记录与数据中心版本列表，不要重复提交。', 'The call outcome is not confirmed. Check the activity log and Data center release list; do not resubmit.'),
  PRODUCTION_SKILL_UNAVAILABLE: pair('数据生成 Skill 不可用或摘要校验失败，无法进入对话。', 'The data generation Skill is unavailable or its digest check failed; chat production is blocked.'),
  PRODUCTION_INVALID_DRAFT: pair('草稿已失效，请重新生成后再保存。', 'The draft is no longer valid. Generate it again before saving.'),
  PRODUCTION_UNSUPPORTED: pair('内置规则只支持已列出的日频操作，请调整需求。', 'Built-in rules support only the documented daily operations. Adjust the request.'),
  PRODUCTION_WINDOW: pair('行情范围不满足研究窗口或日期限制。', 'The market data range does not satisfy research window or date limits.'),
  PRODUCTION_UNAVAILABLE: pair('生产接口不可用，请稍后重试。', 'The production service is unavailable. Try again later.'),
  MODEL_CALLS_DISABLED: pair('宿主未开启模型调用，请使用内置离线规则。', 'Model calls are disabled by the host. Use the built-in offline rules.'),
  MODEL_CONFIRMATION_REQUIRED: pair('本轮未获发送授权。请核对发送范围后重新发送。', 'This turn was not authorized. Review the scope and send again.'),
  SOURCE_UNAVAILABLE: pair('当前行情版本已失效或无法读取。可从零新建，或返回数据中心重新选择。', 'The selected prices are unavailable. Start from scratch or choose another release in Data center.'),
  MODEL_UNAVAILABLE: pair('所选模型不可用，请重新选择。', 'The selected model is unavailable. Choose another model.'),
  CHANNEL_REVISION_STALE: pair('模型通道已更新，请刷新后重新选择。', 'The model channel changed. Refresh and choose again.'),
  CHANNEL_UNKNOWN: pair('未找到所选模型通道。', 'The selected model channel was not found.'),
  CHANNEL_NOT_INSTALLED: pair('模型通道未安装或不可执行。', 'The model channel is not installed or executable.'),
  CHANNEL_MODEL_UNAVAILABLE: pair('所选模型不在通道目录中。', 'The model is not in the channel catalog.'),
  CHANNEL_EFFORT_UNAVAILABLE: pair('所选推理强度不受该模型支持。', 'The model does not support this reasoning effort.'),
  CHANNEL_ADAPTER_REQUIRED: pair('模型通道尚未绑定受控执行入口。', 'The channel has no bound execution adapter.'),
  CHANNEL_UNSAFE: pair('模型通道未通过安全校验。', 'The model channel failed the safety check.'),
  CHANNEL_CATALOG_INVALID: pair('模型通道目录无效。', 'The model channel catalog is invalid.'),
  CHANNEL_TIMEOUT: pair('模型通道调用超时。', 'The model channel timed out.'),
  CHANNEL_OUTPUT_TOO_LARGE: pair('模型通道输出过大。', 'The model channel response was too large.'),
  CHANNEL_EXIT_FAILED: pair('模型通道进程异常退出。', 'The model channel process failed.'),
  CHANNEL_OUTPUT_INVALID: pair('无法读取模型回复，请检查通道后手动重新发送。', 'Unreadable model output. Check the channel and send again.'),
  CHANNEL_OUTPUT_PARSE_FAILED: pair('模型未返回单个有效的 JSON 对象。请简化需求后手动重新发送。', 'The reply was not valid JSON. Simplify the request and send again.'),
  CHANNEL_OUTPUT_SCHEMA_INVALID: pair('模型回复不符合行情配方或澄清问题的格式。请明确数据源和操作后手动重新发送。', 'The reply did not match a recipe or clarification. Specify the source and change, then send again.'),
  CHANNEL_EMPTY_RESPONSE: pair('模型通道未返回内容。', 'The model channel returned no content.'),
  CHANNEL_PROMPT_INVALID: pair('发送给模型通道的内容无效。', 'The prompt for the model channel is invalid.'),
  CHANNEL_RUN_FAILED: pair('模型通道启动失败。', 'The model channel failed to start.'),
  AGENT_DISABLED: pair('所选智能体已停用。', 'The selected agent is disabled.'),
  AGENT_SETTINGS_STALE: pair('智能体设置已更新，请刷新后重试。', 'Agent settings changed. Refresh and try again.'),
  AGENT_INVALID: pair('智能体或模型配置无效。', 'The agent or model configuration is invalid.'),
  TOO_LARGE: pair('请求超过 1 MiB 上限，请减少附件内容。', 'The request exceeds the 1 MiB limit. Reduce attachment contents.'),
  IDEMPOTENCY_CONFLICT: pair('相同命令编号对应了不同的参数，请核对记录。', 'The same command ID was used with different parameters. Check the activity log.'),
  COMMAND_CONFLICT: pair('请先核对之前的操作回执，再提交新的命令。', 'Check the previous receipt before submitting another command.'),
  UNKNOWN_OUTCOME: pair('未收到有效回执，结果尚未确认。请先核对操作记录与数据中心，避免重复提交。', 'No valid receipt was received. The outcome is unknown. Check the activity log and data center before resubmitting.'),
  CANCELLED_NO_SUBMIT: pair('本次未提交，请核对上次操作。', 'Not submitted. Check the previous operation.'),
  INVALID_RESPONSE: pair('服务返回了无法识别的响应。', 'The service returned an unrecognized response.'),
}

const SOURCE_TEXT: Record<string, Pair> = {
  '': pair('选择数据源', 'Choose data source'),
  auto: pair('从零新建', 'From scratch'),
  sample: pair('合成行情', 'Sample market data'),
  example: pair('示例 CSV', 'Example CSV'),
  current: pair('当前行情', 'Current market data'),
  csv: pair('本地文件', 'Local files'),
}
const SOURCE_DESCRIPTION: Record<string, Pair> = {
  '': pair('选择数据源', 'Choose data source'),
  auto: pair('从需求创建独立数据源，无需已有行情。', 'Describe a new, independent data source.'),
  sample: pair('A–D 四只虚构证券，按工作日生成日线', 'Four fictional symbols A–D, daily bars on business days'),
  example: pair('交易日历、成分、日行情三个示例文件', 'Three bundled example tables: sessions, membership and bars'),
  current: pair('基于所选 L1 的只读快照创建草稿', 'Draft from a read-only snapshot of the selected market data'),
  csv: pair('添加 CSV 文件与可选字段映射', 'Add CSV files and an optional field mapping'),
}
const EFFORT_TEXT: Record<string, Pair> = {
  '': pair('默认', 'Default'),
  minimal: pair('极低', 'Minimal'),
  low: pair('低', 'Low'),
  medium: pair('中等', 'Medium'),
  high: pair('高', 'High'),
  xhigh: pair('极高', 'Extra high'),
  max: pair('最高', 'Max'),
}
const CHECK_TEXT: Record<string, Pair> = {
  daily: pair('日频结构', 'Daily schema'),
  events: pair('事件与可知时间', 'Events & availability'),
  manifest: pair('发布清单', 'Release manifest'),
  window: pair('研究窗口', 'Research window'),
  independent: pair('独立来源', 'Independent source'),
  script: pair('生产脚本', 'Production script'),
}
const ISSUE_TEXT: Record<string, Pair> = {
  calls_disabled: pair('宿主未开启模型调用', 'Model calls are disabled by the host'),
  not_installed: pair('通道未安装或不可执行', 'Channel is not installed or executable'),
  auth_missing: pair('通道缺少登录凭据', 'Channel credentials are missing'),
  unsupported: pair('通道不支持安全调用', 'Channel does not support safe calls'),
  agent_disabled: pair('智能体已停用', 'Agent is disabled'),
  catalog_invalid: pair('通道目录无效', 'Channel catalog is invalid'),
  stale: pair('模型绑定已过期', 'Model binding is stale'),
  no_models: pair('通道暂无可用模型', 'Channel has no available models'),
  unbound: pair('通道未绑定受控执行入口', 'Channel has no bound adapter'),
}
const ATTACHMENT_ERROR_TEXT: Record<string, Pair> = {
  invalid_name: pair('文件名无效或不支持该 CSV 表名', 'Invalid file name or unsupported CSV table name'),
  unsupported_type: pair('只支持 CSV 与一份 TXT/MD 字段映射', 'Only CSV files and one TXT/MD field mapping are supported'),
  duplicate: pair('已存在同名附件', 'A file with this name is already attached'),
  too_many: pair('最多添加 5 份附件', 'Up to 5 files can be attached'),
  csv_too_large: pair('CSV 单份不能超过 768 KiB', 'Each CSV file must be at most 768 KiB'),
  note_too_large: pair('字段映射不能超过 4 KiB', 'The field mapping must be at most 4 KiB'),
  note_limit: pair('最多附 1 份 TXT/MD 字段映射', 'Only one TXT/MD field mapping is allowed'),
  empty: pair('文件内容为空', 'The file is empty'),
  binary: pair('不接受二进制或包含空字节的文件', 'Binary files or files with NUL bytes are not accepted'),
  invalid_utf8: pair('文件不是有效的 UTF-8 编码', 'File is not valid UTF-8'),
  read_error: pair('文件读取失败，请重试', 'Unable to read the file; try again'),
}
const LOCAL_TEXT = pair('内置离线规则', 'Built-in offline rules')
const WARNING_TEXT: Record<string, Pair> = {
  RESEARCH_WINDOW_UNMET: pair(
    '独立数据源可保存。当前研究需要更长的时间区间、匹配的基准或配套财报，请先调整研究配置。',
    'You can save this independent source. The current study requires a longer time window, a matching benchmark or financial reports.',
  ),
  NO_CLOSE_AT_SIGNAL: pair(
    '收盘信号时点没有可用的当日收盘价。依赖当日收盘价的研究可能无法训练。L1 数据仍可保存。',
    'No same-day closing price is available at the close signal time. Studies that depend on same-day close prices may fail to train. L1 data can still be saved.',
  ),
}
export const RELEASE_UNAVAILABLE_PAIR = pair(
  '所选行情版本不在当前运行或已失效，请返回数据中心重新选择。',
  'This market data release is unavailable or expired in this run. Return to Data center and choose again.',
)

const lookup = (table: Record<string, Pair>, key: string): Pair | null =>
  Object.hasOwn(table, key) ? table[key] : null

export function codePair(code: string): Pair | null {
  return lookup(CODE_TEXT, code)
}
export function answerPair(answer: string): Pair | null {
  return codePair(answer.trim())
}
export function sourcePair(source: SourceKey | ''): Pair {
  return SOURCE_TEXT[source] ?? SOURCE_TEXT['']
}
export function sourceDescriptionPair(source: SourceKey | ''): Pair {
  return SOURCE_DESCRIPTION[source] ?? SOURCE_DESCRIPTION['']
}
export function effortPair(effort: string): Pair {
  return EFFORT_TEXT[effort] ?? [effort, effort]
}
export function checkPair(code: string): Pair {
  return CHECK_TEXT[code] ?? [code, code]
}
export function localChannelPair(): Pair {
  return LOCAL_TEXT
}
export function issuePair(issue: string): Pair {
  if (issue === '') return ['', '']
  return ISSUE_TEXT[issue] ?? [issue, issue]
}
export function attachmentErrorPair(code: string): Pair {
  return ATTACHMENT_ERROR_TEXT[code] ?? [code, code]
}

// ---------------------------------------------------------------------------
// Production metadata, runtime channels and model options

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

const isString = (value: unknown): value is string => typeof value === 'string'
const isCount = (value: unknown): value is number =>
  typeof value === 'number' && Number.isInteger(value) && value >= 0

function failProduction(): never {
  throw new Error('PRODUCTION_UNAVAILABLE')
}

function parseRelease(raw: unknown): ProductionRelease {
  if (!isRecord(raw)) failProduction()
  const { name, kind, version, release_sha256: sha, tables, parent } = raw
  if (!isString(name) || !isString(kind) || !isString(version) || !isString(sha) || !isString(parent)) failProduction()
  if (!Array.isArray(tables) || !tables.every(item => isString(item))) failProduction()
  return { name, kind, version, release_sha256: sha, tables: [...tables], parent }
}

function parseLocalChannel(raw: unknown): ProductionMeta['local'] {
  if (!isRecord(raw)) failProduction()
  const { provider, name, mode, installed, auth, models, revision, description } = raw
  if (!isString(provider) || provider === '' || !isString(mode) || !isString(auth) || !isString(revision)) failProduction()
  if (typeof installed !== 'boolean' || !Array.isArray(models)) failProduction()
  const parsedModels = models.map(item => {
    if (!isRecord(item) || !isString(item.id) || item.id === '' || !Array.isArray(item.efforts)) failProduction()
    if (!item.efforts.every(effort => isString(effort))) failProduction()
    return { id: item.id, efforts: [...item.efforts] as string[] }
  })
  return {
    provider,
    name: isString(name) ? name : '',
    mode,
    installed,
    auth,
    models: parsedModels,
    revision,
    description: isString(description) ? description : '',
  }
}

const isPin = (value: unknown): value is string => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value)

function isSource(raw: unknown): raw is SavedSource {
  if (!isRecord(raw) || !isPin(raw.source_id) || !isPin(raw.script_sha256) || raw.collected !== false) return false
  const s = raw.spec
  return isRecord(s) && s.provider === 'yfinance' && s.interval === '1d'
    && typeof s.days === 'number' && Number.isInteger(s.days) && s.days > 0 && s.days <= 365
    && (s.unit === 'calendar' || s.unit === 'sessions') && isString(s.symbol)
    && /^[A-Z][A-Z0-9.-]{0,14}$/.test(s.symbol) && !/\.\.|[.-]$/.test(s.symbol)
}

export function parseSourcePlan(raw: unknown): SourcePlan | null {
  return isSource(raw) && 'script' in raw && isString(raw.script) && raw.script.trim()
    ? { ...raw, script: raw.script } : null
}

export function savedSourceId(raw: unknown, expected: string): string | null {
  return isRecord(raw) && raw.ok === true && raw.source_id === expected && isCount(raw.revision) ? expected : null
}

export function parseProductionMeta(raw: unknown): ProductionMeta {
  if (!isRecord(raw)) failProduction()
  const { run_id, skill, calls_enabled, base, current, revision, releases, local } = raw
  if (!isString(run_id) || run_id === '' || typeof calls_enabled !== 'boolean') failProduction()
  if (!isString(base) || !isString(current) || typeof revision !== 'number' || !Number.isFinite(revision)) failProduction()
  if (!isRecord(skill) || !isString(skill.name) || skill.name === '' || !isString(skill.sha256) || skill.sha256 === '') failProduction()
  if (!Array.isArray(releases)) failProduction()
  if (raw.sources !== undefined && (!Array.isArray(raw.sources) || !raw.sources.every(isSource))) failProduction()
  return {
    run_id,
    skill: { name: skill.name, sha256: skill.sha256 },
    calls_enabled,
    base,
    current,
    revision,
    releases: releases.map(parseRelease),
    ...(Array.isArray(raw.sources) ? { sources: raw.sources } : {}),
    local: parseLocalChannel(local),
  }
}

function channelIssue(channel: ReturnType<typeof normalizeChannels>[number], callsEnabled: boolean): string {
  if (!callsEnabled) return 'calls_disabled'
  if (!channel.installed) return 'not_installed'
  if (channel.auth === 'missing') return 'auth_missing'
  if (channel.mode === 'cli' && channel.agent) {
    const agent = channel.agent
    if (!agent.supported) return 'unsupported'
    if (!agent.enabled) return 'agent_disabled'
    if (agent.catalog === 'invalid') return 'catalog_invalid'
    if (agent.stale) return 'stale'
    if (agentModels(channel).length === 0) return 'no_models'
    if (agent.adapter === 'unbound') return 'unbound'
    return ''
  }
  if (channel.models.length === 0) return 'no_models'
  return ''
}

export function buildModelOptions(meta: Pick<ProductionMeta, 'local' | 'calls_enabled'>, rawChannels: unknown, callsEnabled = meta.calls_enabled): ModelOption[] {
  const options: ModelOption[] = []
  const local = meta.local
  for (const model of local.models) {
    const provider = local.provider || 'LOCAL_RECIPE'
    options.push({
      key: `${provider}::${model.id}`,
      provider,
      mode: local.mode || 'local',
      model: model.id,
      effort: '',
      revision: local.revision,
      local: true,
      channelName: local.name || provider,
      efforts: [...model.efforts],
      available: true,
      issue: '',
      isDefault: false,
      preferred: false,
    })
  }
  const channels = normalizeChannels(rawChannels)
  for (const channel of channels) {
    if (channel.provider === local.provider) continue
    const issue = channelIssue(channel, callsEnabled)
    const models = channel.mode === 'cli' && channel.agent ? agentModels(channel) : channel.models
    const agent = channel.agent
    const preferredModel = agent?.model ?? ''
    const named = models.map(item => item.id)
    const designated = preferredModel !== '' && named.includes(preferredModel) ? preferredModel : named[0] ?? ''
    const defaultChannel = agent?.is_default === true
    const preferredChannel = agent?.preferred === true
    if (models.length === 0) {
      options.push({
        key: `${channel.provider}::`,
        provider: channel.provider,
        mode: channel.mode,
        model: '',
        effort: '',
        revision: channel.revision,
        local: false,
        channelName: channel.name || channel.provider,
        efforts: [],
        available: false,
        issue,
        isDefault: false,
        preferred: false,
      })
      continue
    }
    for (const model of models) {
      const efforts = Array.isArray(model.efforts) ? [...model.efforts] : []
      const designatedHere = model.id === designated
      const effort = agent && agent.model === model.id && agent.effort !== '' && efforts.includes(agent.effort)
        ? agent.effort
        : ''
      options.push({
        key: `${channel.provider}::${model.id}`,
        provider: channel.provider,
        mode: channel.mode,
        model: model.id,
        effort,
        revision: channel.revision,
        local: false,
        channelName: channel.name || channel.provider,
        efforts,
        available: issue === '',
        issue,
        isDefault: defaultChannel && designatedHere,
        preferred: preferredChannel && designatedHere,
      })
    }
  }
  return options
}

export function choiceFromOption(option: ModelOption): ModelChoice {
  return {
    provider: option.provider,
    mode: option.mode,
    model: option.model,
    effort: option.effort,
    revision: option.revision,
    local: option.local,
  }
}

export function choiceFromKey(options: readonly ModelOption[], key: string): ModelChoice | null {
  const option = options.find(item => item.key === key)
  if (!option || !option.available) return null
  return choiceFromOption(option)
}

export function defaultModelChoice(options: readonly ModelOption[]): ModelChoice | null {
  if (!options.length) return null
  const real = options.filter(item => !item.local && item.available)
  const picked = real.find(item => item.isDefault) ?? real.find(item => item.preferred) ?? real[0]
    ?? options.find(item => item.local && item.model === 'local-fast')
    ?? options.find(item => item.local)
  return picked ? choiceFromOption(picked) : null
}

const keyOf = (choice: ModelChoice) => `${choice.provider}::${choice.model}`

export function applyModelChoice(
  options: readonly ModelOption[],
  current: ModelChoice | null,
  nextKey: string,
): ModelChoice | null {
  if (!current) return null
  const next = options.find(item => item.key === nextKey)
  if (!next || !next.available) return current
  const effort = next.efforts.includes(current.effort) ? current.effort : ''
  return {
    provider: next.provider,
    mode: next.mode,
    model: next.model,
    effort,
    revision: next.revision,
    local: next.local,
  }
}

export function applyEffortChoice(
  options: readonly ModelOption[],
  current: ModelChoice | null,
  effort: string,
): ModelChoice | null {
  if (!current) return null
  const option = options.find(item => item.key === keyOf(current))
  if (!option || !option.available) return current
  if (effort !== '' && !option.efforts.includes(effort)) return current
  return { ...current, effort }
}

// ---------------------------------------------------------------------------
// Data center selection helpers

export interface CatalogRelease extends Release {
  parent?: string
  added?: boolean
}

const KIND_ORDER = ['dataset', 'factor', 'model', 'strategy', 'simulation']

function kindIndex(kind: string): number {
  const index = KIND_ORDER.indexOf(kind)
  return index === -1 ? KIND_ORDER.length : index
}

export function isBarsRelease(release: { kind?: unknown; tables?: unknown }): boolean {
  return release.kind === 'dataset' && Array.isArray(release.tables) && release.tables.includes('bars')
}

export function mergeCatalogReleases(artifacts: readonly Release[], production: ProductionMeta | null): CatalogRelease[] {
  const merged: CatalogRelease[] = artifacts.map(release => ({ ...release, tables: [...release.tables], added: false }))
  const seen = new Set(merged.map(release => release.release_sha256))
  for (const release of production?.releases ?? []) {
    if (!isBarsRelease(release) || seen.has(release.release_sha256)) continue
    seen.add(release.release_sha256)
    merged.push({ ...release, tables: [...release.tables], added: true })
  }
  // Stable sort keeps the server order within a layer.
  return merged
    .map((release, index) => ({ release, index }))
    .sort((a, b) => kindIndex(a.release.kind) - kindIndex(b.release.kind) || a.index - b.index)
    .map(item => item.release)
}

export function catalogBarsRepresentative(list: readonly CatalogRelease[], selectedSha: string): CatalogRelease | null {
  const selected = selectedSha ? list.find(release => release.release_sha256 === selectedSha) : undefined
  if (selected && isBarsRelease(selected)) return selected
  return list.find(release => isBarsRelease(release)) ?? null
}

export function selectCatalogRelease(
  list: readonly CatalogRelease[],
  queryRelease: string,
  production: ProductionMeta | null,
  productionFailed: boolean,
): { sha: string; invalid: boolean } {
  if (queryRelease !== '') {
    const found = list.find(release => release.release_sha256 === queryRelease)
    return found ? { sha: queryRelease, invalid: false } : { sha: queryRelease, invalid: true }
  }
  if (production && !productionFailed) {
    const current = production.current
    const found = list.find(release => release.release_sha256 === current)
    return found ? { sha: current, invalid: false } : { sha: current, invalid: true }
  }
  return { sha: list[0]?.release_sha256 ?? '', invalid: false }
}

export function addedReleaseParent(release: CatalogRelease): string {
  return release.added ? release.parent ?? '' : ''
}

export function catalogTableUrl(release: CatalogRelease, table: string, page: number, size: number): string {
  const base = release.added ? '/api/studio/production/table' : '/api/artifacts/table'
  const encodedTable = encodeURIComponent(table)
  return release.added
    ? `${base}?release_sha256=${release.release_sha256}&table=${encodedTable}&page=${page}&page_size=${size}`
    : `${base}?release_sha256=${release.release_sha256}&table=${encodedTable}&page_size=${size}&page=${page}`
}

// ---------------------------------------------------------------------------
// Suggestions and route validation

export interface SuggestionDefinition {
  id: string
  label: [string, string]
  prompt: [string, string]
  source: SourceKey
}

export function suggestionDefinitions(mode: RunMode): SuggestionDefinition[] {
  if (mode === 'edit') {
    return [
      {
        id: 'append',
        label: ['追加 5 个交易日', 'Append 5 sessions'],
        prompt: [
          '追加 5 个交易日，保留原有行情，同步更新交易日历、生产脚本和产物。',
          'Append 5 trading days while keeping existing bars, and update the sessions calendar, production script and artifacts together.',
        ],
        source: 'current',
      },
      {
        id: 'delay',
        label: ['调整可知时间', 'Adjust availability'],
        prompt: [
          '把收盘行情的可知时间调整为收盘后 3 分钟，保持开盘成交价不变，并重新生成产物。',
          'Make close bars available 3 minutes after close, keep open execution prices unchanged, and rebuild the artifacts.',
        ],
        source: 'current',
      },
      {
        id: 'rebuild',
        label: ['重新生成产物', 'Rebuild artifacts'],
        prompt: [
          '沿用当前行情和生产逻辑，重新生成 SQLite 快照和发布清单，保留原版本。',
          'Reuse the current bars and production logic to rebuild the SQLite snapshot and release manifest while keeping the original version.',
        ],
        source: 'current',
      },
    ]
  }
  return [
    {
      id: 'example',
      label: ['导入示例 CSV', 'Import example CSV'],
      prompt: [
        '用这三份 CSV 生成日频行情。核对日历、成分和行情字段，保留原始开盘价，生成生产脚本和数据快照。',
        'Generate daily market data from the three example CSV tables. Check sessions, membership and bar fields, keep raw open prices, and produce the script and data snapshot.',
      ],
      source: 'example',
    },
    {
      id: 'sample',
      label: ['生成合成行情', 'Generate sample market data'],
      prompt: [
        '为 A、B、C、D 四只虚构证券生成 60 个交易日的日线行情，包含交易日历和成分，按 UTC 记录。',
        'Generate 60 sessions of daily bars for four fictional symbols A, B, C and D, including sessions and membership, recorded in UTC.',
      ],
      source: 'sample',
    },
    {
      id: 'current',
      label: ['基于当前版本新建', 'New from current release'],
      prompt: [
        '基于当前版本新建一份行情，把收盘行情的可知时间设为收盘后 3 分钟。',
        'Create a new market data set from the current release and make close bars available 3 minutes after close.',
      ],
      source: 'current',
    },
  ]
}

export function validReleaseShas(meta: ProductionMeta): Set<string> {
  const valid = new Set<string>()
  if (meta.base !== '') valid.add(meta.base)
  if (meta.current !== '') valid.add(meta.current)
  for (const release of meta.releases) valid.add(release.release_sha256)
  return valid
}

export function resolveProduceRoute(
  modeRaw: unknown,
  releaseRaw: unknown,
  meta: ProductionMeta,
): { mode: RunMode | null; release: string; error: '' | 'route' | 'unknown' } {
  if (modeRaw !== 'new' && modeRaw !== 'edit') return { mode: null, release: '', error: 'route' }
  if (modeRaw === 'new' && releaseRaw === undefined) return { mode: 'new', release: meta.current, error: '' }
  if (!isString(releaseRaw) || releaseRaw === '') return { mode: modeRaw, release: '', error: 'route' }
  if (!validReleaseShas(meta).has(releaseRaw)) return { mode: modeRaw, release: releaseRaw, error: 'unknown' }
  return { mode: modeRaw, release: releaseRaw, error: '' }
}

export function releaseLabel(release: { name: string; version: string }): string {
  return `${release.name} · ${release.version}`
}

export function shortSha(sha: string, length = 12): string {
  return sha.slice(0, length)
}

// ---------------------------------------------------------------------------
// Messages and attachments

export function validateMessage(message: string): boolean {
  const trimmed = message.trim()
  return trimmed.length >= 1 && trimmed.length <= MAX_MESSAGE
}

const utf8Bytes = (text: string): number => new TextEncoder().encode(text).length

export interface AttachmentCandidate {
  name: string
  content: string
  bytes?: number
  invalidUtf8?: boolean
  readError?: boolean
}

export interface AttachmentError {
  name: string
  code: string
}

export interface AttachmentBatch {
  accepted: Attachment[]
  errors: AttachmentError[]
}

const safeBaseName = (name: string): boolean =>
  name !== '' && !name.includes('/') && !name.includes('\\') && !name.includes('..') && name !== '.' && name !== '..'

export function validateAttachmentBatch(
  existing: readonly Attachment[],
  candidates: readonly AttachmentCandidate[],
): AttachmentBatch {
  const working = [...existing]
  const accepted: Attachment[] = []
  const errors: AttachmentError[] = []
  for (const candidate of candidates) {
    const name = typeof candidate.name === 'string' ? candidate.name : ''
    const content = typeof candidate.content === 'string' ? candidate.content : ''
    const lower = name.toLowerCase()
    let kind: Attachment['kind'] | null = null
    let code = ''
    if (!safeBaseName(name)) code = 'invalid_name'
    else if (lower.endsWith('.csv')) {
      if (CSV_NAMES.has(name)) kind = 'csv'
      else code = 'invalid_name'
    } else if (lower.endsWith('.txt') || lower.endsWith('.md')) kind = 'note'
    else code = 'unsupported_type'
    if (!code && working.some(item => item.name.toLowerCase() === lower)) code = 'duplicate'
    if (!code && working.length >= ATTACHMENT_LIMITS.maxFiles) code = 'too_many'
    const declared = typeof candidate.bytes === 'number' && Number.isFinite(candidate.bytes) && candidate.bytes >= 0
      ? candidate.bytes
      : 0
    const bytes = Math.max(declared, utf8Bytes(content))
    if (!code && kind === 'csv' && bytes > ATTACHMENT_LIMITS.maxCsvBytes) code = 'csv_too_large'
    if (!code && kind === 'note' && bytes > ATTACHMENT_LIMITS.maxNoteBytes) code = 'note_too_large'
    if (!code && candidate.invalidUtf8 === true) code = 'invalid_utf8'
    if (!code && candidate.readError === true) code = 'read_error'
    if (!code && content.replace(/^\uFEFF/, '').length === 0) code = 'empty'
    if (!code && content.includes('\u0000')) code = 'binary'
    if (!code && kind === 'note' && working.some(item => item.kind === 'note')) code = 'note_limit'
    if (code || !kind) {
      errors.push({ name, code: code || 'invalid_name' })
      continue
    }
    const attachment: Attachment = { name, content, bytes, kind }
    working.push(attachment)
    accepted.push(attachment)
  }
  return { accepted, errors }
}

export function attachmentSizeText(bytes: number): string {
  if (bytes >= 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(1) + ' MB'
  return Math.max(1, Math.ceil(bytes / 1024)) + ' KB'
}

export interface CsvAttachmentSummary {
  name: string
  headers: string[]
  rows: number
}

function sanitizeHeaders(line: string): string[] {
  const seen = new Set<string>()
  const headers: string[] = []
  for (const raw of line.replace(/\uFEFF/g, '').split(',')) {
    const cleaned = raw.trim().replace(/^"|"$/g, '').trim()
    if (!SAFE_FIELD.test(cleaned) || seen.has(cleaned)) continue
    seen.add(cleaned)
    headers.push(cleaned)
  }
  return headers
}

export function csvAttachmentSummary(attachment: Attachment): CsvAttachmentSummary {
  const lines = attachment.content.replace(/^\uFEFF/, '').split(/\r?\n/).filter(line => line.trim() !== '')
  if (!lines.length) return { name: attachment.name, headers: [], rows: 0 }
  return { name: attachment.name, headers: sanitizeHeaders(lines[0]), rows: Math.max(0, lines.length - 1) }
}

export function buildFilesPayload(source: SourceKey, attachments: readonly Attachment[]): Array<{ name: string; content: string }> {
  if (source !== 'csv') return []
  return attachments.map(item => ({ name: item.name, content: item.content }))
}

export interface DisclosureData {
  source: SourceKey
  csv: CsvAttachmentSummary[]
  noteCount: number
  contextFields: string[]
  contextRows: number | null
  prior: ({ name: string; version: string } & PreviewCounts) | null
}

function sampleFields(sample: readonly Record<string, unknown>[]): string[] {
  const seen = new Set<string>()
  const fields: string[] = []
  for (const row of sample) {
    for (const key of Object.keys(row)) {
      if (!SAFE_FIELD.test(key) || seen.has(key)) continue
      seen.add(key)
      fields.push(key)
    }
  }
  return fields
}

export function disclosureData(input: {
  source: SourceKey
  attachments: readonly Attachment[]
  contextPreview?: Preview | null
  priorPreview?: Preview | null
}): DisclosureData {
  const context = input.contextPreview ?? null
  const prior = input.priorPreview ?? null
  return {
    source: input.source,
    csv: input.attachments.filter(item => item.kind === 'csv').map(csvAttachmentSummary),
    noteCount: input.attachments.filter(item => item.kind === 'note').length,
    contextFields: context ? sampleFields(context.sample) : [],
    contextRows: context ? context.rows : null,
    prior: prior ? { name: prior.name, version: prior.version, days: prior.days, symbols: prior.symbols, rows: prior.rows } : null,
  }
}

// ---------------------------------------------------------------------------
// Generate payload and receipts

export interface GenerateInput {
  meta: ProductionMeta
  revision: number
  mode: RunMode
  release: string
  source: SourceKey
  message: string
  attachments: readonly Attachment[]
  choice: ModelChoice
  prior: string
  confirmCalls: boolean
}

export function buildGeneratePayload(input: GenerateInput): GeneratePayload {
  return {
    run_id: input.meta.run_id,
    revision: input.revision,
    mode: input.mode,
    release: input.release,
    source: input.source,
    message: input.message.trim(),
    files: buildFilesPayload(input.source, input.attachments),
    model: {
      provider: input.choice.provider,
      mode: input.choice.mode,
      model: input.choice.model,
      effort: input.choice.effort,
      revision: input.choice.revision,
    },
    confirm_calls: input.choice.local ? false : input.confirmCalls === true,
    prior: input.prior || '',
  }
}

export function commandBytes(payload: object, action = 'generate'): number {
  return utf8Bytes(JSON.stringify({
    action,
    payload,
    command_id: '00000000-0000-4000-8000-000000000000',
  }))
}

export function commandFits(payload: object, action = 'generate'): boolean {
  return commandBytes(payload, action) <= ATTACHMENT_LIMITS.maxCommandBytes
}

function parseCounts(raw: unknown): PreviewCounts | null {
  if (!isRecord(raw)) return null
  if (!isCount(raw.days) || !isCount(raw.symbols) || !isCount(raw.rows)) return null
  return { days: raw.days, symbols: raw.symbols, rows: raw.rows }
}

function parsePreviewFile(raw: unknown): PreviewFile | null {
  if (!isRecord(raw)) return null
  if (!isString(raw.name) || raw.name === '' || !isString(raw.sha256) || !isCount(raw.bytes)) return null
  return { name: raw.name, sha256: raw.sha256, bytes: raw.bytes }
}

function parseSample(raw: unknown): Record<string, string | number | null>[] | null {
  if (!Array.isArray(raw)) return null
  const rows: Record<string, string | number | null>[] = []
  for (const item of raw) {
    if (!isRecord(item)) return null
    const row: Record<string, string | number | null> = {}
    for (const [key, value] of Object.entries(item)) {
      if (value === null || typeof value === 'string') row[key] = value
      else if (typeof value === 'number' && Number.isFinite(value)) row[key] = value
      else return null
    }
    rows.push(row)
  }
  return rows
}

export function parsePreview(raw: unknown): Preview | null {
  if (!isRecord(raw)) return null
  const draftId = raw.draft_id
  const digest = raw.digest
  const name = raw.name
  const version = raw.version
  const releaseSha = raw.release_sha256
  const parent = raw.parent
  const script = raw.script
  const previousScript = raw.previous_script
  const moduleName = raw.module
  const source = raw.source
  const days = raw.days
  const symbols = raw.symbols
  const rows = raw.rows
  if (!isString(draftId) || draftId === '' || !isString(digest) || !isString(name) || !isString(version)
    || !isString(releaseSha) || !isString(parent) || !isString(script) || !isString(previousScript)
    || !isString(moduleName) || !isString(source)) return null
  if (!isCount(days) || !isCount(symbols) || !isCount(rows)) return null
  let previous: PreviewCounts | null = null
  if (raw.previous !== null) {
    previous = parseCounts(raw.previous)
    if (!previous) return null
  }
  const sample = parseSample(raw.sample)
  if (!sample) return null
  if (!Array.isArray(raw.files)) return null
  const files: PreviewFile[] = []
  for (const item of raw.files) {
    const file = parsePreviewFile(item)
    if (!file) return null
    files.push(file)
  }
  if (!Array.isArray(raw.checks)) return null
  const checks: string[] = []
  for (const item of raw.checks) {
    if (!isString(item)) return null
    checks.push(item)
  }
  let warnings: string[] | undefined
  if (raw.warnings !== undefined) {
    if (!Array.isArray(raw.warnings)) return null
    warnings = []
    for (const item of raw.warnings) {
      if (!isString(item)) return null
      warnings.push(item)
    }
  }
  return {
    draft_id: draftId,
    digest,
    name,
    version,
    release_sha256: releaseSha,
    parent,
    days,
    symbols,
    rows,
    previous,
    sample,
    script,
    previous_script: previousScript,
    module: moduleName,
    files,
    checks,
    source,
    ...(raw.independent === true ? { independent: true } : {}),
    ...(warnings !== undefined ? { warnings } : {}),
  }
}

type PreviewScope = Partial<Pick<Preview, 'source' | 'independent'>>
export function requiredChecks(preview: PreviewScope): readonly string[] {
  return preview.independent || preview.source === 'auto'
    ? PREVIEW_CHECK_CODES.map(c => c === 'window' ? 'independent' : c) : PREVIEW_CHECK_CODES
}
export function previewAllChecksPassed(preview: Pick<Preview, 'checks'> & PreviewScope): boolean {
  return requiredChecks(preview).every(code => preview.checks.includes(code))
}

export function warningPair(code: string): readonly [string, string] {
  return Object.hasOwn(WARNING_TEXT, code) ? WARNING_TEXT[code] : [code, code]
}
export function previewWarningCodes(preview: Pick<Preview, 'warnings'>): string[] {
  const seen = new Set<string>()
  const codes: string[] = []
  for (const code of preview.warnings ?? []) {
    if (seen.has(code)) continue
    seen.add(code)
    codes.push(code)
  }
  return codes
}

export function parseGenerateResult(raw: unknown): GenerateResult | null {
  if (!isRecord(raw) || raw.ok !== true) return null
  const status = raw.status
  if (status === 'source_ready' && raw.answer === 'SOURCE_READY' && isRecord(raw.preview)) {
    const plan = parseSourcePlan(raw.preview)
    const { draft_id, digest } = raw.preview
    if (!plan || !isPin(draft_id) || !isPin(digest)) return null
    return { ok: true, status, answer: raw.answer, sourceDraft: { ...plan, draft_id, digest } }
  }
  if (status !== 'ready' && status !== 'clarify' && status !== 'cancelled') return null
  if (!isString(raw.answer)) return null
  if (status === 'ready') {
    const preview = parsePreview(raw.preview)
    if (!preview) return null
    return { ok: true, status, answer: raw.answer, preview }
  }
  return { ok: true, status, answer: raw.answer }
}

export function parseSaveResult(raw: unknown): SaveResult | null {
  if (!isRecord(raw) || raw.ok !== true || !isRecord(raw.release)) return null
  const release = raw.release
  if (!isString(release.name) || !isString(release.kind) || !isString(release.version) || !isString(release.release_sha256)) return null
  if (!Array.isArray(release.tables) || !release.tables.every(item => isString(item))) return null
  if (!isCount(raw.revision)) return null
  return {
    ok: true,
    release: {
      name: release.name,
      kind: release.kind,
      version: release.version,
      release_sha256: release.release_sha256,
      tables: [...release.tables],
    },
    revision: raw.revision,
  }
}

export type { SuggestionItem }
