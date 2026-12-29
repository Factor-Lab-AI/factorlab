import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { setLocale } from '../studio/i18n'
import { diffRows, previewFacts } from './diff'
import type { AssistantMeta, AssistantPreview, ResearchAssistantConfig } from './types'
import type { Plan, StartPayload } from '../books/types'
import type { Plugin } from '../research/types'

function sha(ch: string): string {
  return ch.repeat(64)
}

function plugin(over: Partial<Plugin> = {}): Plugin {
  return {
    id: 'momentum',
    version: '1.2.0',
    params: { lookback: 3 },
    choices: { lookback: [3, 5, 10], ridge: [0.1, 1], use_volume: [true, false] },
    ...over,
  }
}

function plan(over: Partial<Plan> = {}): Plan {
  return {
    strategy: 'dual_ma',
    strategy_sha: sha('d'),
    symbols: ['AAA', 'BBB', 'CCC'],
    start: '2025-01-02',
    end_excl: '2025-06-30',
    benchmark: 'AAA',
    fee_bps: 10,
    slippage_bps: 2,
    initial_cash: 100000,
    ...over,
  }
}

function researchInitial(over: Partial<ResearchAssistantConfig> = {}): ResearchAssistantConfig {
  return {
    name: 'momentum-run',
    layer: 'L2',
    dataset: 'project',
    generations: 2,
    iterations: 2,
    candidates: 2,
    patience: 1,
    min_delta: 0.01,
    budget: 5,
    seed: 7,
    profile_id: '',
    params: { plugin: 'momentum', lookback: 3 },
    ...over,
  }
}

function l5Initial(over: Partial<StartPayload> = {}): StartPayload {
  return {
    name: 'dual-ma-replay',
    mode: 'replay',
    strategy: 'dual_ma',
    strategy_sha: sha('d'),
    symbols: ['AAA', 'BBB'],
    start: '2025-02-01',
    end_excl: '2025-05-01',
    benchmark: 'AAA',
    fee_bps: 5,
    slippage_bps: 1,
    initial_cash: 50000,
    frequency: '1d',
    ...over,
  }
}

function researchMeta(over: Partial<AssistantMeta> = {}): AssistantMeta {
  return {
    run_id: 'run-1',
    layer: 'L2',
    source: '',
    source_name: '',
    target: 'momentum',
    binding: sha('a'),
    skill: { name: 'factorlab-factors', sha256: sha('b') },
    local: {
      provider: 'LOCAL_RULES',
      name: 'Offline rules',
      mode: 'local',
      installed: true,
      auth: 'ready',
      models: [{ id: 'rules', efforts: [] }],
      revision: 'rev-1',
      description: 'Offline deterministic rules',
    },
    calls_enabled: false,
    initial: researchInitial(),
    catalog: [plugin()],
    plans: [],
    ...over,
  }
}

function l5Meta(over: Partial<AssistantMeta> = {}): AssistantMeta {
  return {
    run_id: 'run-1',
    layer: 'L5',
    source: '',
    source_name: '',
    target: 'dual_ma',
    binding: sha('a'),
    skill: { name: 'factorlab-replay', sha256: sha('b') },
    local: {
      provider: 'LOCAL_RULES',
      name: 'Offline rules',
      mode: 'local',
      installed: true,
      auth: 'ready',
      models: [{ id: 'rules', efforts: [] }],
      revision: 'rev-1',
      description: 'Offline deterministic rules',
    },
    calls_enabled: false,
    initial: l5Initial(),
    catalog: [],
    plans: [plan()],
    ...over,
  }
}

function researchPreview(
  config: ResearchAssistantConfig = researchInitial(),
  trials: number | null = 4,
): AssistantPreview {
  return { draft_id: 'draft-1', digest: sha('e'), config, trials }
}

function l5Preview(config: StartPayload = l5Initial()): AssistantPreview {
  return { draft_id: 'draft-1', digest: sha('e'), config, trials: null }
}

beforeEach(() => setLocale('zh-CN'))
afterEach(() => setLocale('zh-CN'))

