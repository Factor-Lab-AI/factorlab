// Studio projection and request helpers for the project collection-script contract
// (docs/contract.md, "普通业务项目的采集脚本"). This module owns all parsing,
// validation and strict request-shape construction for collectors; UI components
// only render the values returned here and never shape requests themselves.
import { command, get } from '../api'
import type {
  CollectorAttempt,
  CollectorColumn,
  CollectorDetail,
  CollectorLatest,
  CollectorPreview,
  CollectorRows,
  CollectorSavePayload,
  CollectorSpec,
  CollectorStatus,
  CollectorSummary,
  LegacyCollectorPreview,
  TransferSourcePayload,
  TransferSourceResult,
} from './collector-types'
import type { SavedSource, SourcePlan } from './types'

const PIN_RE = /^[0-9a-f]{64}$/
const COLUMN_TYPES = new Set(['INTEGER', 'REAL', 'TEXT'])
const STATUSES = new Set<string>(['saved', 'running', 'collected', 'failed', 'integrity_error'])

export function isCollectorPin(value: string): boolean {
  return PIN_RE.test(value)
}

export function isCollectorSha(value: unknown): value is string {
  return typeof value === 'string' && PIN_RE.test(value)
}

export function isValidCollectorScript(value: unknown): value is string {
  return typeof value === 'string'
    && value.length > 0
    && !value.includes('\u0000')
    && new TextEncoder().encode(value).length <= 65536
}

export function isValidCollectorScriptPath(value: unknown, pin: string): value is string {
  return isCollectorPin(pin) && value === `production/collectors/${pin}/collect.py`
}

export function isValidCollectorCommand(value: unknown, pin: string): value is string {
  return isCollectorPin(pin) && value === `.venv/bin/python -I -m factorlab collect ${pin}`
}

const MAX_SAFE_INTEGER = BigInt(Number.MAX_SAFE_INTEGER)
const MIN_INT64 = -(1n << 63n)
const MAX_INT64 = (1n << 63n) - 1n

function isValidCollectorRowValue(value: unknown, type?: CollectorColumn['type']): boolean {
  if (value === null) return true
  if (type !== 'INTEGER') return typeof value === 'string' || Number.isFinite(value)
  if (typeof value === 'number') return Number.isSafeInteger(value)
  if (typeof value !== 'string' || !/^-?[1-9][0-9]{0,18}$/.test(value)) return false
  const integer = BigInt(value)
  return integer >= MIN_INT64 && integer <= MAX_INT64
    && (integer < -MAX_SAFE_INTEGER || integer > MAX_SAFE_INTEGER)
}

export function isStrictRowsPayload(
  value: unknown,
  expected: { page: number; pageSize: number; releaseSha256?: string },
): value is CollectorRows {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const rows = value as CollectorRows
  return isCollectorSha(rows.release_sha256)
    && (expected.releaseSha256 === undefined || rows.release_sha256 === expected.releaseSha256)
    && typeof rows.table === 'string' && rows.table !== ''
    && isColumns(rows.columns) && rows.columns.length > 0
    && Array.isArray(rows.rows)
    && rows.rows.every(row =>
      !!row && typeof row === 'object' && !Array.isArray(row)
      && Object.entries(row).every(([name, value]) =>
        isValidCollectorRowValue(value, rows.columns.find(column => column.name === name)?.type)))
    && Number.isInteger(rows.page) && rows.page >= 1 && rows.page === expected.page
    && Number.isInteger(rows.page_size) && rows.page_size >= 1 && rows.page_size <= 100
    && rows.page_size === expected.pageSize
    && Number.isInteger(rows.total) && rows.total >= 0
}

export function isStrictDetailShape(value: unknown, pin: string): value is CollectorDetail {
  if (!isCollectorPin(pin) || !isSummaryBaseShape(value)) return false
  const detail = value as CollectorDetail
  return detail.pin === pin
    && isValidCollectorScriptPath(detail.script_path, pin)
    && isValidCollectorCommand(detail.command, pin)
    && isValidCollectorScript(detail.script)
}

