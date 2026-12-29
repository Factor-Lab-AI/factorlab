// Strict response-shape validation for the L2-L5 assistant wire protocol.
// Pure functions: never mutate inputs, never read inherited prototype keys.
import { MAX_MESSAGE } from '../production/logic'
import type { LocalChannel, ModelSpec } from '../production/types'
import type { Choice, Plugin } from '../research/types'
import type { Plan, StartPayload } from '../books/types'
import type {
  AssistantGenerateResult,
  AssistantMeta,
  AssistantPreview,
  AssistantStartResult,
  LayerCode,
  ResearchAssistantConfig,
} from './types'

export interface AssistantExpectation {
  layer: LayerCode
  source: string
  target: string
}

const HEX64 = /^[0-9a-f]{64}$/
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/

const RESEARCH_KEYS = [
  'name', 'layer', 'dataset', 'generations', 'iterations', 'candidates',
  'patience', 'min_delta', 'budget', 'seed', 'profile_id', 'params',
] as const

const L5_KEYS = [
  'name', 'mode', 'strategy', 'strategy_sha', 'symbols', 'start', 'end_excl',
  'benchmark', 'fee_bps', 'slippage_bps', 'initial_cash', 'frequency',
] as const

const PREVIEW_KEYS = ['draft_id', 'digest', 'config', 'trials'] as const
const GENERATE_KEYS = ['ok', 'status', 'answer', 'preview'] as const

const isPlainObject = (value: unknown): value is Record<string, unknown> => {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return false
  const proto = Object.getPrototypeOf(value)
  return proto === Object.prototype || proto === null
}

const isString = (value: unknown): value is string => typeof value === 'string'
const isNonEmptyString = (value: unknown): value is string => typeof value === 'string' && value !== ''
const isFiniteNumber = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value)
const isInteger = (value: unknown): value is number => typeof value === 'number' && Number.isInteger(value)

function isIntegerInRange(value: unknown, min: number, max: number): value is number {
  return isInteger(value) && value >= min && value <= max
}

function isChoice(value: unknown): value is Choice {
  return typeof value === 'string' || typeof value === 'boolean' || isFiniteNumber(value)
}

function validCost(value: unknown): value is number {
  return isFiniteNumber(value) && value >= 0 && value < 10000
}

function validCash(value: unknown): value is number {
  return isFiniteNumber(value) && value >= 1
}

function onlyKeys(raw: Record<string, unknown>, allowed: readonly string[]): boolean {
  const set = new Set<string>(allowed)
  return Object.keys(raw).every(key => set.has(key))
}

function defineKey(target: Record<string, unknown>, key: string, value: unknown): void {
  Object.defineProperty(target, key, { value, enumerable: true, writable: true, configurable: true })
}

