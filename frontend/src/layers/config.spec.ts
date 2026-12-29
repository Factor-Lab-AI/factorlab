import { describe, expect, it } from 'vitest'
import {
  parseAssistantMeta,
  parseGenerateResult,
  parseStartResult,
  validateAssistantMessage,
  validateAssistantName,
} from './config'
import type { AssistantExpectation } from './config'
import type { AssistantMeta, ResearchAssistantConfig } from './types'
import type { Plan } from '../books/types'
import type { Plugin } from '../research/types'

function sha(ch: string): string {
  return ch.repeat(64)
}

function deepFreeze<T>(value: T): T {
  if (value !== null && typeof value === 'object') {
    Object.freeze(value)
    for (const child of Object.values(value as Record<string, unknown>)) deepFreeze(child)
  }
  return value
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

function researchInitial(over: Record<string, unknown> = {}): Record<string, unknown> {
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

function l5Config(over: Record<string, unknown> = {}): Record<string, unknown> {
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

function localChannel(over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    provider: 'LOCAL_RULES',
    name: 'Offline rules',
    mode: 'local',
    installed: true,
    auth: 'ready',
    models: [{ id: 'rules', efforts: [] }],
    revision: 'rev-1',
    description: 'Offline deterministic rules',
    ...over,
  }
}

function rawMeta(over: Record<string, unknown> = {}): Record<string, unknown> {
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

function rawL5Meta(over: Record<string, unknown> = {}): Record<string, unknown> {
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
    initial: l5Config(),
    catalog: [],
    plans: [plan()],
    ...over,
  }
}

function expectFor(over: Partial<AssistantExpectation> = {}): AssistantExpectation {
  return { layer: 'L2', source: '', target: '', ...over }
}

function parseResearch(
  initial: unknown,
  opts: { catalog?: Plugin[]; target?: string; expectedTarget?: string } = {},
): AssistantMeta | null {
  return parseAssistantMeta(
    rawMeta({
      initial,
      catalog: opts.catalog ?? [plugin()],
      target: opts.target ?? 'momentum',
    }),
    { layer: 'L2', source: '', target: opts.expectedTarget ?? '' },
  )
}

function parseL5(initial: unknown, plans: Plan[] = [plan()], target = 'dual_ma'): AssistantMeta | null {
  return parseAssistantMeta(
    rawL5Meta({ initial, plans, target }),
    { layer: 'L5', source: '', target: '' },
  )
}

function metaResearch(over: Partial<AssistantMeta> = {}): AssistantMeta {
  return {
    run_id: 'run-1',
    layer: 'L2',
    source: '',
    source_name: '',
    target: 'momentum',
    binding: sha('a'),
    skill: { name: 'factorlab-factors', sha256: sha('b') },
    local: localChannel() as unknown as AssistantMeta['local'],
    calls_enabled: false,
    initial: researchInitial() as unknown as ResearchAssistantConfig,
    catalog: [plugin()],
    plans: [],
    ...over,
  }
}

function metaL5(over: Partial<AssistantMeta> = {}): AssistantMeta {
  return {
    run_id: 'run-1',
    layer: 'L5',
    source: '',
    source_name: '',
    target: 'dual_ma',
    binding: sha('a'),
    skill: { name: 'factorlab-replay', sha256: sha('b') },
    local: localChannel() as unknown as AssistantMeta['local'],
    calls_enabled: false,
    initial: l5Config() as unknown as AssistantMeta['initial'],
    catalog: [],
    plans: [plan()],
    ...over,
  }
}

function rawPreviewResearch(over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    draft_id: 'draft-1',
    digest: 'digest-1',
    config: researchInitial({ name: 'new-name' }),
    trials: 4,
    ...over,
  }
}

function rawPreviewL5(over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    draft_id: 'draft-1',
    digest: 'digest-1',
    config: l5Config({ name: 'new-book' }),
    trials: null,
    ...over,
  }
}

describe('validateAssistantName', () => {
  it('accepts trimmed strings of 1..80 UTF-16 code units', () => {
    expect(validateAssistantName('a')).toBe(true)
    expect(validateAssistantName('  factor run  ')).toBe(true)
    expect(validateAssistantName('a'.repeat(80))).toBe(true)
    expect(validateAssistantName(` ${'a'.repeat(80)} `)).toBe(true)
    expect(validateAssistantName('中'.repeat(80))).toBe(true)
  })

  it('rejects blank, overlong and non-string names', () => {
    expect(validateAssistantName('')).toBe(false)
    expect(validateAssistantName('   ')).toBe(false)
    expect(validateAssistantName('a'.repeat(81))).toBe(false)
    expect(validateAssistantName(` ${'a'.repeat(81)} `)).toBe(false)
    expect(validateAssistantName(null)).toBe(false)
    expect(validateAssistantName(undefined)).toBe(false)
    expect(validateAssistantName(42)).toBe(false)
    expect(validateAssistantName({ name: 'a' })).toBe(false)
  })
})

describe('validateAssistantMessage', () => {
  it('accepts trimmed messages of 1..2400 characters', () => {
    expect(validateAssistantMessage('lookback=5')).toBe(true)
    expect(validateAssistantMessage(` ${'x'.repeat(2400)} `)).toBe(true)
    expect(validateAssistantMessage('中'.repeat(2400))).toBe(true)
  })

  it('rejects blank, overlong and non-string messages', () => {
    expect(validateAssistantMessage('')).toBe(false)
    expect(validateAssistantMessage(' \n\t ')).toBe(false)
    expect(validateAssistantMessage('x'.repeat(2401))).toBe(false)
    expect(validateAssistantMessage(null)).toBe(false)
    expect(validateAssistantMessage(123)).toBe(false)
    expect(validateAssistantMessage(['x'])).toBe(false)
  })
})