describe('diffRows research layers', () => {
  it('lists localized research rows with actual change flags in contract order', () => {
    const meta = researchMeta({
      initial: researchInitial({ name: 'old-name', params: { plugin: 'momentum', lookback: 3 } }),
    })
    const config = researchInitial({
      name: 'new-name',
      params: { plugin: 'momentum', lookback: 5, ridge: 0.1, use_volume: true },
      budget: 2,
      generations: 1,
      seed: 42,
      patience: 0,
      min_delta: 0,
    })
    const rows = diffRows('L2', meta, researchPreview(config, 2))
    expect(rows.map(row => row.key)).toEqual([
      'name', 'plugin', 'param.lookback', 'param.ridge', 'param.use_volume',
      'budget', 'generations', 'iterations', 'candidates', 'seed', 'patience', 'min_delta',
    ])
    expect(rows).toEqual([
      { key: 'name', label: '名称', before: 'old-name', after: 'new-name', changed: true },
      { key: 'plugin', label: '插件', before: 'momentum', after: 'momentum', changed: false },
      { key: 'param.lookback', label: '参数 lookback', before: '3', after: '5', changed: true },
      { key: 'param.ridge', label: '参数 ridge', before: '搜索', after: '0.1', changed: true },
      { key: 'param.use_volume', label: '参数 use_volume', before: '搜索', after: 'true', changed: true },
      { key: 'budget', label: '预算', before: '5', after: '2', changed: true },
      { key: 'generations', label: '最大代数', before: '2', after: '1', changed: true },
      { key: 'iterations', label: '每代轮数', before: '2', after: '2', changed: false },
      { key: 'candidates', label: '每轮候选', before: '2', after: '2', changed: false },
      { key: 'seed', label: '随机种子', before: '7', after: '42', changed: true },
      { key: 'patience', label: '耐心代数', before: '1', after: '0', changed: true },
      { key: 'min_delta', label: '最小改善量', before: '0.01', after: '0', changed: true },
    ])
  })

  it('shows search for a side without a fixed value and compares real values', () => {
    const initial = researchInitial({ params: { plugin: 'momentum', lookback: 3, ridge: 1 } })
    const meta = researchMeta({ initial })
    const both = diffRows('L2', meta, researchPreview(researchInitial({ params: { plugin: 'momentum' } })))
    expect(both.find(row => row.key === 'param.lookback')).toEqual({
      key: 'param.lookback', label: '参数 lookback', before: '3', after: '搜索', changed: true,
    })
    expect(both.find(row => row.key === 'param.ridge')).toEqual({
      key: 'param.ridge', label: '参数 ridge', before: '1', after: '搜索', changed: true,
    })
    const same = diffRows('L2', meta, researchPreview(researchInitial({ params: { plugin: 'momentum', lookback: 3 } })))
    expect(same.find(row => row.key === 'param.lookback')).toEqual({
      key: 'param.lookback', label: '参数 lookback', before: '3', after: '3', changed: false,
    })
    const typed = diffRows(
      'L2',
      meta,
      researchPreview(researchInitial({ params: { plugin: 'momentum', lookback: '3' } })),
    )
    expect(typed.find(row => row.key === 'param.lookback')).toEqual({
      key: 'param.lookback', label: '参数 lookback', before: '3', after: '3', changed: true,
    })
    const boolMeta = researchMeta({
      initial: researchInitial({ params: { plugin: 'momentum', use_volume: true } }),
    })
    const boolDiff = diffRows(
      'L2',
      boolMeta,
      researchPreview(researchInitial({ params: { plugin: 'momentum', use_volume: false } })),
    )
    expect(boolDiff.find(row => row.key === 'param.use_volume')).toEqual({
      key: 'param.use_volume', label: '参数 use_volume', before: 'true', after: 'false', changed: true,
    })
  })

  it('unions baseline and draft param keys with baseline keys first', () => {
    const meta = researchMeta({ initial: researchInitial({ params: { plugin: 'momentum', lookback: 3 } }) })
    const rows = diffRows(
      'L2',
      meta,
      researchPreview(researchInitial({ params: { plugin: 'momentum', ridge: 0.1, lookback: 3, use_volume: false } })),
    )
    const paramKeys = rows.filter(row => row.key.startsWith('param.')).map(row => row.key)
    expect(paramKeys).toEqual(['param.lookback', 'param.ridge', 'param.use_volume'])
  })

  it('localizes research labels and search text in English', () => {
    setLocale('en')
    const meta = researchMeta({ initial: researchInitial({ params: { plugin: 'momentum', lookback: 3 } }) })
    const config = researchInitial({
      name: 'new-name',
      params: { plugin: 'momentum', ridge: 0.1 },
      budget: 2,
      generations: 1,
      iterations: 1,
      candidates: 1,
      seed: 42,
      patience: 0,
      min_delta: 0,
    })
    const rows = diffRows('L3', meta, researchPreview(config, 2))
    expect(rows.map(row => row.label)).toEqual([
      'Name', 'Plugin', 'Parameter lookback', 'Parameter ridge',
      'Budget', 'Max generations', 'Iterations per generation', 'Candidates per iteration',
      'Random seed', 'Patience generations', 'Minimum improvement',
    ])
    expect(rows.find(row => row.key === 'param.lookback')).toEqual({
      key: 'param.lookback', label: 'Parameter lookback', before: '3', after: 'Search', changed: true,
    })
    expect(rows.find(row => row.key === 'param.ridge')).toEqual({
      key: 'param.ridge', label: 'Parameter ridge', before: 'Search', after: '0.1', changed: true,
    })
  })
})

