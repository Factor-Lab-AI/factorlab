// Structured scope shown in the real-model confirmation dialog.
// Mirrors the filtered payload: this round's text, current effective config (without names)
// and the layer's allow-listed fields. Never includes project ids, user names, ledgers,
// raw rows, source, paths, prior text, role teams, strategy paths or strategy digests.

import { t } from '../studio/i18n'
import type { AssistantInitial, AssistantMeta, ResearchAssistantConfig, StartPayload } from './types'

export interface DisclosureField {
  key: string
  label: string
  value: string
}

export function disclosureFields(meta: AssistantMeta, current?: AssistantInitial): DisclosureField[] {
  const config = current ?? meta.initial
  if (meta.layer === 'L5') {
    const initial = config as StartPayload
    const plan = meta.plans.find(item => item.strategy === initial.strategy && item.strategy_sha === initial.strategy_sha)
      ?? meta.plans.find(item => item.strategy === meta.target)
      ?? meta.plans[0]
    const start = typeof initial.start === 'string' ? initial.start : ''
    const end = typeof initial.end_excl === 'string' ? initial.end_excl : ''
    const symbols = Array.isArray(initial.symbols) ? initial.symbols.join(', ') : ''
    const fields: DisclosureField[] = [
      {
        key: 'mode',
        label: t('运行方式', 'Mode'),
        value: initial.mode === 'daily' ? t('每日模拟', 'Daily simulation') : t('历史回放', 'Replay'),
      },
      { key: 'window', label: t('模拟区间', 'Simulation window'), value: `${start || '—'} → ${end || '—'}` },
      { key: 'symbols', label: t('标的', 'Symbols'), value: symbols || '—' },
      { key: 'initial_cash', label: t('初始资金', 'Initial cash'), value: String(initial.initial_cash) },
      { key: 'fee_bps', label: t('费率', 'Fee'), value: `${initial.fee_bps} bp` },
      { key: 'slippage_bps', label: t('滑点', 'Slippage'), value: `${initial.slippage_bps} bp` },
      { key: 'benchmark', label: t('固定基准', 'Fixed benchmark'), value: initial.benchmark || '—' },
    ]
    if (plan) {
      fields.push(
        { key: 'plan_symbols', label: t('计划可选标的', 'Plan symbols'), value: plan.symbols.join(', ') || '—' },
        {
          key: 'plan_window',
          label: t('计划可选区间', 'Plan window'),
          value: `${plan.start || '—'} → ${plan.end_excl || '—'}`,
        },
      )
    }
    return fields
  }
  const initial = config as ResearchAssistantConfig
  const pluginId = typeof initial.params?.plugin === 'string' ? initial.params.plugin : ''
  const plugin = meta.catalog.find(item => item.id === meta.target)
    ?? meta.catalog.find(item => item.id === pluginId)
    ?? null
  const fields: DisclosureField[] = [
    {
      key: 'plugin',
      label: t('研究插件', 'Research plugin'),
      value: plugin ? `${plugin.id} · ${plugin.version}` : '—',
    },
  ]
  if (plugin) {
    for (const [key, choices] of Object.entries(plugin.choices)) {
      fields.push({ key: `param.${key}`, label: key, value: choices.map(String).join(' / ') })
    }
  }
  const fixed = Object.entries(initial.params ?? {}).filter(([key]) => key !== 'plugin')
  fields.push(
    {
      key: 'params',
      label: t('当前固定参数', 'Current fixed parameters'),
      value: fixed.length
        ? fixed.map(([key, value]) => `${key}=${String(value)}`).join(', ')
        : t('全部搜索', 'All search'),
    },
    { key: 'generations', label: t('最大代数', 'Generations'), value: String(initial.generations) },
    { key: 'iterations', label: t('每代轮数', 'Rounds per generation'), value: String(initial.iterations) },
    { key: 'candidates', label: t('每轮候选', 'Candidates per round'), value: String(initial.candidates) },
    { key: 'budget', label: t('预算', 'Budget'), value: String(initial.budget) },
    { key: 'patience', label: t('耐心代数', 'Patience'), value: String(initial.patience) },
    { key: 'min_delta', label: t('最小改善量', 'Minimum improvement'), value: String(initial.min_delta) },
    { key: 'seed', label: t('随机种子', 'Random seed'), value: String(initial.seed) },
  )
  return fields
}
