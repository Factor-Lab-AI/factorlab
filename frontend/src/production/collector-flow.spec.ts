import { describe, expect, it } from 'vitest'
import {
  beginCollectorGenerate,
  beginCollectorSave,
  classifyCollectorGenerate,
  collectorSaveAllowed,
  createCollectorFlowState,
  invalidateCollectorFlow,
  resolveCollectorGenerate,
  resolveCollectorSave,
  readDataQuery,
  saveRouteFor,
} from './collector-flow'
import type { CollectorPreview } from './collector-types'

const PIN = '1'.repeat(64)
const DRAFT = 'e'.repeat(64)
const SHA = '7'.repeat(64)
const EXTRA_SHA = '2'.repeat(64)
const SCRIPT = 'def collect():\n    return []\n'
const RUN_ID = 'run-fixture-1'

const SPEC = {
  version: 1 as const,
  title: 'Some Provider Index',
  provider: 'some-provider',
  description: 'Daily index snapshot from a general provider',
  dependencies: ['requests==2.31.0'],
  table: 'index_daily',
  columns: [{ name: 'day', type: 'TEXT' as const }, { name: 'value', type: 'REAL' as const }],
  keys: ['day'],
  time_column: 'day',
  expected_rows: 7,
}

function preview(over: Partial<CollectorPreview> = {}): CollectorPreview {
  return {
    kind: 'collector',
    draft_id: DRAFT,
    revision: 2,
    pin: PIN,
    spec: SPEC,
    script: SCRIPT,
    script_sha256: SHA,
    script_path: `production/collectors/${PIN}/collect.py`,
    command: `.venv/bin/python -I -m factorlab collect ${PIN}`,
    ...over,
  }
}

function ready(over: Partial<CollectorPreview> = {}) {
  return { ok: true, status: 'collector_ready', answer: 'COLLECTOR_READY', preview: preview(over) }
}

function readyWith(previewValue: unknown) {
  return { ok: true, status: 'collector_ready', answer: 'COLLECTOR_READY', preview: previewValue }
}

describe('collector-flow strict generate response classification', () => {
  it('classifies generate responses strictly without falling back to legacy parsing', () => {
    const valid = classifyCollectorGenerate(ready(), 'auto')
    expect(valid).toEqual({ kind: 'collector', draft: preview() })

    const legacyPayloads: unknown[] = [
      { ok: true, status: 'clarify', answer: 'CLARIFY_DAYS' },
      { ok: true, status: 'ready', answer: 'PRODUCTION_READY', preview: { draft_id: 'x', digest: 'y' } },
      { ok: true, status: 'source_ready', answer: 'SOURCE_READY', preview: { source_id: PIN } },
    ]
    for (const raw of legacyPayloads) {
      const outcome = classifyCollectorGenerate(raw, 'auto')
      expect(outcome).toEqual({ kind: 'legacy', raw })
    }

    const wrongContext = classifyCollectorGenerate(ready(), 'sample')
    expect(wrongContext).toMatchObject({ kind: 'error', errorCode: 'INVALID_RESPONSE' })

    const invalidVariants: unknown[] = [
      readyWith(preview({ draft_id: '' })),
      readyWith(preview({ revision: -1 })),
      readyWith(preview({ revision: 1.5 })),
      readyWith(preview({ pin: 'A'.repeat(64) })),
      readyWith(preview({ pin: 'x' })),
      readyWith(preview({ pin: '1'.repeat(63) })),
      readyWith(preview({ script_sha256: 'Z'.repeat(64) })),
      readyWith(preview({ script_sha256: '7'.repeat(63) })),
      readyWith(preview({ script: '' })),
      readyWith(preview({ script_path: `production/collectors/${EXTRA_SHA}/collect.py` })),
      readyWith(preview({ command: '' })),
      readyWith(preview({ command: '.venv/bin/python -I -m factorlab collect ' + EXTRA_SHA })),
      readyWith(preview({ command: `.venv/bin/python -I -m factorlab collect ${PIN} --extra` })),
      readyWith(preview({ command: `.venv/bin/python -I -m factorlab collect ${PIN} ` })),
      readyWith(preview({ command: `python -I -m factorlab collect ${PIN}` })),
      readyWith(preview({ command: `.venv/bin/python -I -m factorlab collect ${PIN} && echo hi` })),
      readyWith(preview({ spec: { ...SPEC, columns: [] } })),
      readyWith(preview({ spec: { ...SPEC, expected_rows: 0 } })),
      readyWith({ ...preview(), spec: { ...SPEC, version: 2 } }),
      { ...ready(), ok: false },
      { ok: true, status: 'collector_ready', answer: 'COLLECTOR_READY' },
      { ok: true, status: 'collector_ready', answer: 'WRONG', preview: preview() },
      { ok: true, status: 'collector_ready', answer: 'COLLECTOR_READY', preview: preview(), kind: 'collector' },
      { kind: 'collector' },
      preview(),
      { kind: 'collector', ok: true, status: 'clarify', answer: 'x' },
      { kind: 'other', ok: true, status: 'clarify', answer: 'x' },
      { ok: true, status: 'unknown_status', answer: 'x' },
      { ok: true, status: 'collector_saved', answer: 'COLLECTOR_SAVED', collector: preview() },
      { pin: PIN },
      { script_path: `production/collectors/${PIN}/collect.py` },
    ]
    for (const raw of invalidVariants) {
      const outcome = classifyCollectorGenerate(raw, 'auto')
      expect(outcome).toMatchObject({ kind: 'error', errorCode: 'INVALID_RESPONSE' })
      expect(outcome).not.toHaveProperty('draft')
    }

    expect(classifyCollectorGenerate(ready(), 'auto')).toEqual({ kind: 'collector', draft: preview() })
    for (const key of ['sample', 'example', 'current', 'csv']) {
      expect(classifyCollectorGenerate(ready(), key)).toMatchObject({ kind: 'error', errorCode: 'INVALID_RESPONSE' })
    }
  })
})

