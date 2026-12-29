import type {
  Dataset,
  Handoff,
  JobConfig,
  JobState,
  JsonObjectResult,
  Layer,
  Plugin,
  ScorePoint,
  ScoreSeries,
  StateTone,
  Trial,
  ValidationContext,
} from './types'
import { normalizeDesignConfig, validateDesign } from './wizard/design'
import { t } from '../studio/i18n'

export const LAYERS: Layer[] = ['L2', 'L3', 'L4']
export const DATASETS: Dataset[] = ['project']

export const STATE_LABELS: Record<JobState, string> = {
  queued: '已排队',
  running: '运行中',
  waiting: '等待交接',
  paused: '已暂停',
  stopped: '已停止',
  completed: '已完成',
  failed: '失败',
}

const STATE_LABELS_EN: Record<JobState, string> = {
  queued: 'Queued',
  running: 'Running',
  waiting: 'Awaiting handoff',
  paused: 'Paused',
  stopped: 'Stopped',
  completed: 'Completed',
  failed: 'Failed',
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function deepClone<T>(value: T): T {
  if (Array.isArray(value)) {
    return value.map((item) => deepClone(item)) as unknown as T
  }
  if (isPlainObject(value)) {
    const out: Record<string, unknown> = {}
    for (const [key, item] of Object.entries(value)) {
      Object.defineProperty(out, key, {
        value: deepClone(item),
        enumerable: true,
        writable: true,
        configurable: true,
      })
    }
    return out as T
  }
  return value
}

function toFiniteNumber(value: unknown): number | null {
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : null
  }
  if (typeof value === 'string') {
    const trimmed = value.trim()
    if (trimmed === '') return null
    const parsed = Number(trimmed)
    return Number.isFinite(parsed) ? parsed : null
  }
  return null
}

function normalizeInt(value: unknown, min: number, fallback: number): number {
  const n = toFiniteNumber(value)
  return n !== null && Number.isInteger(n) && n >= min ? n : fallback
}

function isStrictInt(value: unknown, min: number): boolean {
  return typeof value === 'number' && Number.isInteger(value) && value >= min
}

export function defaultConfig(): JobConfig {
  return {
    name: '',
    layer: 'L2',
    dataset: 'project',
    generations: 1,
    iterations: 1,
    candidates: 1,
    patience: 2,
    min_delta: 0.001,
    budget: 1,
    seed: 7,
    profile_id: '',
    params: {},
  }
}

export function normalizeConfig(raw: unknown, fallbackName?: string): JobConfig {
  const defaults = defaultConfig()
  const fallback = typeof fallbackName === 'string' ? fallbackName.trim() : ''
  if (!isPlainObject(raw)) {
    return { ...defaults, name: fallback }
  }

  const rawName = typeof raw.name === 'string' ? raw.name.trim() : ''
  const name = rawName !== '' ? rawName : fallback

  const layer = LAYERS.includes(raw.layer as Layer) ? (raw.layer as Layer) : defaults.layer
  const dataset = DATASETS.includes(raw.dataset as Dataset)
    ? (raw.dataset as Dataset)
    : defaults.dataset

  const minDelta = toFiniteNumber(raw.min_delta)
  const seedRaw = toFiniteNumber(raw.seed)

  const result: JobConfig = {
    name,
    layer,
    dataset,
    generations: normalizeInt(raw.generations, 1, defaults.generations),
    iterations: normalizeInt(raw.iterations, 1, defaults.iterations),
    candidates: normalizeInt(raw.candidates, 1, defaults.candidates),
    patience: normalizeInt(raw.patience, 0, defaults.patience),
    min_delta: minDelta !== null && minDelta >= 0 ? minDelta : defaults.min_delta,
    budget: normalizeInt(raw.budget, 1, defaults.budget),
    seed: seedRaw !== null && Number.isInteger(seedRaw) ? seedRaw : defaults.seed,
    profile_id: typeof raw.profile_id === 'string' ? raw.profile_id.trim() : '',
    params: isPlainObject(raw.params) ? deepClone(raw.params) : {},
  }
  const design = normalizeDesignConfig(raw.design)
  if (design) result.design = design
  return result
}

