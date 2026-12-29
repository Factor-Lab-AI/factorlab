import { roleLabelEn } from '../../team/i18n-text'
import { buildRoleLimitsPayload } from './studio21'
import { t } from '../../studio/i18n'

export type RoleKey = 'lead' | 'researcher' | 'engineer' | 'reviewer' | 'analyst'
export type DesignRoles = Record<RoleKey, string>
export type RoleLimits = Partial<Record<RoleKey, number>>
export type RoleLimitInputs = Partial<Record<RoleKey, number | string>>

export interface DesignConfig {
  version: 2
  mode: 'explore'
  hypothesis: string
  formula: string
  roles: DesignRoles
  max_calls: number
  role_limits: RoleLimits
}

export const ROLE_KEYS: readonly RoleKey[] = [
  'lead',
  'researcher',
  'engineer',
  'reviewer',
  'analyst',
]

export const ROLE_META: Record<RoleKey, { label: string; duty: string }> = {
  lead: { label: '负责人', duty: '明确研究方向与检验标准' },
  researcher: { label: '研究员', duty: '提出候选参数或改进建议' },
  engineer: { label: '算法', duty: '细化算法与可执行参数' },
  reviewer: { label: '审查', duty: '决定是否计算当前候选' },
  analyst: { label: '复盘', duty: '从第 2 次尝试起总结上次结果' },
}

const ROLE_DUTY_EN: Record<RoleKey, string> = {
  lead: 'Set direction and acceptance criteria',
  researcher: 'Propose candidate parameters or improvements',
  engineer: 'Refine algorithms and executable parameters',
  reviewer: 'Decide whether to compute the current candidate',
  analyst: 'Summarize the previous trial from the second attempt',
}

export function roleTitle(key: RoleKey): string {
  return t(ROLE_META[key].label, roleLabelEn(key))
}

export function roleDuty(key: RoleKey): string {
  return t(ROLE_META[key].duty, ROLE_DUTY_EN[key])
}

export const DEFAULT_MAX_CALLS = 12
export const MAX_HYPOTHESIS_CHARS = 500
export const MAX_NOTE_CHARS = 500

export function unicodeLength(value: string): number {
  return Array.from(value).length
}

export function normalizeHypothesis(value: unknown): string {
  if (typeof value !== 'string') return ''
  return unicodeLength(value) <= MAX_HYPOTHESIS_CHARS ? value : ''
}

export interface ProposalFieldOption {
  label: string
  value: number
}

export interface ProposalField {
  key: string
  kind: 'note' | 'approve' | 'enum'
  label: string
  options?: ProposalFieldOption[]
}

export type ProposalValues = Record<string, string | undefined>

