import type { CollectorPreview } from './collector-types'
import { isCollectorDraftInvalidatingError, normalizeCollectorError } from './collectors'

// --- Collector preview -> confirm flow state (pure reducer) ---

export type CollectorFlowStatus = 'idle' | 'draft' | 'saving' | 'saved' | 'error'

export interface CollectorFlowState {
  draft: CollectorPreview | null
  context: string
  generation: number
  saveGeneration: number
  status: CollectorFlowStatus
  errorCode: string | null
  savedPin: string | null
}

export interface CollectorSavePayload {
  run_id: string
  draft_id: string
  revision: number
  pin: string
}

export interface CollectorSaveRequest {
  generation: number
  payload: CollectorSavePayload
}

export type CollectorSaveResult =
  | { kind: 'success'; pin: string }
  | { kind: 'error'; code: string }
  | { kind: 'malformed' }

export interface CollectorGenerateResolution {
  state: CollectorFlowState
  result: 'applied' | 'stale' | 'legacy' | 'error'
}

export function createCollectorFlowState(context = 'auto'): CollectorFlowState {
  return { draft: null, context, generation: 0, saveGeneration: 0, status: 'idle', errorCode: null, savedPin: null }
}

export function invalidateCollectorFlow(state: CollectorFlowState, context = state.context): CollectorFlowState {
  return {
    ...state,
    draft: null,
    context,
    generation: state.generation + 1,
    saveGeneration: state.saveGeneration + 1,
    status: 'idle',
    errorCode: null,
    savedPin: null,
  }
}

export function beginCollectorGenerate(state: CollectorFlowState): CollectorFlowState {
  return {
    ...state,
    draft: null,
    generation: state.generation + 1,
    status: 'idle',
    errorCode: null,
    savedPin: null,
  }
}

export function resolveCollectorGenerate(
  state: CollectorFlowState,
  raw: unknown,
  sourceKey: string,
  generation: number,
): CollectorGenerateResolution {
  if (generation !== state.generation) return { state, result: 'stale' }
  const declaresCollector = isRecord(raw) && raw.status === 'collector_ready'
  if (declaresCollector && (sourceKey !== state.context || sourceKey !== 'auto')) {
    return { state: { ...state, draft: null, status: 'error', errorCode: 'INVALID_RESPONSE' }, result: 'error' }
  }
  const outcome = classifyCollectorGenerate(raw, sourceKey)
  if (outcome.kind === 'collector') {
    return {
      state: { ...state, draft: outcome.draft as unknown as CollectorPreview, status: 'draft', errorCode: null },
      result: 'applied',
    }
  }
  if (outcome.kind === 'legacy') {
    return { state: { ...state, draft: null, status: 'idle', errorCode: null }, result: 'legacy' }
  }
  return {
    state: { ...state, draft: null, status: 'error', errorCode: outcome.errorCode ?? 'INVALID_RESPONSE' },
    result: 'error',
  }
}

export function collectorSaveAllowed(state: CollectorFlowState): boolean {
  return !!state.draft && state.status !== 'saving' && state.status !== 'saved' && isStrictCollectorPreview(state.draft)
}

export function beginCollectorSave(
  state: CollectorFlowState,
  runId: string,
): { state: CollectorFlowState; request: CollectorSaveRequest | null } {
  if (!collectorSaveAllowed(state) || !state.draft) return { state, request: null }
  if (typeof runId !== 'string' || runId === '') return { state, request: null }
  const generation = state.saveGeneration + 1
  const payload: CollectorSavePayload = {
    run_id: runId,
    draft_id: state.draft.draft_id,
    revision: state.draft.revision,
    pin: state.draft.pin,
  }
  return {
    state: { ...state, status: 'saving', errorCode: null, saveGeneration: generation },
    request: { generation, payload },
  }
}

export function resolveCollectorSave(
  state: CollectorFlowState,
  generation: number,
  result: CollectorSaveResult,
): CollectorFlowState {
  if (state.status !== 'saving' || generation !== state.saveGeneration) return state
  if (result.kind === 'success') {
    if (!state.draft || !isFlowSha(result.pin) || result.pin !== state.draft.pin) {
      return { ...state, draft: null, status: 'error', errorCode: 'INVALID_RESPONSE', savedPin: null }
    }
    return { ...state, draft: null, status: 'saved', errorCode: null, savedPin: result.pin }
  }
  const code = result.kind === 'error' ? normalizeCollectorError(result.code, 'INVALID_RESPONSE') : 'INVALID_RESPONSE'
  if (isCollectorDraftInvalidatingError(code) || code === 'INVALID_RESPONSE' || code === 'INVALID_REQUEST') {
    return { ...state, draft: null, status: 'error', errorCode: code, savedPin: null }
  }
  return { ...state, status: 'error', errorCode: code, savedPin: null }
}