describe('diffRows L5', () => {
  it('lists localized simulation rows with before/after values', () => {
    const meta = l5Meta({ initial: l5Initial({ name: 'book-old' }) })
    const config = l5Initial({
      name: 'book-new',
      mode: 'daily',
      symbols: ['AAA', 'CCC'],
      start: '2025-03-01',
      end_excl: '2025-04-01',
      initial_cash: 1000,
      fee_bps: 10,
      slippage_bps: 0,
    })
    const rows = diffRows('L5', meta, l5Preview(config))
    expect(rows.map(row => row.key)).toEqual([
      'name', 'mode', 'start', 'end_excl', 'symbols', 'benchmark',
      'initial_cash', 'fee_bps', 'slippage_bps', 'strategy', 'strategy_sha',
    ])
    expect(rows).toEqual([
      { key: 'name', label: '名称', before: 'book-old', after: 'book-new', changed: true },
      { key: 'mode', label: '模式', before: '历史回放', after: '每日模拟', changed: true },
      { key: 'start', label: '开始日期', before: '2025-02-01', after: '2025-03-01', changed: true },
      { key: 'end_excl', label: '结束日期（不含）', before: '2025-05-01', after: '2025-04-01', changed: true },
      { key: 'symbols', label: '标的', before: 'AAA, BBB', after: 'AAA, CCC', changed: true },
      { key: 'benchmark', label: '固定基准', before: 'AAA', after: 'AAA', changed: false },
      { key: 'initial_cash', label: '初始资金', before: '50000', after: '1000', changed: true },
      { key: 'fee_bps', label: '费率', before: '5 bp', after: '10 bp', changed: true },
      { key: 'slippage_bps', label: '滑点', before: '1 bp', after: '0 bp', changed: true },
      { key: 'strategy', label: '策略', before: 'dual_ma', after: 'dual_ma', changed: false },
      { key: 'strategy_sha', label: '策略摘要', before: sha('d'), after: sha('d'), changed: false },
    ])
  })

  it('compares symbols by array content and shows a dash for empty lists', () => {
    const collisionMeta = l5Meta({ initial: l5Initial({ symbols: ['A, B'] }) })
    const collision = diffRows('L5', collisionMeta, l5Preview(l5Initial({ symbols: ['A', 'B'] })))
      .find(row => row.key === 'symbols')
    expect(collision).toEqual({
      key: 'symbols', label: '标的', before: 'A, B', after: 'A, B', changed: true,
    })
    const emptyMeta = l5Meta({ initial: l5Initial({ symbols: [] }) })
    const empty = diffRows('L5', emptyMeta, l5Preview(l5Initial({ symbols: [] })))
      .find(row => row.key === 'symbols')
    expect(empty).toEqual({ key: 'symbols', label: '标的', before: '—', after: '—', changed: false })
    const added = diffRows('L5', emptyMeta, l5Preview(l5Initial({ symbols: ['AAA'] })))
      .find(row => row.key === 'symbols')
    expect(added).toEqual({ key: 'symbols', label: '标的', before: '—', after: 'AAA', changed: true })
  })

  it('localizes L5 labels and mode values in English and falls back for unknown modes', () => {
    setLocale('en')
    const meta = l5Meta()
    const rows = diffRows('L5', meta, l5Preview(l5Initial({ mode: 'daily' })))
    expect(rows.map(row => row.label)).toEqual([
      'Name', 'Mode', 'Start date', 'End date (exclusive)', 'Symbols', 'Fixed benchmark',
      'Initial cash', 'Fee', 'Slippage', 'Strategy', 'Strategy digest',
    ])
    expect(rows.find(row => row.key === 'mode')).toEqual({
      key: 'mode', label: 'Mode', before: 'Replay', after: 'Daily simulation', changed: true,
    })
    const unknown = diffRows('L5', meta, l5Preview(l5Initial({ mode: 'live' as StartPayload['mode'] })))
      .find(row => row.key === 'mode')
    expect(unknown).toEqual({ key: 'mode', label: 'Mode', before: 'Replay', after: 'live', changed: true })
  })
})

