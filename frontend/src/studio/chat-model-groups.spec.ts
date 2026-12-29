import { describe, expect, it } from 'vitest'
import { buildModelGroups, searchModelGroups } from './chat-model-groups'
import type { ChatModelGroup, ChatModelSearchResult } from './chat-model-groups'
import type { ModelOption } from '../production/types'

function option(provider: string, model: string, overrides: Partial<ModelOption> = {}): ModelOption {
  return {
    provider,
    mode: 'api',
    model,
    effort: '',
    revision: 'rev-1',
    local: false,
    key: `${provider}:${model}`,
    channelName: `${provider} channel`,
    efforts: [],
    available: true,
    issue: '',
    isDefault: false,
    preferred: false,
    ...overrides,
  }
}

describe('buildModelGroups', () => {
  it('returns no groups for an empty catalog', () => {
    expect(buildModelGroups([], '离线')).toEqual([])
    const result = searchModelGroups([], '  GPU  ', '离线')
    expect(result).toEqual({ query: 'GPU', groups: [], emptyCatalog: true, hasMatch: false })
  })

  it('groups by exact provider in first-seen order and keeps option order, references and input intact', () => {
    const first = option('beta', 'm1', { channelName: 'Beta One', mode: 'api' })
    const second = option('alpha', 'm2')
    const third = option('beta', 'm3', { channelName: 'Beta Two', mode: 'cli' })
    const fourth = option('Alpha', 'm4')
    const fifth = option('alpha', 'm5')
    const input = [first, second, third, fourth, fifth]
    const before = JSON.stringify(input)

    const groups = buildModelGroups(input, 'Local')

    expect(groups.map((group) => group.provider)).toEqual(['beta', 'alpha', 'Alpha'])
    expect(groups).toHaveLength(3)
    expect(groups[0].name).toBe('Beta One')
    expect(groups[0].channelName).toBe('Beta One')
    expect(groups[0].local).toBe(false)
    expect(groups[0].matchedByGroup).toBe(false)
    expect(groups[0].options).toEqual([first, third])
    expect(groups[0].options).not.toBe(input)
    expect(groups[0].options[0]).toBe(first)
    expect(groups[0].options[1]).toBe(third)
    expect(groups[0].models).toEqual([first, third])
    expect(groups[1].options).toEqual([second, fifth])
    expect(groups[2].options).toEqual([fourth])
    expect(JSON.stringify(input)).toBe(before)
    expect(input).toEqual([first, second, third, fourth, fifth])
  })

  it('does not mutate a deeply frozen catalog and returns original option references', () => {
    const alpha = Object.freeze(option('alpha', 'gpt-4o', { channelName: 'Alpha Chat', issue: '锁定' }))
    const beta = Object.freeze(option('beta', 'gpt-4o', { channelName: 'Beta Chat' }))
    const input = Object.freeze([alpha, beta]) as readonly ModelOption[]

    const groups = buildModelGroups(input, '本地离线')
    expect(groups.map((group) => group.provider)).toEqual(['alpha', 'beta'])
    expect(groups[0].options[0]).toBe(alpha)
    expect(groups[1].options[0]).toBe(beta)

    const result = searchModelGroups(input, ' GPT ', '本地离线')
    expect(result.query).toBe('GPT')
    expect(result.groups.map((group) => group.provider)).toEqual(['alpha', 'beta'])
    expect(result.groups[0].models[0]).toBe(alpha)
    expect(result.groups[1].models[0]).toBe(beta)
    expect(result.groups[0].issues).toEqual(['锁定'])
  })

  it('keeps the same model ID distinct under different providers', () => {
    const alpha = option('alpha', 'shared-model', { channelName: 'Alpha Chat' })
    const beta = option('beta', 'shared-model', { channelName: 'Beta Chat' })

    const groups = buildModelGroups([alpha, beta], 'Local')
    expect(groups).toHaveLength(2)
    expect(groups[0].provider).toBe('alpha')
    expect(groups[1].provider).toBe('beta')
    expect(groups[0].options[0]).toBe(alpha)
    expect(groups[1].options[0]).toBe(beta)

    const result = searchModelGroups([alpha, beta], 'shared', 'Local')
    expect(result.groups).toHaveLength(2)
    expect(result.groups.map((group) => group.provider)).toEqual(['alpha', 'beta'])
    expect(result.groups.map((group) => group.models.map((item) => item.key))).toEqual([
      ['alpha:shared-model'],
      ['beta:shared-model'],
    ])
    expect(result.groups[0].matchedByGroup).toBe(false)
    expect(result.groups[0].models[0]).toBe(alpha)
    expect(result.groups[1].models[0]).toBe(beta)
  })
})