describe('parseAssistantMeta research layers', () => {
  it('parses a complete research meta without mutating the frozen input', () => {
    const raw = deepFreeze(rawMeta({ source: 'run-old', source_name: 'Old run' }))
    const parsed = parseAssistantMeta(raw, { layer: 'L2', source: 'run-old', target: 'momentum' })
    expect(parsed).toEqual({
      run_id: 'run-1',
      layer: 'L2',
      source: 'run-old',
      source_name: 'Old run',
      target: 'momentum',
      binding: sha('a'),
      skill: { name: 'factorlab-factors', sha256: sha('b') },
      local: localChannel(),
      calls_enabled: false,
      initial: researchInitial(),
      catalog: [plugin()],
      plans: [],
    })
    expect(parsed).not.toBe(raw)
    expect(parsed!.catalog).not.toBe(raw.catalog)
    expect(parsed!.local.models).not.toBe((raw.local as Record<string, unknown>).models)
    expect(parsed!.initial).not.toBe(raw.initial)
    expect(parsed!.skill).not.toBe(raw.skill)
  })

  it('accepts L3 and L4 when the expected layer matches', () => {
    for (const layer of ['L3', 'L4'] as const) {
      const raw = rawMeta({ layer, initial: researchInitial({ layer }) })
      const parsed = parseAssistantMeta(raw, { layer, source: '', target: '' })
      expect(parsed?.layer, layer).toBe(layer)
      expect((parsed?.initial as unknown as Record<string, unknown>).layer, layer).toBe(layer)
    }
  })

  it('rejects non-plain envelopes and mistyped top-level fields', () => {
    for (const bad of [null, undefined, 7, 'x', [], new Date()]) {
      expect(parseAssistantMeta(bad, expectFor())).toBeNull()
    }
    expect(parseAssistantMeta(rawMeta({ run_id: '' }), expectFor())).toBeNull()
    expect(parseAssistantMeta(rawMeta({ run_id: 1 }), expectFor())).toBeNull()
    expect(parseAssistantMeta(rawMeta({ source_name: null }), expectFor())).toBeNull()
    expect(parseAssistantMeta(rawMeta({ binding: sha('A') }), expectFor())).toBeNull()
    expect(parseAssistantMeta(rawMeta({ binding: 'a'.repeat(63) }), expectFor())).toBeNull()
    expect(parseAssistantMeta(rawMeta({ binding: 'g'.repeat(64) }), expectFor())).toBeNull()
    expect(parseAssistantMeta(rawMeta({ binding: 5 }), expectFor())).toBeNull()
    expect(parseAssistantMeta(rawMeta({ calls_enabled: 'false' }), expectFor())).toBeNull()
    expect(parseAssistantMeta(rawMeta({ skill: null }), expectFor())).toBeNull()
    expect(parseAssistantMeta(rawMeta({ skill: { name: '', sha256: sha('b') } }), expectFor())).toBeNull()
    expect(parseAssistantMeta(rawMeta({ skill: { name: 1, sha256: sha('b') } }), expectFor())).toBeNull()
    expect(parseAssistantMeta(rawMeta({ skill: { name: 'x', sha256: sha('B') } }), expectFor())).toBeNull()
    expect(parseAssistantMeta(rawMeta({ skill: { name: 'x', sha256: 'b'.repeat(63) } }), expectFor())).toBeNull()
  })

  it('enforces expected layer and source exactly', () => {
    expect(parseAssistantMeta(rawMeta(), { layer: 'L3', source: '', target: '' })).toBeNull()
    expect(parseAssistantMeta(rawMeta({ source: 'run-old' }), { layer: 'L2', source: '', target: '' })).toBeNull()
    expect(parseAssistantMeta(rawMeta({ source: '' }), { layer: 'L2', source: 'run-old', target: '' })).toBeNull()
    const ok = parseAssistantMeta(
      rawMeta({ source: 'run-old', source_name: 'Old' }),
      { layer: 'L2', source: 'run-old', target: '' },
    )
    expect(ok?.source).toBe('run-old')
    expect(ok?.source_name).toBe('Old')
  })

  it('validates target against expectation and directory', () => {
    expect(parseAssistantMeta(rawMeta(), { layer: 'L2', source: '', target: 'other' })).toBeNull()
    expect(parseAssistantMeta(rawMeta({ target: 3 }), expectFor())).toBeNull()
    expect(parseAssistantMeta(rawMeta({ target: '' }), expectFor())).toBeNull()
    expect(parseAssistantMeta(rawMeta({ target: 'unknown' }), expectFor())).toBeNull()
    expect(parseAssistantMeta(rawMeta({ target: 'momentum' }), expectFor())?.target).toBe('momentum')
    const empty = rawMeta({
      target: '',
      catalog: [],
      initial: researchInitial({ params: { plugin: '' } }),
    })
    expect(parseAssistantMeta(empty, expectFor())?.target).toBe('')
    expect(parseAssistantMeta({ ...empty, target: 'momentum' }, expectFor())).toBeNull()
    const explicit = rawMeta({
      target: 'momentum',
      catalog: [],
      initial: researchInitial({ params: { plugin: '' } }),
    })
    expect(parseAssistantMeta(explicit, { layer: 'L2', source: '', target: 'momentum' })?.target).toBe('momentum')
  })

  it('validates the local channel structure strictly', () => {
    const bads: Array<Record<string, unknown>> = [
      { provider: '' },
      { name: 1 },
      { mode: null },
      { installed: 'true' },
      { auth: 3 },
      { revision: false },
      { description: [] },
      { models: 'x' },
      { models: [null] },
      { models: [{ id: '', efforts: [] }] },
      { models: [{ id: 'x', efforts: 'low' }] },
      { models: [{ id: 'x', efforts: [1] }] },
    ]
    for (const over of bads) {
      expect(parseAssistantMeta(rawMeta({ local: localChannel(over) }), expectFor()), JSON.stringify(over)).toBeNull()
    }
    expect(parseAssistantMeta(rawMeta({ local: null }), expectFor())).toBeNull()
    const emptyModels = parseAssistantMeta(rawMeta({ local: localChannel({ models: [] }) }), expectFor())
    expect(emptyModels?.local.models).toEqual([])
    const withEfforts = parseAssistantMeta(
      rawMeta({
        local: localChannel({
          models: [{ id: 'rules', efforts: ['low', 'high'] }, { id: 'fast', efforts: [] }],
        }),
      }),
      expectFor(),
    )
    expect(withEfforts?.local.models).toEqual([
      { id: 'rules', efforts: ['low', 'high'] },
      { id: 'fast', efforts: [] },
    ])
  })

  it('validates catalog plugins, choice values, duplicate ids and prototype keys', () => {
    const badPlugins: unknown[] = [
      null,
      [],
      { id: '', version: '1', params: {}, choices: {} },
      { id: 'p', version: '', params: {}, choices: {} },
      { id: 'p', version: '1', params: [], choices: {} },
      { id: 'p', version: '1', params: { a: null }, choices: {} },
      { id: 'p', version: '1', params: { a: [] }, choices: {} },
      { id: 'p', version: '1', params: { a: Number.NaN }, choices: {} },
      { id: 'p', version: '1', params: { a: Number.POSITIVE_INFINITY }, choices: {} },
      { id: 'p', version: '1', params: {}, choices: [] },
      { id: 'p', version: '1', params: {}, choices: { a: [] } },
      { id: 'p', version: '1', params: {}, choices: { a: [null] } },
      { id: 'p', version: '1', params: {}, choices: { a: [{}] } },
      { id: 'p', version: '1', params: {}, choices: { a: [Number.NaN] } },
    ]
    for (const item of badPlugins) {
      const raw = rawMeta({
        catalog: [item],
        target: 'momentum',
        initial: researchInitial({ params: { plugin: '' } }),
      })
      expect(parseAssistantMeta(raw, expectFor()), JSON.stringify(item)).toBeNull()
    }
    expect(parseAssistantMeta(rawMeta({ catalog: 'nope' }), expectFor())).toBeNull()
    expect(parseAssistantMeta(rawMeta({ catalog: [plugin(), plugin()] }), expectFor())).toBeNull()
    const valid = rawMeta({
      target: 'other',
      catalog: [plugin({ id: 'other', version: '9', params: { x: true }, choices: { x: ['s', true, 2.5] } })],
      initial: researchInitial({ params: { plugin: 'other', x: true } }),
    })
    expect(parseAssistantMeta(valid, expectFor())?.catalog).toEqual([
      { id: 'other', version: '9', params: { x: true }, choices: { x: ['s', true, 2.5] } },
    ])
    // prototype-looking keys must only match own choice keys
    expect(parseResearch(researchInitial({ params: { plugin: 'momentum', hasOwnProperty: 1 } }))).toBeNull()
    const rawParams = JSON.parse('{"plugin":"momentum","lookback":3,"__proto__":1}') as Record<string, unknown>
    expect(parseResearch(researchInitial({ params: rawParams }))).toBeNull()
    expect(({} as Record<string, unknown>).lookback).toBeUndefined()
  })

  it('validates L5 plans: identity, symbols, real dates, ordering and numbers', () => {
    const bads: Array<Record<string, unknown>> = [
      { strategy: '' },
      { strategy_sha: '' },
      { symbols: [] },
      { symbols: [''] },
      { symbols: 'AAA' },
      { start: '2025-1-1' },
      { start: '20250101' },
      { start: '2025-13-01' },
      { start: '2025-00-10' },
      { start: '2025-02-30' },
      { start: '2025-02-29' },
      { end_excl: '2025-04-31' },
      { end_excl: '2024-02-30' },
      { start: '2025-06-30', end_excl: '2025-06-30' },
      { start: '2025-07-01', end_excl: '2025-06-30' },
      { benchmark: '' },
      { fee_bps: Number.NaN },
      { fee_bps: '10' },
      { slippage_bps: Number.POSITIVE_INFINITY },
      { initial_cash: Number.NaN },
      { initial_cash: '1000' },
    ]
    for (const over of bads) {
      const raw = rawL5Meta({ plans: [plan(over as Partial<Plan>)] })
      expect(parseAssistantMeta(raw, { layer: 'L5', source: '', target: '' }), JSON.stringify(over)).toBeNull()
    }
    const { initial_cash: _drop, ...noCash } = plan({ start: '2024-02-29', end_excl: '2024-03-01' })
    const leap = parseAssistantMeta(
      rawL5Meta({
        plans: [noCash],
        initial: l5Config({ start: '2024-02-29', end_excl: '2024-03-01' }),
      }),
      { layer: 'L5', source: '', target: '' },
    )
    expect(leap?.plans).toHaveLength(1)
    expect(leap?.plans[0].initial_cash).toBeUndefined()
    const negativeFees = parseAssistantMeta(
      rawL5Meta({ plans: [plan({ fee_bps: -1, slippage_bps: -2 })] }),
      { layer: 'L5', source: '', target: '' },
    )
    expect(negativeFees?.plans[0].fee_bps).toBe(-1)
    expect(parseAssistantMeta(rawL5Meta({ plans: 'nope' }), { layer: 'L5', source: '', target: '' })).toBeNull()
    expect(parseAssistantMeta(rawL5Meta({ plans: [null] }), { layer: 'L5', source: '', target: '' })).toBeNull()
  })

  it('validates research initial keys, name and numeric ranges', () => {
    expect(parseResearch(null)).toBeNull()
    expect(parseResearch([])).toBeNull()
    expect(parseResearch(researchInitial({ design: { version: 2 } }))).toBeNull()
    expect(parseResearch(researchInitial({ extra: 1 }))).toBeNull()
    expect(parseResearch(researchInitial({ name: 7 }))).toBeNull()
    expect(parseResearch(researchInitial({ name: '' }))?.initial).toBeTruthy()
    expect(parseResearch(researchInitial({ name: '   ' }))?.initial).toBeTruthy()
    expect(parseResearch(researchInitial({ name: 'a'.repeat(80) }))?.initial).toBeTruthy()
    expect(parseResearch(researchInitial({ name: 'a'.repeat(81) }))).toBeNull()
    expect(parseResearch(researchInitial({ name: ` ${'a'.repeat(80)} ` }))?.initial).toBeTruthy()
    expect(parseResearch(researchInitial({ layer: 'L3' }))).toBeNull()
    expect(parseResearch(researchInitial({ dataset: 'other' }))).toBeNull()
    const { patience: _patience, ...missing } = researchInitial()
    expect(parseResearch(missing)).toBeNull()
    for (const key of ['generations', 'iterations', 'candidates', 'budget']) {
      expect(parseResearch(researchInitial({ [key]: 0 })), key).toBeNull()
      expect(parseResearch(researchInitial({ [key]: 10001 })), key).toBeNull()
      expect(parseResearch(researchInitial({ [key]: 1.5 })), key).toBeNull()
      expect(parseResearch(researchInitial({ [key]: '2' })), key).toBeNull()
      expect(parseResearch(researchInitial({ [key]: true })), key).toBeNull()
      expect(parseResearch(researchInitial({ [key]: 1 }))?.initial, key).toBeTruthy()
      expect(parseResearch(researchInitial({ [key]: 10000 }))?.initial, key).toBeTruthy()
    }
    expect(parseResearch(researchInitial({ patience: -1 }))).toBeNull()
    expect(parseResearch(researchInitial({ patience: 10001 }))).toBeNull()
    expect(parseResearch(researchInitial({ patience: 1.5 }))).toBeNull()
    expect(parseResearch(researchInitial({ patience: 0 }))?.initial).toBeTruthy()
    expect(parseResearch(researchInitial({ patience: 10000 }))?.initial).toBeTruthy()
    expect(parseResearch(researchInitial({ min_delta: -0.1 }))).toBeNull()
    expect(parseResearch(researchInitial({ min_delta: Number.NaN }))).toBeNull()
    expect(parseResearch(researchInitial({ min_delta: Number.POSITIVE_INFINITY }))).toBeNull()
    expect(parseResearch(researchInitial({ min_delta: '0.1' }))).toBeNull()
    expect(parseResearch(researchInitial({ min_delta: 0 }))?.initial).toBeTruthy()
    expect(parseResearch(researchInitial({ min_delta: 2.5 }))?.initial).toBeTruthy()
    for (const seed of [0, -3, 7, 100000]) {
      expect(parseResearch(researchInitial({ seed }))?.initial, `seed ${seed}`).toBeTruthy()
    }
    for (const seed of [1.5, '7', true, Number.NaN, Number.POSITIVE_INFINITY, null]) {
      expect(parseResearch(researchInitial({ seed })), `seed ${String(seed)}`).toBeNull()
    }
    expect(parseResearch(researchInitial({ profile_id: 'p1' }))).toBeNull()
  })

  it('validates research plugin and fixed params against catalog choices', () => {
    const catalog = [
      plugin(),
      plugin({ id: 'value', version: '2.0.0', params: { window: 5 }, choices: { window: [5, 20] } }),
    ]
    expect(parseResearch(researchInitial({ params: null }))).toBeNull()
    expect(parseResearch(researchInitial({ params: [] }))).toBeNull()
    expect(parseResearch(researchInitial({ params: {} }))).toBeNull()
    expect(parseResearch(researchInitial({ params: { plugin: 1 } }))).toBeNull()
    expect(parseResearch(researchInitial({ params: { plugin: '' } }))).toBeNull()
    expect(parseResearch(researchInitial({ params: { plugin: 'unknown' } }))).toBeNull()
    expect(parseResearch(researchInitial({ params: { plugin: 'value' } }), { catalog, target: 'momentum' })).toBeNull()
    expect(parseResearch(researchInitial({ params: { plugin: 'momentum', extra: 1 } }))).toBeNull()
    expect(parseResearch(researchInitial({ params: { plugin: 'momentum', lookback: 4 } }))).toBeNull()
    expect(parseResearch(researchInitial({ params: { plugin: 'momentum', lookback: '3' } }))).toBeNull()
    expect(parseResearch(researchInitial({ params: { plugin: 'momentum', use_volume: 1 } }))).toBeNull()
    expect(parseResearch(researchInitial({ params: { plugin: 'momentum', lookback: 5, use_volume: true } }))?.initial)
      .toMatchObject({ params: { plugin: 'momentum', lookback: 5, use_volume: true } })
    expect(parseResearch(researchInitial({ params: { plugin: 'momentum' } }))?.initial)
      .toMatchObject({ params: { plugin: 'momentum' } })
    expect(
      parseResearch(researchInitial({ params: { plugin: 'value', window: 20 } }), { catalog, target: 'value' })?.initial,
    ).toMatchObject({ params: { plugin: 'value', window: 20 } })
  })

  it('accepts empty-catalog research initial with structural checks only', () => {
    expect(parseResearch(researchInitial({ params: { plugin: '' } }), { catalog: [], target: '' })?.initial)
      .toMatchObject({ params: { plugin: '' } })
    expect(
      parseResearch(researchInitial({ params: { plugin: 'momentum', lookback: 3 } }), { catalog: [], target: '' })?.initial,
    ).toMatchObject({ params: { plugin: 'momentum', lookback: 3 } })
    expect(parseResearch(researchInitial({ params: { plugin: '' } }), { catalog: [], target: 'momentum' })).toBeNull()
    expect(parseResearch(researchInitial({ params: { plugin: '', bad: null } }), { catalog: [], target: '' })).toBeNull()
    expect(parseResearch(researchInitial({ params: { lookback: 3 } }), { catalog: [], target: '' })).toBeNull()
    expect(parseResearch(
      researchInitial({ generations: 0, params: { plugin: '' } }),
      { catalog: [], target: '' },
    )).toBeNull()
    expect(parseResearch(
      researchInitial({ dataset: 'other', params: { plugin: '' } }),
      { catalog: [], target: '' },
    )).toBeNull()
  })
})