function isSummaryBaseShape(value: unknown): value is CollectorSummary {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const summary = value as CollectorSummary
  return typeof summary.pin === 'string' && isCollectorPin(summary.pin)
    && isSpec(summary.spec)
    && isCollectorSha(summary.script_sha256)
    && typeof summary.collected === 'boolean'
    && STATUSES.has(summary.status)
    && isAttempt(summary.last_attempt)
    && isLatest(summary.latest)
}

export function isStrictPreviewForLegacy(
  value: unknown,
  legacyPin: string,
): value is { ok: true; status: 'collector_ready'; answer: 'COLLECTOR_READY'; preview: LegacyCollectorPreview } {
  if (!isCollectorPin(legacyPin)) return false
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const data = value as Record<string, unknown>
  if (Object.keys(data).length !== 4) return false
  if (data.ok !== true || data.status !== 'collector_ready' || data.answer !== 'COLLECTOR_READY') return false
  return isLegacyPreview(data.preview) && data.preview.legacy_pin === legacyPin
}

export function isStrictSaveResult(
  value: unknown,
  pin: string,
): value is { ok: true; status: 'collector_saved'; answer: 'COLLECTOR_SAVED'; collector: CollectorSummary } {
  if (!isCollectorPin(pin)) return false
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const data = value as Record<string, unknown>
  if (Object.keys(data).length !== 4) return false
  if (data.ok !== true || data.status !== 'collector_saved' || data.answer !== 'COLLECTOR_SAVED') return false
  const collector = parseCollectorSummary(data.collector)
  return collector !== null && collector.pin === pin
}

export function isStrictTransferResult(
  value: unknown,
  expected: { pin: string; legacyPin: string },
): value is { ok: true; status: 'collector_saved'; answer: 'COLLECTOR_SAVED'; legacy_pin: string; collector: CollectorSummary } {
  if (!isCollectorPin(expected.pin) || !isCollectorPin(expected.legacyPin)) return false
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const data = value as Record<string, unknown>
  if (Object.keys(data).length !== 5) return false
  if (data.ok !== true || data.status !== 'collector_saved' || data.answer !== 'COLLECTOR_SAVED') return false
  if (data.legacy_pin !== expected.legacyPin) return false
  const collector = parseCollectorSummary(data.collector)
  return collector !== null && collector.pin === expected.pin
}

/** Studio never saves or runs a collector without this review being shown first. */
export const COLLECTOR_REVIEW_NOTICE: [string, string] = [
  '请先审阅脚本、来源和依赖，确认后才会保存。采集不会自动执行，也不会改变 current.json、历史研究产物或已发布的行情。',
  'Review the script, source and dependencies first. Nothing runs automatically and current.json, historical research artifacts and existing releases stay unchanged.',
]

export function collectorStatusPair(status: CollectorStatus): [string, string] {
  switch (status) {
    case 'saved':
      return ['仅保存，未采集', 'Saved only, not collected']
    case 'running':
      return ['运行中', 'Running']
    case 'collected':
      return ['已采集', 'Collected']
    case 'failed':
      return ['上次运行失败', 'Last run failed']
    case 'integrity_error':
      return ['完整性错误', 'Integrity error']
  }
}

export function collectorCollectedPair(collected: boolean): [string, string] {
  return collected ? ['已采集', 'Collected'] : ['未采集', 'Not collected']
}

/** Corrupted or merely-saved content must never be reported as collected. */
export function isCollectorCollected(summary: Pick<CollectorSummary, 'collected' | 'status'>): boolean {
  return summary.collected === true && summary.status !== 'integrity_error'
}

export function collectorRangeText(latest: Pick<CollectorLatest, 'start' | 'end'>): string {
  return (latest.start ?? '—') + ' ~ ' + (latest.end ?? '—')
}

