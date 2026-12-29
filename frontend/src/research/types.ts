export type Layer = 'L2' | 'L3' | 'L4'
export type Dataset = 'project'
export type RoleKey = 'lead' | 'researcher' | 'engineer' | 'reviewer' | 'analyst'
export type DesignRoles = Record<RoleKey, string>
export type RoleLimits = Partial<Record<RoleKey, number>>
export interface DesignConfig {
  version: 2
  mode: 'explore'
  hypothesis: string
  formula: string
  roles: DesignRoles
  max_calls: number
  role_limits: RoleLimits
}
export interface ModelCall {
  id: string
  run_id: string
  handoff_id: string
  role: string
  profile_id: string
  provider: string
  model: string
  effort: string
  mode: string
  state: string
  error: string
  started_at: string
  elapsed_ms: number | null
  cost_usd: number | null
}
export interface StageEntry {
  index?: number
  role?: string
  profile_id?: string
  reply_profile_id?: string
  handoff_id?: string
  proposal?: unknown
  [key: string]: unknown
}
export interface ProfileCheckResult {
  kind: 'check' | 'probe' | 'test'
  busy: boolean
  notice?: string
  ready?: boolean
  reason?: string
  error?: string
}
export interface ProfileCheckState extends ProfileCheckResult {
  previous?: ProfileCheckResult[]
}
export type JobState =
  | 'queued'
  | 'running'
  | 'waiting'
  | 'paused'
  | 'stopped'
  | 'completed'
  | 'failed'

export interface JobConfig {
  name: string
  layer: Layer
  dataset: Dataset
  generations: number
  iterations: number
  candidates: number
  patience: number
  min_delta: number
  budget: number
  seed: number
  profile_id: string
  params: Record<string, unknown>
  design?: DesignConfig
}
export interface JobStartPayload extends JobConfig {
  confirm_calls?: true
}

export interface JobSummary {
  run_id: string
  name: string
  layer: Layer
  state: JobState
  revision: number
  config: JobConfig
  completed: number
  best_score: number | null
  reason: string
  created_at: string
}

export interface Trial {
  generation: number
  iteration: number
  candidate: number
  score: number | null
  label?: string | null
  metrics?: Record<string, unknown> | null
  artifact?: string | null
  error?: string | null
  [key: string]: unknown
}

export interface Handoff {
  handoff_id: string
  context: Record<string, unknown>
  [key: string]: unknown
}

export interface JobDetail extends JobSummary {
  trials: Trial[]
  handoff: Handoff | null
  bridge_status?: string | null
  bridge_reason?: string
  stages?: StageEntry[]
  model_calls?: ModelCall[]
  model_profiles?: Profile[]
}

export interface Profile {
  id: string
  name: string
  model: string
  mode: string
  provider?: string
  effort?: string
  revision?: string
  description?: string
  auth?: string
  installed?: boolean
}

export interface Template {
  id: string
  name: string
  config: JobConfig
}

export type Choice = number | string | boolean
export interface Plugin {
  id: string
  version: string
  params: Record<string, Choice>
  choices: Record<string, Choice[]>
}

export interface StudioOptions {
  project: string
  hypothesis_generation?: boolean
  project_id: string
  run_id: string
  framework: string
  releases: Record<string, string>
  catalog: Record<Layer, Plugin[]>
  fills: number
}

export interface ValidationContext {
  options: StudioOptions | null
  profiles: Profile[] | null
}

export type JsonObjectResult =
  | { ok: true; value: Record<string, unknown> }
  | { ok: false; error: string }

export interface ScorePoint {
  index: number
  score: number
  label: string
  generation: number
  iteration: number
  candidate: number
}

export interface ScoreSeries {
  points: ScorePoint[]
  min: number
  max: number
  best: number | null
}

export type StateTone = 'ok' | 'wait' | 'bad' | 'neutral' | 'info'