export function validateConfig(config: JobConfig, ctx: ValidationContext): string[] {
  const errors: string[] = []

  const name = typeof config.name === 'string' ? config.name.trim() : ''
  if (name === '') {
    errors.push(t('任务名称不能为空', 'Research name is required'))
  } else if (name.length > 80) {
    errors.push(t('任务名称不能超过 80 个字符', 'Research name must be at most 80 characters'))
  }

  if (!LAYERS.includes(config.layer)) {
    errors.push(t('层级只能是 L2、L3 或 L4', 'Layer must be L2, L3, or L4'))
  }
  if (!DATASETS.includes(config.dataset)) {
    errors.push(t('只能使用当前项目的发布版本', 'Only the current project release can be used'))
  }
  if ([config.generations, config.iterations, config.candidates, config.budget, config.patience]
      .some(v => v > 10000)) errors.push(t('研究规模不能超过 10000', 'Research size cannot exceed 10000'))

  if (!isStrictInt(config.generations, 1)) {
    errors.push(t('最大代数必须是大于等于 1 的整数', 'Generations must be an integer of at least 1'))
  }
  if (!isStrictInt(config.iterations, 1)) {
    errors.push(t('迭代轮数必须是大于等于 1 的整数', 'Rounds per generation must be an integer of at least 1'))
  }
  if (!isStrictInt(config.candidates, 1)) {
    errors.push(t('每轮候选数必须是大于等于 1 的整数', 'Candidates per round must be an integer of at least 1'))
  }
  if (!isStrictInt(config.budget, 1)) {
    errors.push(t('预算必须是大于等于 1 的整数', 'Budget must be an integer of at least 1'))
  }
  if (!isStrictInt(config.patience, 0)) {
    errors.push(t('耐心代数必须是大于等于 0 的整数', 'Patience must be an integer of at least 0'))
  }
  if (typeof config.seed !== 'number' || !Number.isInteger(config.seed)) {
    errors.push(t('随机种子必须是整数', 'Random seed must be an integer'))
  }
  if (
    typeof config.min_delta !== 'number' ||
    !Number.isFinite(config.min_delta) ||
    config.min_delta < 0
  ) {
    errors.push(t('最小改善量必须是不小于 0 的有限数字', 'Minimum improvement must be a finite number of at least 0'))
  }

  const profileId = typeof config.profile_id === 'string' ? config.profile_id.trim() : ''
  if (config.design) {
    if (profileId !== '') {
      errors.push(t('五角色研究不使用单一交接配置', 'Five-role research does not use a single handoff profile'))
    }
    if (config.design.version !== 2 || config.design.mode !== 'explore') {
      errors.push(t('五角色研究仅支持 explore 模式', 'Five-role research only supports explore mode'))
    }
    errors.push(
      ...validateDesign({
        roles: config.design.roles,
        maxCalls: config.design.max_calls,
        roleLimits: config.design.role_limits,
        hypothesis: config.design.hypothesis,
        profiles: ctx.profiles,
      }),
    )
  } else if (profileId !== '' && ctx.profiles !== null) {
    const profile = Array.isArray(ctx.profiles)
      ? ctx.profiles.find((p) => p.id === profileId)
      : undefined
    if (!profile) {
      errors.push(t('所选配置不存在，请重新选择', 'Selected profile no longer exists; choose another'))
    } else if (profile.mode !== 'manual') {
      errors.push(t('单一交接仅支持人工配置，自动模型请使用五角色研究', 'Single handoff only supports manual profiles; use five-role research for models'))
    }
  }

  errors.push(...validateParams(config, ctx))

  return errors
}

export function candidateCount(plugin: Plugin, params: Record<string, unknown>): number {
  return Object.entries(plugin.choices).reduce(
    (total, [name, choices]) => Object.hasOwn(params, name) ? total : total * choices.length, 1)
}

export function validateParams(config: JobConfig, context: ValidationContext): string[] {
  const plugin = context.options?.catalog[config.layer]?.find(p => p.id === config.params.plugin)
  if (!plugin) return [t('请选择项目中已注册的插件', 'Choose a plugin registered in this project')]
  for (const [key, value] of Object.entries(config.params)) {
    if (key !== 'plugin' && (!Object.hasOwn(plugin.choices, key)
      || !plugin.choices[key].some(v => v === value))) return [t('参数超出项目声明的可选范围', 'Parameter is outside the project-declared choices')]
  }
  const limit = candidateCount(plugin, config.params)
  if (!config.profile_id && trialLimit(config) > limit)
    return [t('计划试验次数超过可选参数组合数，请降低预算或取消固定值', 'Planned trials exceed available parameter combinations; lower the budget or unlock a value')]
  return []
}

export function parseJsonObject(text: string, label: string): JsonObjectResult {
  const trimmed = typeof text === 'string' ? text.trim() : ''
  if (trimmed === '') {
    return { ok: true, value: {} }
  }
  let parsed: unknown
  try {
    parsed = JSON.parse(trimmed)
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err)
    return { ok: false, error: t(`${label}不是合法 JSON：${message}`, `${label} is not valid JSON: ${message}`) }
  }
  if (!isPlainObject(parsed)) {
    return { ok: false, error: t(`${label}必须是 JSON 对象（{...}）`, `${label} must be a JSON object ({...})`) }
  }
  return { ok: true, value: parsed }
}

