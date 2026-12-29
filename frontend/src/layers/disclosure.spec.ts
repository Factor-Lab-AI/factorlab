import { afterEach, expect, it } from 'vitest'
import { disclosureFields } from './disclosure'
import { setLocale } from '../studio/i18n'
import type { AssistantMeta, LayerCode, ResearchAssistantConfig, StartPayload } from './types'

afterEach(() => setLocale('zh-CN'))

function meta(layer: LayerCode, over: Partial<AssistantMeta> = {}): AssistantMeta {
  const base = {
    run_id: 'run-secret-id',
    layer,
    source: '',
    source_name: 'secret-project-name',
    target: layer === 'L5' ? 'strategy/a/v1' : 'drift',
    binding: 'b'.repeat(64),
    skill: { name: 'factorlab-factors', sha256: 'c'.repeat(64) },
    local: {
      provider: 'LOCAL_RECIPE', name: 'local', mode: 'local', installed: true, auth: 'ready',
      models: [{ id: 'local-fast', efforts: [] }], revision: 'local-1', description: 'rules',
    },
    calls_enabled: false,
    catalog: layer === 'L5' ? [] : [{
      id: 'drift', version: 'v1', params: { trend_score: true },
      choices: { lookback: [3, 5], trend_score: [true, false], ridge: [0.1, 0.5] },
    }],
    plans: layer === 'L5' ? [{
      strategy: 'strategy/a/v1', strategy_sha: 'a'.repeat(64), symbols: ['X', 'Y'],
      start: '2025-01-02', end_excl: '2025-01-30', benchmark: 'MKT', fee_bps: 4, slippage_bps: 2, initial_cash: 1000,
    }] : [],
    initial: layer === 'L5' ? {
      name: 'Secret 账户名', mode: 'replay', strategy: 'strategy/a/v1', strategy_sha: 'a'.repeat(64),
      symbols: ['X'], start: '2025-01-03', end_excl: '2025-01-29', benchmark: 'MKT',
      fee_bps: 5, slippage_bps: 1, initial_cash: 50000, frequency: '1d',
    } : {
      name: '研究甲', layer, dataset: 'project', generations: 1, iterations: 1, candidates: 1,
      patience: 0, min_delta: 0, budget: 2, seed: 7, profile_id: '',
      params: { plugin: 'drift', lookback: 3 },
    },
    ...over,
  }
  return base as AssistantMeta
}

it('describes research plugin choices and the full filtered current settings without private fields', () => {
  const fields = disclosureFields(meta('L2'))
  const byKey = Object.fromEntries(fields.map(item => [item.key, item.value]))
  expect(byKey.plugin).toContain('drift')
  expect(byKey.plugin).toContain('v1')
  expect(byKey['param.lookback']).toBe('3 / 5')
  expect(byKey['param.trend_score']).toBe('true / false')
  expect(byKey['param.ridge']).toBe('0.1 / 0.5')
  expect(byKey.params).toBe('lookback=3')
  expect(byKey.generations).toBe('1')
  expect(byKey.iterations).toBe('1')
  expect(byKey.candidates).toBe('1')
  expect(byKey.budget).toBe('2')
  expect(byKey.patience).toBe('0')
  expect(byKey.min_delta).toBe('0')
  expect(byKey.seed).toBe('7')
  expect(Object.keys(byKey)).not.toContain('name')
  const joined = fields.map(item => `${item.label} ${item.value}`).join(' ')
  expect(joined).not.toContain('研究甲')
  expect(joined).not.toContain('secret-project-name')
  expect(joined).not.toContain('run-secret-id')
  expect(fields.every(item => item.label.length > 0 && item.value.length > 0)).toBe(true)
})

it('prefers the current draft configuration over the initial configuration without sending its name', () => {
  const draft: ResearchAssistantConfig = {
    name: '草稿新名称', layer: 'L2', dataset: 'project', generations: 2, iterations: 3, candidates: 4,
    patience: 5, min_delta: 0.25, budget: 9, seed: 42, profile_id: '',
    params: { plugin: 'drift', lookback: 5, ridge: 0.5 },
  }
  const fields = disclosureFields(meta('L2'), draft)
  const byKey = Object.fromEntries(fields.map(item => [item.key, item.value]))
  expect(byKey.params).toBe('lookback=5, ridge=0.5')
  expect(byKey).toMatchObject({
    generations: '2', iterations: '3', candidates: '4', patience: '5', min_delta: '0.25', budget: '9', seed: '42',
  })
  expect(fields.map(item => `${item.label} ${item.value}`).join(' ')).not.toContain('草稿新名称')
})