describe('collector-flow preview generation and invalidation', () => {
  it('binds previews to generation and context and invalidates on changes', () => {
    const initial = createCollectorFlowState('auto')
    expect(initial.draft).toBeNull()
    expect(initial.status).toBe('idle')

    const requested = beginCollectorGenerate(initial)
    expect(requested.generation).toBe(initial.generation + 1)
    const applied = resolveCollectorGenerate(requested, ready(), 'auto', requested.generation)
    expect(applied.result).toBe('applied')
    expect(applied.state.draft).toEqual(preview())
    expect(applied.state.status).toBe('draft')
    expect(applied.state.errorCode).toBeNull()
    expect(collectorSaveAllowed(applied.state)).toBe(true)

    // A stale generate response from an older generation must be ignored.
    const stale = resolveCollectorGenerate(applied.state, ready({ revision: 9 }), 'auto', requested.generation - 1)
    expect(stale.result).toBe('stale')
    expect(stale.state).toBe(applied.state)

    // A response bound to another context is rejected, never applied.
    const wrongContext = resolveCollectorGenerate(requested, ready(), 'sample', requested.generation)
    expect(wrongContext.result).toBe('error')
    expect(wrongContext.state.draft).toBeNull()
    expect(wrongContext.state.errorCode).toBe('INVALID_RESPONSE')

    // Starting a new request invalidates any previous draft immediately.
    const regenerated = beginCollectorGenerate(applied.state)
    expect(regenerated.generation).toBe(applied.state.generation + 1)
    expect(regenerated.draft).toBeNull()
    expect(regenerated.status).toBe('idle')
    expect(collectorSaveAllowed(regenerated)).toBe(false)

    // Editing input / switching source / reset clears preview, confirm and error, bumps generation.
    const errored = { ...applied.state, status: 'error' as const, errorCode: 'SOURCE_CONFLICT' }
    const invalidated = invalidateCollectorFlow(errored)
    expect(invalidated.draft).toBeNull()
    expect(invalidated.status).toBe('idle')
    expect(invalidated.errorCode).toBeNull()
    expect(invalidated.generation).toBe(errored.generation + 1)
    expect(collectorSaveAllowed(invalidated)).toBe(false)
    expect(invalidateCollectorFlow(errored, 'csv').context).toBe('csv')

    // Legacy response goes back to idle and releases the collector draft.
    const legacy = resolveCollectorGenerate(requested, { ok: true, status: 'clarify', answer: 'x' }, 'auto', requested.generation)
    expect(legacy.result).toBe('legacy')
    expect(legacy.state.draft).toBeNull()
    expect(legacy.state.status).toBe('idle')

    // Malformed collector response fails closed without inheriting old detail.
    const bad = resolveCollectorGenerate(requested, { kind: 'collector' }, 'auto', requested.generation)
    expect(bad.result).toBe('error')
    expect(bad.state.draft).toBeNull()
    expect(bad.state.status).toBe('error')
    expect(bad.state.errorCode).toBe('INVALID_RESPONSE')
  })
})

