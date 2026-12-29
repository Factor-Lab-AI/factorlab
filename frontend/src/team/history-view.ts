import { t } from '../studio/i18n'
import { PREFERENCE_LAYERS, type PreferenceLayer } from '../studio/preference-model'
import { profileNameEn, roleLabelEn } from './i18n-text'
import { ROLE_DEFINITIONS, profileName, shortId, type TeamProfile } from './team'

type Kind = 'agents' | 'roles' | 'chat'
type Dict = Record<string, unknown>
export interface Revision {
  id: string
  date: string
  label: string
  summary: string
}
export interface Series {
  kind: Kind
  layer?: PreferenceLayer
  title: string
  current: string
  summary: string
  rows: Revision[]
}

const layerNames = {
  L1: ['数据对话', 'Data'],
  L2: ['因子研究', 'Factors'],
  L3: ['模型研究', 'Models'],
  L4: ['策略研究', 'Strategies'],
  L5: ['模拟盘', 'Paper trading'],
} as const
const captions = {
  default: ['默认智能体', 'Default agent'],
  defaults: ['模型偏好', 'Model preference'],
  enable: ['启停', 'Availability'],
  update: ['修改', 'Changed'],
  save: ['保存', 'Saved'],
  select: ['选择', 'Selection'],
  restore: ['恢复', 'Restored'],
  legacy: ['旧运行迁入', 'Imported'],
} as const

function object(value: unknown): Dict {
  if (typeof value === 'object' && value && !Array.isArray(value)) return value as Dict
  return {}
}
function text(value: unknown) {
  return typeof value === 'string' ? value : ''
}
function array(value: unknown): unknown[] {
  return Array.isArray(value) ? value : []
}
function dateLabel(source: string) {
  const ms = Date.parse(source)
  if (Number.isNaN(ms)) return source
  return new Date(ms).toISOString().slice(0, 19).replace('T', ' ') + ' UTC'
}
function modelLabel(provider: string, fields: Dict) {
  return [provider, text(fields.model), text(fields.effort)].filter(Boolean).join(' · ')
}
function describeAgents(fields: Dict) {
  const agent = text(object(fields.default).provider)
  const disabled = array(fields.disabled).map(text).filter(Boolean)
  const parts = [agent ? t('默认 ', 'Default ') + agent : t('自动选择', 'Automatic')]
  if (disabled.length) parts.push(t('已停用 ', 'Disabled ') + disabled.join(', '))
  for (const [provider, model] of Object.entries(object(fields.models))) {
    parts.push(modelLabel(provider, object(model)))
  }
  return parts.join(' / ')
}
function describeRoles(fields: Dict, profiles: TeamProfile[]) {
  function assignment(id: string) {
    if (!id) return t('脚本', 'Script')
    if (id === 'manual') return t('人工交接', 'Manual handoff')
    const saved = profiles.find(profile => profile.id === id)
    return saved ? t(profileName(saved), profileNameEn(saved)) : shortId(id)
  }
  return ROLE_DEFINITIONS.map(({ key, label }) =>
    t(label, roleLabelEn(key)) + ': ' + assignment(text(fields[key]))
  ).join(' · ')
}
function describeSelection(fields: Dict) {
  if (!text(fields.model)) return t('未保存选择', 'No saved choice')
  const channel = fields.local === true ? t('内置离线规则', 'Offline rules') : text(fields.provider)
  const version = text(fields.revision)
  return modelLabel(channel, fields) + (version ? ' · ' + shortId(version) : '')
}

// Only present fields the settings UI understands. Restoration sends the original
// version ID, never a reconstructed object or a copy of a previous authorization.
export function historyView(value: unknown, profiles: TeamProfile[]) {
  const snapshot = object(value)
  const history = object(snapshot.history)
  if (snapshot.schema !== 1 || !text(snapshot.project_id) || !text(object(snapshot.agents).id)
    || !text(object(snapshot.roles).id) || !snapshot.chat || !snapshot.history) return null

  function series(kind: Kind, title: string, layer?: PreferenceLayer): Series {
    const item = object(layer ? object(snapshot.chat)[layer] : snapshot[kind])
    const revisions = array(layer ? object(history.chat)[layer] : history[kind])
    function label(raw: unknown) {
      const data = object(raw)
      if (kind === 'agents') return describeAgents(data)
      if (kind === 'roles') return describeRoles(data, profiles)
      return describeSelection(data)
    }
    const rows: Revision[] = []
    for (const value of revisions) {
      const row = object(value)
      const id = text(row.id)
      const action = text(row.action)
      if (!id || !text(row.at) || !Object.hasOwn(captions, action) || !row.value) continue
      const pair = captions[action as keyof typeof captions]
      rows.push({ id, label: t(pair[0], pair[1]), date: dateLabel(text(row.at)), summary: label(row.value) })
    }
    return { title, kind, layer, current: text(item.id), summary: label(item.value), rows }
  }
  let conflictCount = 0
  let rejectedCount = 0
  for (const entry of array(snapshot.migrations)) {
    const detail = object(object(entry).detail)
    conflictCount += array(detail.conflicts).length
    rejectedCount += array(detail.rejected).length
  }
  return {
    conflictCount, rejectedCount,
    project: [
      series('agents', t('智能体偏好', 'Agent preferences')),
      series('roles', t('角色分工历史', 'Role assignment history')),
    ],
    layers: PREFERENCE_LAYERS.map(layer =>
      series('chat', layer + ' · ' + t(layerNames[layer][0], layerNames[layer][1]), layer)
    ),
  }
}