export function emptyRoles(): DesignRoles {
  return { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' }
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function ownValue(source: Record<string, unknown>, key: string): unknown {
  return Object.prototype.hasOwnProperty.call(source, key) ? source[key] : undefined
}

const MAX_LIMIT = 10000

function parseInteger(value: unknown, max: number | null): number | null {
  if (typeof value === 'number') {
    if (!Number.isInteger(value) || value < 0) return null
    return max !== null && value > max ? null : value
  }
  if (typeof value === 'string') {
    const text = value.trim()
    if (!/^\d+$/.test(text)) return null
    const parsed = Number(text)
    if (!Number.isFinite(parsed) || !Number.isInteger(parsed) || parsed < 0) return null
    return max !== null && parsed > max ? null : parsed
  }
  return null
}

function parseBoundedInt(value: unknown): number | null {
  return parseInteger(value, MAX_LIMIT)
}

export function effectiveLimit(shared: unknown, role: unknown): number | null {
  const total = parseBoundedInt(shared)
  if (role === undefined || role === '') return total
  const cap = parseBoundedInt(role)
  return total === null || cap === null ? null : Math.min(total, cap)
}

function parseNonNegInt(value: unknown): number | null {
  return parseInteger(value, null)
}

export function normalizeRoles(
  raw: unknown,
  fallback?: DesignRoles | null,
): DesignRoles {
  const out = emptyRoles()
  if (!isPlainObject(raw)) return out
  for (const key of ROLE_KEYS) {
    const value = ownValue(raw, key)
    if (typeof value === 'string') out[key] = value.trim()
    else if (fallback && typeof fallback[key] === 'string') out[key] = fallback[key].trim()
  }
  return out
}

export function parseTeamResponse(raw: unknown): DesignRoles | null {
  if (!isPlainObject(raw)) return null
  return normalizeRoles(raw)
}

export function defaultExploreDesign(): DesignConfig {
  return {
    version: 2,
    mode: 'explore',
    hypothesis: '',
    formula: '',
    roles: emptyRoles(),
    max_calls: DEFAULT_MAX_CALLS,
    role_limits: {},
  }
}

export function normalizeDesignConfig(raw: unknown): DesignConfig | null {
  if (!isPlainObject(raw)) return null
  return {
    version: 2,
    mode: 'explore',
    hypothesis: normalizeHypothesis(raw.hypothesis),
    formula: '',
    roles: normalizeRoles(raw.roles),
    max_calls: parseBoundedInt(raw.max_calls) ?? DEFAULT_MAX_CALLS,
    role_limits: buildRoleLimitsPayload(raw.role_limits),
  }
}

export function buildDesignPayload(input: {
  roles: unknown
  maxCalls: unknown
  roleLimits?: unknown
  hypothesis?: unknown
}): DesignConfig {
  const source = isPlainObject(input)
    ? input
    : { roles: undefined, maxCalls: undefined, roleLimits: undefined, hypothesis: undefined }
  return {
    version: 2,
    mode: 'explore',
    hypothesis: normalizeHypothesis(source.hypothesis),
    formula: '',
    roles: normalizeRoles(source.roles),
    max_calls: parseNonNegInt(source.maxCalls) ?? 0,
    role_limits: buildRoleLimitsPayload(source.roleLimits),
  }
}

export function validateDesign(input: {
  roles: unknown
  maxCalls: unknown
  roleLimits?: unknown
  hypothesis?: unknown
  profiles: readonly { id?: unknown; mode?: unknown }[] | null
}): string[] {
  const source = isPlainObject(input)
    ? input
    : { roles: undefined, maxCalls: undefined, roleLimits: undefined, hypothesis: undefined, profiles: null }
  const errors: string[] = []
  const add = (message: string) => {
    if (!errors.includes(message)) errors.push(message)
  }
  const profiles = Array.isArray(source.profiles)
    ? (source.profiles as readonly { id?: unknown; mode?: unknown }[])
    : null
  const roles = isPlainObject(source.roles) ? source.roles : {}
  for (const key of ROLE_KEYS) {
    const rawValue = ownValue(roles, key)
    const value = typeof rawValue === 'string' ? rawValue.trim() : ''
    if (value === '' || value === 'manual' || profiles === null) continue
    if (!profiles.some((profile) => isPlainObject(profile) && profile.id === value)) {
      add(t(
        `「${ROLE_META[key].label}」所选模型配置不存在，请重新选择`,
        `Selected profile for "${roleLabelEn(key)}" does not exist; choose another`,
      ))
    }
  }
  const hypothesis = source.hypothesis
  if (hypothesis !== undefined) {
    if (typeof hypothesis !== 'string') add(t('研究假设格式无效', 'Hypothesis has an invalid format'))
    else if (unicodeLength(hypothesis) > MAX_HYPOTHESIS_CHARS) {
      add(t('研究假设不能超过 500 个字符', 'Hypothesis cannot exceed 500 characters'))
    }
  }
  if (parseBoundedInt(source.maxCalls) === null) {
    add(t('模型最大调用次数必须是 0 到 10000 的整数', 'Maximum model calls must be an integer from 0 to 10000'))
  }
  const limits = source.roleLimits
  if (isPlainObject(limits)) {
    for (const key of ROLE_KEYS) {
      const value = limits[key]
      if (value === undefined || value === null) continue
      if (typeof value === 'string' && value.trim() === '') continue
      if (parseBoundedInt(value) === null) {
        add(t(
          `「${ROLE_META[key].label}」调用上限必须是 0–10000 的整数`,
          `Call limit for "${roleLabelEn(key)}" must be an integer from 0 to 10000`,
        ))
      }
    }
  }
  return errors
}

export function rolesHaveAutomaticCall(
  roles: unknown,
  profiles: readonly { id?: unknown; mode?: unknown }[] | null,
): boolean {
  const source = isPlainObject(roles) ? roles : {}
  const list = Array.isArray(profiles) ? profiles : null
  for (const key of ROLE_KEYS) {
    const rawValue = ownValue(source, key)
    const value = typeof rawValue === 'string' ? rawValue.trim() : ''
    if (value === '' || value === 'manual') continue
    if (list !== null) {
      const profile = list.find((entry) => isPlainObject(entry) && entry.id === value)
      if (profile && profile.mode === 'manual') continue
    }
    return true
  }
  return false
}

export function handoffAllowed(context: unknown): Record<string, unknown> | null {
  if (!isPlainObject(context)) return null
  const binding = context.binding
  if (!isPlainObject(binding)) return null
  const allowed = binding.allowed
  if (!isPlainObject(allowed)) return null
  return allowed
}

export function proposalFields(context: unknown): ProposalField[] | null {
  const allowed = handoffAllowed(context)
  if (allowed === null) return null
  const keys = Object.keys(allowed)
  if (keys.length === 0) return null
  const fields: ProposalField[] = []
  for (const key of keys) {
    if (key === 'note') {
      fields.push({ key, kind: 'note', label: t('交接说明', 'Handoff note') })
      continue
    }
    const spec = allowed[key]
    if (key === 'approve' && !(isPlainObject(spec) && Array.isArray(spec.enum))) {
      fields.push({ key, kind: 'approve', label: t('审查结论', 'Review verdict') })
      continue
    }
    if (!isPlainObject(spec) || !Array.isArray(spec.enum)) continue
    fields.push({
      key,
      kind: 'enum',
      label: key,
      options: spec.enum.map((value, index) => ({ label: String(value), value: index })),
    })
  }
  return fields
}

export function buildManualProposal(
  context: unknown,
  values: ProposalValues,
):
  | { ok: true; proposal: Record<string, unknown> }
  | { ok: false; errors: string[] } {
  const fields = proposalFields(context)
  if (fields === null) return { ok: false, errors: [t('当前交接不支持结构化回复', 'This handoff does not support structured replies')] }
  const allowed = handoffAllowed(context)
  const source: Record<string, unknown> = isPlainObject(values) ? values : {}
  const errors: string[] = []
  const addError = (message: string) => {
    if (!errors.includes(message)) errors.push(message)
  }
  const role =
    isPlainObject(context) && typeof context.role === 'string' ? context.role.trim() : ''
  const proposal: Record<string, unknown> = {}
  let note = ''
  let hasApprove = false
  let approve: boolean | undefined
  let hasEnum = false
  let selectedEnums = 0

  for (const field of fields) {
    if (field.kind === 'note') {
      const raw = source[field.key]
      if (raw === undefined) continue
      if (typeof raw !== 'string') {
        addError(t('交接说明格式无效', 'Handoff note has an invalid format'))
        continue
      }
      const trimmed = raw.trim()
      if (unicodeLength(trimmed) > MAX_NOTE_CHARS) {
        addError(t(`交接说明不能超过 ${MAX_NOTE_CHARS} 字`, `Handoff note cannot exceed ${MAX_NOTE_CHARS} characters`))
        note = trimmed
        continue
      }
      if (trimmed !== '') {
        proposal[field.key] = trimmed
        note = trimmed
      }
      continue
    }
    if (field.kind === 'approve') {
      hasApprove = true
      const raw = source[field.key]
      if (raw === 'true') {
        approve = true
        proposal[field.key] = true
      } else if (raw === 'false') {
        approve = false
        proposal[field.key] = false
      } else {
        addError(t('请选择通过或退回', 'Choose approve or decline'))
      }
      continue
    }
    hasEnum = true
    const raw = source[field.key]
    if (raw === undefined) continue
    if (typeof raw === 'string' && raw.trim() === '') continue
    const spec = allowed !== null ? allowed[field.key] : undefined
    const enumValues = isPlainObject(spec) && Array.isArray(spec.enum) ? spec.enum : []
    const options = field.options ?? []
    let chosen: number | null = null
    if (typeof raw === 'string') {
      const text = raw.trim()
      if (/^\d+$/.test(text)) {
        const index = Number(text)
        if (Number.isInteger(index) && index >= 0 && index < options.length) {
          chosen = index
        }
      }
    }
    if (chosen === null || chosen >= enumValues.length) {
      addError(t(`参数「${field.key}」取值无效`, `Invalid value for parameter "${field.key}"`))
    } else {
      proposal[field.key] = enumValues[chosen]
      selectedEnums += 1
    }
  }

  if (role === 'reviewer') {
    if (approve === undefined) addError(t('请选择通过或退回', 'Choose approve or decline'))
  } else if (role === 'lead' || role === 'analyst') {
    if (!hasEnum && !hasApprove && note === '') addError(t('请填写交接说明', 'Please fill in the handoff note'))
  } else if (role === 'researcher' || role === 'engineer') {
    if (hasEnum) {
      if (selectedEnums === 0) addError(t('请至少选择一个参数', 'Select at least one parameter'))
    } else if (note === '') {
      addError(t('请填写交接说明', 'Please fill in the handoff note'))
    }
  }
  if (errors.length > 0) return { ok: false, errors }
  return { ok: true, proposal }
}