const ERROR_PAIRS: Readonly<Record<string, [string, string]>> = {
  INVALID_REQUEST: ['操作未成功', 'The operation did not succeed'],
  PRODUCTION_SCOPE: ['当前操作范围已变化，请刷新后重试', 'The operation scope has changed. Refresh and try again.'],
  INVALID_SPEC: ['采集方案不合法', 'The collection spec is invalid'],
  INVALID_SCRIPT: ['采集脚本不合法', 'The collection script is invalid'],
  SOURCE_CONFLICT: ['来源已变更，请刷新后重试', 'The source has changed. Refresh and try again.'],
  SOURCE_NOT_FOUND: ['未找到该来源', 'The source could not be found'],
  SOURCE_INTEGRITY: ['完整性校验失败', 'Integrity verification failed'],
  COLLECTION_BUSY: ['系统正忙，请稍后重试', 'The system is busy. Try again later.'],
  COLLECTION_FAILED: ['采集失败，已保留上次有效版本', 'Collection failed; the last valid version is preserved'],
  INVALID_OUTPUT: ['采集输出不合法', 'The collection output is invalid'],
  INCOMPLETE_OUTPUT: ['采集输出不完整', 'The collection output is incomplete'],
  ARTIFACT_INTEGRITY: ['产出物完整性校验失败', 'Artifact integrity verification failed'],
  STALE_REVISION: ['内容已变更，请刷新后重试', 'The content has changed. Refresh and try again.'],
  PRODUCTION_INVALID_DRAFT: ['草稿已失效，请重新生成', 'The draft is no longer valid. Generate it again.'],
  PRODUCTION_UNKNOWN: ['结果未知，请检查记录后再操作', 'The outcome is unknown. Check the activity log before trying again.'],
  PRODUCTION_UNAVAILABLE: ['生产服务暂不可用', 'The production service is unavailable'],
  INVALID_RESPONSE: ['服务器返回的数据不合法', 'The server response is invalid'],
  TOO_LARGE: ['请求超出大小限制', 'The request exceeds the size limit'],
  IDEMPOTENCY_CONFLICT: ['该命令已用不同参数提交过', 'This command was already used with different parameters'],
  COMMAND_CONFLICT: ['请先核对上一次结果', 'Check the previous result first'],
  INVALID_COMMAND: ['请检查命令字段', 'Check the command fields'],
  CANCELLED_NO_SUBMIT: ['已取消，未提交', 'Cancelled. Nothing was submitted.'],
}

const PUBLIC_ERROR_ALIASES: Readonly<Record<string, string>> = {
  REQUEST_CONFLICT: 'SOURCE_CONFLICT',
  NOT_FOUND: 'SOURCE_NOT_FOUND',
  ARTIFACT_UNAVAILABLE: 'SOURCE_INTEGRITY',
  STATE_LOCKED: 'COLLECTION_BUSY',
  PRODUCTION_INPUT_INVALID: 'INVALID_SPEC',
  PRODUCTION_UNAVAILABLE: 'COLLECTION_FAILED',
}

/** Public HTTP and local receipt codes share the same display and action semantics. */
export function normalizeCollectorError(code: unknown, fallback = 'INVALID_REQUEST'): string {
  if (typeof code !== 'string') return fallback
  if (Object.hasOwn(PUBLIC_ERROR_ALIASES, code)) return PUBLIC_ERROR_ALIASES[code]
  return Object.hasOwn(ERROR_PAIRS, code) ? code : fallback
}

export function collectorErrorPair(code: string): [string, string] {
  return Object.hasOwn(ERROR_PAIRS, code) ? ERROR_PAIRS[code] : ERROR_PAIRS.INVALID_REQUEST
}

export function collectorErrorCode(caught: unknown, fallback = 'INVALID_REQUEST'): string {
  const code = caught && typeof caught === 'object' ? (caught as { code?: unknown }).code : undefined
  return normalizeCollectorError(code, fallback)
}