describe('parseAssistantMeta L5', () => {
  it('parses a complete L5 meta and validates initial shape and ranges', () => {
    const raw = deepFreeze(rawL5Meta())
    const parsed = parseAssistantMeta(raw, { layer: 'L5', source: '', target: '' })
    expect(parsed).toEqual({
      run_id: 'run-1',
      layer: 'L5',
      source: '',
      source_name: '',
      target: 'dual_ma',
      binding: sha('a'),
      skill: { name: 'factorlab-replay', sha256: sha('b') },
      local: localChannel(),
      calls_enabled: false,
      initial: l5Config(),
      catalog: [],
      plans: [plan()],
    })
    expect(parsed).not.toBe(raw)
    expect(parsed!.plans).not.toBe(raw.plans)
    expect(parsed!.plans[0]).not.toBe((raw.plans as unknown[])[0])
    expect(parseL5(null)).toBeNull()
    expect(parseL5([])).toBeNull()
    expect(parseL5(l5Config({ design: { version: 2 } }))).toBeNull()
    expect(parseL5(l5Config({ extra: 1 }))).toBeNull()
    const { frequency: _frequency, ...missing } = l5Config()
    expect(parseL5(missing)).toBeNull()
    expect(parseL5(l5Config({ name: 1 }))).toBeNull()
    expect(parseL5(l5Config({ name: '' }))).toBeTruthy()
    expect(parseL5(l5Config({ name: '   ' }))).toBeTruthy()
    expect(parseL5(l5Config({ name: 'a'.repeat(80) }))).toBeTruthy()
    expect(parseL5(l5Config({ name: 'a'.repeat(81) }))).toBeNull()
    expect(parseL5(l5Config({ mode: 'live' }))).toBeNull()
    expect(parseL5(l5Config({ mode: 'daily' }))).toBeTruthy()
    expect(parseL5(l5Config({ strategy: 1 }))).toBeNull()
    expect(parseL5(l5Config({ strategy_sha: 1 }))).toBeNull()
    expect(parseL5(l5Config({ benchmark: 1 }))).toBeNull()
    expect(parseL5(l5Config({ frequency: '1m' }))).toBeNull()
    expect(parseL5(l5Config({ symbols: 'AAA' }))).toBeNull()
    expect(parseL5(l5Config({ symbols: [''] }))).toBeNull()
    expect(parseL5(l5Config({ symbols: ['AAA', 1] }))).toBeNull()
    expect(parseL5(l5Config({ symbols: [] }))).toBeNull()
    expect(parseL5(l5Config({ symbols: ['AAA', 'ZZZ'] }))).toBeNull()
    expect(parseL5(l5Config({ symbols: ['CCC'] }))).toBeTruthy()
    const badRanges: Array<[string, string]> = [
      ['2025-2-1', '2025-05-01'],
      ['2025-02-30', '2025-05-01'],
      ['2025-02-01', '2025-02-30'],
      ['2025-05-01', '2025-05-01'],
      ['2025-05-02', '2025-05-01'],
      ['2025-01-01', '2025-05-01'],
      ['2025-02-01', '2025-07-01'],
    ]
    for (const [start, end] of badRanges) {
      expect(parseL5(l5Config({ start, end_excl: end })), `${start}..${end}`).toBeNull()
    }
    expect(parseL5(l5Config({ start: '2025-01-02', end_excl: '2025-06-30' }))).toBeTruthy()
    for (const key of ['fee_bps', 'slippage_bps']) {
      expect(parseL5(l5Config({ [key]: -0.01 })), key).toBeNull()
      expect(parseL5(l5Config({ [key]: 10000 })), key).toBeNull()
      expect(parseL5(l5Config({ [key]: Number.NaN })), key).toBeNull()
      expect(parseL5(l5Config({ [key]: Number.POSITIVE_INFINITY })), key).toBeNull()
      expect(parseL5(l5Config({ [key]: '1' })), key).toBeNull()
      expect(parseL5(l5Config({ [key]: 0 })), key).toBeTruthy()
      expect(parseL5(l5Config({ [key]: 9999.99 })), key).toBeTruthy()
    }
    expect(parseL5(l5Config({ initial_cash: 0.5 }))).toBeNull()
    expect(parseL5(l5Config({ initial_cash: 0 }))).toBeNull()
    expect(parseL5(l5Config({ initial_cash: -10 }))).toBeNull()
    expect(parseL5(l5Config({ initial_cash: '100' }))).toBeNull()
    expect(parseL5(l5Config({ initial_cash: Number.NaN }))).toBeNull()
    expect(parseL5(l5Config({ initial_cash: 1 }))).toBeTruthy()
  })

  it('requires L5 initial to match a frozen plan identity, symbols and window', () => {
    expect(parseL5(l5Config({ strategy: 'other' }))).toBeNull()
    expect(parseL5(l5Config({ strategy_sha: sha('e') }))).toBeNull()
    expect(parseL5(l5Config({ benchmark: 'BBB' }))).toBeNull()
    const second = plan({
      strategy: 'second',
      strategy_sha: sha('e'),
      benchmark: 'BBB',
      symbols: ['BBB'],
      start: '2025-02-01',
      end_excl: '2025-03-01',
      initial_cash: 10,
    })
    const config = l5Config({
      strategy: 'second',
      strategy_sha: sha('e'),
      benchmark: 'BBB',
      symbols: ['BBB'],
      start: '2025-02-01',
      end_excl: '2025-03-01',
      initial_cash: 10,
    })
    expect(parseL5(config, [plan(), second], 'second')).toBeTruthy()
    expect(parseL5(config, [plan({ fee_bps: -5, slippage_bps: -1 }), second], 'second')).toBeTruthy()
  })

  it('accepts empty-plan L5 initial while still checking structure, ranges and dates', () => {
    const empty = l5Config({ symbols: [], strategy: '', strategy_sha: '', benchmark: '' })
    expect(parseL5(empty, [], '')).toBeTruthy()
    expect(parseL5(
      l5Config({ symbols: [], strategy: 'anything', strategy_sha: 'x', benchmark: 'y' }),
      [],
      '',
    )).toBeTruthy()
    expect(parseL5(l5Config({ symbols: [''] }), [], '')).toBeNull()
    expect(parseL5(l5Config({ symbols: [], start: '2025-02-30' }), [], '')).toBeNull()
    expect(parseL5(l5Config({ symbols: [], start: '2025-05-01', end_excl: '2025-05-01' }), [], '')).toBeNull()
    expect(parseL5(l5Config({ symbols: [], fee_bps: 10000 }), [], '')).toBeNull()
    expect(parseL5(l5Config({ symbols: [], initial_cash: 0 }), [], '')).toBeNull()
    expect(parseL5(l5Config({ symbols: [], generations: 1 }), [], '')).toBeNull()
  })

  it('validates L5 meta target against plans', () => {
    expect(parseAssistantMeta(
      rawL5Meta({ target: '' }),
      { layer: 'L5', source: '', target: '' },
    )).toBeNull()
    expect(parseAssistantMeta(
      rawL5Meta({ target: 'unknown' }),
      { layer: 'L5', source: '', target: '' },
    )).toBeNull()
    const empty = parseAssistantMeta(
      rawL5Meta({ target: '', plans: [], initial: l5Config({ symbols: [], strategy: '', strategy_sha: '', benchmark: '' }) }),
      { layer: 'L5', source: '', target: '' },
    )
    expect(empty?.target).toBe('')
    expect(parseAssistantMeta(
      rawL5Meta({
        target: 'dual_ma',
        plans: [],
        initial: l5Config({ symbols: [], strategy: '', strategy_sha: '', benchmark: '' }),
      }),
      { layer: 'L5', source: '', target: '' },
    )).toBeNull()
    expect(parseAssistantMeta(
      rawL5Meta({ target: 'dual_ma' }),
      { layer: 'L5', source: '', target: 'other' },
    )).toBeNull()
  })
})