export function canPause(state: JobState): boolean {
  return ['queued','waiting','running'].includes(state)
}

export function canResume(state: JobState): boolean {
  return state === 'paused'
}

export function canStop(state: JobState): boolean {
  return state === 'queued' || state === 'running' || state === 'waiting' || state === 'paused'
}

export function needsHandoff(state: JobState, handoff: Handoff | null | undefined): boolean {
  return (
    state === 'waiting' &&
    handoff !== null &&
    handoff !== undefined &&
    typeof handoff.handoff_id === 'string' &&
    handoff.handoff_id.trim() !== ''
  )
}

export function stateTone(state: JobState): StateTone {
  switch (state) {
    case 'running':
      return 'ok'
    case 'waiting':
    case 'paused':
      return 'wait'
    case 'queued':
    case 'completed':
      return 'info'
    case 'failed':
      return 'bad'
    case 'stopped':
      return 'neutral'
    default:
      return 'neutral'
  }
}

export function stateLabel(state: JobState | string): string {
  const key = state as JobState
  const zh = STATE_LABELS[key]
  if (zh === undefined) return state
  return t(zh, STATE_LABELS_EN[key])
}

export function trialLimit(config: JobConfig | null | undefined): number {
  if (!config) return 0
  return Math.min(config.budget, config.generations * config.iterations * config.candidates)
}

export function progressPercent(completed: number, total: number): number {
  if (typeof total !== 'number' || !Number.isFinite(total) || total <= 0) return 0
  const done = typeof completed === 'number' && Number.isFinite(completed) ? completed : 0
  const pct = (done / total) * 100
  return Math.min(100, Math.max(0, pct))
}

export function formatScore(score: number | null | undefined): string {
  if (typeof score !== 'number' || !Number.isFinite(score)) return '—'
  return score.toFixed(4)
}

function pad2(n: number): string {
  return String(n).padStart(2, '0')
}

export function formatDateTime(iso: string | null | undefined): string {
  if (iso === null || iso === undefined || iso === '') return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${pad2(
    date.getHours(),
  )}:${pad2(date.getMinutes())}`
}

export function scoreSeries(trials: Trial[]): ScoreSeries {
  const points: ScorePoint[] = []
  const list = Array.isArray(trials) ? trials : []
  for (let index = 0; index < list.length; index += 1) {
    const trial = list[index]
    if (typeof trial?.score !== 'number' || !Number.isFinite(trial.score)) continue
    points.push({
      index,
      score: trial.score,
      label: `${trial.generation}.${trial.iteration}.${trial.candidate}`,
      generation: trial.generation,
      iteration: trial.iteration,
      candidate: trial.candidate,
    })
  }
  if (points.length === 0) {
    return { points: [], min: 0, max: 0, best: null }
  }
  let min = points[0].score
  let max = points[0].score
  for (const point of points) {
    if (point.score < min) min = point.score
    if (point.score > max) max = point.score
  }
  return { points, min, max, best: max }
}

export function configSummary(config: JobConfig | null | undefined): string {
  if (config === null || config === undefined) return ''
  const base = t(
    `${config.layer} · ${config.params.plugin} · ${config.generations}×${
      config.iterations
    }×${config.candidates} · 预算 ${config.budget} · 种子 ${config.seed}`,
    `${config.layer} · ${config.params.plugin} · ${config.generations}×${
      config.iterations
    }×${config.candidates} · Budget ${config.budget} · Seed ${config.seed}`,
  )
  return base + (config.design ? t(' · 五角色研究', ' · Five-role research') : '')
}

let commandSequence = 0

export function newCommandId(prefix = 'ui'): string {
  const p = typeof prefix === 'string' && prefix !== '' ? prefix : 'ui'
  const cryptoObj = (globalThis as { crypto?: { randomUUID?: () => string } }).crypto
  if (cryptoObj && typeof cryptoObj.randomUUID === 'function') {
    return `${p}-${cryptoObj.randomUUID()}`
  }
  commandSequence += 1
  const time = Date.now().toString(36)
  const random = Math.random().toString(36).slice(2, 10)
  return `${p}-${time}-${commandSequence.toString(36)}-${random}`
}

export function trialOrder(trials: Trial[], ranked: boolean) {
  const rows = trials.map((trial, index) => ({trial,index}))
  return ranked
    ? rows.sort((a,b) => (b.trial.score ?? -Infinity) - (a.trial.score ?? -Infinity))
    : rows.reverse()
}