export function collectorReadError(caught: unknown): string {
  const code = collectorErrorCode(caught)
  switch (code) {
    case 'INVALID_RESPONSE':
    case 'SOURCE_NOT_FOUND':
    case 'SOURCE_INTEGRITY':
    case 'ARTIFACT_INTEGRITY':
    case 'COLLECTION_BUSY':
      return code
    default:
      return 'PRODUCTION_UNAVAILABLE'
  }
}

export function isCollectorDraftInvalidatingError(code: string): boolean {
  return code === 'STALE_REVISION' || code === 'PRODUCTION_INVALID_DRAFT'
}

function isColumn(value: unknown): value is CollectorColumn {
  return !!value && typeof value === 'object'
    && typeof (value as CollectorColumn).name === 'string'
    && COLUMN_TYPES.has((value as CollectorColumn).type)
}

function isColumns(value: unknown): value is CollectorColumn[] {
  return Array.isArray(value) && value.every(isColumn)
}

function isSpec(value: unknown): value is CollectorSpec {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const spec = value as CollectorSpec
  return spec.version === 1
    && typeof spec.provider === 'string' && spec.provider !== ''
    && typeof spec.title === 'string' && spec.title !== ''
    && typeof spec.description === 'string'
    && Array.isArray(spec.dependencies) && spec.dependencies.every(item => typeof item === 'string')
    && typeof spec.table === 'string' && spec.table !== ''
    && isColumns(spec.columns) && spec.columns.length > 0
    && Array.isArray(spec.keys) && spec.keys.every(item => typeof item === 'string')
    && (spec.time_column === null || typeof spec.time_column === 'string')
    && (spec.expected_rows === null
      || (typeof spec.expected_rows === 'number'
        && Number.isInteger(spec.expected_rows)
        && spec.expected_rows >= 1
        && spec.expected_rows <= 100000))
}

const ATTEMPT_ERRORS = new Set([
  'COLLECTION_FAILED', 'ARTIFACT_INTEGRITY', 'INVALID_OUTPUT', 'INCOMPLETE_OUTPUT',
  'SOURCE_INTEGRITY', 'COLLECTION_BUSY', 'INVALID_SPEC', 'INVALID_SCRIPT',
  'SOURCE_CONFLICT', 'SOURCE_NOT_FOUND',
])

function isAttempt(value: unknown): value is CollectorAttempt | null {
  if (value === null) return true
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const attempt = value as CollectorAttempt
  if (Object.keys(attempt).length !== 3 || typeof attempt.at !== 'string'
    || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(attempt.at)
    || !Number.isFinite(Date.parse(attempt.at))) return false
  if (attempt.status === 'failed') {
    return typeof attempt.error_code === 'string' && ATTEMPT_ERRORS.has(attempt.error_code)
  }
  return (attempt.status === 'collected' || attempt.status === 'running') && attempt.error_code === null
}

function isLatest(value: unknown): value is CollectorLatest | null {
  if (value === null) return true
  if (!value || typeof value !== 'object') return false
  const latest = value as CollectorLatest
  return isCollectorSha(latest.release_sha256)
    && typeof latest.table === 'string'
    && typeof latest.row_count === 'number'
    && isColumns(latest.columns)
    && (latest.start === null || typeof latest.start === 'string')
    && (latest.end === null || typeof latest.end === 'string')
    && typeof latest.collected_at === 'string'
    && Array.isArray(latest.files) && latest.files.every(item => typeof item === 'string')
}

function isSummaryShape(value: unknown): value is CollectorSummary {
  if (!isSummaryBaseShape(value)) return false
  const summary = value as CollectorSummary
  return isValidCollectorScriptPath(summary.script_path, summary.pin)
    && isValidCollectorCommand(summary.command, summary.pin)
}

