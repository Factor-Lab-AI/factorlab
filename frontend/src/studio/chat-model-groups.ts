import type { ModelOption } from '../production/types'

export interface ChatModelGroup {
  provider: string
  name: string
  channelName: string
  local: boolean
  shortLabel: string
  /** Original catalog entries, including those outside the current search. */
  options: readonly ModelOption[]
  /** Only matching rows and the reasons relevant to those rows. */
  models: readonly ModelOption[]
  issues: readonly string[]
  matchedByGroup: boolean
}

export interface ChatModelSearchResult {
  query: string
  groups: ChatModelGroup[]
  emptyCatalog: boolean
  hasMatch: boolean
}

function shortLabelFor(name: string, provider: string): string {
  const compact = name.replace(/\s+/g, '')
  if (/^[A-Za-z0-9]/.test(compact)) {
    return compact.replace(/[^A-Za-z0-9]/g, '').slice(0, 2).toUpperCase()
  }
  const unicode = Array.from(compact).find(char => /[\p{L}\p{N}]/u.test(char))
  return unicode ?? Array.from(provider).slice(0, 2).join('').toUpperCase()
}

export function buildModelGroups(options: readonly ModelOption[], localLabel: string): ChatModelGroup[] {
  return searchModelGroups(options, '', localLabel).groups
}

export function searchModelGroups(
  options: readonly ModelOption[],
  rawQuery: string,
  localLabel: string,
): ChatModelSearchResult {
  const byProvider = new Map<string, ModelOption[]>()
  for (const option of options) {
    const existing = byProvider.get(option.provider)
    if (existing) existing.push(option)
    else byProvider.set(option.provider, [option])
  }

  const query = rawQuery.trim()
  const needle = query.toLowerCase()
  const matches = (value: string) => value.toLowerCase().includes(needle)
  const groups: ChatModelGroup[] = []
  for (const [provider, entries] of byProvider) {
    const first = entries[0]
    const channelName = first.channelName.trim() ? first.channelName : provider
    const name = (first.local && localLabel.trim()) || first.channelName.trim() || provider
    // A provider match opens its whole catalog. Otherwise show only matching IDs.
    const matchedByGroup = !!needle && [name, channelName, provider].some(matches)
    const models = !needle || matchedByGroup ? entries : entries.filter(item => matches(item.model))
    if (!models.length) continue
    groups.push({
      provider, name, channelName, local: first.local, shortLabel: shortLabelFor(name, provider),
      options: entries, models, matchedByGroup,
      issues: [...new Set(models.map(item => item.issue).filter(Boolean))],
    })
  }
  return { query, groups, emptyCatalog: options.length === 0, hasMatch: groups.length > 0 }
}