it('describes the current simulation settings and fixed plan range without strategy path or digest', () => {
  const fields = disclosureFields(meta('L5'))
  const byKey = Object.fromEntries(fields.map(item => [item.key, item.value]))
  expect(byKey.mode).toBe('历史回放')
  expect(byKey.window).toBe('2025-01-03 → 2025-01-29')
  expect(byKey.symbols).toBe('X')
  expect(byKey.initial_cash).toBe('50000')
  expect(byKey.fee_bps).toBe('5 bp')
  expect(byKey.slippage_bps).toBe('1 bp')
  expect(byKey.benchmark).toBe('MKT')
  expect(byKey.plan_symbols).toBe('X, Y')
  expect(byKey.plan_window).toBe('2025-01-02 → 2025-01-30')
  expect(Object.keys(byKey)).not.toContain('strategy')
  expect(Object.keys(byKey)).not.toContain('strategy_sha')
  const joined = fields.map(item => `${item.label} ${item.value}`).join(' ')
  expect(joined).not.toContain('strategy/a/v1')
  expect(joined).not.toContain('a'.repeat(64))
  expect(joined).not.toContain('Secret 账户名')
  expect(joined).not.toContain('secret-project-name')
  expect(joined).not.toContain('run-secret-id')
})

it('prefers the current draft simulation settings in the disclosed scope', () => {
  const draft: StartPayload = {
    name: '草稿账户', mode: 'daily', strategy: 'strategy/a/v1', strategy_sha: 'a'.repeat(64),
    symbols: ['Y'], start: '2025-01-06', end_excl: '2025-01-20', benchmark: 'MKT',
    fee_bps: 7, slippage_bps: 3, initial_cash: 2500, frequency: '1d',
  }
  const fields = disclosureFields(meta('L5'), draft)
  const byKey = Object.fromEntries(fields.map(item => [item.key, item.value]))
  expect(byKey).toMatchObject({
    mode: '每日模拟', window: '2025-01-06 → 2025-01-20', symbols: 'Y',
    initial_cash: '2500', fee_bps: '7 bp', slippage_bps: '3 bp', benchmark: 'MKT',
  })
  expect(fields.map(item => `${item.label} ${item.value}`).join(' ')).not.toContain('草稿账户')
})

it('localizes the disclosed scope and handles an empty catalog', () => {
  setLocale('en')
  const l5Fields = disclosureFields(meta('L5'))
  const l5 = Object.fromEntries(l5Fields.map(item => [item.key, item.value]))
  expect(l5.mode).toBe('Replay')
  expect(Object.fromEntries(l5Fields.map(item => [item.key, item.label]))).toMatchObject({
    window: 'Simulation window', benchmark: 'Fixed benchmark', plan_symbols: 'Plan symbols', plan_window: 'Plan window',
  })
  const research = Object.fromEntries(disclosureFields(meta('L2')).map(item => [item.key, item.label]))
  expect(research).toMatchObject({
    plugin: 'Research plugin', generations: 'Generations', iterations: 'Rounds per generation',
    candidates: 'Candidates per round', budget: 'Budget', patience: 'Patience',
    min_delta: 'Minimum improvement', seed: 'Random seed',
  })
  const empty = meta('L3', { catalog: [], target: '' })
  const fields = disclosureFields(empty)
  expect(fields.find(item => item.key === 'plugin')?.value).toBe('—')
  expect(fields.map(item => item.key)).toEqual(expect.arrayContaining(['params', 'budget']))
})

it('covers plan fallbacks, missing plans and defensive empty configs', () => {
  const l5 = meta('L5')
  const plan = l5.plans[0]
  const otherPlan = { ...plan, strategy: 'strategy/b/v2', strategy_sha: 'b'.repeat(64), benchmark: 'BMK' }
  const initial = l5.initial as StartPayload
  const mismatched = { ...initial, strategy: 'strategy/x/v9', strategy_sha: 'x'.repeat(64) }
  const byTarget = disclosureFields(meta('L5', { plans: [otherPlan], target: otherPlan.strategy, initial: mismatched }))
  expect(byTarget.find(item => item.key === 'plan_symbols')?.value).toBe('X, Y')
  const firstPlan = disclosureFields(meta('L5', { plans: [otherPlan], target: 'strategy/other', initial: mismatched }))
  expect(firstPlan.find(item => item.key === 'plan_symbols')?.value).toBe('X, Y')
  const noPlans = disclosureFields(meta('L5', { plans: [] }))
  expect(noPlans.find(item => item.key === 'plan_symbols')).toBeUndefined()
  expect(noPlans.find(item => item.key === 'plan_window')).toBeUndefined()
  const malformed = disclosureFields(meta('L5', { plans: [] }), {} as never)
  expect(Object.fromEntries(malformed.map(item => [item.key, item.value]))).toMatchObject({
    window: '— → —', symbols: '—', benchmark: '—',
  })
  const allSearch = disclosureFields(meta('L2'), { ...initial, params: { plugin: 'drift' } } as never)
  expect(allSearch.find(item => item.key === 'params')?.value).toBe('全部搜索')
  const noParams = disclosureFields(meta('L2', { catalog: [], target: '' }), { params: undefined } as never)
  expect(noParams.find(item => item.key === 'plugin')?.value).toBe('—')
  expect(noParams.find(item => item.key === 'params')?.value).toBe('全部搜索')
})
