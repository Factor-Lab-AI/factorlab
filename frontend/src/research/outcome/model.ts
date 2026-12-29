import { roleLabelEn } from '../../team/i18n-text'
import { t } from '../../studio/i18n'
import { normalizeRoles } from '../wizard/design'
import { normalizeRoleLimits, shortId } from '../wizard/studio21'
import type { DesignRoles, RoleKey, RoleLimits } from '../wizard/design'

export const ROLE_ORDER: readonly RoleKey[] = [
  'lead',
  'researcher',
  'engineer',
  'reviewer',
  'analyst',
]

export const ROLE_LABELS: Record<string, string> = {
  lead: '负责人',
  researcher: '研究员',
  engineer: '算法',
  reviewer: '审查',
  analyst: '复盘',
}

export interface StageRow {
  index: number
  role: string
  roleLabel: string
  profileId: string
  sourceLabel: string
  proposalText: string
  proposalJson: string
}

interface DesignConfig {
  version: 2
  mode: string
  hypothesis: string
  formula: string
  roles: DesignRoles
  max_calls: number
  role_limits?: RoleLimits
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function textOf(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

function nonNegativeInt(value: unknown): number | null {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 ? value : null
}

function compactJson(value: unknown): string {
  try {
    const text = JSON.stringify(value)
    if (text !== undefined) return text
  } catch {
    // Fall through to String for circular or non-serializable values.
  }
  return String(value)
}

export function roleLabel(role: unknown): string {
  const text = textOf(role)
  if (text === '') return '—'
  if (!Object.prototype.hasOwnProperty.call(ROLE_LABELS, text)) return text
  return t(ROLE_LABELS[text], roleLabelEn(text as RoleKey))
}

export function roleSourceLabel(value: unknown): string {
  const text = textOf(value)
  if (text === '') return t('脚本', 'Script')
  if (text === 'manual') return t('人工', 'Manual')
  return `${t('配置 ', 'Profile ')}${shortId(text)}`
}

export function rolesSummary(roles: unknown): string {
  const raw = isPlainObject(roles) ? roles : {}
  return ROLE_ORDER.map((role) => `${roleLabel(role)} ${roleSourceLabel(raw[role])}`).join(' · ')
}

export function modeLabel(mode: unknown): string {
  const text = textOf(mode)
  if (text === '') return '—'
  return text === 'explore' ? t('探索', 'Explore') : text
}

export function designOf(job: unknown): DesignConfig | null {
  if (!isPlainObject(job)) return null
  const config = job.config
  if (!isPlainObject(config)) return null
  const raw = config.design
  if (!isPlainObject(raw) || raw.version !== 2) return null
  const result: DesignConfig = {
    version: 2,
    mode: textOf(raw.mode),
    hypothesis: textOf(raw.hypothesis),
    formula: textOf(raw.formula),
    roles: normalizeRoles(raw.roles),
    max_calls: nonNegativeInt(raw.max_calls) ?? 0,
  }
  const limits = normalizeRoleLimits(raw.role_limits)
  if (Object.keys(limits).length > 0) result.role_limits = limits
  return result
}

export function stageRows(stages: unknown): StageRow[] {
  if (!Array.isArray(stages)) return []
  const rows: StageRow[] = []
  stages.forEach((raw, position) => {
    if (!isPlainObject(raw)) return
    const index = nonNegativeInt(raw.index) ?? position
    const role = textOf(raw.role)
    const profileId = textOf(raw.profile_id)
    const proposal = raw.proposal
    rows.push({
      index,
      role,
      roleLabel: roleLabel(role),
      profileId,
      sourceLabel: roleSourceLabel(textOf(raw.reply_profile_id) || profileId),
      proposalText: describeProposal(role, proposal),
      proposalJson: safePretty(proposal),
    })
  })
  return rows
}

export function describeProposal(role: unknown, proposal: unknown): string {
  if (!isPlainObject(proposal)) {
    if (proposal === null || proposal === undefined) return '—'
    if (typeof proposal === 'string') {
      const text = proposal.trim()
      return text === '' ? '—' : text
    }
    if (typeof proposal === 'object') return safePretty(proposal)
    return String(proposal)
  }
  const roleText = textOf(role)
  const note = textOf(proposal.note)
  if (roleText === 'reviewer') {
    const base =
      proposal.approve === true
        ? t('同意', 'Approve')
        : proposal.approve === false
          ? t('驳回', 'Reject')
          : t('未表态', 'Undecided')
    return note === '' ? base : `${base} · ${note}`
  }
  const parts: string[] = []
  for (const [key, value] of Object.entries(proposal)) {
    // Outside the reviewer role, approve can be an ordinary plugin parameter.
    if (key === 'note') continue
    if (value === null || value === undefined) continue
    if (typeof value === 'string') {
      const text = value.trim()
      if (text !== '') parts.push(`${key} ${text}`)
    } else if (typeof value === 'number' || typeof value === 'boolean') {
      parts.push(`${key} ${String(value)}`)
    } else if (typeof value === 'object') {
      parts.push(`${key} ${compactJson(value)}`)
    }
  }
  if (note !== '') {
    if (parts.length === 0) return note
    parts.push(`${t('说明', 'Note')} ${note}`)
  }
  return parts.length === 0 ? '—' : parts.join(' · ')
}

export function safePretty(value: unknown): string {
  if (value === undefined) return '—'
  try {
    const text = JSON.stringify(value, null, 2)
    if (text === undefined) return String(value)
    return text
  } catch {
    return String(value)
  }
}