describe('searchModelGroups', () => {
  it('returns every option for empty and whitespace-only queries', () => {
    const a = option('alpha', 'GPT-4o', { channelName: 'Alpha Chat' })
    const b = option('alpha', 'deepseek', { channelName: 'Alpha Chat' })
    const c = option('beta', 'claude', { channelName: 'Beta Chat' })

    for (const raw of ['', '   ', '\t\n']) {
      const result = searchModelGroups([a, b, c], raw, 'Local Offline')
      expect(result.query).toBe('')
      expect(result.emptyCatalog).toBe(false)
      expect(result.hasMatch).toBe(true)
      expect(result.groups).toHaveLength(2)
      expect(result.groups.map((group) => group.provider)).toEqual(['alpha', 'beta'])
      expect(result.groups[0].options).toEqual([a, b])
      expect(result.groups[0].models).toEqual([a, b])
      expect(result.groups[0].models[0]).toBe(a)
      expect(result.groups[0].matchedByGroup).toBe(false)
      expect(result.groups[1].models).toEqual([c])
    }
  })

  it('keeps the trimmed query case for display while matching case-insensitively', () => {
    const a = option('alpha', 'GPT-4o', { channelName: 'Alpha Chat' })
    const result = searchModelGroups([a], '  gPt-4O  ', '本地离线')
    expect(result.query).toBe('gPt-4O')
    expect(result.emptyCatalog).toBe(false)
    expect(result.hasMatch).toBe(true)
    expect(result.groups).toHaveLength(1)
    expect(result.groups[0].matchedByGroup).toBe(false)
    expect(result.groups[0].models).toEqual([a])
  })

  it('keeps the whole group when the group name matches', () => {
    const first = option('alpha', 'first-model', { channelName: 'Alpha Chat' })
    const second = option('alpha', 'second-model', { channelName: 'Second Name' })
    const other = option('beta', 'third-model', { channelName: 'Beta Chat' })

    const result = searchModelGroups([first, second, other], '  alpha  ', '本地离线')
    expect(result.query).toBe('alpha')
    expect(result.hasMatch).toBe(true)
    expect(result.emptyCatalog).toBe(false)
    expect(result.groups).toHaveLength(1)
    expect(result.groups[0].provider).toBe('alpha')
    expect(result.groups[0].matchedByGroup).toBe(true)
    expect(result.groups[0].options).toEqual([first, second])
    expect(result.groups[0].models).toEqual([first, second])
    expect(result.groups[0].models[0]).toBe(first)
    expect(result.groups[0].models[1]).toBe(second)
  })

  it('filters rows to matching model IDs for model-only matches', () => {
    const mini = option('alpha', 'gpt-4o-mini', { channelName: 'Alpha Chat' })
    const deepseek = option('alpha', 'deepseek', { channelName: 'Alpha Chat' })
    const gpt = option('alpha', 'gpt-4o', { channelName: 'Alpha Chat' })
    const other = option('beta', 'other-model', { channelName: 'Beta Chat' })

    const result = searchModelGroups([mini, deepseek, gpt, other], 'GPT', '本地离线')
    expect(result.hasMatch).toBe(true)
    expect(result.emptyCatalog).toBe(false)
    expect(result.groups).toHaveLength(1)
    expect(result.groups[0].provider).toBe('alpha')
    expect(result.groups[0].matchedByGroup).toBe(false)
    expect(result.groups[0].options).toEqual([mini, deepseek, gpt])
    expect(result.groups[0].models).toEqual([mini, gpt])
    expect(result.groups[0].models[0]).toBe(mini)
    expect(result.groups[0].models[1]).toBe(gpt)
  })

  it('returns all matching groups in first-seen order across group and model matches', () => {
    const gamma = option('gamma', 'gamma-model', { channelName: 'Shared Gamma' })
    const alpha = option('alpha', 'shared-token', { channelName: 'Alpha Chat' })
    const beta = option('beta', 'beta-other', { channelName: 'Shared Agent' })
    const delta = option('delta', 'delta-model', { channelName: 'Delta Chat' })

    const result = searchModelGroups([gamma, alpha, beta, delta], 'shared', 'Local')
    expect(result.query).toBe('shared')
    expect(result.hasMatch).toBe(true)
    expect(result.emptyCatalog).toBe(false)
    expect(result.groups).toHaveLength(3)
    expect(result.groups.map((group) => group.provider)).toEqual(['gamma', 'alpha', 'beta'])
    expect(result.groups.map((group) => group.matchedByGroup)).toEqual([true, false, true])
    expect(result.groups[0].models).toEqual([gamma])
    expect(result.groups[1].models).toEqual([alpha])
    expect(result.groups[2].models).toEqual([beta])
  })

  it('matches group names by provider ID and channel name', () => {
    const byProvider = option('OPENAI_PROVIDER', 'model-one', { channelName: 'Neutral Label' })
    const byChannel = option('other', 'model-two', { channelName: '  DeepSeek 渠道  ' })

    const providerResult = searchModelGroups([byProvider, byChannel], 'openai_provider', '离线')
    expect(providerResult.groups).toHaveLength(1)
    expect(providerResult.groups[0].provider).toBe('OPENAI_PROVIDER')
    expect(providerResult.groups[0].matchedByGroup).toBe(true)
    expect(providerResult.groups[0].models).toEqual([byProvider])

    const channelResult = searchModelGroups([byProvider, byChannel], 'deepseek', '离线')
    expect(channelResult.groups).toHaveLength(1)
    expect(channelResult.groups[0].provider).toBe('other')
    expect(channelResult.groups[0].name).toBe('DeepSeek 渠道')
    expect(channelResult.groups[0].channelName).toBe('  DeepSeek 渠道  ')
    expect(channelResult.groups[0].matchedByGroup).toBe(true)
    expect(channelResult.groups[0].models).toEqual([byChannel])
  })

  it('uses localized offline labels for local group names and matching in Chinese and English', () => {
    const localZh = option('LOCAL', 'local-model', { channelName: '内置通道', local: true })
    const localEn = option('LOCAL', 'local-model', { channelName: 'Embedded Channel', local: true })
    const remote = option('remote', 'remote-model', { channelName: 'Remote Chat', local: false })

    const zhGroups = buildModelGroups([localZh, remote], '  本地离线  ')
    expect(zhGroups).toHaveLength(2)
    expect(zhGroups[0].name).toBe('本地离线')
    expect(zhGroups[0].local).toBe(true)
    expect(zhGroups[0].shortLabel).toBe('本')
    expect(zhGroups[1].name).toBe('Remote Chat')
    expect(zhGroups[1].local).toBe(false)

    const zhSearch = searchModelGroups([localZh, remote], '离线', '本地离线')
    expect(zhSearch.groups).toHaveLength(1)
    expect(zhSearch.groups[0].provider).toBe('LOCAL')
    expect(zhSearch.groups[0].name).toBe('本地离线')
    expect(zhSearch.groups[0].matchedByGroup).toBe(true)
    expect(zhSearch.groups[0].models).toEqual([localZh])

    const enGroups = buildModelGroups([localEn, remote], 'Local Offline')
    expect(enGroups).toHaveLength(2)
    expect(enGroups[0].name).toBe('Local Offline')
    expect(enGroups[0].shortLabel).toBe('LO')

    const enSearch = searchModelGroups([localEn, remote], 'LOCAL offline', 'Local Offline')
    expect(enSearch.query).toBe('LOCAL offline')
    expect(enSearch.groups).toHaveLength(1)
    expect(enSearch.groups[0].provider).toBe('LOCAL')
    expect(enSearch.groups[0].matchedByGroup).toBe(true)

    const enChannel = searchModelGroups([localEn, remote], 'embedded', 'Local Offline')
    expect(enChannel.groups).toHaveLength(1)
    expect(enChannel.groups[0].provider).toBe('LOCAL')
    expect(enChannel.groups[0].matchedByGroup).toBe(true)

    const labelOnly = searchModelGroups([localEn, remote], 'offline', 'Local Offline')
    expect(labelOnly.groups).toHaveLength(1)
    expect(labelOnly.groups[0].provider).toBe('LOCAL')
  })

  it('falls back to channel name then provider when a local label is blank', () => {
    const withChannel = option('local-a', 'm1', { channelName: '  Embedded Hub  ', local: true })
    const withoutChannel = option('local-b', 'm2', { channelName: '   ', local: true })
    const other = option('other', 'other-model', { channelName: 'Other Chat' })

    const groups = buildModelGroups([withChannel, withoutChannel], '   ')
    expect(groups).toHaveLength(2)
    expect(groups[0].local).toBe(true)
    expect(groups[0].name).toBe('Embedded Hub')
    expect(groups[0].channelName).toBe('  Embedded Hub  ')
    expect(groups[0].shortLabel).toBe('EM')
    expect(groups[1].local).toBe(true)
    expect(groups[1].name).toBe('local-b')
    expect(groups[1].channelName).toBe('local-b')
    expect(groups[1].shortLabel).toBe('LO')

    const result = searchModelGroups([withChannel, other], 'other', '   ')
    expect(result.groups).toHaveLength(1)
    expect(result.groups[0].provider).toBe('other')
    expect(result.groups[0].matchedByGroup).toBe(true)
  })

  it('falls back to provider when a non-local channel name is blank and ignores the local label', () => {
    const emptyChannel = option('provider-x', 'model-a', { channelName: '' })
    const blankChannel = option('provider-y', 'model-b', { channelName: '   ' })

    const groups = buildModelGroups([emptyChannel, blankChannel], 'Local Offline')
    expect(groups).toHaveLength(2)
    expect(groups[0].name).toBe('provider-x')
    expect(groups[0].channelName).toBe('provider-x')
    expect(groups[0].local).toBe(false)
    expect(groups[1].name).toBe('provider-y')
    expect(groups[1].channelName).toBe('provider-y')

    const result = searchModelGroups([emptyChannel, blankChannel], 'offline', 'Local Offline')
    expect(result.groups).toEqual([])
    expect(result.hasMatch).toBe(false)
  })

  it('returns no groups when nothing matches', () => {
    const a = option('alpha', 'deepseek', { channelName: 'Alpha Chat' })
    const result = searchModelGroups([a], 'zzz', '离线')
    expect(result).toEqual({ query: 'zzz', groups: [], emptyCatalog: false, hasMatch: false })
  })

  it('never matches an empty model string for a non-empty query', () => {
    const emptyModel = option('alpha', '', { channelName: 'Alpha Chat' })
    const valid = option('alpha', 'gpt-4o', { channelName: 'Alpha Chat' })

    const result = searchModelGroups([emptyModel, valid], 'gpt', '离线')
    expect(result.groups).toHaveLength(1)
    expect(result.groups[0].matchedByGroup).toBe(false)
    expect(result.groups[0].options).toEqual([emptyModel, valid])
    expect(result.groups[0].models).toEqual([valid])

    const onlyEmpty = searchModelGroups([emptyModel], 'x', '离线')
    expect(onlyEmpty.groups).toEqual([])
    expect(onlyEmpty.hasMatch).toBe(false)
    expect(onlyEmpty.emptyCatalog).toBe(false)
  })

  it('collects unique non-empty issues in first-seen order from visible models only', () => {
    const first = option('alpha', 'model-a', { channelName: 'Alpha Chat', issue: '缺少凭据' })
    const emptyIssue = option('alpha', 'model-gpt', { channelName: 'Alpha Chat', issue: '' })
    const duplicate = option('alpha', 'model-c', { channelName: 'Alpha Chat', issue: '缺少凭据' })
    const busy = option('alpha', 'model-gpt-mini', { channelName: 'Alpha Chat', issue: '通道繁忙' })
    const limited = option('alpha', 'model-e', { channelName: 'Alpha Chat', issue: '限流' })
    const catalog = [first, emptyIssue, duplicate, busy, limited]

    const all = buildModelGroups(catalog, '离线')
    expect(all).toHaveLength(1)
    expect(all[0].issues).toEqual(['缺少凭据', '通道繁忙', '限流'])

    const filtered = searchModelGroups(catalog, 'GPT', '离线')
    expect(filtered.groups).toHaveLength(1)
    expect(filtered.groups[0].matchedByGroup).toBe(false)
    expect(filtered.groups[0].models).toEqual([emptyIssue, busy])
    expect(filtered.groups[0].issues).toEqual(['通道繁忙'])

    const byGroup = searchModelGroups(catalog, 'alpha', '离线')
    expect(byGroup.groups).toHaveLength(1)
    expect(byGroup.groups[0].matchedByGroup).toBe(true)
    expect(byGroup.groups[0].models).toEqual(catalog)
    expect(byGroup.groups[0].issues).toEqual(['缺少凭据', '通道繁忙', '限流'])
  })

  it('keeps unavailable options in groups, searches and issue lists', () => {
    const disabled = option('alpha', 'gpt-disabled', {
      channelName: 'Alpha Chat',
      available: false,
      issue: '无权限',
    })
    const enabled = option('alpha', 'gpt-enabled', { channelName: 'Alpha Chat' })

    const groups = buildModelGroups([disabled, enabled], '离线')
    expect(groups).toHaveLength(1)
    expect(groups[0].options).toEqual([disabled, enabled])
    expect(groups[0].issues).toEqual(['无权限'])

    const byModel = searchModelGroups([disabled, enabled], 'disabled', '离线')
    expect(byModel.groups).toHaveLength(1)
    expect(byModel.groups[0].matchedByGroup).toBe(false)
    expect(byModel.groups[0].models).toEqual([disabled])
    expect(byModel.groups[0].issues).toEqual(['无权限'])

    const byName = searchModelGroups([disabled, enabled], 'ALPHA', '离线')
    expect(byName.groups).toHaveLength(1)
    expect(byName.groups[0].matchedByGroup).toBe(true)
    expect(byName.groups[0].models).toEqual([disabled, enabled])
    expect(byName.groups[0].issues).toEqual(['无权限'])
  })
})

