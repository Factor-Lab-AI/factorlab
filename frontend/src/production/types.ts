// L1 data center request and preview types, documented in docs/contract.md.

export type RunMode = 'new' | 'edit'
export const SOURCE_KEYS = ['auto', 'sample', 'example', 'current', 'csv'] as const
export type SourceKey = typeof SOURCE_KEYS[number]
export const PREVIEW_CHECK_CODES = ['daily', 'events', 'manifest', 'window', 'script'] as const
export type PreviewTab = 'rows' | 'code' | 'files' | 'checks'
export type GenerateStatus = 'ready' | 'source_ready' | 'clarify' | 'cancelled'

export interface SavedSource {
  source_id: string
  script_sha256: string
  collected: false
  spec: {
    provider: 'yfinance'
    symbol: string
    interval: '1d'
    days: number
    unit: 'calendar' | 'sessions'
  }
}

export interface SourcePlan extends SavedSource { script: string }
export interface SourceDraft extends SourcePlan { draft_id: string, digest: string }

export interface ProductionSkill {
  name: string
  sha256: string
}

export interface ProductionRelease {
  name: string
  kind: string
  version: string
  release_sha256: string
  tables: string[]
  parent: string
}

export interface ModelSpec {
  id: string
  efforts: string[]
}

export interface LocalChannel {
  provider: string
  name: string
  mode: string
  installed: boolean
  auth: string
  models: ModelSpec[]
  revision: string
  description: string
}

export interface ProductionMeta {
  run_id: string
  skill: ProductionSkill
  calls_enabled: boolean
  base: string
  current: string
  revision: number
  releases: ProductionRelease[]
  sources?: SavedSource[]
  local: LocalChannel
}

export interface PreviewCounts {
  days: number
  symbols: number
  rows: number
}

export interface PreviewFile {
  name: string
  sha256: string
  bytes: number
}

export interface Preview {
  draft_id: string
  digest: string
  name: string
  version: string
  release_sha256: string
  parent: string
  days: number
  symbols: number
  rows: number
  previous: PreviewCounts | null
  sample: Record<string, string | number | null>[]
  script: string
  previous_script: string
  module: string
  files: PreviewFile[]
  checks: string[]
  source: string
  independent?: boolean
  warnings?: string[]
}

export interface GeneratePayload {
  run_id: string
  revision: number
  mode: RunMode
  release: string
  source: SourceKey
  message: string
  files: Array<{ name: string; content: string }>
  model: {
    provider: string
    mode: string
    model: string
    effort: string
    revision: string
  }
  confirm_calls: boolean
  prior: string
}

export interface GenerateResult {
  ok: true
  status: GenerateStatus
  answer: string
  preview?: Preview
  sourceDraft?: SourceDraft
}

export interface SavePayload {
  run_id: string
  revision: number
  draft_id: string
  digest: string
  confirm: true
}

export interface SaveRelease {
  name: string
  kind: string
  version: string
  release_sha256: string
  tables: string[]
}

export interface SaveResult {
  ok: true
  release: SaveRelease
  revision: number
}

export interface Attachment {
  name: string
  content: string
  bytes: number
  kind: 'csv' | 'note'
}

export interface ModelChoice {
  provider: string
  mode: string
  model: string
  effort: string
  revision: string
  local: boolean
}

export interface ModelOption extends ModelChoice {
  key: string
  channelName: string
  efforts: string[]
  available: boolean
  issue: string
  isDefault: boolean
  preferred: boolean
}

export interface SuggestionItem {
  id: string
  label: string
  prompt: string
  source: SourceKey
}
