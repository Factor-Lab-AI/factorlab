export const smallCatalogLimit = 9
export const AGENT_DEFAULT_MODEL = '@agent-default'

export const ORCA_HANDOFF_NOTICE =
  '普通宿主转交给 Orca 时会在独立工作区创建会话，可能使用智能体自身权限；组合 Agent 计一次框架调用，内部次数与费用可能未知。'

function trimmedString(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

interface ModelEntry {
  id: string
  efforts: unknown
}

function validModelEntries(models: unknown): ModelEntry[] {
  if (!Array.isArray(models)) return []
  const entries: ModelEntry[] = []
  for (const item of models) {
    if (typeof item !== 'object' || item === null) continue
    const id = trimmedString((item as {id?: unknown}).id)
    if (!id) continue
    entries.push({id, efforts: (item as {efforts?: unknown}).efforts})
  }
  return entries
}

export function isAgentDefaultModel(value: unknown): boolean {
  return typeof value === 'string' && value.trim() === AGENT_DEFAULT_MODEL
}

export function modelDisplayName(value: unknown): string {
  if (isAgentDefaultModel(value)) return '智能体默认'
  return trimmedString(value)
}

export function modelFollowLabel(value: unknown): string {
  if (isAgentDefaultModel(value)) return '跟随智能体默认'
  return trimmedString(value)
}

export function modelDetailLabel(value: unknown): string {
  if (isAgentDefaultModel(value)) return '智能体默认（实际模型未知）'
  return trimmedString(value) || '未知'
}

export function modelOptionLabel(value: unknown): string {
  if (isAgentDefaultModel(value)) return '跟随智能体默认（实际模型未知）'
  return trimmedString(value)
}

export function modelChipEffortLabel(value: unknown, efforts: unknown): string {
  if (isAgentDefaultModel(value)) return '实际模型未知'
  if (Array.isArray(efforts)) {
    const labels = efforts
      .filter((effort): effort is string => typeof effort === 'string')
      .map(effort => effort.trim())
      .filter(Boolean)
    if (labels.length > 0) return labels.join(' / ')
  }
  return '默认强度'
}

export function profileEffortLabel(model: unknown, effort: unknown): string {
  if (isAgentDefaultModel(model)) return '智能体自身决定'
  return trimmedString(effort)
}

export function profileModelLabel(value: unknown): string {
  if (isAgentDefaultModel(value)) return '智能体默认（实际模型未知）'
  return trimmedString(value) || '未知'
}

export function replaceAgentDefaultMarker(value: unknown): string {
  if (typeof value !== 'string') return ''
  return value.replaceAll(AGENT_DEFAULT_MODEL, '智能体默认')
}

export function agentAdapterLabel(adapter: unknown): string {
  switch (adapter) {
    case 'native':
      return '原生 CLI'
    case 'orca':
      return '宿主 Orca 适配'
    case 'bridge':
      return '独立受控适配'
    case 'unbound':
      return '需宿主绑定'
    default:
      return '需宿主绑定'
  }
}

export function agentCatalogLabel(catalog: unknown): string {
  switch (catalog) {
    case 'cache':
      return '本机缓存'
    case 'builtin':
      return '内置候选'
    case 'host':
      return '宿主登记'
    case 'merged':
      return '合并目录'
    case 'orca':
      return 'Orca 同步目录'
    case 'default':
      return '按智能体自身默认'
    case 'invalid':
      return '同步目录无效，请宿主重新同步'
    case 'empty':
      return '暂无目录'
    default:
      return '暂无目录'
  }
}

export function concreteModelCount(models: unknown): number {
  const ids = new Set<string>()
  for (const entry of validModelEntries(models)) {
    if (!isAgentDefaultModel(entry.id)) ids.add(entry.id)
  }
  return ids.size
}

export function hasOnlyDefaultModel(models: unknown): boolean {
  if (!Array.isArray(models)) return false
  const entries = validModelEntries(models)
  const hasDefault = entries.some(entry => isAgentDefaultModel(entry.id))
  return hasDefault && concreteModelCount(models) === 0
}

export function modelCandidateSummary(models: unknown, catalog?: unknown): string {
  const concrete = concreteModelCount(models)
  if (concrete > 0) return `模型候选 · 共 ${concrete} 个`
  if (hasOnlyDefaultModel(models) || catalog === 'default') {
    return '模型候选 · 跟随智能体默认，实际模型未知'
  }
  return '模型候选 · 共 0 个'
}

export function orcaHandoffNotice(adapters: readonly unknown[]): string {
  return Array.isArray(adapters) && adapters.includes('orca')
    ? ORCA_HANDOFF_NOTICE
    : ''
}

export function agentModelChips(
  models: unknown,
): Array<{id: string; label: string; detail: string}> {
  const entries = validModelEntries(models)
  const named = entries.filter(entry => !isAgentDefaultModel(entry.id))
  if (named.length > 0) {
    return named.map(entry => ({
      id: entry.id,
      label: modelDisplayName(entry.id),
      detail: modelChipEffortLabel(entry.id, entry.efforts),
    }))
  }
  if (entries.some(entry => isAgentDefaultModel(entry.id))) {
    return [
      {
        id: AGENT_DEFAULT_MODEL,
        label: modelDisplayName(AGENT_DEFAULT_MODEL),
        detail: modelChipEffortLabel(AGENT_DEFAULT_MODEL, undefined),
      },
    ]
  }
  return []
}
