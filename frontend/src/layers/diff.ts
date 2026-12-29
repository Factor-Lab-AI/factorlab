// Localized differences and complete draft facts for the L2-L5 preview card.
// Calls t() at render time so switching locale recomputes the strings.
import { t } from '../studio/i18n'
import type {
  AssistantMeta,
  AssistantPreview,
  DiffRow,
  LayerCode,
  PreviewFact,
  ResearchAssistantConfig,
} from './types'
import type { StartPayload } from '../books/types'

function researchInitial(meta: AssistantMeta): ResearchAssistantConfig {
  return meta.initial as ResearchAssistantConfig
}

function researchConfig(preview: AssistantPreview): ResearchAssistantConfig {
  return preview.config as ResearchAssistantConfig
}

function l5Initial(meta: AssistantMeta): StartPayload {
  return meta.initial as StartPayload
}

function l5Config(preview: AssistantPreview): StartPayload {
  return preview.config as StartPayload
}

function sameList(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((item, index) => item === b[index])
}

function modeLabel(mode: string): string {
  if (mode === 'replay') return t('历史回放', 'Replay')
  if (mode === 'daily') return t('每日模拟', 'Daily simulation')
  return mode
}

function symbolsText(symbols: readonly string[]): string {
  return symbols.length === 0 ? '—' : symbols.join(', ')
}

function numberRow(key: string, label: string, before: number, after: number): DiffRow {
  return { key, label, before: String(before), after: String(after), changed: before !== after }
}

function paramChanged(
  before: Record<string, unknown>,
  after: Record<string, unknown>,
  key: string,
): boolean {
  const beforeFixed = Object.hasOwn(before, key)
  const afterFixed = Object.hasOwn(after, key)
  return beforeFixed !== afterFixed || (beforeFixed && afterFixed && before[key] !== after[key])
}

function researchRows(meta: AssistantMeta, preview: AssistantPreview): DiffRow[] {
  const initial = researchInitial(meta)
  const config = researchConfig(preview)
  const initialParams = initial.params
  const configParams = config.params
  const rows: DiffRow[] = [{
    key: 'name',
    label: t('名称', 'Name'),
    before: initial.name,
    after: config.name,
    changed: initial.name !== config.name,
  }]
  rows.push({
    key: 'plugin',
    label: t('插件', 'Plugin'),
    before: initialParams.plugin === undefined ? '' : String(initialParams.plugin),
    after: configParams.plugin === undefined ? '' : String(configParams.plugin),
    changed: initialParams.plugin !== configParams.plugin,
  })
  const paramKeys: string[] = []
  for (const key of Object.keys(initialParams)) {
    if (key !== 'plugin') paramKeys.push(key)
  }
  for (const key of Object.keys(configParams)) {
    if (key !== 'plugin' && !paramKeys.includes(key)) paramKeys.push(key)
  }
  for (const key of paramKeys) {
    const beforeFixed = Object.hasOwn(initialParams, key)
    const afterFixed = Object.hasOwn(configParams, key)
    rows.push({
      key: `param.${key}`,
      label: t(`参数 ${key}`, `Parameter ${key}`),
      before: beforeFixed ? String(initialParams[key]) : t('搜索', 'Search'),
      after: afterFixed ? String(configParams[key]) : t('搜索', 'Search'),
      changed: paramChanged(initialParams, configParams, key),
    })
  }
  rows.push(numberRow('budget', t('预算', 'Budget'), initial.budget, config.budget))
  rows.push(numberRow('generations', t('最大代数', 'Max generations'), initial.generations, config.generations))
  rows.push(numberRow('iterations', t('每代轮数', 'Iterations per generation'), initial.iterations, config.iterations))
  rows.push(numberRow('candidates', t('每轮候选', 'Candidates per iteration'), initial.candidates, config.candidates))
  rows.push(numberRow('seed', t('随机种子', 'Random seed'), initial.seed, config.seed))
  rows.push(numberRow('patience', t('耐心代数', 'Patience generations'), initial.patience, config.patience))
  rows.push(numberRow('min_delta', t('最小改善量', 'Minimum improvement'), initial.min_delta, config.min_delta))
  return rows
}