export function parseCollectorSummary(value: unknown): CollectorSummary | null {
  return isSummaryShape(value) ? value : null
}

function isLegacyPreview(value: unknown): value is LegacyCollectorPreview {
  if (!value || typeof value !== 'object') return false
  const preview = value as LegacyCollectorPreview
  return preview.kind === 'collector'
    && typeof preview.draft_id === 'string' && preview.draft_id !== ''
    && typeof preview.revision === 'number' && Number.isInteger(preview.revision) && preview.revision >= 0
    && typeof preview.pin === 'string' && isCollectorPin(preview.pin)
    && typeof preview.legacy_pin === 'string' && isCollectorPin(preview.legacy_pin)
    && isSpec(preview.spec)
    && isValidCollectorScript(preview.script)
    && isCollectorSha(preview.script_sha256)
    && isValidCollectorScriptPath(preview.script_path, preview.pin)
    && isValidCollectorCommand(preview.command, preview.pin)
}

export interface LegacySourceDetail {
  plan: SourcePlan
  collector: CollectorSummary | null
}

function isCollectorPreviewShape(value: unknown): value is CollectorPreview {
  if (!value || typeof value !== 'object') return false
  const preview = value as CollectorPreview
  return preview.kind === 'collector'
    && typeof preview.draft_id === 'string' && preview.draft_id !== ''
    && typeof preview.revision === 'number' && Number.isInteger(preview.revision) && preview.revision >= 0
    && typeof preview.pin === 'string' && isCollectorPin(preview.pin)
    && isSpec(preview.spec)
    && isValidCollectorScript(preview.script)
    && isCollectorSha(preview.script_sha256)
    && isValidCollectorScriptPath(preview.script_path, preview.pin)
    && isValidCollectorCommand(preview.command, preview.pin)
}

/** Validates the collector draft a `generate` turn may return directly (docs/contract.md, "普通业务项目的采集脚本"). */
export function parseCollectorPreview(value: unknown): CollectorPreview | null {
  return isCollectorPreviewShape(value) ? value : null
}

export function parseLegacySourceDetail(raw: unknown, ref: SavedSource): LegacySourceDetail | null {
  if (!raw || typeof raw !== 'object') return null
  const data = raw as Record<string, unknown>
  if (typeof data.script !== 'string' || !data.script) return null
  // The server echoes the source's own identity; it must match the saved
  // reference being requested or the response is not trustworthy.
  if (data.source_id !== ref.source_id || data.script_sha256 !== ref.script_sha256) return null
  const spec = data.spec as Partial<SavedSource['spec']> | undefined
  if (!spec || spec.symbol !== ref.spec.symbol || spec.days !== ref.spec.days || spec.unit !== ref.spec.unit) return null
  let collector: CollectorSummary | null = null
  if (data.collector !== undefined && data.collector !== null) {
    const parsed = parseCollectorSummary(data.collector)
    if (!parsed) return null
    collector = parsed
  }
  return { plan: { ...ref, script: data.script }, collector }
}

function invalidResponse(): Error {
  return Object.assign(new Error('INVALID_RESPONSE'), { code: 'INVALID_RESPONSE' })
}

function timeout(ms: number): Promise<never> {
  return new Promise((_resolve, reject) => {
    setTimeout(() => reject(Object.assign(new Error('PRODUCTION_UNAVAILABLE'), { code: 'PRODUCTION_UNAVAILABLE' })), ms)
  })
}

export async function listCollectors(timeoutMs?: number): Promise<CollectorSummary[]> {
  const request = get<{ collectors: unknown }>('/api/studio/collectors')
  const response = timeoutMs === undefined ? await request : await Promise.race([request, timeout(timeoutMs)])
  if (!response || typeof response !== 'object' || !Array.isArray(response.collectors)) throw invalidResponse()
  const parsed: CollectorSummary[] = []
  for (const item of response.collectors) {
    const summary = parseCollectorSummary(item)
    if (!summary) throw invalidResponse()
    parsed.push(summary)
  }
  return parsed
}

