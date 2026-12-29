// Shared types for the L2-L5 assistant chat flow.
import type { LocalChannel } from '../production/types'
import type { JobConfig, Layer, Plugin } from '../research/types'
import type { Plan, StartPayload } from '../books/types'

export type { Plan, StartPayload } from '../books/types'

export type LayerCode = 'L2' | 'L3' | 'L4' | 'L5'
export const LAYER_CODES: readonly LayerCode[] = ['L2', 'L3', 'L4', 'L5']
export const RESEARCH_LAYERS: readonly ('L2' | 'L3' | 'L4')[] = ['L2', 'L3', 'L4']

export interface AssistantSkill {
  name: string
  sha256: string
}

export interface ResearchAssistantConfig extends JobConfig {
  layer: 'L2' | 'L3' | 'L4'
  profile_id: ''
  design?: never
}

export type AssistantInitial = ResearchAssistantConfig | StartPayload

export interface AssistantMeta {
  run_id: string
  layer: LayerCode
  source: string
  source_name: string
  target: string
  binding: string
  skill: AssistantSkill
  local: LocalChannel
  calls_enabled: boolean
  initial: AssistantInitial
  catalog: Plugin[]
  plans: Plan[]
}

export interface AssistantPreview {
  draft_id: string
  digest: string
  config: AssistantInitial
  trials: number | null
}

export interface AssistantModel {
  mode: string
  provider: string
  model: string
  effort: string
  revision: string
}

export interface AssistantGeneratePayload {
  run_id: string
  layer: LayerCode
  source: string
  target: string
  binding: string
  message: string
  model: AssistantModel
  confirm_calls: boolean
  prior: string
}

export interface AssistantStartPayload {
  run_id: string
  draft_id: string
  digest: string
  name: string
  confirm: true
}

export type AssistantGenerateStatus = 'ready' | 'clarify' | 'cancelled'

export interface AssistantGenerateResult {
  ok: true
  status: AssistantGenerateStatus
  answer: string
  preview?: AssistantPreview
}

export interface AssistantStartResult {
  ok: true
  run_id?: string
  account_id?: string
}

export interface SuggestionItem {
  id: string
  label: string
  prompt: string
}

export interface DiffRow {
  key: string
  label: string
  before: string
  after: string
  changed: boolean
}

export interface PreviewFact {
  key: string
  label: string
  value: string
  changed: boolean
}
