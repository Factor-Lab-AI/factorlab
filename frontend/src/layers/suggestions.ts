// Deterministic, localized example prompts derived only from metadata and initial config.
import { t } from '../studio/i18n'
import type { AssistantMeta, LayerCode, ResearchAssistantConfig, SuggestionItem } from './types'
import type { Plugin } from '../research/types'

function item(id: string, text: string): SuggestionItem {
  return { id, label: text, prompt: text }
}

function commonItems(): SuggestionItem[] {
  return [
    item('use-current', t('使用当前配置', 'Use current settings')),
    item('restore', t('恢复原配置', 'Restore original settings')),
  ]
}

const TOP_LEVEL_FIELDS = new Set([
  'name', 'layer', 'dataset', 'generations', 'iterations', 'candidates',
  'patience', 'min_delta', 'budget', 'seed', 'profile_id', 'params', 'plugin', 'design',
])

function paramAssignment(key: string, value: string): string {
  return TOP_LEVEL_FIELDS.has(key) ? `params.${key}=${value}` : `${key}=${value}`
}

function choiceEntries(plugin: Plugin): Array<[string, unknown]> {
  const choices = (plugin as unknown as { choices?: unknown }).choices
  if (choices === null || typeof choices !== 'object' || Array.isArray(choices)) return []
  const raw = choices as Record<string, unknown>
  return Object.keys(raw).map(key => [key, raw[key]] as [string, unknown])
}

function usableChoiceEntries(plugin: Plugin): Array<[string, unknown[]]> {
  const usable: Array<[string, unknown[]]> = []
  for (const [key, value] of choiceEntries(plugin)) {
    if (Array.isArray(value) && value.length > 0) usable.push([key, value])
  }
  return usable
}

function combinationCount(plugin: Plugin): number {
  const entries = choiceEntries(plugin)
  if (entries.length === 0) return 0
  let total = 1
  for (const [, value] of entries) {
    if (!Array.isArray(value) || value.length === 0) return 0
    total *= value.length
  }
  return total
}

function researchItems(meta: AssistantMeta): SuggestionItem[] {
  const items = commonItems()
  const initial = meta.initial as ResearchAssistantConfig
  const initialPlugin = typeof initial.params.plugin === 'string' ? initial.params.plugin : ''
  const plugin: Plugin | undefined = meta.catalog.find(entry => entry.id === meta.target)
    ?? meta.catalog.find(entry => entry.id === initialPlugin)
  if (plugin) {
    const keys = usableChoiceEntries(plugin).slice(0, 2)
    keys.forEach(([key, choices], index) => {
      items.push(item(`param-${key}`, paramAssignment(key, String(choices[0]))))
      if (index === 0) items.push(item(`param-${key}-auto`, paramAssignment(key, 'auto')))
    })
  }
  items.push(item('seed', t('种子设为 42', 'seed=42')))
  if (plugin && combinationCount(plugin) >= 2) {
    items.push(item('search-trials', t('搜索 2 组', 'Search 2 trials')))
  }
  items.push(item('budget', 'budget=2'))
  return items
}

function validCash(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 1
}

function validCost(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value < 10000
}

function nonEmptyString(value: unknown): value is string {
  return typeof value === 'string' && value !== ''
}

function stringList(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  return value.filter((entry): entry is string => nonEmptyString(entry))
}

function l5Items(meta: AssistantMeta): SuggestionItem[] {
  const items = commonItems()
  const plan = meta.plans.find(entry => entry.strategy === meta.target) ?? meta.plans[0]
  if (!plan) return items
  const initial = meta.initial as unknown as Record<string, unknown>
  const frozen = plan as unknown as Record<string, unknown>
  const initialCash = initial.initial_cash
  const planCash = frozen.initial_cash
  const cash: number | null = validCash(initialCash) ? initialCash : validCash(planCash) ? planCash : null
  const initialFee = initial.fee_bps
  const planFee = frozen.fee_bps
  const fee: number | null = validCost(initialFee) ? initialFee : validCost(planFee) ? planFee : null
  const initialSlip = initial.slippage_bps
  const planSlip = frozen.slippage_bps
  const slip: number | null = validCost(initialSlip) ? initialSlip : validCost(planSlip) ? planSlip : null
  const initialSymbols = stringList(initial.symbols)
  const symbols = initialSymbols.length > 0 ? initialSymbols : stringList(frozen.symbols)
  const initialStart = initial.start
  const planStart = frozen.start
  const start = nonEmptyString(initialStart) ? initialStart : nonEmptyString(planStart) ? planStart : ''
  const initialEnd = initial.end_excl
  const planEnd = frozen.end_excl
  const endExcl = nonEmptyString(initialEnd) ? initialEnd : nonEmptyString(planEnd) ? planEnd : ''
  items.push(item('mode-replay', t('历史回放', 'mode=replay')))
  items.push(item('mode-daily', t('每日模拟', 'mode=daily')))
  if (cash !== null) items.push(item('cash', t(`初始资金 ${cash}`, `initial_cash=${cash}`)))
  if (fee !== null && slip !== null) {
    items.push(item('costs', t(`费率 ${fee} bp，滑点 ${slip} bp`, `fee_bps=${fee}, slippage_bps=${slip}`)))
  }
  if (symbols.length > 0) items.push(item('symbols', `symbols=${symbols.join(',')}`))
  if (start !== '' && endExcl !== '') items.push(item('window', `start=${start}, end_excl=${endExcl}`))
  return items
}

export function suggestionItems(layer: LayerCode, meta: AssistantMeta): SuggestionItem[] {
  return layer === 'L5' ? l5Items(meta) : researchItems(meta)
}