export async function getCollectorDetail(pin: string): Promise<CollectorDetail> {
  if (!isCollectorPin(pin)) throw invalidResponse()
  const response = await get<unknown>(`/api/studio/collectors/${pin}`)
  if (!isStrictDetailShape(response, pin)) throw invalidResponse()
  return response
}

export async function getCollectorRows(
  pin: string,
  page: number,
  pageSize: number,
  releaseSha256?: string,
): Promise<CollectorRows> {
  if (!isCollectorPin(pin) || !Number.isInteger(page) || page < 1) throw invalidResponse()
  if (!Number.isInteger(pageSize) || pageSize < 1 || pageSize > 100) throw invalidResponse()
  if (releaseSha256 !== undefined && !isCollectorSha(releaseSha256)) throw invalidResponse()
  const params = new URLSearchParams()
  params.set('page', String(page))
  params.set('page_size', String(pageSize))
  if (releaseSha256 !== undefined) params.set('release_sha256', releaseSha256)
  const response = await get<unknown>(`/api/studio/collectors/${pin}/rows?${params.toString()}`)
  if (!isStrictRowsPayload(response, { page, pageSize, releaseSha256 })) throw invalidResponse()
  return response
}

function isRunContext(payload: { run_id: unknown; revision: unknown }): boolean {
  return typeof payload.run_id === 'string' && payload.run_id !== ''
    && typeof payload.revision === 'number' && Number.isInteger(payload.revision) && payload.revision >= 0
}

export async function previewTransferSource(
  payload: { run_id: string; revision: number; pin: string },
  commandId?: string,
): Promise<LegacyCollectorPreview> {
  if (payload === null || typeof payload !== 'object' || Array.isArray(payload)) throw invalidResponse()
  if (!isRunContext(payload) || !isCollectorPin(payload.pin)) throw invalidResponse()
  const body = { run_id: payload.run_id, revision: payload.revision, pin: payload.pin }
  const response = await command('production', 'preview_transfer_source', body, commandId)
  if (!isStrictPreviewForLegacy(response, payload.pin)) throw invalidResponse()
  return response.preview
}

export async function transferSource(
  payload: TransferSourcePayload,
  commandId?: string,
): Promise<TransferSourceResult> {
  if (payload === null || typeof payload !== 'object' || Array.isArray(payload)) throw invalidResponse()
  if (!isRunContext(payload)) throw invalidResponse()
  if (typeof payload.draft_id !== 'string' || payload.draft_id === '') throw invalidResponse()
  if (!isCollectorPin(payload.pin) || !isCollectorPin(payload.legacy_pin)) throw invalidResponse()
  const body = {
    run_id: payload.run_id,
    draft_id: payload.draft_id,
    revision: payload.revision,
    pin: payload.pin,
    legacy_pin: payload.legacy_pin,
  }
  const response = await command('production', 'transfer_source', body, commandId)
  if (!isStrictTransferResult(response, { pin: payload.pin, legacyPin: payload.legacy_pin })) throw invalidResponse()
  return { legacy_pin: response.legacy_pin, collector: response.collector }
}

export async function saveCollector(payload: CollectorSavePayload, commandId?: string): Promise<CollectorSummary> {
  if (payload === null || typeof payload !== 'object' || Array.isArray(payload)) throw invalidResponse()
  if (!isRunContext(payload)) throw invalidResponse()
  if (typeof payload.draft_id !== 'string' || payload.draft_id === '') throw invalidResponse()
  if (!isCollectorPin(payload.pin)) throw invalidResponse()
  const body = { run_id: payload.run_id, draft_id: payload.draft_id, revision: payload.revision, pin: payload.pin }
  const response = await command('production', 'save_collector', body, commandId)
  if (!isStrictSaveResult(response, payload.pin)) throw invalidResponse()
  return response.collector
}
