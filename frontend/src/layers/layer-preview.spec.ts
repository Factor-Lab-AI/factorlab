// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import LayerPreview from './LayerPreview.vue'
import { setLocale } from '../studio/i18n'
import type { AssistantMeta, AssistantPreview, ResearchAssistantConfig } from './types'
import type { Plan, StartPayload } from '../books/types'
import type { Plugin } from '../research/types'

function sha(ch: string): string {
  return ch.repeat(64)
}

function plugin(): Plugin {
  return {
    id: 'momentum',
    version: '1.2.0',
    params: { lookback: 3 },
    choices: { lookback: [3, 5, 10], ridge: [0.1, 1], use_volume: [true, false] },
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
    name: 'factor-run',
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
    name: 'book-old',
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

function localChannel(): AssistantMeta['local'] {
  return {
    provider: 'LOCAL_RULES',
    name: 'Offline rules',
    mode: 'local',
    installed: true,
    auth: 'ready',
    models: [{ id: 'rules', efforts: [] }],
    revision: 'rev-1',
    description: 'Offline deterministic rules',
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
    local: localChannel(),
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
    local: localChannel(),
    calls_enabled: false,
    initial: l5Initial(),
    catalog: [],
    plans: [plan()],
    ...over,
  }
}

function researchPreview(): AssistantPreview {
  return {
    draft_id: 'draft-1',
    digest: sha('e'),
    config: researchInitial({
      name: 'factor-v2',
      params: { plugin: 'momentum', lookback: 5, ridge: 0.1 },
      budget: 2,
      generations: 1,
      iterations: 1,
      candidates: 2,
      seed: 42,
      patience: 1,
      min_delta: 0.01,
    }),
    trials: 2,
  }
}

function l5Preview(): AssistantPreview {
  return {
    draft_id: 'draft-1',
    digest: sha('e'),
    config: l5Initial({
      name: 'book-new',
      mode: 'daily',
      symbols: ['AAA', 'CCC'],
      start: '2025-02-01',
      end_excl: '2025-04-01',
      initial_cash: 1000,
      fee_bps: 10,
      slippage_bps: 0,
    }),
    trials: null,
  }
}

beforeEach(() => setLocale('zh-CN'))
afterEach(() => setLocale('zh-CN'))

describe('LayerPreview', () => {
  it('renders research changes and folded facts with an accessible toggle', async () => {
    const view = mount(LayerPreview, {
      props: { meta: researchMeta(), preview: researchPreview(), canStart: true },
    })
    expect(view.element.tagName).toBe('SECTION')
    expect(view.classes()).toContain('summary-card')
    expect(view.attributes('data-preview-card')).toBeDefined()

    const headline = view.find('.headline')
    expect(headline.exists()).toBe(true)
    const heading = headline.find('h3')
    expect(heading.text()).toContain('factor-v2')
    expect(headline.find('.stage-tag').text()).toBe('L2')
    expect(headline.find('.preview-status').text()).toBe('已修改 7 项')

    const diff = view.find('.diff-section')
    expect(diff.exists()).toBe(true)
    expect(diff.attributes('data-diff')).toBeDefined()
    expect(diff.text()).toContain('变更（原值 → 草稿）')
    const rows = diff.findAll('.diff-row')
    expect(rows.map(row => row.attributes('data-key'))).toEqual([
      'name', 'param.lookback', 'param.ridge', 'budget', 'generations', 'iterations', 'seed',
    ])
    for (const row of rows) {
      expect(row.find('.diff-label').exists()).toBe(true)
      expect(row.find('del.before').exists()).toBe(true)
      expect(row.find('strong.after').exists()).toBe(true)
      expect(row.find('svg').exists()).toBe(true)
    }
    const row = (key: string) => rows.find(item => item.attributes('data-key') === key)!
    expect(row('name').find('.diff-label').text()).toBe('名称')
    expect(row('name').find('del.before').text()).toBe('factor-run')
    expect(row('name').find('strong.after').text()).toBe('factor-v2')
    expect(row('param.lookback').find('.diff-label').text()).toBe('参数 lookback')
    expect(row('param.lookback').find('del.before').text()).toBe('3')
    expect(row('param.lookback').find('strong.after').text()).toBe('5')
    expect(row('param.ridge').find('del.before').text()).toBe('搜索')
    expect(row('param.ridge').find('strong.after').text()).toBe('0.1')
    expect(diff.find('.diff-row[data-key="plugin"]').exists()).toBe(false)
    expect(diff.find('.diff-row[data-key="candidates"]').exists()).toBe(false)
    expect(diff.find('.diff-empty').exists()).toBe(false)

    const facts = view.find('.preview-facts')
    expect(facts.exists()).toBe(true)
    expect(facts.attributes('data-facts')).toBeDefined()
    const factItems = facts.findAll('.fact')
    expect(factItems.map(item => item.attributes('data-key'))).toEqual([
      'plugin', 'param.lookback', 'param.ridge', 'param.use_volume',
      'budget', 'trials', 'plan', 'seed',
    ])
    for (const item of factItems) {
      expect(item.find('small').exists()).toBe(true)
      expect(item.find('span').exists()).toBe(true)
    }
    const fact = (key: string) => facts.find(`.fact[data-key="${key}"]`)!
    expect(fact('plugin').find('small').text()).toBe('插件')
    expect(fact('plugin').find('span').text()).toBe('momentum · 1.2.0')
    expect(fact('param.lookback').find('small').text()).toBe('参数 lookback')
    expect(fact('param.lookback').find('span').text()).toBe('固定 5')
    expect(fact('param.ridge').find('span').text()).toBe('固定 0.1')
    expect(fact('param.use_volume').find('span').text()).toBe('搜索')
    expect(fact('budget').find('span').text()).toBe('2')
    expect(fact('trials').find('small').text()).toBe('试验上限')
    expect(fact('trials').find('span').text()).toBe('2')
    expect(fact('plan').find('span').text()).toBe('1 × 1 × 2')
    expect(fact('seed').find('span').text()).toBe('42')
    for (const hidden of ['generations', 'iterations', 'candidates', 'patience', 'min_delta']) {
      expect(view.find(`.fact[data-key="${hidden}"]`).exists(), hidden).toBe(false)
    }

    const toggle = view.find('button[data-action="facts-toggle"]')
    expect(toggle.exists()).toBe(true)
    expect(toggle.attributes('type')).toBe('button')
    expect(toggle.attributes('aria-expanded')).toBe('false')
    expect(toggle.text()).toBe('展开全部')
    await toggle.trigger('click')
    const expandedToggle = view.find('button[data-action="facts-toggle"]')
    expect(expandedToggle.attributes('aria-expanded')).toBe('true')
    expect(expandedToggle.text()).toBe('收起')
    expect(view.find('.preview-facts').findAll('.fact').map(item => item.attributes('data-key'))).toEqual([
      'plugin', 'param.lookback', 'param.ridge', 'param.use_volume',
      'budget', 'trials', 'plan', 'seed',
      'generations', 'iterations', 'candidates', 'patience', 'min_delta',
    ])
    const expandedFact = (key: string) => view.find(`.fact[data-key="${key}"]`)!
    expect(expandedFact('generations').find('small').text()).toBe('最大代数')
    expect(expandedFact('generations').find('span').text()).toBe('1')
    expect(expandedFact('iterations').find('small').text()).toBe('每代轮数')
    expect(expandedFact('iterations').find('span').text()).toBe('1')
    expect(expandedFact('candidates').find('small').text()).toBe('每轮候选')
    expect(expandedFact('candidates').find('span').text()).toBe('2')
    expect(expandedFact('patience').find('small').text()).toBe('耐心代数')
    expect(expandedFact('patience').find('span').text()).toBe('1')
    expect(expandedFact('min_delta').find('small').text()).toBe('最小改善量')
    expect(expandedFact('min_delta').find('span').text()).toBe('0.01')

    const button = view.find('.summary-actions button.btn.primary[data-action="start-draft"]')
    expect(button.exists()).toBe(true)
    expect(button.attributes('type')).toBe('button')
    expect(button.attributes('disabled')).toBeUndefined()
    expect(button.text()).toContain('启动新任务')
  })

  it('renders L5 core facts and reveals folded plan identity on demand', async () => {
    const view = mount(LayerPreview, {
      props: { meta: l5Meta(), preview: l5Preview(), canStart: true },
    })
    const heading = view.find('h3')
    expect(heading.text()).toContain('book-new')
    expect(view.find('.stage-tag').text()).toBe('L5')
    expect(view.find('.preview-status').text()).toBe('已修改 7 项')

    const diff = view.find('.diff-section')
    const rows = diff.findAll('.diff-row')
    expect(rows.map(row => row.attributes('data-key'))).toEqual([
      'name', 'mode', 'end_excl', 'symbols', 'initial_cash', 'fee_bps', 'slippage_bps',
    ])
    const row = (key: string) => rows.find(item => item.attributes('data-key') === key)!
    expect(row('mode').find('.diff-label').text()).toBe('模式')
    expect(row('mode').find('del.before').text()).toBe('历史回放')
    expect(row('mode').find('strong.after').text()).toBe('每日模拟')
    expect(row('symbols').find('del.before').text()).toBe('AAA, BBB')
    expect(row('symbols').find('strong.after').text()).toBe('AAA, CCC')
    expect(row('fee_bps').find('del.before').text()).toBe('5 bp')
    expect(row('fee_bps').find('strong.after').text()).toBe('10 bp')
    expect(diff.find('.diff-row[data-key="start"]').exists()).toBe(false)
    expect(diff.find('.diff-row[data-key="benchmark"]').exists()).toBe(false)
    expect(diff.find('.diff-row[data-key="strategy"]').exists()).toBe(false)
    expect(diff.find('.diff-row[data-key="strategy_sha"]').exists()).toBe(false)

    const facts = view.find('.preview-facts')
    expect(facts.findAll('.fact').map(item => item.attributes('data-key'))).toEqual([
      'benchmark', 'mode', 'window', 'symbols', 'initial_cash', 'fee_bps', 'slippage_bps',
    ])
    const fact = (key: string) => facts.find(`.fact[data-key="${key}"]`)!
    expect(fact('benchmark').find('small').text()).toBe('固定基准')
    expect(fact('benchmark').find('span').text()).toBe('AAA')
    expect(fact('mode').find('span').text()).toBe('每日模拟')
    expect(fact('window').find('span').text()).toBe('2025-02-01 → 2025-04-01')
    expect(fact('symbols').find('span').text()).toBe('AAA, CCC')
    expect(fact('initial_cash').find('span').text()).toBe('1000')
    expect(fact('fee_bps').find('span').text()).toBe('10 bp')
    expect(fact('slippage_bps').find('span').text()).toBe('0 bp')
    for (const hidden of ['strategy', 'strategy_sha', 'plan_symbols', 'plan_window', 'frequency']) {
      expect(view.find(`.fact[data-key="${hidden}"]`).exists(), hidden).toBe(false)
    }

    const toggle = view.find('button[data-action="facts-toggle"]')
    expect(toggle.exists()).toBe(true)
    expect(toggle.attributes('aria-expanded')).toBe('false')
    expect(toggle.text()).toBe('展开全部')
    await toggle.trigger('click')
    expect(view.find('button[data-action="facts-toggle"]').attributes('aria-expanded')).toBe('true')
    expect(view.find('button[data-action="facts-toggle"]').text()).toBe('收起')
    expect(view.find('.preview-facts').findAll('.fact').map(item => item.attributes('data-key'))).toEqual([
      'benchmark', 'mode', 'window', 'symbols', 'initial_cash', 'fee_bps', 'slippage_bps',
      'strategy', 'strategy_sha', 'plan_symbols', 'plan_window', 'frequency',
    ])
    const expanded = (key: string) => view.find(`.fact[data-key="${key}"]`)!
    expect(expanded('strategy').find('small').text()).toBe('策略')
    expect(expanded('strategy').find('span').text()).toBe('dual_ma')
    expect(expanded('strategy_sha').find('small').text()).toBe('策略摘要')
    expect(expanded('strategy_sha').find('span').text()).toBe(sha('d'))
    expect(expanded('strategy_sha').find('span').attributes('title')).toBe(sha('d'))
    expect(expanded('plan_symbols').find('small').text()).toBe('计划标的')
    expect(expanded('plan_symbols').find('span').text()).toBe('AAA, BBB, CCC')
    expect(expanded('plan_window').find('small').text()).toBe('计划区间')
    expect(expanded('plan_window').find('span').text()).toBe('2025-01-02 → 2025-06-30')
    expect(expanded('frequency').find('small').text()).toBe('频率')
    expect(expanded('frequency').find('span').text()).toBe('1d')

    const button = view.find('button[data-action="start-draft"]')
    expect(button.text()).toContain('启动新模拟账户')
  })

  it('shows the empty diff state when nothing changed', async () => {
    const preview: AssistantPreview = {
      draft_id: 'draft-1',
      digest: sha('e'),
      config: researchInitial(),
      trials: 5,
    }
    const view = mount(LayerPreview, {
      props: { meta: researchMeta(), preview, canStart: true },
    })
    expect(view.find('.preview-status').text()).toBe('无变更')
    expect(view.findAll('.diff-row')).toHaveLength(0)
    expect(view.find('.diff-section').text()).toContain('变更（原值 → 草稿）')
    expect(view.find('.diff-empty').text()).toBe('与原配置一致')
    expect(view.findAll('.fact')).toHaveLength(8)
    expect(view.find('.fact[data-key="trials"] span').text()).toBe('5')
    await view.find('button[data-action="facts-toggle"]').trigger('click')
    expect(view.findAll('.fact')).toHaveLength(13)
  })

  it('disables start when canStart is false and emits start only when allowed', async () => {
    const view = mount(LayerPreview, {
      props: { meta: researchMeta(), preview: researchPreview(), canStart: false },
    })
    const button = view.find('button[data-action="start-draft"]')
    expect(button.attributes('disabled')).toBeDefined()
    await button.trigger('click')
    expect(view.emitted('start')).toBeUndefined()
    await view.setProps({ canStart: true })
    expect(view.find('button[data-action="start-draft"]').attributes('disabled')).toBeUndefined()
    await view.find('button[data-action="start-draft"]').trigger('click')
    expect(view.emitted('start')).toHaveLength(1)
  })

  it('recomputes labels and mode values after switching locale', async () => {
    const view = mount(LayerPreview, {
      props: { meta: researchMeta(), preview: researchPreview(), canStart: true },
    })
    expect(view.find('.preview-status').text()).toBe('已修改 7 项')
    const zhToggle = view.find('button[data-action="facts-toggle"]')
    expect(zhToggle.exists()).toBe(true)
    expect(zhToggle.text()).toBe('展开全部')
    await zhToggle.trigger('click')
    expect(view.find('button[data-action="facts-toggle"]').text()).toBe('收起')
    expect(view.find('.fact[data-key="generations"] small').text()).toBe('最大代数')
    setLocale('en')
    await nextTick()
    expect(view.find('.preview-status').text()).toBe('7 changed')
    expect(view.find('button[data-action="facts-toggle"]').text()).toBe('Show less')
    expect(view.find('.fact[data-key="generations"] small').text()).toBe('Max generations')
    expect(view.find('.fact[data-key="patience"] small').text()).toBe('Patience generations')
    expect(view.find('.fact[data-key="min_delta"] small').text()).toBe('Minimum improvement')
    expect(view.find('.diff-section').text()).toContain('Changes (original → draft)')
    expect(view.find('.diff-row[data-key="param.lookback"] .diff-label').text()).toBe('Parameter lookback')
    expect(view.find('.fact[data-key="plugin"] small').text()).toBe('Plugin')
    expect(view.find('.fact[data-key="param.lookback"] span').text()).toBe('Fixed 5')
    expect(view.find('.fact[data-key="param.use_volume"] span').text()).toBe('Search')
    expect(view.find('.fact[data-key="trials"] small').text()).toBe('Effective trials')
    expect(view.find('button[data-action="start-draft"]').text()).toContain('Start new study')
    expect(view.find('.stage-tag').text()).toBe('L2')
    expect(view.find('h3').text()).toContain('factor-v2')

    setLocale('zh-CN')
    await nextTick()
    expect(view.find('button[data-action="facts-toggle"]').text()).toBe('收起')
    expect(view.find('.fact[data-key="generations"] small').text()).toBe('最大代数')
    setLocale('en')
    await nextTick()
    expect(view.find('button[data-action="facts-toggle"]').text()).toBe('Show less')

    const l5 = mount(LayerPreview, {
      props: { meta: l5Meta(), preview: l5Preview(), canStart: true },
    })
    expect(l5.find('.preview-status').text()).toBe('7 changed')
    expect(l5.find('.diff-row[data-key="mode"] del.before').text()).toBe('Replay')
    expect(l5.find('.diff-row[data-key="mode"] strong.after').text()).toBe('Daily simulation')
    expect(l5.find('.fact[data-key="window"] span').text()).toBe('2025-02-01 → 2025-04-01')
    expect(l5.find('.fact[data-key="benchmark"] small').text()).toBe('Fixed benchmark')
    expect(l5.find('.fact[data-key="mode"] span').text()).toBe('Daily simulation')
    expect(l5.find('button[data-action="start-draft"]').text()).toContain('Start new simulation')
    const l5Toggle = l5.find('button[data-action="facts-toggle"]')
    expect(l5Toggle.exists()).toBe(true)
    expect(l5Toggle.text()).toBe('Show all')
    await l5Toggle.trigger('click')
    expect(l5.find('button[data-action="facts-toggle"]').text()).toBe('Show less')
    expect(l5.find('.fact[data-key="strategy"] small').text()).toBe('Strategy')
    expect(l5.find('.fact[data-key="strategy_sha"] small').text()).toBe('Strategy digest')
    expect(l5.find('.fact[data-key="plan_symbols"] small').text()).toBe('Plan symbols')
    expect(l5.find('.fact[data-key="plan_window"] small').text()).toBe('Plan range')
    expect(l5.find('.fact[data-key="frequency"] small').text()).toBe('Frequency')

    const same = mount(LayerPreview, {
      props: {
        meta: researchMeta(),
        preview: { draft_id: 'draft-1', digest: sha('e'), config: researchInitial(), trials: 5 },
        canStart: true,
      },
    })
    expect(same.find('.preview-status').text()).toBe('No changes')
    expect(same.find('.diff-empty').text()).toBe('Same as original settings')
  })

  it('updates when the preview prop changes without mutating props', async () => {
    const meta = researchMeta()
    const preview = researchPreview()
    const props = Object.freeze({ meta, preview, canStart: true })
    const snapshot = JSON.stringify(props)
    const view = mount(LayerPreview, { props })
    await view.setProps({
      preview: {
        draft_id: 'draft-2',
        digest: sha('f'),
        config: researchInitial({
          name: 'factor-v3',
          params: { plugin: 'momentum', lookback: 5 },
        }),
        trials: 5,
      },
    })
    expect(view.find('h3').text()).toContain('factor-v3')
    expect(JSON.stringify(props)).toBe(snapshot)
    expect(view.find('.preview-status').text()).toBe('已修改 2 项')
    expect(view.findAll('.diff-row').map(row => row.attributes('data-key'))).toEqual([
      'name', 'param.lookback',
    ])
  })

  it('abbreviates long core values in the collapsed view with a full title and reveals them on expand', async () => {
    const longSymbols = ['AAA', 'BBB', 'CCC', 'DDD', 'EEE', 'FFF', 'GGG', 'HHH', 'III']
    const symbolsText = longSymbols.join(', ')
    const longStrategy = 'strategies/very_long_dual_ma_definition.py'
    const meta = l5Meta({
      plans: [plan({ strategy: longStrategy, symbols: longSymbols })],
      initial: l5Initial({ strategy: longStrategy, symbols: longSymbols }),
    })
    const preview: AssistantPreview = {
      draft_id: 'draft-1',
      digest: sha('e'),
      config: l5Initial({ name: 'book-long', strategy: longStrategy, symbols: longSymbols }),
      trials: null,
    }
    const view = mount(LayerPreview, { props: { meta, preview, canStart: true } })
    const symbolsFact = view.find('.fact[data-key="symbols"]')
    expect(symbolsFact.find('span').text()).toBe(`${symbolsText.slice(0, 28)}…`)
    expect(symbolsFact.find('span').attributes('title')).toBe(symbolsText)
    expect(symbolsFact.attributes('title')).toBe(symbolsText)
    expect(view.find('.fact[data-key="strategy"]').exists()).toBe(false)
    expect(view.find('.fact[data-key="strategy_sha"]').exists()).toBe(false)

    await view.find('button[data-action="facts-toggle"]').trigger('click')
    expect(view.find('.fact[data-key="symbols"] span').text()).toBe(symbolsText)
    expect(view.find('.fact[data-key="plan_symbols"] span').text()).toBe(symbolsText)
    expect(view.find('.fact[data-key="plan_symbols"] span').attributes('title')).toBe(symbolsText)
    expect(view.find('.fact[data-key="strategy"] span').text()).toBe(longStrategy)
    expect(view.find('.fact[data-key="strategy_sha"] span').text()).toBe(sha('d'))
    expect(view.find('.fact[data-key="strategy_sha"] span').attributes('title')).toBe(sha('d'))
  })

  it('localizes the facts toggle and start button in English and keeps start disabled', async () => {
    setLocale('en')
    const view = mount(LayerPreview, {
      props: { meta: researchMeta(), preview: researchPreview(), canStart: false },
    })
    const toggle = view.find('button[data-action="facts-toggle"]')
    expect(toggle.exists()).toBe(true)
    expect(toggle.text()).toBe('Show all')
    expect(toggle.attributes('aria-expanded')).toBe('false')
    const start = view.find('button[data-action="start-draft"]')
    expect(start.attributes('disabled')).toBeDefined()
    expect(start.text()).toContain('Start new study')
    await toggle.trigger('click')
    expect(view.find('button[data-action="facts-toggle"]').text()).toBe('Show less')
    expect(view.find('.fact[data-key="generations"] small').text()).toBe('Max generations')
    expect(view.find('.fact[data-key="min_delta"] small').text()).toBe('Minimum improvement')
    await start.trigger('click')
    expect(view.emitted('start')).toBeUndefined()

    const l5 = mount(LayerPreview, {
      props: { meta: l5Meta(), preview: l5Preview(), canStart: false },
    })
    const l5Start = l5.find('button[data-action="start-draft"]')
    expect(l5Start.attributes('disabled')).toBeDefined()
    expect(l5Start.text()).toContain('Start new simulation')
    const l5Toggle = l5.find('button[data-action="facts-toggle"]')
    expect(l5Toggle.exists()).toBe(true)
    expect(l5Toggle.text()).toBe('Show all')
    await l5Toggle.trigger('click')
    expect(l5.find('button[data-action="facts-toggle"]').text()).toBe('Show less')
    expect(l5.find('.fact[data-key="strategy"] small').text()).toBe('Strategy')
    expect(l5.find('.fact[data-key="strategy_sha"] small').text()).toBe('Strategy digest')
    expect(l5.find('.fact[data-key="plan_symbols"] small').text()).toBe('Plan symbols')
    expect(l5.find('.fact[data-key="plan_window"] small').text()).toBe('Plan range')
    expect(l5.find('.fact[data-key="frequency"] small').text()).toBe('Frequency')
  })

  it('toggles folded facts back off and keeps diff before facts and the start action', async () => {
    const view = mount(LayerPreview, {
      props: { meta: researchMeta(), preview: researchPreview(), canStart: true },
    })
    expect(view.find('.fact[data-key="patience"]').exists()).toBe(false)
    await view.find('button[data-action="facts-toggle"]').trigger('click')
    expect(view.find('.fact[data-key="patience"]').exists()).toBe(true)
    await view.find('button[data-action="facts-toggle"]').trigger('click')
    expect(view.find('.fact[data-key="patience"]').exists()).toBe(false)
    const toggle = view.find('button[data-action="facts-toggle"]')
    expect(toggle.attributes('aria-expanded')).toBe('false')
    expect(toggle.text()).toBe('展开全部')
    const html = view.html()
    expect(html.indexOf('data-diff')).toBeGreaterThan(-1)
    expect(html.indexOf('data-diff')).toBeLessThan(html.indexOf('data-facts'))
    expect(html.indexOf('data-facts')).toBeLessThan(html.indexOf('data-action="start-draft"'))
  })
})
