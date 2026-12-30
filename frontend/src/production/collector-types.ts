// Collector types shared with the Studio backend projection (docs/contract.md).

export type CollectorStatus = 'saved' | 'running' | 'collected' | 'failed' | 'integrity_error'
export type CollectorColumnType = 'INTEGER' | 'REAL' | 'TEXT'

export interface CollectorColumn {
  name: string
  type: CollectorColumnType
}

export interface CollectorSpec {
  version: 1
  provider: string
  title: string
  description: string
  dependencies: string[]
  table: string
  columns: CollectorColumn[]
  keys: string[]
  time_column: string | null
  expected_rows: number | null
}

export interface CollectorAttempt {
  status: string
  at: string
  error_code: string | null
}

export interface CollectorLatest {
  release_sha256: string
  table: string
  row_count: number
  columns: CollectorColumn[]
  start: string | null
  end: string | null
  collected_at: string
  files: string[]
}

export interface CollectorSummary {
  pin: string
  spec: CollectorSpec
  script_sha256: string
  script_path: string
  collected: boolean
  status: CollectorStatus
  last_attempt: CollectorAttempt | null
  latest: CollectorLatest | null
  command: string
}

export interface CollectorDetail extends CollectorSummary {
  script: string
}

export interface CollectorRows {
  release_sha256: string
  table: string
  columns: CollectorColumn[]
  rows: Record<string, string | number | null>[]
  page: number
  page_size: number
  total: number
}

/** Server-validated draft returned by an authorized generate turn. */
export interface CollectorPreview {
  kind: 'collector'
  draft_id: string
  revision: number
  pin: string
  spec: CollectorSpec
  script: string
  script_sha256: string
  script_path: string
  command: string
}

/** Read-only conversion preview for a legacy yfinance definition. */
export interface LegacyCollectorPreview extends CollectorPreview {
  legacy_pin: string
}

export interface CollectorSavePayload {
  run_id: string
  draft_id: string
  revision: number
  pin: string
}

export interface PreviewTransferSourcePayload {
  run_id: string
  revision: number
  pin: string
}

export interface TransferSourcePayload {
  run_id: string
  draft_id: string
  revision: number
  pin: string
  legacy_pin: string
}

export interface TransferSourceResult {
  legacy_pin: string
  collector: CollectorSummary
}