describe('shortLabel', () => {
  it('builds compact labels for ASCII, Unicode and symbol names with provider fallback', () => {
    const cases = [
      { name: 'OpenAI', provider: 'p1', short: 'OP' },
      { name: 'a-b', provider: 'p2', short: 'AB' },
      { name: '4o-mini', provider: 'p3', short: '4O' },
      { name: 'Q', provider: 'p4', short: 'Q' },
      { name: '内部离线', provider: 'p5', short: '内' },
      { name: '内', provider: 'p6', short: '内' },
      { name: '---', provider: 'p7', short: 'P7' },
      { name: '!!!!', provider: 'p8', short: 'P8' },
    ]

    for (const item of cases) {
      const groups = buildModelGroups([option(item.provider, 'm', { channelName: item.name })], 'Local Offline')
      expect(groups).toHaveLength(1)
      expect(groups[0].name).toBe(item.name)
      expect(groups[0].shortLabel).toBe(item.short)
    }
  })

  it('falls back to provider when the name is empty or whitespace-only', () => {
    const emptyName = option('', '', { channelName: '   ' })
    const emptyGroups = buildModelGroups([emptyName], '')
    expect(emptyGroups).toHaveLength(1)
    expect(emptyGroups[0].name).toBe('')
    expect(emptyGroups[0].shortLabel).toBe('')

    const whitespaceProvider = option('   ', 'm', { channelName: '' })
    const whitespaceGroups = buildModelGroups([whitespaceProvider], '')
    expect(whitespaceGroups).toHaveLength(1)
    expect(whitespaceGroups[0].name).toBe('   ')
    expect(whitespaceGroups[0].shortLabel).toBe('  ')

    const emptyChannel = option('acme', 'm', { channelName: '' })
    const channelGroups = buildModelGroups([emptyChannel], 'Local')
    expect(channelGroups).toHaveLength(1)
    expect(channelGroups[0].name).toBe('acme')
    expect(channelGroups[0].shortLabel).toBe('AC')
  })
})

describe('contract exports', () => {
  it('returns values assignable to the exported group and search types', () => {
    const groups: ChatModelGroup[] = buildModelGroups([option('alpha', 'm')], 'Local')
    const result: ChatModelSearchResult = searchModelGroups([option('alpha', 'm')], '', 'Local')
    expect(groups).toHaveLength(1)
    expect(groups[0].provider).toBe('alpha')
    expect(result.hasMatch).toBe(true)
    expect(result.emptyCatalog).toBe(false)
  })
})