function l5Rows(meta: AssistantMeta, preview: AssistantPreview): DiffRow[] {
  const initial = l5Initial(meta)
  const config = l5Config(preview)
  return [
    {
      key: 'name',
      label: t('名称', 'Name'),
      before: initial.name,
      after: config.name,
      changed: initial.name !== config.name,
    },
    {
      key: 'mode',
      label: t('模式', 'Mode'),
      before: modeLabel(initial.mode),
      after: modeLabel(config.mode),
      changed: initial.mode !== config.mode,
    },
    {
      key: 'start',
      label: t('开始日期', 'Start date'),
      before: initial.start,
      after: config.start,
      changed: initial.start !== config.start,
    },
    {
      key: 'end_excl',
      label: t('结束日期（不含）', 'End date (exclusive)'),
      before: initial.end_excl,
      after: config.end_excl,
      changed: initial.end_excl !== config.end_excl,
    },
    {
      key: 'symbols',
      label: t('标的', 'Symbols'),
      before: symbolsText(initial.symbols),
      after: symbolsText(config.symbols),
      changed: !sameList(initial.symbols, config.symbols),
    },
    {
      key: 'benchmark',
      label: t('固定基准', 'Fixed benchmark'),
      before: initial.benchmark,
      after: config.benchmark,
      changed: initial.benchmark !== config.benchmark,
    },
    {
      key: 'initial_cash',
      label: t('初始资金', 'Initial cash'),
      before: String(initial.initial_cash),
      after: String(config.initial_cash),
      changed: initial.initial_cash !== config.initial_cash,
    },
    {
      key: 'fee_bps',
      label: t('费率', 'Fee'),
      before: `${initial.fee_bps} bp`,
      after: `${config.fee_bps} bp`,
      changed: initial.fee_bps !== config.fee_bps,
    },
    {
      key: 'slippage_bps',
      label: t('滑点', 'Slippage'),
      before: `${initial.slippage_bps} bp`,
      after: `${config.slippage_bps} bp`,
      changed: initial.slippage_bps !== config.slippage_bps,
    },
    {
      key: 'strategy',
      label: t('策略', 'Strategy'),
      before: initial.strategy,
      after: config.strategy,
      changed: initial.strategy !== config.strategy,
    },
    {
      key: 'strategy_sha',
      label: t('策略摘要', 'Strategy digest'),
      before: initial.strategy_sha,
      after: config.strategy_sha,
      changed: initial.strategy_sha !== config.strategy_sha,
    },
  ]
}

export function diffRows(layer: LayerCode, meta: AssistantMeta, preview: AssistantPreview): DiffRow[] {
  return layer === 'L5' ? l5Rows(meta, preview) : researchRows(meta, preview)
}

