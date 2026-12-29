import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { setLocale } from '../studio/i18n'
import { suggestionItems } from './suggestions'
import type { AssistantMeta, ResearchAssistantConfig } from './types'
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

function metaBase(over: Partial<AssistantMeta> = {}): AssistantMeta {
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

function researchMeta(over: Partial<AssistantMeta> = {}): AssistantMeta {
  return metaBase(over)
}

function l5Meta(over: Partial<AssistantMeta> = {}): AssistantMeta {
  return metaBase({
    layer: 'L5',
    target: 'dual_ma',
    skill: { name: 'factorlab-replay', sha256: sha('b') },
    initial: l5Initial(),
    catalog: [],
    plans: [plan()],
    ...over,
  })
}

beforeEach(() => setLocale('zh-CN'))
afterEach(() => setLocale('zh-CN'))

describe('suggestionItems research layers', () => {
  it('generates deterministic suggestions from the target plugin choices', () => {
    const meta = researchMeta()
    const items = suggestionItems('L2', meta)
    expect(items).toEqual([
      { id: 'use-current', label: '使用当前配置', prompt: '使用当前配置' },
      { id: 'restore', label: '恢复原配置', prompt: '恢复原配置' },
      { id: 'param-lookback', label: 'lookback=3', prompt: 'lookback=3' },
      { id: 'param-lookback-auto', label: 'lookback=auto', prompt: 'lookback=auto' },
      { id: 'param-ridge', label: 'ridge=0.1', prompt: 'ridge=0.1' },
      { id: 'seed', label: '种子设为 42', prompt: '种子设为 42' },
      { id: 'search-trials', label: '搜索 2 组', prompt: '搜索 2 组' },
      { id: 'budget', label: 'budget=2', prompt: 'budget=2' },
    ])
    expect(suggestionItems('L2', meta)).toEqual(items)
    expect(new Set(items.map(item => item.id)).size).toBe(items.length)
  })

  it('localizes research suggestions in English', () => {
    setLocale('en')
    expect(suggestionItems('L4', researchMeta())).toEqual([
      { id: 'use-current', label: 'Use current settings', prompt: 'Use current settings' },
      { id: 'restore', label: 'Restore original settings', prompt: 'Restore original settings' },
      { id: 'param-lookback', label: 'lookback=3', prompt: 'lookback=3' },
      { id: 'param-lookback-auto', label: 'lookback=auto', prompt: 'lookback=auto' },
      { id: 'param-ridge', label: 'ridge=0.1', prompt: 'ridge=0.1' },
      { id: 'seed', label: 'seed=42', prompt: 'seed=42' },
      { id: 'search-trials', label: 'Search 2 trials', prompt: 'Search 2 trials' },
      { id: 'budget', label: 'budget=2', prompt: 'budget=2' },
    ])
  })

  it('formats boolean and string choices and handles a single parameter key', () => {
    const flags = suggestionItems('L3', researchMeta({
      target: 'flags',
      catalog: [plugin({
        id: 'flags',
        version: '1',
        params: {},
        choices: { use_volume: [true, false], mode: ['fast', 'slow'] },
      })],
    }))
    expect(flags.slice(2, 5)).toEqual([
      { id: 'param-use_volume', label: 'use_volume=true', prompt: 'use_volume=true' },
      { id: 'param-use_volume-auto', label: 'use_volume=auto', prompt: 'use_volume=auto' },
      { id: 'param-mode', label: 'mode=fast', prompt: 'mode=fast' },
    ])
    const single = suggestionItems('L2', researchMeta({
      target: 'simple',
      catalog: [plugin({ id: 'simple', version: '1', params: {}, choices: { window: [20] } })],
    }))
    expect(single.slice(2, 5)).toEqual([
      { id: 'param-window', label: 'window=20', prompt: 'window=20' },
      { id: 'param-window-auto', label: 'window=auto', prompt: 'window=auto' },
      { id: 'seed', label: '种子设为 42', prompt: '种子设为 42' },
    ])
  })

  it('uses the initial plugin choices when the target is not in the catalog', () => {
    const meta = researchMeta({
      target: 'missing',
      catalog: [plugin()],
      initial: researchInitial({ params: { plugin: 'momentum', lookback: 3 } }),
    })
    expect(suggestionItems('L2', meta).map(item => item.id)).toEqual([
      'use-current', 'restore', 'param-lookback', 'param-lookback-auto', 'param-ridge',
      'seed', 'search-trials', 'budget',
    ])
  })

  it('omits parameter suggestions when no plugin is available', () => {
    const empty = researchMeta({
      target: '',
      catalog: [],
      initial: researchInitial({ params: { plugin: '' } }),
    })
    expect(suggestionItems('L2', empty).map(item => item.id)).toEqual([
      'use-current', 'restore', 'seed', 'budget',
    ])
    const missing = researchMeta({
      target: 'missing',
      catalog: [plugin({ id: 'other', choices: { x: [1] } })],
      initial: researchInitial({ params: { plugin: '' } }),
    })
    const ids = suggestionItems('L2', missing).map(item => item.id)
    expect(ids).toEqual(['use-current', 'restore', 'seed', 'budget'])
    expect(ids.some(id => id.startsWith('param-'))).toBe(false)
  })

  it('adds search-trials only when the plugin has at least two parameter combinations', () => {
    const twoChoices = suggestionItems('L2', researchMeta({
      target: 'pair',
      catalog: [plugin({ id: 'pair', version: '1', params: {}, choices: { lookback: [3, 5] } })],
    }))
    expect(twoChoices.map(item => item.id)).toContain('search-trials')
    expect(twoChoices.find(item => item.id === 'search-trials')?.label).toBe('搜索 2 组')

    const singleChoice = suggestionItems('L2', researchMeta({
      target: 'simple',
      catalog: [plugin({ id: 'simple', version: '1', params: {}, choices: { window: [20] } })],
    }))
    expect(singleChoice.map(item => item.id)).toEqual([
      'use-current', 'restore', 'param-window', 'param-window-auto', 'seed', 'budget',
    ])

    const productOne = suggestionItems('L2', researchMeta({
      target: 'unit',
      catalog: [plugin({ id: 'unit', version: '1', params: {}, choices: { lookback: [3], ridge: [0.1] } })],
    }))
    expect(productOne.map(item => item.id)).toEqual([
      'use-current', 'restore', 'param-lookback', 'param-lookback-auto', 'param-ridge', 'seed', 'budget',
    ])
    const emptyChoices = suggestionItems('L2', researchMeta({
      target: 'blank',
      catalog: [plugin({ id: 'blank', version: '1', params: {}, choices: {} })],
    }))
    expect(emptyChoices.map(item => item.id)).toEqual(['use-current', 'restore', 'seed', 'budget'])
  })

  it('skips unregistered or malformed choice entries and omits search-trials conservatively', () => {
    const mixed = suggestionItems('L2', researchMeta({
      target: 'mixed',
      catalog: [plugin({
        id: 'mixed',
        version: '1',
        params: {},
        choices: { empty: [], lookback: [3, 5], window: [20] },
      })],
    }))
    expect(mixed.map(item => item.id)).toEqual([
      'use-current', 'restore', 'param-lookback', 'param-lookback-auto', 'param-window', 'seed', 'budget',
    ])
    expect(mixed.find(item => item.id === 'param-lookback')?.label).toBe('lookback=3')
    expect(mixed.find(item => item.id === 'param-lookback-auto')?.label).toBe('lookback=auto')

    const notArray = suggestionItems('L2', researchMeta({
      target: 'bad',
      catalog: [plugin({
        id: 'bad',
        version: '1',
        params: {},
        choices: { lookback: 'oops', ridge: [0.1, 1] } as unknown as Plugin['choices'],
      })],
    }))
    expect(notArray.map(item => item.id)).toEqual([
      'use-current', 'restore', 'param-ridge', 'param-ridge-auto', 'seed', 'budget',
    ])

    const { choices: _drop, ...withoutChoices } = plugin()
    const noChoices = suggestionItems('L2', researchMeta({
      target: 'momentum',
      catalog: [withoutChoices as Plugin],
    }))
    expect(noChoices.map(item => item.id)).toEqual(['use-current', 'restore', 'seed', 'budget'])

    const nullChoices = suggestionItems('L2', researchMeta({
      target: 'momentum',
      catalog: [plugin({ choices: null as unknown as Plugin['choices'] })],
    }))
    expect(nullChoices.map(item => item.id)).toEqual(['use-current', 'restore', 'seed', 'budget'])

    const arrayChoices = suggestionItems('L2', researchMeta({
      target: 'momentum',
      catalog: [plugin({ choices: [] as unknown as Plugin['choices'] })],
    }))
    expect(arrayChoices.map(item => item.id)).toEqual(['use-current', 'restore', 'seed', 'budget'])
  })

  it('prefixes parameter names that collide with JobConfig top-level fields', () => {
    const meta = researchMeta({
      target: 'conflict',
      catalog: [plugin({
        id: 'conflict',
        version: '1',
        params: {},
        choices: {
          seed: [2, 3],
          budget: [100, 200],
          name: ['a', 'b'],
          generations: [1, 2],
          lookback: [3, 5],
        },
      })],
    })
    expect(suggestionItems('L2', meta)).toEqual([
      { id: 'use-current', label: '使用当前配置', prompt: '使用当前配置' },
      { id: 'restore', label: '恢复原配置', prompt: '恢复原配置' },
      { id: 'param-seed', label: 'params.seed=2', prompt: 'params.seed=2' },
      { id: 'param-seed-auto', label: 'params.seed=auto', prompt: 'params.seed=auto' },
      { id: 'param-budget', label: 'params.budget=100', prompt: 'params.budget=100' },
      { id: 'seed', label: '种子设为 42', prompt: '种子设为 42' },
      { id: 'search-trials', label: '搜索 2 组', prompt: '搜索 2 组' },
      { id: 'budget', label: 'budget=2', prompt: 'budget=2' },
    ])
    const second = suggestionItems('L2', researchMeta({
      target: 'second',
      catalog: [plugin({
        id: 'second',
        version: '1',
        params: {},
        choices: { lookback: [3, 5], generations: [1, 2] },
      })],
    }))
    expect(second.slice(2, 5)).toEqual([
      { id: 'param-lookback', label: 'lookback=3', prompt: 'lookback=3' },
      { id: 'param-lookback-auto', label: 'lookback=auto', prompt: 'lookback=auto' },
      { id: 'param-generations', label: 'params.generations=1', prompt: 'params.generations=1' },
    ])
    const reserved = [
      'name', 'layer', 'dataset', 'generations', 'iterations', 'candidates',
      'patience', 'min_delta', 'budget', 'seed', 'profile_id', 'params', 'plugin', 'design',
    ]
    for (const key of reserved) {
      const options = suggestionItems('L2', researchMeta({
        target: key,
        catalog: [plugin({
          id: key,
          version: '1',
          params: {},
          choices: { [key]: [7, 8] } as Plugin['choices'],
        })],
      }))
      expect(options.find(item => item.id === `param-${key}`), key).toEqual({
        id: `param-${key}`,
        label: `params.${key}=7`,
        prompt: `params.${key}=7`,
      })
      expect(options.find(item => item.id === `param-${key}-auto`), key).toEqual({
        id: `param-${key}-auto`,
        label: `params.${key}=auto`,
        prompt: `params.${key}=auto`,
      })
      expect(options.find(item => item.id === 'seed')?.label, key).toBe('种子设为 42')
      expect(options.find(item => item.id === 'budget')?.label, key).toBe('budget=2')
    }
  })

  it('uses the params prefix for conflicted keys in English too', () => {
    setLocale('en')
    const items = suggestionItems('L3', researchMeta({
      target: 'conflict',
      catalog: [plugin({
        id: 'conflict',
        version: '1',
        params: {},
        choices: { seed: [2, 3], mode: ['fast', 'slow'] },
      })],
    }))
    expect(items.map(item => item.label)).toEqual([
      'Use current settings', 'Restore original settings',
      'params.seed=2', 'params.seed=auto', 'mode=fast',
      'seed=42', 'Search 2 trials', 'budget=2',
    ])
  })
})

describe('suggestionItems L5', () => {
  it('generates deterministic L5 suggestions from the target plan and initial values', () => {
    const meta = l5Meta()
    const items = suggestionItems('L5', meta)
    expect(items).toEqual([
      { id: 'use-current', label: '使用当前配置', prompt: '使用当前配置' },
      { id: 'restore', label: '恢复原配置', prompt: '恢复原配置' },
      { id: 'mode-replay', label: '历史回放', prompt: '历史回放' },
      { id: 'mode-daily', label: '每日模拟', prompt: '每日模拟' },
      { id: 'cash', label: '初始资金 50000', prompt: '初始资金 50000' },
      { id: 'costs', label: '费率 5 bp，滑点 1 bp', prompt: '费率 5 bp，滑点 1 bp' },
      { id: 'symbols', label: 'symbols=AAA,BBB', prompt: 'symbols=AAA,BBB' },
      {
        id: 'window',
        label: 'start=2025-02-01, end_excl=2025-05-01',
        prompt: 'start=2025-02-01, end_excl=2025-05-01',
      },
    ])
    expect(suggestionItems('L5', meta)).toEqual(items)
  })

  it('localizes L5 suggestions in English', () => {
    setLocale('en')
    expect(suggestionItems('L5', l5Meta())).toEqual([
      { id: 'use-current', label: 'Use current settings', prompt: 'Use current settings' },
      { id: 'restore', label: 'Restore original settings', prompt: 'Restore original settings' },
      { id: 'mode-replay', label: 'mode=replay', prompt: 'mode=replay' },
      { id: 'mode-daily', label: 'mode=daily', prompt: 'mode=daily' },
      { id: 'cash', label: 'initial_cash=50000', prompt: 'initial_cash=50000' },
      { id: 'costs', label: 'fee_bps=5, slippage_bps=1', prompt: 'fee_bps=5, slippage_bps=1' },
      { id: 'symbols', label: 'symbols=AAA,BBB', prompt: 'symbols=AAA,BBB' },
      {
        id: 'window',
        label: 'start=2025-02-01, end_excl=2025-05-01',
        prompt: 'start=2025-02-01, end_excl=2025-05-01',
      },
    ])
  })

  it('selects the target plan or first plan and falls back to plan values', () => {
    const first = plan({
      strategy: 'first',
      strategy_sha: sha('1'),
      symbols: ['AAA'],
      start: '2025-01-02',
      end_excl: '2025-03-01',
      benchmark: 'AAA',
      fee_bps: 10,
      slippage_bps: 2,
      initial_cash: 100000,
    })
    const target = plan({
      strategy: 'target',
      strategy_sha: sha('2'),
      symbols: ['CCC'],
      start: '2025-02-01',
      end_excl: '2025-06-01',
      benchmark: 'CCC',
      fee_bps: 20,
      slippage_bps: 3,
      initial_cash: 200000,
    })
    const initial = l5Initial({
      symbols: [],
      start: '',
      end_excl: '',
      fee_bps: 12000,
      slippage_bps: -1,
      initial_cash: 0,
    })
    const selected = suggestionItems('L5', l5Meta({ target: 'target', plans: [first, target], initial }))
    expect(selected.find(item => item.id === 'cash')?.label).toBe('初始资金 200000')
    expect(selected.find(item => item.id === 'costs')?.label).toBe('费率 20 bp，滑点 3 bp')
    expect(selected.find(item => item.id === 'symbols')?.label).toBe('symbols=CCC')
    expect(selected.find(item => item.id === 'window')?.label).toBe('start=2025-02-01, end_excl=2025-06-01')
    const fallback = suggestionItems('L5', l5Meta({
      target: 'missing',
      plans: [first, target],
      initial: l5Initial({ symbols: [], start: '', end_excl: '' }),
    }))
    expect(fallback.find(item => item.id === 'symbols')?.label).toBe('symbols=AAA')
    expect(fallback.find(item => item.id === 'window')?.label).toBe('start=2025-01-02, end_excl=2025-03-01')
  })

  it('omits L5 items whose values are empty or outside contract ranges', () => {
    const bare = plan({
      symbols: [],
      start: '',
      end_excl: '',
      fee_bps: 10000,
      slippage_bps: -1,
      benchmark: 'AAA',
    })
    delete bare.initial_cash
    const initial = l5Initial({
      symbols: [],
      start: '',
      end_excl: '',
      fee_bps: 10000,
      slippage_bps: -1,
      initial_cash: 0,
    })
    const items = suggestionItems('L5', l5Meta({ initial, plans: [bare] }))
    expect(items.map(item => item.id)).toEqual(['use-current', 'restore', 'mode-replay', 'mode-daily'])
    const planCash = suggestionItems('L5', l5Meta({
      initial: l5Initial({ initial_cash: 0 }),
      plans: [plan({ fee_bps: 7, slippage_bps: 2, initial_cash: 1234 })],
    }))
    expect(planCash.find(item => item.id === 'cash')?.label).toBe('初始资金 1234')
    const badCosts = suggestionItems('L5', l5Meta({
      initial: l5Initial({ fee_bps: -1, slippage_bps: 10000 }),
      plans: [plan({ fee_bps: 10000, slippage_bps: -1 })],
    }))
    expect(badCosts.some(item => item.id === 'costs')).toBe(false)
    const withoutCash = plan()
    delete withoutCash.initial_cash
    const badCash = suggestionItems('L5', l5Meta({
      initial: l5Initial({ initial_cash: 0 }),
      plans: [withoutCash],
    }))
    expect(badCash.some(item => item.id === 'cash')).toBe(false)
  })

  it('returns only common suggestions when no plan exists', () => {
    const meta = l5Meta({
      plans: [],
      initial: l5Initial({ symbols: [], strategy: '', strategy_sha: '', benchmark: '' }),
    })
    expect(suggestionItems('L5', meta)).toEqual([
      { id: 'use-current', label: '使用当前配置', prompt: '使用当前配置' },
      { id: 'restore', label: '恢复原配置', prompt: '恢复原配置' },
    ])
  })

  it('keeps label and prompt identical for every item', () => {
    for (const items of [suggestionItems('L2', researchMeta()), suggestionItems('L5', l5Meta())]) {
      for (const item of items) expect(item.prompt).toBe(item.label)
    }
  })
})