describe('previewFacts research layers', () => {
  it('lists complete draft facts with fixed/search state and change flags', () => {
    const meta = researchMeta()
    const config = researchInitial({
      params: { plugin: 'momentum', lookback: 5, ridge: 0.1 },
      budget: 2,
      generations: 1,
      iterations: 1,
      candidates: 2,
    })
    const facts = previewFacts('L2', meta, researchPreview(config, 2))
    expect(facts.map(fact => fact.key)).toEqual([
      'plugin', 'param.lookback', 'param.ridge', 'param.use_volume',
      'budget', 'trials', 'plan', 'seed', 'patience', 'min_delta',
    ])
    expect(facts).toEqual([
      { key: 'plugin', label: '插件', value: 'momentum · 1.2.0', changed: false },
      { key: 'param.lookback', label: '参数 lookback', value: '固定 5', changed: true },
      { key: 'param.ridge', label: '参数 ridge', value: '固定 0.1', changed: true },
      { key: 'param.use_volume', label: '参数 use_volume', value: '搜索', changed: false },
      { key: 'budget', label: '预算', value: '2', changed: true },
      { key: 'trials', label: '试验上限', value: '2', changed: true },
      { key: 'plan', label: '计划', value: '1 × 1 × 2', changed: true },
      { key: 'seed', label: '随机种子', value: '7', changed: false },
      { key: 'patience', label: '耐心代数', value: '1', changed: false },
      { key: 'min_delta', label: '最小改善量', value: '0.01', changed: false },
    ])
  })

  it('marks facts unchanged when the draft equals initial and effective trials match', () => {
    const meta = researchMeta()
    const facts = previewFacts('L2', meta, researchPreview(researchInitial(), 5))
    expect(facts.every(fact => !fact.changed)).toBe(true)
    expect(facts.find(fact => fact.key === 'trials')?.value).toBe('5')
  })

  it('falls back to the plan limit when preview trials is null', () => {
    const meta = researchMeta()
    const config = researchInitial({ generations: 1, iterations: 1, candidates: 3, budget: 5 })
    const facts = previewFacts('L2', meta, researchPreview(config, null))
    expect(facts.find(fact => fact.key === 'trials')).toEqual({
      key: 'trials', label: '试验上限', value: '3', changed: true,
    })
    expect(facts.find(fact => fact.key === 'plan')?.value).toBe('1 × 1 × 3')
  })

  it('falls back to the plugin id when the catalog does not contain it', () => {
    const meta = researchMeta({ catalog: [] })
    const facts = previewFacts('L2', meta, researchPreview(researchInitial(), 4))
    expect(facts.map(fact => fact.key)).toEqual([
      'plugin', 'budget', 'trials', 'plan', 'seed', 'patience', 'min_delta',
    ])
    expect(facts[0]).toEqual({ key: 'plugin', label: '插件', value: 'momentum', changed: false })
  })

  it('describes the draft plugin choices when the plugin changes', () => {
    const meta = researchMeta({
      catalog: [
        plugin(),
        plugin({ id: 'value', version: '2.0.0', params: {}, choices: { window: [5, 20] } }),
      ],
    })
    const facts = previewFacts(
      'L4',
      meta,
      researchPreview(researchInitial({ params: { plugin: 'value', window: 20 } }), 3),
    )
    expect(facts.map(fact => fact.key)).toEqual([
      'plugin', 'param.window', 'budget', 'trials', 'plan', 'seed', 'patience', 'min_delta',
    ])
    expect(facts[0]).toEqual({ key: 'plugin', label: '插件', value: 'value · 2.0.0', changed: true })
    expect(facts[1]).toEqual({
      key: 'param.window', label: '参数 window', value: '固定 20', changed: true,
    })
  })

  it('localizes research fact labels and fixed/search states in English', () => {
    setLocale('en')
    const meta = researchMeta({ initial: researchInitial({ params: { plugin: 'momentum' } }) })
    const facts = previewFacts(
      'L2',
      meta,
      researchPreview(researchInitial({ params: { plugin: 'momentum', lookback: 5 } }), 5),
    )
    expect(facts.find(fact => fact.key === 'plugin')).toEqual({
      key: 'plugin', label: 'Plugin', value: 'momentum · 1.2.0', changed: false,
    })
    expect(facts.find(fact => fact.key === 'param.lookback')).toEqual({
      key: 'param.lookback', label: 'Parameter lookback', value: 'Fixed 5', changed: true,
    })
    expect(facts.find(fact => fact.key === 'param.ridge')).toEqual({
      key: 'param.ridge', label: 'Parameter ridge', value: 'Search', changed: false,
    })
    expect(facts.find(fact => fact.key === 'trials')?.label).toBe('Effective trials')
    expect(facts.find(fact => fact.key === 'plan')?.label).toBe('Plan')
    expect(facts.find(fact => fact.key === 'budget')?.label).toBe('Budget')
    expect(facts.find(fact => fact.key === 'seed')?.label).toBe('Random seed')
    expect(facts.find(fact => fact.key === 'patience')?.label).toBe('Patience generations')
    expect(facts.find(fact => fact.key === 'min_delta')?.label).toBe('Minimum improvement')
  })
})