function researchFacts(meta: AssistantMeta, preview: AssistantPreview): PreviewFact[] {
  const initial = researchInitial(meta)
  const config = researchConfig(preview)
  const initialPluginId = typeof initial.params.plugin === 'string' ? initial.params.plugin : ''
  const pluginId = typeof config.params.plugin === 'string' ? config.params.plugin : ''
  const plugin = meta.catalog.find(item => item.id === pluginId)
  const facts: PreviewFact[] = [{
    key: 'plugin',
    label: t('插件', 'Plugin'),
    value: plugin ? `${plugin.id} · ${plugin.version}` : pluginId,
    changed: pluginId !== initialPluginId,
  }]
  if (plugin) {
    for (const key of Object.keys(plugin.choices)) {
      const afterFixed = Object.hasOwn(config.params, key)
      facts.push({
        key: `param.${key}`,
        label: t(`参数 ${key}`, `Parameter ${key}`),
        value: afterFixed ? `${t('固定', 'Fixed')} ${String(config.params[key])}` : t('搜索', 'Search'),
        changed: paramChanged(initial.params, config.params, key),
      })
    }
  }
  const planLimit = config.generations * config.iterations * config.candidates
  const initialPlanLimit = initial.generations * initial.iterations * initial.candidates
  const effectiveTrials = preview.trials ?? planLimit
  const baselineTrials = Math.min(initialPlanLimit, initial.budget)
  facts.push({
    key: 'budget',
    label: t('预算', 'Budget'),
    value: String(config.budget),
    changed: config.budget !== initial.budget,
  })
  facts.push({
    key: 'trials',
    label: t('试验上限', 'Effective trials'),
    value: String(effectiveTrials),
    changed: effectiveTrials !== baselineTrials,
  })
  facts.push({
    key: 'plan',
    label: t('计划', 'Plan'),
    value: `${config.generations} × ${config.iterations} × ${config.candidates}`,
    changed: config.generations !== initial.generations
      || config.iterations !== initial.iterations
      || config.candidates !== initial.candidates,
  })
  facts.push({
    key: 'seed',
    label: t('随机种子', 'Random seed'),
    value: String(config.seed),
    changed: config.seed !== initial.seed,
  })
  facts.push({
    key: 'patience',
    label: t('耐心代数', 'Patience generations'),
    value: String(config.patience),
    changed: config.patience !== initial.patience,
  })
  facts.push({
    key: 'min_delta',
    label: t('最小改善量', 'Minimum improvement'),
    value: String(config.min_delta),
    changed: config.min_delta !== initial.min_delta,
  })
  return facts
}

function l5Facts(meta: AssistantMeta, preview: AssistantPreview): PreviewFact[] {
  const initial = l5Initial(meta)
  const config = l5Config(preview)
  return [
    {
      key: 'strategy',
      label: t('策略', 'Strategy'),
      value: config.strategy,
      changed: config.strategy !== initial.strategy,
    },
    {
      key: 'strategy_sha',
      label: t('策略摘要', 'Strategy digest'),
      value: config.strategy_sha,
      changed: config.strategy_sha !== initial.strategy_sha,
    },
    {
      key: 'benchmark',
      label: t('固定基准', 'Fixed benchmark'),
      value: config.benchmark,
      changed: config.benchmark !== initial.benchmark,
    },
    {
      key: 'mode',
      label: t('模式', 'Mode'),
      value: modeLabel(config.mode),
      changed: config.mode !== initial.mode,
    },
    {
      key: 'window',
      label: t('区间', 'Range'),
      value: `${config.start} → ${config.end_excl}`,
      changed: config.start !== initial.start || config.end_excl !== initial.end_excl,
    },
    {
      key: 'symbols',
      label: t('标的', 'Symbols'),
      value: symbolsText(config.symbols),
      changed: !sameList(config.symbols, initial.symbols),
    },
    {
      key: 'initial_cash',
      label: t('初始资金', 'Initial cash'),
      value: String(config.initial_cash),
      changed: config.initial_cash !== initial.initial_cash,
    },
    {
      key: 'fee_bps',
      label: t('费率', 'Fee'),
      value: `${config.fee_bps} bp`,
      changed: config.fee_bps !== initial.fee_bps,
    },
    {
      key: 'slippage_bps',
      label: t('滑点', 'Slippage'),
      value: `${config.slippage_bps} bp`,
      changed: config.slippage_bps !== initial.slippage_bps,
    },
    {
      key: 'frequency',
      label: t('频率', 'Frequency'),
      value: config.frequency,
      changed: config.frequency !== initial.frequency,
    },
  ]
}

export function previewFacts(layer: LayerCode, meta: AssistantMeta, preview: AssistantPreview): PreviewFact[] {
  return layer === 'L5' ? l5Facts(meta, preview) : researchFacts(meta, preview)
}