function isCalendarDate(value: unknown): value is string {
  if (typeof value !== 'string' || !DATE_RE.test(value)) return false
  const year = Number(value.slice(0, 4))
  const month = Number(value.slice(5, 7))
  const day = Number(value.slice(8, 10))
  if (month < 1 || month > 12 || day < 1) return false
  const leap = (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0
  const lengths = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
  return day <= lengths[month - 1]
}

function parseLocalChannel(raw: unknown): LocalChannel | null {
  if (!isPlainObject(raw)) return null
  const provider = raw.provider
  const name = raw.name
  const mode = raw.mode
  const installed = raw.installed
  const auth = raw.auth
  const models = raw.models
  const revision = raw.revision
  const description = raw.description
  if (!isNonEmptyString(provider) || !isString(name) || !isString(mode) || typeof installed !== 'boolean'
    || !isString(auth) || !isString(revision) || !isString(description) || !Array.isArray(models)) return null
  const parsedModels: ModelSpec[] = []
  for (const item of models) {
    if (!isPlainObject(item)) return null
    const id = item.id
    const efforts = item.efforts
    if (!isNonEmptyString(id) || !Array.isArray(efforts)) return null
    const copiedEfforts: string[] = []
    for (const effort of efforts) {
      if (!isString(effort)) return null
      copiedEfforts.push(effort)
    }
    parsedModels.push({ id, efforts: copiedEfforts })
  }
  return { provider, name, mode, installed, auth, models: parsedModels, revision, description }
}

function parsePlugin(raw: unknown): Plugin | null {
  if (!isPlainObject(raw)) return null
  const id = raw.id
  const version = raw.version
  const paramsRaw = raw.params
  const choicesRaw = raw.choices
  if (!isNonEmptyString(id) || !isNonEmptyString(version)) return null
  if (!isPlainObject(paramsRaw) || !isPlainObject(choicesRaw)) return null
  const params: Record<string, Choice> = {}
  for (const key of Object.keys(paramsRaw)) {
    const value = paramsRaw[key]
    if (!isChoice(value)) return null
    defineKey(params, key, value)
  }
  const choices: Record<string, Choice[]> = {}
  for (const key of Object.keys(choicesRaw)) {
    const list = choicesRaw[key]
    if (!Array.isArray(list) || list.length === 0) return null
    const copied: Choice[] = []
    for (const item of list) {
      if (!isChoice(item)) return null
      copied.push(item)
    }
    defineKey(choices, key, copied)
  }
  return { id, version, params, choices }
}

function parsePlan(raw: unknown): Plan | null {
  if (!isPlainObject(raw)) return null
  const strategy = raw.strategy
  const strategySha = raw.strategy_sha
  const benchmark = raw.benchmark
  const symbolsRaw = raw.symbols
  const start = raw.start
  const endExcl = raw.end_excl
  const feeBps = raw.fee_bps
  const slippageBps = raw.slippage_bps
  if (!isNonEmptyString(strategy) || !isNonEmptyString(strategySha) || !isNonEmptyString(benchmark)) return null
  if (!Array.isArray(symbolsRaw) || symbolsRaw.length === 0) return null
  const symbols: string[] = []
  for (const symbol of symbolsRaw) {
    if (!isNonEmptyString(symbol)) return null
    symbols.push(symbol)
  }
  if (!isCalendarDate(start) || !isCalendarDate(endExcl) || !(start < endExcl)) return null
  if (!isFiniteNumber(feeBps) || !isFiniteNumber(slippageBps)) return null
  const plan: Plan = {
    strategy,
    strategy_sha: strategySha,
    symbols,
    start,
    end_excl: endExcl,
    benchmark,
    fee_bps: feeBps,
    slippage_bps: slippageBps,
  }
  if (Object.hasOwn(raw, 'initial_cash')) {
    if (!isFiniteNumber(raw.initial_cash)) return null
    plan.initial_cash = raw.initial_cash
  }
  return plan
}

function allowedChoice(plugin: Plugin, key: string, value: unknown): boolean {
  return Object.hasOwn(plugin.choices, key) && plugin.choices[key].some(choice => choice === value)
}

function parseResearchConfig(
  raw: unknown,
  layer: 'L2' | 'L3' | 'L4',
  catalog: Plugin[],
  target: string,
  ready: boolean,
): ResearchAssistantConfig | null {
  if (!isPlainObject(raw)) return null
  if (!onlyKeys(raw, RESEARCH_KEYS)) return null
  const name = raw.name
  if (!isString(name)) return null
  const trimmed = name.trim()
  if (trimmed.length > 80) return null
  if (ready && trimmed.length < 1) return null
  if (raw.layer !== layer || raw.dataset !== 'project' || raw.profile_id !== '') return null
  if (!isIntegerInRange(raw.generations, 1, 10000) || !isIntegerInRange(raw.iterations, 1, 10000)
    || !isIntegerInRange(raw.candidates, 1, 10000) || !isIntegerInRange(raw.budget, 1, 10000)) return null
  if (!isIntegerInRange(raw.patience, 0, 10000)) return null
  if (!isFiniteNumber(raw.min_delta) || raw.min_delta < 0) return null
  if (!isInteger(raw.seed)) return null
  const paramsRaw = raw.params
  if (!isPlainObject(paramsRaw)) return null
  if (!Object.hasOwn(paramsRaw, 'plugin') || !isString(paramsRaw.plugin)) return null
  const pluginId = paramsRaw.plugin
  const params: Record<string, unknown> = {}
  defineKey(params, 'plugin', pluginId)
  if (catalog.length === 0) {
    // Empty catalog is only valid for initial view state; ready drafts are never startable.
    if (ready) return null
    for (const key of Object.keys(paramsRaw)) {
      if (key === 'plugin') continue
      const value = paramsRaw[key]
      if (!isChoice(value)) return null
      defineKey(params, key, value)
    }
  } else {
    const plugin = catalog.find(item => item.id === pluginId)
    if (!plugin || pluginId !== target) return null
    for (const key of Object.keys(paramsRaw)) {
      if (key === 'plugin') continue
      const value = paramsRaw[key]
      if (!allowedChoice(plugin, key, value)) return null
      defineKey(params, key, value)
    }
  }
  return {
    name,
    layer,
    dataset: 'project',
    generations: raw.generations,
    iterations: raw.iterations,
    candidates: raw.candidates,
    patience: raw.patience,
    min_delta: raw.min_delta,
    budget: raw.budget,
    seed: raw.seed,
    profile_id: '',
    params,
  }
}

function parseL5Config(raw: unknown, plans: Plan[], requirePlan: boolean): StartPayload | null {
  if (!isPlainObject(raw)) return null
  if (!onlyKeys(raw, L5_KEYS)) return null
  const name = raw.name
  const mode = raw.mode
  const strategy = raw.strategy
  const strategySha = raw.strategy_sha
  const benchmark = raw.benchmark
  const symbolsRaw = raw.symbols
  const start = raw.start
  const endExcl = raw.end_excl
  const feeBps = raw.fee_bps
  const slippageBps = raw.slippage_bps
  const initialCash = raw.initial_cash
  const frequency = raw.frequency
  if (!isString(name)) return null
  const trimmed = name.trim()
  if (trimmed.length > 80) return null
  if (requirePlan && trimmed.length < 1) return null
  if (mode !== 'replay' && mode !== 'daily') return null
  if (!isString(strategy) || !isString(strategySha) || !isString(benchmark)) return null
  if (frequency !== '1d') return null
  if (!Array.isArray(symbolsRaw)) return null
  const symbols: string[] = []
  for (const symbol of symbolsRaw) {
    if (!isNonEmptyString(symbol)) return null
    symbols.push(symbol)
  }
  if (!isCalendarDate(start) || !isCalendarDate(endExcl) || !(start < endExcl)) return null
  if (!validCost(feeBps) || !validCost(slippageBps) || !validCash(initialCash)) return null
  if (plans.length === 0) {
    if (requirePlan) return null
  } else {
    const plan = plans.find(item =>
      item.strategy === strategy && item.strategy_sha === strategySha && item.benchmark === benchmark)
    if (!plan) return null
    if (symbols.length === 0) return null
    if (!symbols.every(symbol => plan.symbols.includes(symbol))) return null
    if (!(plan.start <= start && start < endExcl && endExcl <= plan.end_excl)) return null
  }
  return {
    name,
    mode,
    strategy,
    strategy_sha: strategySha,
    symbols,
    start,
    end_excl: endExcl,
    benchmark,
    fee_bps: feeBps,
    slippage_bps: slippageBps,
    initial_cash: initialCash,
    frequency: '1d',
  }
}

export function parseAssistantMeta(raw: unknown, expected: AssistantExpectation): AssistantMeta | null {
  if (!isPlainObject(raw)) return null
  const runId = raw.run_id
  const layer = raw.layer
  const source = raw.source
  const sourceName = raw.source_name
  const target = raw.target
  const binding = raw.binding
  const skill = raw.skill
  const callsEnabled = raw.calls_enabled
  const local = raw.local
  const initial = raw.initial
  const catalogRaw = raw.catalog
  const plansRaw = raw.plans
  if (!isNonEmptyString(runId)) return null
  if (layer !== expected.layer) return null
  if (source !== expected.source) return null
  const resolvedLayer: LayerCode = expected.layer
  const resolvedSource: string = expected.source
  if (!isString(sourceName) || !isString(target)) return null
  if (!isString(binding) || !HEX64.test(binding)) return null
  if (!isPlainObject(skill) || !isNonEmptyString(skill.name) || !isString(skill.sha256) || !HEX64.test(skill.sha256)) {
    return null
  }
  if (typeof callsEnabled !== 'boolean') return null
  const parsedLocal = parseLocalChannel(local)
  if (!parsedLocal) return null
  if (!Array.isArray(catalogRaw) || !Array.isArray(plansRaw)) return null
  const catalog: Plugin[] = []
  const pluginIds = new Set<string>()
  for (const item of catalogRaw) {
    const parsed = parsePlugin(item)
    if (!parsed || pluginIds.has(parsed.id)) return null
    pluginIds.add(parsed.id)
    catalog.push(parsed)
  }
  const plans: Plan[] = []
  for (const item of plansRaw) {
    const parsed = parsePlan(item)
    if (!parsed) return null
    plans.push(parsed)
  }
  const isL5 = resolvedLayer === 'L5'
  if (expected.target !== '') {
    if (target !== expected.target) return null
  } else if (isL5) {
    if (plans.length > 0) {
      if (target === '' || !plans.some(plan => plan.strategy === target)) return null
    } else if (target !== '') {
      return null
    }
  } else if (catalog.length > 0) {
    if (target === '' || !catalog.some(plugin => plugin.id === target)) return null
  } else if (target !== '') {
    return null
  }
  let parsedInitial: AssistantMeta['initial']
  if (isL5) {
    const config = parseL5Config(initial, plans, false)
    if (!config) return null
    parsedInitial = config
  } else {
    const config = parseResearchConfig(initial, resolvedLayer as 'L2' | 'L3' | 'L4', catalog, target, false)
    if (!config) return null
    parsedInitial = config
  }
  return {
    run_id: runId,
    layer: resolvedLayer,
    source: resolvedSource,
    source_name: sourceName,
    target,
    binding,
    skill: { name: skill.name, sha256: skill.sha256 },
    local: parsedLocal,
    calls_enabled: callsEnabled,
    initial: parsedInitial,
    catalog,
    plans,
  }
}

function parseAssistantPreview(raw: unknown, meta: AssistantMeta): AssistantPreview | null {
  if (!isPlainObject(raw)) return null
  if (!onlyKeys(raw, PREVIEW_KEYS)) return null
  const draftId = raw.draft_id
  const digest = raw.digest
  const configRaw = raw.config
  const trials = raw.trials
  if (!isNonEmptyString(draftId) || !isNonEmptyString(digest)) return null
  if (meta.layer === 'L5') {
    if (trials !== null) return null
    const config = parseL5Config(configRaw, meta.plans, true)
    if (!config) return null
    return { draft_id: draftId, digest, config, trials: null }
  }
  if (!isIntegerInRange(trials, 1, 10000)) return null
  const config = parseResearchConfig(configRaw, meta.layer as 'L2' | 'L3' | 'L4', meta.catalog, meta.target, true)
  if (!config) return null
  if (trials > config.budget) return null
  return { draft_id: draftId, digest, config, trials }
}

export function parseGenerateResult(raw: unknown, meta: AssistantMeta): AssistantGenerateResult | null {
  if (!isPlainObject(raw)) return null
  if (!onlyKeys(raw, GENERATE_KEYS)) return null
  if (raw.ok !== true) return null
  const status = raw.status
  if (status !== 'ready' && status !== 'clarify' && status !== 'cancelled') return null
  const answer = raw.answer
  if (!isString(answer)) return null
  const hasPreview = Object.hasOwn(raw, 'preview')
  if (status === 'ready') {
    if (answer.trim() === '') return null
    if (!hasPreview) return null
    const preview = parseAssistantPreview(raw.preview, meta)
    if (!preview) return null
    return { ok: true, status, answer, preview }
  }
  if (hasPreview) return null
  if (status === 'clarify') {
    if (answer.trim() === '') return null
    return { ok: true, status, answer }
  }
  if (answer !== '') return null
  return { ok: true, status, answer: '' }
}

export function parseStartResult(raw: unknown, layer: LayerCode): AssistantStartResult | null {
  if (!isPlainObject(raw) || raw.ok !== true) return null
  if (layer === 'L5') {
    if (!isNonEmptyString(raw.account_id)) return null
    return { ok: true, account_id: raw.account_id }
  }
  if (!isNonEmptyString(raw.run_id)) return null
  return { ok: true, run_id: raw.run_id }
}

export function validateAssistantName(name: unknown): boolean {
  if (!isString(name)) return false
  const length = name.trim().length
  return length >= 1 && length <= 80
}

export function validateAssistantMessage(text: unknown): boolean {
  if (!isString(text)) return false
  const length = text.trim().length
  return length >= 1 && length <= MAX_MESSAGE
}