describe('collector-flow legacy response compatibility', () => {
  it('passes legacy responses through unchanged in non-auto contexts while rejecting collectors there', () => {
    for (const context of ['auto', 'sample', 'current', 'csv']) {
      const requested = beginCollectorGenerate(createCollectorFlowState(context))
      const legacy = resolveCollectorGenerate(requested, { ok: true, status: 'clarify', answer: 'x' }, context, requested.generation)
      expect(legacy.result).toBe('legacy')
      expect(legacy.state.draft).toBeNull()
      expect(legacy.state.errorCode).toBeNull()
      expect(legacy.state.status).toBe('idle')

      const collector = resolveCollectorGenerate(requested, ready(), context, requested.generation)
      if (context === 'auto') {
        expect(collector.result).toBe('applied')
      } else {
        expect(collector.result).toBe('error')
        expect(collector.state.draft).toBeNull()
        expect(collector.state.errorCode).toBe('INVALID_RESPONSE')
      }
    }
  })
})

describe('collector-flow confirm save state machine', () => {
  it('sends strict payload once and maps save outcomes by generation', () => {
    const requested = beginCollectorGenerate(createCollectorFlowState('auto'))
    const applied = resolveCollectorGenerate(requested, ready(), 'auto', requested.generation).state
    expect(collectorSaveAllowed(applied)).toBe(true)

    const { state: saving, request } = beginCollectorSave(applied, RUN_ID)
    expect(request).not.toBeNull()
    expect(request!.payload).toEqual({ run_id: RUN_ID, draft_id: DRAFT, revision: 2, pin: PIN })
    expect(Object.keys(request!.payload).sort()).toEqual(['draft_id', 'pin', 'revision', 'run_id'])
    expect(saving.status).toBe('saving')
    expect(collectorSaveAllowed(saving)).toBe(false)

    // No second save while one is in flight.
    const again = beginCollectorSave(saving, RUN_ID)
    expect(again.request).toBeNull()
    expect(again.state).toBe(saving)

    // Missing run context cannot start a save.
    expect(beginCollectorSave(applied, '').request).toBeNull()

    // Stale / late save responses are ignored.
    const stale = resolveCollectorSave(saving, request!.generation - 1, { kind: 'success', pin: PIN })
    expect(stale).toBe(saving)
    const staleError = resolveCollectorSave(saving, request!.generation - 1, { kind: 'error', code: 'STALE_REVISION' })
    expect(staleError).toBe(saving)

    // Success returns saved summary and releases the draft.
    const saved = resolveCollectorSave(saving, request!.generation, { kind: 'success', pin: PIN })
    expect(saved.status).toBe('saved')
    expect(saved.savedPin).toBe(PIN)
    expect(saved.draft).toBeNull()
    expect(saved.errorCode).toBeNull()
    expect(collectorSaveAllowed(saved)).toBe(false)

    // Double-click / retry after success is refused.
    expect(beginCollectorSave(saved, RUN_ID).request).toBeNull()

    // SOURCE_CONFLICT keeps the draft and error for a manual retry.
    const conflict = resolveCollectorSave(saving, request!.generation, { kind: 'error', code: 'SOURCE_CONFLICT' })
    expect(conflict.status).toBe('error')
    expect(conflict.errorCode).toBe('SOURCE_CONFLICT')
    expect(conflict.draft).toEqual(preview())
    expect(collectorSaveAllowed(conflict)).toBe(true)
    const retry = beginCollectorSave(conflict, RUN_ID)
    expect(retry.request).not.toBeNull()
    expect(retry.state.saveGeneration).toBe(request!.generation + 1)

    // SOURCE_CONFLICT does not auto-retry: the state never issues its own request.
    expect(conflict.saveGeneration).toBe(request!.generation)

    for (const code of ['STALE_REVISION', 'PRODUCTION_INVALID_DRAFT']) {
      const invalid = resolveCollectorSave(saving, request!.generation, { kind: 'error', code })
      expect(invalid.status).toBe('error')
      expect(invalid.errorCode).toBe(code)
      expect(invalid.draft).toBeNull()
      expect(invalid.savedPin).toBeNull()
      expect(collectorSaveAllowed(invalid)).toBe(false)
      expect(beginCollectorSave(invalid, RUN_ID).request).toBeNull()
    }

    // Malformed / unknown responses fail closed with controlled code, never inheriting detail.
    for (const result of [
      { kind: 'malformed' } as const,
      { kind: 'error', code: 'SOMETHING_ELSE' } as const,
      { kind: 'success', pin: 'f'.repeat(64) } as const,
    ]) {
      const failed = resolveCollectorSave(saving, request!.generation, result)
      expect(failed.status).toBe('error')
      expect(failed.errorCode).toBe('INVALID_RESPONSE')
      expect(failed.draft).toBeNull()
      expect(collectorSaveAllowed(failed)).toBe(false)
      expect(failed.savedPin).toBeNull()
    }

    // A draft invalidated while saving cannot complete with success.
    const invalidated = invalidateCollectorFlow(saving)
    expect(beginCollectorSave(invalidated, RUN_ID).request).toBeNull()
    const late = resolveCollectorSave(invalidated, request!.generation, { kind: 'success', pin: PIN })
    expect(late).toBe(invalidated)
  })
})