describe('parseGenerateResult', () => {
  it('parses a valid ready research result without mutating input', () => {
    const raw = deepFreeze({ ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: rawPreviewResearch() })
    const parsed = parseGenerateResult(raw, metaResearch())
    expect(parsed).toEqual({
      ok: true,
      status: 'ready',
      answer: 'ASSISTANT_READY',
      preview: {
        draft_id: 'draft-1',
        digest: 'digest-1',
        config: researchInitial({ name: 'new-name' }),
        trials: 4,
      },
    })
    expect(parsed?.preview).not.toBe(raw.preview)
  })

  it('rejects invalid envelopes and statuses', () => {
    for (const bad of [null, [], 'x', 1, new Date()]) {
      expect(parseGenerateResult(bad, metaResearch())).toBeNull()
    }
    expect(parseGenerateResult({ status: 'ready', answer: 'x', preview: rawPreviewResearch() }, metaResearch())).toBeNull()
    expect(parseGenerateResult({ ok: false, status: 'ready', answer: 'x' }, metaResearch())).toBeNull()
    expect(parseGenerateResult({ ok: 'true', status: 'ready', answer: 'x' }, metaResearch())).toBeNull()
    expect(parseGenerateResult({ ok: true, status: 'unknown', answer: 'x' }, metaResearch())).toBeNull()
    expect(parseGenerateResult(
      { ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: rawPreviewResearch(), extra: 1 },
      metaResearch(),
    )).toBeNull()
    expect(parseGenerateResult(
      { ok: true, status: 'clarify', answer: 'Which one?', extra: 1 },
      metaResearch(),
    )).toBeNull()
    expect(parseGenerateResult({ ok: true, status: 'ready', preview: rawPreviewResearch() }, metaResearch())).toBeNull()
    expect(parseGenerateResult(
      { ok: true, status: 'ready', answer: 7, preview: rawPreviewResearch() },
      metaResearch(),
    )).toBeNull()
    expect(parseGenerateResult(
      { ok: true, status: 'ready', answer: '', preview: rawPreviewResearch() },
      metaResearch(),
    )).toBeNull()
    expect(parseGenerateResult(
      { ok: true, status: 'ready', answer: '   ', preview: rawPreviewResearch() },
      metaResearch(),
    )).toBeNull()
  })

  it('parses clarify without preview and rejects preview or blank answers', () => {
    expect(parseGenerateResult({ ok: true, status: 'clarify', answer: 'Use momentum or value?' }, metaResearch()))
      .toEqual({ ok: true, status: 'clarify', answer: 'Use momentum or value?' })
    expect(parseGenerateResult({ ok: true, status: 'clarify', answer: '' }, metaResearch())).toBeNull()
    expect(parseGenerateResult({ ok: true, status: 'clarify', answer: '  ' }, metaResearch())).toBeNull()
    expect(parseGenerateResult({ ok: true, status: 'clarify', answer: 'x', preview: null }, metaResearch())).toBeNull()
    expect(parseGenerateResult(
      { ok: true, status: 'clarify', answer: 'x', preview: rawPreviewResearch() },
      metaResearch(),
    )).toBeNull()
    expect(parseGenerateResult(
      { ok: true, status: 'clarify', answer: 'x', preview: undefined },
      metaResearch(),
    )).toBeNull()
  })

  it('parses cancelled only with an empty answer and no preview', () => {
    expect(parseGenerateResult({ ok: true, status: 'cancelled', answer: '' }, metaResearch()))
      .toEqual({ ok: true, status: 'cancelled', answer: '' })
    expect(parseGenerateResult({ ok: true, status: 'cancelled', answer: 'stopped' }, metaResearch())).toBeNull()
    expect(parseGenerateResult({ ok: true, status: 'cancelled' }, metaResearch())).toBeNull()
    expect(parseGenerateResult(
      { ok: true, status: 'cancelled', answer: '', preview: null },
      metaResearch(),
    )).toBeNull()
  })

  it('requires a strict research preview shape and trial bounds', () => {
    expect(parseGenerateResult({ ok: true, status: 'ready', answer: 'ASSISTANT_READY' }, metaResearch())).toBeNull()
    expect(parseGenerateResult(
      { ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: null },
      metaResearch(),
    )).toBeNull()
    const ready = (preview: Record<string, unknown>) =>
      parseGenerateResult({ ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview }, metaResearch())
    expect(ready(rawPreviewResearch({ extra: 1 }))).toBeNull()
    expect(ready(rawPreviewResearch({ draft_id: '' }))).toBeNull()
    expect(ready(rawPreviewResearch({ digest: '' }))).toBeNull()
    expect(ready(rawPreviewResearch({ digest: 3 }))).toBeNull()
    const { trials: _trials, ...noTrials } = rawPreviewResearch()
    expect(ready(noTrials)).toBeNull()
    for (const trials of [null, true, '4', 0, 4.5, 10001, 6]) {
      expect(ready(rawPreviewResearch({ trials })), `trials ${String(trials)}`).toBeNull()
    }
    expect(ready(rawPreviewResearch({ trials: 5 }))?.preview?.trials).toBe(5)
    expect(ready(rawPreviewResearch({ trials: 1 }))?.preview?.trials).toBe(1)
  })

  it('validates ready research config strictly with required name and target plugin', () => {
    const meta = metaResearch()
    const run = (config: Record<string, unknown>, override: AssistantMeta = meta) =>
      parseGenerateResult(
        { ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: rawPreviewResearch({ config }) },
        override,
      )
    expect(run(researchInitial({ name: '' }))).toBeNull()
    expect(run(researchInitial({ name: '   ' }))).toBeNull()
    expect(run(researchInitial({ name: 'a'.repeat(81) }))).toBeNull()
    expect(run(researchInitial({ name: 'a'.repeat(80) }))).not.toBeNull()
    expect(run(researchInitial({ design: { version: 2 } }))).toBeNull()
    expect(run(researchInitial({ extra: 1 }))).toBeNull()
    expect(run(researchInitial({ layer: 'L3' }))).toBeNull()
    expect(run(researchInitial({ profile_id: 'p1' }))).toBeNull()
    expect(run(
      researchInitial({ params: { plugin: 'other' } }),
      metaResearch({ catalog: [plugin(), plugin({ id: 'other', version: '1', params: {}, choices: {} })] }),
    )).toBeNull()
    expect(run(researchInitial({ params: { plugin: 'momentum', lookback: 4 } }))).toBeNull()
    expect(run(researchInitial({ params: { plugin: 'momentum', lookback: '3' } }))).toBeNull()
    expect(run(researchInitial({ params: { plugin: 'momentum', extra: 1 } }))).toBeNull()
    expect(run(researchInitial({ params: { plugin: 'missing' } }))).toBeNull()
    expect(run(
      researchInitial({ params: { plugin: '' } }),
      metaResearch({ catalog: [], target: '' }),
    )).toBeNull()
    expect(run(
      researchInitial({ params: { plugin: 'momentum' } }),
      metaResearch({ target: '' }),
    )).toBeNull()
    const ok = run(researchInitial({
      name: '新名称',
      params: { plugin: 'momentum', lookback: 5, ridge: 1, use_volume: false },
    }))
    expect(ok?.preview?.config).toEqual(researchInitial({
      name: '新名称',
      params: { plugin: 'momentum', lookback: 5, ridge: 1, use_volume: false },
    }))
  })

  it('validates ready L5 previews against plans and requires trials null', () => {
    const meta = metaL5()
    const run = (
      config: Record<string, unknown>,
      trials: unknown = null,
      override: AssistantMeta = meta,
    ) => parseGenerateResult(
      { ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: rawPreviewL5({ config, trials }) },
      override,
    )
    const direct = parseGenerateResult(
      { ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: rawPreviewL5() },
      meta,
    )
    expect(direct).toEqual({
      ok: true,
      status: 'ready',
      answer: 'ASSISTANT_READY',
      preview: {
        draft_id: 'draft-1',
        digest: 'digest-1',
        config: l5Config({ name: 'new-book' }),
        trials: null,
      },
    })
    expect(run(l5Config({ name: '' }))).toBeNull()
    expect(run(l5Config({ name: '   ' }))).toBeNull()
    expect(run(l5Config({ name: 'a'.repeat(81) }))).toBeNull()
    expect(run(l5Config(), 3)).toBeNull()
    expect(run(l5Config(), 0)).toBeNull()
    expect(run(l5Config(), 'null')).toBeNull()
    const noTrials = { ...rawPreviewL5() }
    delete noTrials.trials
    expect(parseGenerateResult(
      { ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: noTrials },
      meta,
    )).toBeNull()
    expect(parseGenerateResult(
      { ok: true, status: 'ready', answer: 'ASSISTANT_READY', preview: { ...rawPreviewL5(), trials: undefined } },
      meta,
    )).toBeNull()
    expect(run(l5Config({ extra: 1 }))).toBeNull()
    expect(run(l5Config({ design: { version: 2 } }))).toBeNull()
    expect(run(l5Config({ mode: 'live' }))).toBeNull()
    expect(run(l5Config({ frequency: '1m' }))).toBeNull()
    expect(run(l5Config({ strategy: 'other' }))).toBeNull()
    expect(run(l5Config({ strategy_sha: sha('f') }))).toBeNull()
    expect(run(l5Config({ benchmark: 'BBB' }))).toBeNull()
    expect(run(l5Config({ symbols: [] }))).toBeNull()
    expect(run(l5Config({ symbols: ['AAA', 'ZZZ'] }))).toBeNull()
    expect(run(l5Config({ start: '2025-01-01' }))).toBeNull()
    expect(run(l5Config({ end_excl: '2025-07-01' }))).toBeNull()
    expect(run(l5Config({ start: '2025-05-01', end_excl: '2025-05-01' }))).toBeNull()
    expect(run(l5Config({ fee_bps: 10000 }))).toBeNull()
    expect(run(l5Config({ slippage_bps: -1 }))).toBeNull()
    expect(run(l5Config({ initial_cash: 0 }))).toBeNull()
    expect(run(l5Config({ initial_cash: '10' }))).toBeNull()
    expect(run(l5Config({ symbols: [] }), null, metaL5({ plans: [] }))).toBeNull()
  })
})