export type SaveRoute = { path: '/data'; query: { collector: string } | { source: string } }

export function saveRouteFor(kind: 'collector' | 'legacy', pin: string): SaveRoute | null {
  if (!isFlowSha(pin)) return null
  return kind === 'collector' ? { path: '/data', query: { collector: pin } } : { path: '/data', query: { source: pin } }
}

export function readDataQuery(query: Record<string, unknown>): { collector: string | null; source: string | null } {
  const read = (key: string): string | null => {
    const value = query[key]
    return isFlowSha(value) ? value : null
  }
  return { collector: read('collector'), source: read('source') }
}

// Strict generate response classification (see docs/contract.md).
const SHA_RE = /^[0-9a-f]{64}$/

export function isFlowSha(value: unknown): value is string {
  return typeof value === 'string' && SHA_RE.test(value)
}

export function isCollectorFlowSpec(value: unknown): boolean {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const v = value as Record<string, unknown>
  if (v.version !== 1) return false
  for (const key of ['provider', 'title', 'description', 'table'] as const) {
    if (typeof v[key] !== 'string') return false
  }
  if (!Array.isArray(v.dependencies) || !v.dependencies.every((d) => typeof d === 'string')) return false
  if (!Array.isArray(v.columns) || v.columns.length === 0) return false
  for (const col of v.columns) {
    if (!col || typeof col !== 'object' || Array.isArray(col)) return false
    const c = col as Record<string, unknown>
    if (typeof c.name !== 'string' || !['INTEGER', 'REAL', 'TEXT'].includes(c.type as string)) return false
  }
  if (!Array.isArray(v.keys) || !v.keys.every((k) => typeof k === 'string')) return false
  if (v.time_column !== null && typeof v.time_column !== 'string') return false
  if (v.expected_rows !== null) {
    if (typeof v.expected_rows !== 'number' || !Number.isInteger(v.expected_rows)) return false
    if (v.expected_rows < 1 || v.expected_rows > 100000) return false
  }
  return true
}

export function isStrictCollectorPreview(value: unknown): boolean {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const v = value as Record<string, unknown>
  if (v.kind !== 'collector') return false
  if (typeof v.draft_id !== 'string' || v.draft_id === '') return false
  if (typeof v.revision !== 'number' || !Number.isInteger(v.revision) || v.revision < 0) return false
  if (!isFlowSha(v.pin)) return false
  if (!isCollectorFlowSpec(v.spec)) return false
  if (typeof v.script !== 'string' || v.script === '') return false
  if (!isFlowSha(v.script_sha256)) return false
  if (typeof v.script_path !== 'string' || v.script_path !== `production/collectors/${v.pin}/collect.py`) return false
  if (typeof v.command !== 'string' || v.command !== `.venv/bin/python -I -m factorlab collect ${v.pin}`) return false
  if (typeof v.legacy_pin === 'string' && !isFlowSha(v.legacy_pin)) return false
  return true
}

export type LegacyStatus = 'clarify' | 'ready' | 'source_ready' | 'cancelled'
const LEGACY_STATUSES: readonly LegacyStatus[] = ['clarify', 'ready', 'source_ready', 'cancelled']

const COLLECTOR_ONLY_KEYS = ['pin', 'spec', 'script', 'script_sha256', 'script_path', 'command', 'legacy_pin'] as const

export interface CollectorGenerateOutcome {
  kind: 'collector' | 'legacy' | 'error'
  draft?: Record<string, unknown>
  raw?: unknown
  errorCode?: string
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

function fail(): CollectorGenerateOutcome {
  return { kind: 'error', errorCode: 'INVALID_RESPONSE' }
}

export function classifyCollectorGenerate(raw: unknown, sourceKey: string): CollectorGenerateOutcome {
  if (!isRecord(raw)) return fail()
  if ('kind' in raw) return fail()
  if (raw.status === 'collector_ready') {
    if (sourceKey !== 'auto') return fail()
    const envelopeKeys = Object.keys(raw)
    if (envelopeKeys.length !== 4) return fail()
    if (raw.ok !== true || raw.answer !== 'COLLECTOR_READY') return fail()
    if (!isStrictCollectorPreview(raw.preview)) return fail()
    return { kind: 'collector', draft: raw.preview as Record<string, unknown> }
  }
  if (COLLECTOR_ONLY_KEYS.some((key) => key in raw)) return fail()
  if (raw.ok !== true) return fail()
  if (typeof raw.status !== 'string' || !LEGACY_STATUSES.includes(raw.status as LegacyStatus)) return fail()
  return { kind: 'legacy', raw }
}