describe('previewFacts L5', () => {
  it('lists complete localized simulation facts with change flags', () => {
    const meta = l5Meta({ initial: l5Initial({ name: 'book' }) })
    const config = l5Initial({
      name: 'book',
      mode: 'daily',
      symbols: ['AAA', 'CCC'],
      start: '2025-03-01',
      end_excl: '2025-04-01',
      initial_cash: 1000,
      fee_bps: 10,
      slippage_bps: 0,
    })
    const facts = previewFacts('L5', meta, l5Preview(config))
    expect(facts.map(fact => fact.key)).toEqual([
      'strategy', 'strategy_sha', 'benchmark', 'mode', 'window',
      'symbols', 'initial_cash', 'fee_bps', 'slippage_bps', 'frequency',
    ])
    expect(facts).toEqual([
      { key: 'strategy', label: '策略', value: 'dual_ma', changed: false },
      { key: 'strategy_sha', label: '策略摘要', value: sha('d'), changed: false },
      { key: 'benchmark', label: '固定基准', value: 'AAA', changed: false },
      { key: 'mode', label: '模式', value: '每日模拟', changed: true },
      { key: 'window', label: '区间', value: '2025-03-01 → 2025-04-01', changed: true },
      { key: 'symbols', label: '标的', value: 'AAA, CCC', changed: true },
      { key: 'initial_cash', label: '初始资金', value: '1000', changed: true },
      { key: 'fee_bps', label: '费率', value: '10 bp', changed: true },
      { key: 'slippage_bps', label: '滑点', value: '0 bp', changed: true },
      { key: 'frequency', label: '频率', value: '1d', changed: false },
    ])
  })

  it('handles unchanged facts, empty symbols and unknown modes safely', () => {
    const meta = l5Meta({ initial: l5Initial({ symbols: [] }) })
    const same = previewFacts('L5', meta, l5Preview(l5Initial({ symbols: [] })))
    expect(same.every(fact => !fact.changed)).toBe(true)
    expect(same.find(fact => fact.key === 'symbols')?.value).toBe('—')
    const unknown = previewFacts(
      'L5',
      meta,
      l5Preview(l5Initial({ symbols: [], mode: 'live' as StartPayload['mode'] })),
    )
    expect(unknown.find(fact => fact.key === 'mode')).toEqual({
      key: 'mode', label: '模式', value: 'live', changed: true,
    })
  })

  it('localizes L5 fact labels and mode values in English', () => {
    setLocale('en')
    const meta = l5Meta()
    const facts = previewFacts('L5', meta, l5Preview(l5Initial({ mode: 'daily' })))
    expect(facts.find(fact => fact.key === 'mode')).toEqual({
      key: 'mode', label: 'Mode', value: 'Daily simulation', changed: true,
    })
    expect(facts.find(fact => fact.key === 'benchmark')).toEqual({
      key: 'benchmark', label: 'Fixed benchmark', value: 'AAA', changed: false,
    })
    expect(facts.find(fact => fact.key === 'window')).toEqual({
      key: 'window', label: 'Range', value: '2025-02-01 → 2025-05-01', changed: false,
    })
    expect(facts.find(fact => fact.key === 'symbols')).toEqual({
      key: 'symbols', label: 'Symbols', value: 'AAA, BBB', changed: false,
    })
    expect(facts.find(fact => fact.key === 'initial_cash')?.label).toBe('Initial cash')
    expect(facts.find(fact => fact.key === 'fee_bps')).toEqual({
      key: 'fee_bps', label: 'Fee', value: '5 bp', changed: false,
    })
    expect(facts.find(fact => fact.key === 'slippage_bps')).toEqual({
      key: 'slippage_bps', label: 'Slippage', value: '1 bp', changed: false,
    })
    expect(facts.find(fact => fact.key === 'frequency')?.label).toBe('Frequency')
    expect(facts.find(fact => fact.key === 'strategy')?.label).toBe('Strategy')
    expect(facts.find(fact => fact.key === 'strategy_sha')?.label).toBe('Strategy digest')
  })
})