describe('parseStartResult', () => {
  it('parses start results per layer and allows extra fields', () => {
    for (const layer of ['L2', 'L3', 'L4'] as const) {
      expect(parseStartResult({ ok: true, run_id: 'run-2', extra: true }, layer))
        .toEqual({ ok: true, run_id: 'run-2' })
      expect(parseStartResult({ ok: true, run_id: '' }, layer)).toBeNull()
      expect(parseStartResult({ ok: true, run_id: 2 }, layer)).toBeNull()
      expect(parseStartResult({ ok: true, account_id: 'acc-1' }, layer)).toBeNull()
      expect(parseStartResult({ ok: false, run_id: 'run-2' }, layer)).toBeNull()
      expect(parseStartResult({ run_id: 'run-2' }, layer)).toBeNull()
    }
    expect(parseStartResult({ ok: true, account_id: 'acc-9', run_id: 'ignored' }, 'L5'))
      .toEqual({ ok: true, account_id: 'acc-9' })
    expect(parseStartResult({ ok: true, account_id: '' }, 'L5')).toBeNull()
    expect(parseStartResult({ ok: true, account_id: 9 }, 'L5')).toBeNull()
    expect(parseStartResult({ ok: true, run_id: 'run-2' }, 'L5')).toBeNull()
    for (const bad of [null, [], 'ok', true]) {
      expect(parseStartResult(bad, 'L2')).toBeNull()
      expect(parseStartResult(bad, 'L5')).toBeNull()
    }
  })
})