describe('collector-flow routing and query restore', () => {
  it('routes collector and legacy saves separately and reads back query pins', () => {
    expect(saveRouteFor('collector', PIN)).toEqual({ path: '/data', query: { collector: PIN } })
    expect(saveRouteFor('legacy', PIN)).toEqual({ path: '/data', query: { source: PIN } })
    expect(saveRouteFor('collector', PIN)).not.toEqual(saveRouteFor('legacy', PIN))
    expect(saveRouteFor('collector', 'short')).toBeNull()
    expect(saveRouteFor('collector', 'A'.repeat(64))).toBeNull()
    expect(saveRouteFor('legacy', '')).toBeNull()
    expect(saveRouteFor('legacy', PIN + '0')).toBeNull()

    expect(readDataQuery({ collector: PIN })).toEqual({ collector: PIN, source: null })
    expect(readDataQuery({ source: PIN })).toEqual({ collector: null, source: PIN })
    expect(readDataQuery({ collector: PIN, source: EXTRA_SHA })).toEqual({ collector: PIN, source: EXTRA_SHA })
    expect(readDataQuery({ source: EXTRA_SHA })).toEqual({ collector: null, source: EXTRA_SHA })

    expect(readDataQuery({ collector: 'x' })).toEqual({ collector: null, source: null })
    expect(readDataQuery({ collector: 'A'.repeat(64) })).toEqual({ collector: null, source: null })
    expect(readDataQuery({ collector: '' })).toEqual({ collector: null, source: null })
    expect(readDataQuery({ collector: '' , source: PIN })).toEqual({ collector: null, source: PIN })
    expect(readDataQuery({ collector: [PIN] })).toEqual({ collector: null, source: null })
    expect(readDataQuery({ source: [PIN] })).toEqual({ collector: null, source: null })
    expect(readDataQuery({ collector: PIN + ' ', source: 'bad' })).toEqual({ collector: null, source: null })
    expect(readDataQuery({})).toEqual({ collector: null, source: null })
  })
})
