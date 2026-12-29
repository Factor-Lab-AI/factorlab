import { isAgentDefaultModel } from '../team/agent-display'

export type LabelPair = (zh: string, en: string) => string

export type EffortMode = 'none' | 'buttons' | 'range'

export const RANGE_EFFORT_MIN = 3

export function modelDisplayLabel(model: string, t: LabelPair): string {
  if (isAgentDefaultModel(model)) return t('跟随智能体默认', 'Follow agent default')
  return model
}

export function railShortName(name: string, provider: string, local: boolean, t: LabelPair): string {
  if (local) return t('离线', 'Offline')
  const candidates = [name.trim(), provider.trim()].filter(Boolean)
  for (const value of candidates) {
    if (/claude.*agent\s*teams/i.test(value)) return 'Claude Teams'
    if (/claude.*\bcode\b/i.test(value)) return 'Claude Code'
    if (/codebuddy|code\s*buddy/i.test(value)) return 'CodeBuddy'
  }
  return name.trim() || provider.trim()
}

export function effortLevels(efforts: readonly string[]): string[] {
  const seen = new Set<string>([''])
  const levels: string[] = ['']
  for (const effort of efforts) {
    if (seen.has(effort)) continue
    seen.add(effort)
    levels.push(effort)
  }
  return levels
}

export function effortControlMode(efforts: readonly string[]): EffortMode {
  const count = effortLevels(efforts).length - 1
  if (count <= 0) return 'none'
  return count >= RANGE_EFFORT_MIN ? 'range' : 'buttons'
}

export function effortIndex(levels: readonly string[], effort: string): number {
  const index = levels.indexOf(effort)
  return index >= 0 ? index : 0
}

export function effortTickPosition(index: number, count: number): string {
  if (!Number.isFinite(index) || !Number.isFinite(count) || count <= 1) return '0%'
  const clamped = Math.max(0, Math.min(index, count - 1))
  return `${(clamped / (count - 1)) * 100}%`
}
