import { describe, expect, it } from 'vitest'
import {
  ATTACHMENT_LIMITS,
  MAX_MESSAGE,
  PREVIEW_CHECK_CODES,
  SOURCE_KEYS,
  addedReleaseParent,
  answerPair,
  applyEffortChoice,
  applyModelChoice,
  attachmentErrorPair,
  attachmentSizeText,
  buildFilesPayload,
  buildGeneratePayload,
  buildModelOptions,
  catalogBarsRepresentative,
  catalogTableUrl,
  checkPair,
  choiceFromKey,
  choiceFromOption,
  codePair,
  commandBytes,
  commandFits,
  csvAttachmentSummary,
  defaultModelChoice,
  disclosureData,
  effortPair,
  isBarsRelease,
  issuePair,
  localChannelPair,
  mergeCatalogReleases,
  parseGenerateResult,
  parsePreview,
  parseProductionMeta,
  parseSaveResult,
  previewAllChecksPassed,
  previewWarningCodes,
  releaseLabel,
  resolveProduceRoute,
  selectCatalogRelease,
  shortSha,
  sourceDescriptionPair,
  sourcePair,
  suggestionDefinitions,
  validateAttachmentBatch,
  validateMessage,
  validReleaseShas,
  warningPair,
} from './logic'
import type { Attachment, ModelChoice, Preview, ProductionMeta, ProductionRelease } from './types'

const sha = (ch: string, n = 64) => ch.repeat(n)

function release(over: Partial<ProductionRelease> = {}): ProductionRelease {
  return {
    name: 'prices', kind: 'dataset', version: '1.0', release_sha256: sha('a'),
    tables: ['bars', 'sessions', 'membership'], parent: '', ...over,
  }
}

function meta(over: Partial<ProductionMeta> = {}): ProductionMeta {
  return {
    run_id: 'run-1',
    skill: { name: 'factorlab-data', sha256: sha('b') },
    calls_enabled: false,
    base: sha('a'),
    current: sha('a'),
    revision: 3,
    releases: [],
    local: {
      provider: 'LOCAL_RECIPE', name: 'local', mode: 'local', installed: true, auth: 'ready',
      models: [
        { id: 'local-fast', efforts: ['low', 'medium'] },
        { id: 'local-review', efforts: ['medium', 'high'] },
      ],
      revision: 'local-rev-1', description: 'offline',
    },
    ...over,
  }
}

function preview(over: Partial<Preview> = {}): Preview {
  return {
    draft_id: 'draft-1', digest: sha('c'), name: 'prices', version: '1.1',
    release_sha256: sha('d'), parent: sha('a'), days: 65, symbols: 4, rows: 260,
    previous: { days: 60, symbols: 4, rows: 240 },
    sample: [{ sid: 'A', close: 30.5, note: null }],
    script: 'def build():\n    return 1\n', previous_script: 'def build():\n    return 0\n',
    module: 'prices', files: [{ name: 'artifact.sqlite', sha256: sha('e'), bytes: 2048 }],
    checks: [...PREVIEW_CHECK_CODES], source: 'current', ...over,
  }
}

function runtimeChannels() {
  return [
    {
      provider: 'CODEX', name: 'Codex', mode: 'cli', installed: true, auth: 'unknown',
      revision: 'rev-codex',
      models: [{ id: 'gpt-a', efforts: ['low', 'high'] }, { id: 'gpt-b', efforts: ['medium'] }],
      description: 'cli',
      agent: {
        command: 'codex', orca_id: 'codex', adapter: 'native', source: 'path', catalog: 'orca',
        supported: true, enabled: true, preferred: false, is_default: true, model: 'gpt-b',
        effort: 'medium', stale: false, config_revision: 'cfg', calls_enabled: false,
      },
    },
    {
      provider: 'LAB', name: 'Lab HTTP', mode: 'compatible', installed: true, auth: 'ready',
      revision: 'rev-lab', models: [{ id: 'unit', efforts: ['high'] }], description: 'http',
    },
    {
      provider: 'DEAD', name: 'Disabled', mode: 'command', installed: false, auth: 'ready',
      revision: 'rev-dead', models: [{ id: 'x', efforts: [] }], description: 'missing',
    },
  ]
}

describe('localized code and label tables', () => {
  it('maps production, model, channel and agent codes in both languages', () => {
    for (const code of [
      'INVALID_COMMAND', 'STALE_REVISION', 'PRODUCTION_INPUT_INVALID', 'PRODUCTION_FILES_REQUIRED',
      'PRODUCTION_SCOPE', 'PRODUCTION_UNKNOWN', 'PRODUCTION_INVALID_DRAFT', 'PRODUCTION_UNSUPPORTED',
      'PRODUCTION_WINDOW', 'MODEL_CALLS_DISABLED', 'MODEL_CONFIRMATION_REQUIRED', 'MODEL_UNAVAILABLE',
      'CHANNEL_REVISION_STALE', 'CHANNEL_UNKNOWN', 'CHANNEL_NOT_INSTALLED', 'CHANNEL_MODEL_UNAVAILABLE',
      'CHANNEL_EFFORT_UNAVAILABLE', 'CHANNEL_ADAPTER_REQUIRED', 'CHANNEL_UNSAFE', 'CHANNEL_CATALOG_INVALID',
      'CHANNEL_TIMEOUT', 'CHANNEL_OUTPUT_TOO_LARGE', 'CHANNEL_EXIT_FAILED', 'CHANNEL_OUTPUT_INVALID',
      'CHANNEL_EMPTY_RESPONSE', 'CHANNEL_PROMPT_INVALID', 'CHANNEL_RUN_FAILED', 'AGENT_DISABLED',
      'AGENT_SETTINGS_STALE', 'AGENT_INVALID', 'TOO_LARGE', 'IDEMPOTENCY_CONFLICT', 'COMMAND_CONFLICT',
      'UNKNOWN_OUTCOME', 'INVALID_RESPONSE', 'PRODUCTION_SKILL_UNAVAILABLE',
    ]) {
      expect(codePair(code), code).not.toBeNull()
      const [zh, en] = codePair(code)!
      expect(zh.length).toBeGreaterThan(3)
      expect(en.length).toBeGreaterThan(3)
      expect(zh).not.toBe(en)
      expect(codePair(code)).toBe(codePair(code))
    }
    expect(codePair('NOT_A_CODE')).toBeNull()
    expect(codePair('PRODUCTION_UNKNOWN')![0]).toContain('调用结果尚未确认')
    expect(codePair('PRODUCTION_UNKNOWN')![0]).toContain('核对操作记录')
    expect(codePair('PRODUCTION_UNKNOWN')![0]).toContain('不要重复提交')
    expect(codePair('PRODUCTION_SKILL_UNAVAILABLE')![0]).toContain('摘要校验失败')
    expect(codePair('PRODUCTION_SKILL_UNAVAILABLE')![1]).toContain('digest')
    expect(warningPair('NO_CLOSE_AT_SIGNAL')[0]).toBe('收盘信号时点没有可用的当日收盘价。依赖当日收盘价的研究可能无法训练。L1 数据仍可保存。')
    expect(warningPair('NO_CLOSE_AT_SIGNAL')[1]).toContain('No same-day closing price')
    expect(warningPair('NO_CLOSE_AT_SIGNAL')[1]).toContain('L1 data can still be saved')
    expect(warningPair('FUTURE_WARNING')).toEqual(['FUTURE_WARNING', 'FUTURE_WARNING'])
    expect(answerPair('  PRODUCTION_SUPPORTED_ONLY  ')).toBeNull()
    expect(answerPair('PRODUCTION_UNSUPPORTED')).toEqual(codePair('PRODUCTION_UNSUPPORTED'))
    expect(answerPair('请补充交易日历文件')).toBeNull()
  })

  it('labels sources, efforts, checks, local channel and attachment errors', () => {
    expect(SOURCE_KEYS).toEqual(['auto', 'sample', 'example', 'current', 'csv'])
    expect(ATTACHMENT_LIMITS).toEqual({ maxFiles: 5, maxCsvBytes: 768 * 1024, maxNoteBytes: 4 * 1024, maxCommandBytes: 1024 * 1024 })
    expect(MAX_MESSAGE).toBe(2400)
    expect(sourcePair('sample')[0]).toBe('合成行情')
    expect(sourcePair('example')[0]).toBe('示例 CSV')
    expect(sourcePair('current')[0]).toBe('当前行情')
    expect(sourcePair('csv')[0]).toBe('本地文件')
    expect(sourcePair('')[0]).toBe('选择数据源')
    for (const key of SOURCE_KEYS) {
      expect(sourceDescriptionPair(key)[0].length).toBeGreaterThan(2)
      expect(sourceDescriptionPair(key)[1].length).toBeGreaterThan(2)
    }
    expect(sourceDescriptionPair('')).toEqual(['选择数据源', 'Choose data source'])
    expect(effortPair('')).toEqual(['默认', 'Default'])
    expect(effortPair('minimal')[0]).toBe('极低')
    expect(effortPair('low')[0]).toBe('低')
    expect(effortPair('medium')[0]).toBe('中等')
    expect(effortPair('high')[0]).toBe('高')
    expect(effortPair('xhigh')[0]).toBe('极高')
    expect(effortPair('max')[0]).toBe('最高')
    expect(effortPair('custom')).toEqual(['custom', 'custom'])
    expect(checkPair('daily')[0]).toBe('日频结构')
    expect(checkPair('events')[0]).toBe('事件与可知时间')
    expect(checkPair('manifest')[0]).toBe('发布清单')
    expect(checkPair('window')[0]).toBe('研究窗口')
    expect(checkPair('script')[0]).toBe('生产脚本')
    expect(checkPair('extra')).toEqual(['extra', 'extra'])
    expect(localChannelPair()).toEqual(['内置离线规则', 'Built-in offline rules'])
    for (const code of ['invalid_name', 'unsupported_type', 'duplicate', 'too_many', 'csv_too_large', 'note_too_large', 'note_limit', 'empty', 'binary', 'invalid_utf8', 'read_error']) {
      const pair = attachmentErrorPair(code)
      expect(pair[0].length).toBeGreaterThan(2)
      expect(pair[1].length).toBeGreaterThan(2)
    }
    expect(attachmentErrorPair('invalid_utf8')[0]).toContain('UTF-8')
    expect(attachmentErrorPair('invalid_utf8')[1]).toContain('UTF-8')
    for (const issue of ['calls_disabled', 'not_installed', 'auth_missing', 'unsupported', 'agent_disabled', 'catalog_invalid', 'stale', 'no_models', 'unbound']) {
      expect(issuePair(issue)[0].length).toBeGreaterThan(2)
      expect(issuePair(issue)[1].length).toBeGreaterThan(2)
    }
    expect(issuePair('')).toEqual(['', ''])
    expect(issuePair('other')).toEqual(['other', 'other'])
  })
})

describe('production metadata and model options', () => {
  it('parses the strict production response and rejects malformed payloads', () => {
    const parsed = parseProductionMeta(meta({ releases: [release({ parent: sha('a') })] }))
    expect(parsed.run_id).toBe('run-1')
    expect(parsed.skill).toEqual({ name: 'factorlab-data', sha256: sha('b') })
    expect(parsed.local.models.map(m => m.id)).toEqual(['local-fast', 'local-review'])
    expect(parsed.releases[0].parent).toBe(sha('a'))
    for (const bad of [
      null, [], 'text', {},
      { ...meta(), run_id: '' },
      { ...meta(), skill: { name: 'x' } },
      { ...meta(), calls_enabled: 'yes' },
      { ...meta(), base: 1 },
      { ...meta(), revision: '3' },
      { ...meta(), releases: {} },
      { ...meta(), releases: [{ name: 'x' }] },
      { ...meta(), local: { ...meta().local, models: 'nope' } },
      { ...meta(), local: { ...meta().local, provider: '' } },
      { ...meta(), local: { ...meta().local, models: [{ id: 'x', efforts: [1] }] } },
    ]) expect(() => parseProductionMeta(bad), JSON.stringify(bad)).toThrow('PRODUCTION_UNAVAILABLE')
    const loose = parseProductionMeta({ ...meta(), releases: [{ ...release(), tables: ['bars'], parent: '' }], extra: true })
    expect(loose.releases[0].tables).toEqual(['bars'])
  })

  it('keeps real channels unavailable until calls are enabled and falls back to local', () => {
    const disabled = buildModelOptions(meta({ calls_enabled: false }), runtimeChannels())
    expect(disabled.filter(o => o.local).every(o => o.available)).toBe(true)
    const reviewOnly = buildModelOptions(meta({ local: { ...meta().local, models: [{ id: 'local-review', efforts: ['high'] }] } }), [])
    expect(defaultModelChoice(reviewOnly)).toMatchObject({ provider: 'LOCAL_RECIPE', model: 'local-review' })
    const real = disabled.filter(o => !o.local)
    expect(real.length).toBeGreaterThan(0)
    expect(real.every(o => !o.available && o.issue === 'calls_disabled')).toBe(true)
    const choice = defaultModelChoice(disabled)
    expect(choice).toMatchObject({ provider: 'LOCAL_RECIPE', mode: 'local', model: 'local-fast', effort: '', revision: 'local-rev-1', local: true })

    const enabled = buildModelOptions(meta({ calls_enabled: true }), runtimeChannels())
    const codex = enabled.find(o => o.provider === 'CODEX' && o.model === 'gpt-b')
    expect(codex).toMatchObject({ available: true, issue: '', isDefault: true, effort: 'medium', efforts: ['medium'], mode: 'cli', revision: 'rev-codex' })
    expect(codex?.channelName).toBe('Codex')
    const lab = enabled.find(o => o.provider === 'LAB' && o.model === 'unit')
    expect(lab).toMatchObject({ available: true, local: false, effort: '', efforts: ['high'] })
    expect(enabled.find(o => o.provider === 'DEAD')?.issue).toBe('not_installed')
    const chosen = defaultModelChoice(enabled)
    expect(chosen).toMatchObject({ provider: 'CODEX', model: 'gpt-b', effort: 'medium', revision: 'rev-codex', local: false })
    expect(choiceFromKey(enabled, codex?.key ?? 'missing')).toEqual(chosen)
    expect(choiceFromOption(codex as never)).toEqual(chosen)
    expect(choiceFromKey(enabled, 'missing::x')).toBeNull()
  })

  it('describes unavailable real channels with stable issues', () => {
    const cases: Array<[Record<string, unknown>, string]> = [
      [{ installed: false }, 'not_installed'],
      [{ auth: 'missing' }, 'auth_missing'],
      [{ agent: { ...runtimeChannels()[0].agent, supported: false } }, 'unsupported'],
      [{ agent: { ...runtimeChannels()[0].agent, enabled: false } }, 'agent_disabled'],
      [{ agent: { ...runtimeChannels()[0].agent, catalog: 'invalid' } }, 'catalog_invalid'],
      [{ agent: { ...runtimeChannels()[0].agent, stale: true } }, 'stale'],
      [{ agent: { ...runtimeChannels()[0].agent, adapter: 'unbound' } }, 'unbound'],
      [{ models: [] }, 'no_models'],
    ]
    for (const [patch, issue] of cases) {
      const raw = [{ ...runtimeChannels()[0], ...patch }]
      const options = buildModelOptions(meta({ calls_enabled: true }), raw)
      const real = options.filter(o => !o.local)
      expect(real.length, issue).toBeGreaterThan(0)
      expect(real.every(o => !o.available && o.issue === issue), issue).toBe(true)
      expect(defaultModelChoice(options)?.local).toBe(true)
    }
    expect(buildModelOptions(meta({ calls_enabled: true }), 'not-array').every(o => o.local)).toBe(true)
    expect(buildModelOptions(meta({ calls_enabled: true, local: { ...meta().local, models: [] } }), []).length).toBe(0)
    expect(defaultModelChoice([])).toBeNull()
  })

  it('picks the first real channel when no default is marked and supports default-effort models', () => {
    const channels = [
      { ...runtimeChannels()[0], agent: { ...runtimeChannels()[0].agent, is_default: false, preferred: true, model: '', effort: '' } },
    ]
    const options = buildModelOptions(meta({ calls_enabled: true }), channels)
    const first = defaultModelChoice(options)
    expect(first).toMatchObject({ provider: 'CODEX', model: 'gpt-a', effort: '', local: false })
    expect(options.find(o => o.provider === 'CODEX' && o.model === 'gpt-a')?.preferred).toBe(true)
    const agentDefault = [{
      ...channels[0],
      models: [{ id: '@agent-default', efforts: [] }],
      agent: { ...channels[0].agent, model: '', effort: '' },
    }]
    const defaultOptions = buildModelOptions(meta({ calls_enabled: true }), agentDefault)
    expect(defaultOptions.find(o => !o.local)).toMatchObject({ model: '@agent-default', efforts: [], effort: '' })
  })

  it('clears unsupported effort when switching models and keeps supported or default effort', () => {
    const options = buildModelOptions(meta(), runtimeChannels())
    const fast = options.find(o => o.local && o.model === 'local-fast')
    const review = options.find(o => o.local && o.model === 'local-review')
    expect(fast && review).toBeTruthy()
    const fastLow: ModelChoice = { ...choiceFromOption(fast as never), effort: 'low' }
    expect(applyModelChoice(options, fastLow, review?.key ?? 'missing')).toMatchObject({ model: 'local-review', effort: '' })
    const fastMedium: ModelChoice = { ...choiceFromOption(fast as never), effort: 'medium' }
    expect(applyModelChoice(options, fastMedium, review?.key ?? 'missing')).toMatchObject({ model: 'local-review', effort: 'medium' })
    expect(applyModelChoice(options, fastMedium, fast?.key ?? 'missing')).toEqual(fastMedium)
    expect(applyModelChoice(options, fastMedium, 'missing')).toEqual(fastMedium)
    const disabled = buildModelOptions(meta({ calls_enabled: false }), runtimeChannels())
    const real = disabled.find(o => !o.local)
    expect(applyModelChoice(disabled, fastMedium, real?.key ?? 'missing')).toEqual(fastMedium)
    expect(applyEffortChoice(options, fastMedium, 'high')).toEqual(fastMedium)
    expect(applyEffortChoice(options, fastMedium, '')).toMatchObject({ effort: '' })
    expect(applyEffortChoice(options, fastMedium, 'low')).toMatchObject({ effort: 'low' })
    expect(applyEffortChoice(options, fastMedium, 'missing')).toEqual(fastMedium)
    expect(applyEffortChoice(options, null as unknown as ModelChoice, 'low')).toBeNull()
  })
})

describe('release selection helpers for data center', () => {
  const artifacts = [
    { name: 'prices', kind: 'dataset', version: '1.0', release_sha256: sha('a'), tables: ['bars', 'sessions'] },
    { name: 'score', kind: 'simulation', version: '2.0', release_sha256: sha('f'), tables: ['nav'] },
  ]
  const extra = release({ version: '1.1', release_sha256: sha('d'), parent: sha('a'), tables: ['bars'] })
  const duplicate = release({ version: '1.0', release_sha256: sha('a') })
  const reportOnly = { ...release({ version: '9.9', release_sha256: sha('9') }), tables: ['reports'] }

  it('merges additional bars releases without duplicating stored versions or non-bars items', () => {
    expect(isBarsRelease(artifacts[0])).toBe(true)
    expect(isBarsRelease(artifacts[1])).toBe(false)
    expect(isBarsRelease(reportOnly)).toBe(false)
    const merged = mergeCatalogReleases(artifacts, meta({ releases: [extra, duplicate, reportOnly] }))
    expect(merged.map(r => r.release_sha256)).toEqual([sha('a'), sha('d'), sha('f')])
    expect(merged[0].added).toBe(false)
    expect(merged[1]).toMatchObject({ added: true, parent: sha('a'), version: '1.1' })
    expect(merged[2].added).toBe(false)
    expect(mergeCatalogReleases(artifacts, null).map(r => r.release_sha256)).toEqual([sha('a'), sha('f')])
  })

  it('selects the query release or production current without fallback for unknown selections', () => {
    const merged = mergeCatalogReleases(artifacts, meta({ current: sha('d'), releases: [extra] }))
    expect(selectCatalogRelease(merged, '', meta({ current: sha('d'), releases: [extra] }), false)).toEqual({ sha: sha('d'), invalid: false })
    expect(selectCatalogRelease(merged, sha('f'), meta(), false)).toEqual({ sha: sha('f'), invalid: false })
    expect(selectCatalogRelease(merged, sha('8'), meta(), false)).toEqual({ sha: sha('8'), invalid: true })
    expect(selectCatalogRelease(merged, '', meta({ current: sha('8') }), false)).toEqual({ sha: sha('8'), invalid: true })
    expect(selectCatalogRelease(merged, '', null, true)).toEqual({ sha: sha('a'), invalid: false })
    expect(selectCatalogRelease([], '', null, true)).toEqual({ sha: '', invalid: false })
    expect(catalogBarsRepresentative(merged, sha('f'))?.release_sha256).toBe(sha('a'))
    expect(catalogBarsRepresentative(merged, sha('d'))?.release_sha256).toBe(sha('d'))
    expect(catalogBarsRepresentative([merged[2]], sha('f'))).toBeNull()
    expect(addedReleaseParent(merged[1])).toBe(sha('a'))
    expect(addedReleaseParent(merged[0])).toBe('')
  })

  it('builds existing artifact URLs for originals and production URLs for added versions', () => {
    const merged = mergeCatalogReleases(artifacts, meta({ releases: [extra] }))
    expect(catalogTableUrl(merged[0], 'bars', 2, 15))
      .toBe(`/api/artifacts/table?release_sha256=${sha('a')}&table=bars&page_size=15&page=2`)
    expect(catalogTableUrl(merged[1], 'bars', 1, 15))
      .toBe(`/api/studio/production/table?release_sha256=${sha('d')}&table=bars&page=1&page_size=15`)
    expect(catalogTableUrl(merged[1], 'a b&c', 3, 15))
      .toContain('table=a%20b%26c')
  })
})

describe('suggestions and route validation', () => {
  it('returns Plan A suggestion labels, prompts and sources for both modes', () => {
    const fresh = suggestionDefinitions('new')
    expect(fresh.map(s => s.source)).toEqual(['example', 'sample', 'current'])
    expect(fresh[0].label[0]).toBe('导入示例 CSV')
    expect(fresh[1].label[0]).toBe('生成合成行情')
    expect(fresh[2].label[0]).toBe('基于当前版本新建')
    expect(fresh[1].prompt[0]).toContain('60 个交易日')
    expect(fresh[1].prompt[1]).toContain('60 sessions')
    const edit = suggestionDefinitions('edit')
    expect(edit.map(s => s.source)).toEqual(['current', 'current', 'current'])
    expect(edit[0].label[0]).toBe('追加 5 个交易日')
    expect(edit[1].label[0]).toBe('调整可知时间')
    expect(edit[2].label[0]).toBe('重新生成产物')
    expect(edit[0].prompt[0]).toContain('追加 5 个交易日')
    expect(edit[1].prompt[0]).toContain('3 分钟')
  })

  it('validates route mode and release against the current production metadata', () => {
    const m = meta({ releases: [release({ release_sha256: sha('d'), parent: sha('a') })] })
    expect([...validReleaseShas(m)].sort()).toEqual([sha('a'), sha('d')].sort())
    expect(resolveProduceRoute('new', sha('a'), m)).toEqual({ mode: 'new', release: sha('a'), error: '' })
    expect(resolveProduceRoute('edit', sha('d'), m)).toEqual({ mode: 'edit', release: sha('d'), error: '' })
    expect(resolveProduceRoute('create', sha('a'), m).error).toBe('route')
    expect(resolveProduceRoute(undefined, sha('a'), m).error).toBe('route')
    expect(resolveProduceRoute(['new'], sha('a'), m).error).toBe('route')
    expect(resolveProduceRoute('new', undefined, m)).toEqual({ mode: 'new', release: m.current, error: '' })
    expect(resolveProduceRoute('edit', undefined, m).error).toBe('route')
    expect(resolveProduceRoute('new', [], m).error).toBe('route')
    expect(resolveProduceRoute('edit', sha('9'), m).error).toBe('unknown')
    expect(resolveProduceRoute('edit', '../x', m).error).toBe('unknown')
    expect(releaseLabel({ name: 'prices', version: '1.0' })).toBe('prices · 1.0')
    expect(shortSha(sha('a'))).toBe('aaaaaaaaaaaa')
    expect(shortSha('abc', 2)).toBe('ab')
  })
})

describe('message and attachment validation', () => {
  const candidate = (name: string, content: string, bytes?: number) => ({ name, content, bytes: bytes ?? new TextEncoder().encode(content).length })
  const base: Attachment[] = []

  it('validates message length after trimming', () => {
    expect(validateMessage('  hello  ')).toBe(true)
    expect(validateMessage('')).toBe(false)
    expect(validateMessage('   \n ')).toBe(false)
    expect(validateMessage('x'.repeat(MAX_MESSAGE))).toBe(true)
    expect(validateMessage('x'.repeat(MAX_MESSAGE + 1))).toBe(false)
  })

  it('accepts the three required CSV tables, optional reports and one mapping file', () => {
    const batch = validateAttachmentBatch(base, [
      candidate('sessions.csv', 'open_at,bar_end,available_at\n2025-01-06T09:00:00Z,2025-01-06T16:00:00Z,2025-01-06T09:00:00Z\n'),
      candidate('membership.csv', 'sid,start,end_excl,available_at\nA,2025-01-06T00:00:00Z,,2025-01-06T00:00:00Z\n'),
      candidate('bars.csv', '\uFEFFsid,bar_end\nA,2025-01-06T16:00:00Z\n'),
      candidate('reports.csv', 'sid,period_end,available_at,net_profit\nA,2024-12-31,2025-02-01T00:00:00Z,10\n'),
      candidate('mapping.txt', 'ticker=sid\nshares=volume\n'),
    ])
    expect(batch.errors).toEqual([])
    expect(batch.accepted.map(a => [a.name, a.kind])).toEqual([
      ['sessions.csv', 'csv'], ['membership.csv', 'csv'], ['bars.csv', 'csv'], ['reports.csv', 'csv'], ['mapping.txt', 'note'],
    ])
    expect(batch.accepted[2].content.startsWith('\uFEFF')).toBe(true)
    expect(batch.accepted[4].bytes).toBe(new TextEncoder().encode('ticker=sid\nshares=volume\n').length)
    const withDefaultSize = validateAttachmentBatch([], [{ name: 'bars.csv', content: 'sid\nA\n' }])
    expect(withDefaultSize.errors).toEqual([])
    expect(withDefaultSize.accepted[0].bytes).toBe(new TextEncoder().encode('sid\nA\n').length)
    const invalidUtf8 = validateAttachmentBatch([], [{ name: 'bars.csv', content: 'sid\nA\n', bytes: 6, invalidUtf8: true } as never])
    expect(invalidUtf8.accepted).toEqual([])
    expect(invalidUtf8.errors).toEqual([{ name: 'bars.csv', code: 'invalid_utf8' }])
    const readError = validateAttachmentBatch([], [{ name: 'bars.csv', content: 'sid\nA\n', bytes: 6, readError: true } as never])
    expect(readError.accepted).toEqual([])
    expect(readError.errors).toEqual([{ name: 'bars.csv', code: 'read_error' }])
    expect(attachmentSizeText(4096)).toBe('4 KB')
    expect(attachmentSizeText(1024 * 1024 + 512)).toBe('1.0 MB')
    expect(attachmentSizeText(1)).toBe('1 KB')
  })

  it('rejects paths, unsupported names, duplicates, excess count, oversize, empty and binary files', () => {
    const errors = validateAttachmentBatch(base, [
      candidate('../bars.csv', 'sid\nA\n'),
      candidate('BARS.CSV', 'sid\nA\n'),
      candidate('other.csv', 'sid\nA\n'),
      candidate('notes.json', '{}'),
      candidate('notes.bin', 'x'),
      candidate('a.txt', 'a=b\n'),
      candidate('a.md', 'a=b\n'),
      candidate('sessions.csv', ''),
      candidate('membership.csv', '\uFEFF'),
      candidate('reports.csv', 'sid\nA\u0000B\n'),
      candidate('bars.csv', 'x', ATTACHMENT_LIMITS.maxCsvBytes + 1),
      candidate('big.txt', 'x', ATTACHMENT_LIMITS.maxNoteBytes + 1),
    ])
    expect(errors.accepted.map(a => a.name)).toEqual(['a.txt'])
    expect(errors.errors).toEqual([
      { name: '../bars.csv', code: 'invalid_name' },
      { name: 'BARS.CSV', code: 'invalid_name' },
      { name: 'other.csv', code: 'invalid_name' },
      { name: 'notes.json', code: 'unsupported_type' },
      { name: 'notes.bin', code: 'unsupported_type' },
      { name: 'a.md', code: 'note_limit' },
      { name: 'sessions.csv', code: 'empty' },
      { name: 'membership.csv', code: 'empty' },
      { name: 'reports.csv', code: 'binary' },
      { name: 'bars.csv', code: 'csv_too_large' },
      { name: 'big.txt', code: 'note_too_large' },
    ])
  })

  it('reports each rejection code deterministically in order', () => {
    const existing: Attachment[] = [{ name: 'bars.csv', content: 'sid\nA\n', bytes: 6, kind: 'csv' }]
    const batch = validateAttachmentBatch(existing, [
      candidate('bars.csv', 'sid\nB\n'),
      candidate('notes.json', '{}'),
      candidate('sessions.csv', ''),
      candidate('membership.csv', 'sid\nA\u0000\n'),
      candidate('reports.csv', 'x', ATTACHMENT_LIMITS.maxCsvBytes + 1),
      candidate('big.md', 'x', ATTACHMENT_LIMITS.maxNoteBytes + 1),
      candidate('a.txt', 'a=b\n'),
      candidate('b.md', 'b=c\n'),
      candidate('c.csv', 'sid\nA\n'),
      candidate('d.csv', 'sid\nA\n'),
      candidate('e.csv', 'sid\nA\n'),
      candidate('f.csv', 'sid\nA\n'),
    ])
    expect(batch.errors).toEqual([
      { name: 'bars.csv', code: 'duplicate' },
      { name: 'notes.json', code: 'unsupported_type' },
      { name: 'sessions.csv', code: 'empty' },
      { name: 'membership.csv', code: 'binary' },
      { name: 'reports.csv', code: 'csv_too_large' },
      { name: 'big.md', code: 'note_too_large' },
      { name: 'b.md', code: 'note_limit' },
      { name: 'c.csv', code: 'invalid_name' },
      { name: 'd.csv', code: 'invalid_name' },
      { name: 'e.csv', code: 'invalid_name' },
      { name: 'f.csv', code: 'invalid_name' },
    ])
    expect(batch.accepted.map(a => a.name)).toEqual(['a.txt'])
  })

  it('enforces the five-file total and a single mapping file', () => {
    const existing: Attachment[] = [
      { name: 'sessions.csv', content: 'x\n1\n', bytes: 4, kind: 'csv' },
      { name: 'membership.csv', content: 'x\n1\n', bytes: 4, kind: 'csv' },
      { name: 'bars.csv', content: 'x\n1\n', bytes: 4, kind: 'csv' },
      { name: 'reports.csv', content: 'x\n1\n', bytes: 4, kind: 'csv' },
    ]
    const batch = validateAttachmentBatch(existing, [candidate('map.md', 'a=b\n'), candidate('other.txt', 'c=d\n')])
    expect(batch.accepted.map(a => a.name)).toEqual(['map.md'])
    expect(batch.errors).toEqual([{ name: 'other.txt', code: 'too_many' }])
    const full = validateAttachmentBatch([...existing, batch.accepted[0]], [candidate('bars.csv', 'x\n2\n')])
    expect(full.errors[0].code).toBe('duplicate')
    const over = validateAttachmentBatch([...existing, batch.accepted[0]], [candidate('notes.txt', 'z=1\n')])
    expect(over.accepted).toEqual([])
    expect(over.errors).toEqual([{ name: 'notes.txt', code: 'too_many' }])
  })

  it('keeps only CSV payload files for the csv source and never fabricates attachments', () => {
    const attachments: Attachment[] = [
      { name: 'bars.csv', content: 'sid\nA\n', bytes: 6, kind: 'csv' },
      { name: 'map.txt', content: 'a=b\n', bytes: 4, kind: 'note' },
    ]
    expect(buildFilesPayload('csv', attachments)).toEqual([
      { name: 'bars.csv', content: 'sid\nA\n' },
      { name: 'map.txt', content: 'a=b\n' },
    ])
    for (const source of ['sample', 'example', 'current'] as const) {
      expect(buildFilesPayload(source, attachments)).toEqual([])
    }
    expect(buildFilesPayload('csv', [])).toEqual([])
  })
})

describe('generate payload, confirmation scope and receipt parsing', () => {
  const choice: ModelChoice = { provider: 'LOCAL_RECIPE', mode: 'local', model: 'local-fast', effort: '', revision: 'local-rev-1', local: true }
  const input = {
    meta: meta(), revision: 3, mode: 'new' as const, release: sha('a'), source: 'sample' as const,
    message: '  生成 60 个交易日  ', attachments: [] as Attachment[], choice, prior: '', confirmCalls: true,
  }

  it('builds the strict generate payload, forcing confirm_calls false for local rules', () => {
    const payload = buildGeneratePayload(input)
    expect(payload).toEqual({
      run_id: 'run-1', revision: 3, mode: 'new', release: sha('a'), source: 'sample',
      message: '生成 60 个交易日', files: [],
      model: { provider: 'LOCAL_RECIPE', mode: 'local', model: 'local-fast', effort: '', revision: 'local-rev-1' },
      confirm_calls: false, prior: '',
    })
    const real: ModelChoice = { provider: 'CODEX', mode: 'cli', model: 'gpt-a', effort: 'high', revision: 'rev-codex', local: false }
    const files: Attachment[] = [{ name: 'bars.csv', content: 'sid,close\nA,1\n', bytes: 14, kind: 'csv' }]
    const csv = buildGeneratePayload({ ...input, mode: 'edit', source: 'csv', attachments: files, choice: real, prior: 'draft-0', confirmCalls: true })
    expect(csv).toMatchObject({
      mode: 'edit', source: 'csv', files: [{ name: 'bars.csv', content: 'sid,close\nA,1\n' }],
      model: { provider: 'CODEX', mode: 'cli', model: 'gpt-a', effort: 'high', revision: 'rev-codex' },
      confirm_calls: true, prior: 'draft-0',
    })
    expect(buildGeneratePayload({ ...input, choice: real, confirmCalls: false }).confirm_calls).toBe(false)
    expect(buildGeneratePayload({ ...input, source: 'example', attachments: files }).files).toEqual([])
  })

  it('measures the command envelope against the 1 MiB limit', () => {
    const payload = buildGeneratePayload({ ...input, source: 'csv', attachments: [{ name: 'bars.csv', content: 'x'.repeat(600 * 1024), bytes: 600 * 1024, kind: 'csv' }] })
    expect(commandBytes(payload)).toBeGreaterThan(600 * 1024)
    expect(commandFits(payload)).toBe(true)
    const huge = buildGeneratePayload({ ...input, source: 'csv', attachments: [{ name: 'bars.csv', content: 'x'.repeat(1024 * 1024), bytes: 1024 * 1024, kind: 'csv' }] })
    expect(commandFits(huge)).toBe(false)
    expect(commandFits(buildGeneratePayload(input))).toBe(true)
  })

  it('summarizes sanitized CSV headers and counts without exposing row values', () => {
    const csv = '  \uFEFFsid, "close",bad header,open_at\nA,30.5,forbidden,2025-01-06\n\nA,31,forbidden2,2025-01-07\n'
    const att: Attachment = { name: 'bars.csv', content: csv, bytes: csv.length, kind: 'csv' }
    const summary = csvAttachmentSummary(att)
    expect(summary).toEqual({ name: 'bars.csv', headers: ['sid', 'close', 'open_at'], rows: 2 })
    expect(JSON.stringify(summary)).not.toContain('30.5')
    const noNewline = csvAttachmentSummary({ ...att, content: 'sid,close' })
    expect(noNewline.rows).toBe(0)
    expect(csvAttachmentSummary({ ...att, content: '' })).toEqual({ name: 'bars.csv', headers: [], rows: 0 })
    const data = disclosureData({
      source: 'csv', attachments: [att, { name: 'map.txt', content: 'secret=path', bytes: 11, kind: 'note' }],
      contextPreview: preview({ sample: [{ sid: 'A', close: 30 }, { sid: 'B', volume: 9 }], rows: 240 }),
      priorPreview: preview({ name: 'prices', version: '1.0', days: 60, symbols: 4, rows: 240 }),
    })
    expect(data.csv).toEqual([{ name: 'bars.csv', headers: ['sid', 'close', 'open_at'], rows: 2 }])
    expect(data.noteCount).toBe(1)
    expect(data.contextFields).toEqual(['sid', 'close', 'volume'])
    expect(data.contextRows).toBe(240)
    expect(data.prior).toEqual({ name: 'prices', version: '1.0', days: 60, symbols: 4, rows: 240 })
    expect(JSON.stringify(data)).not.toContain('forbidden')
    expect(JSON.stringify(data)).not.toContain('secret')
    const empty = disclosureData({ source: 'sample', attachments: [], contextPreview: null, priorPreview: null })
    expect(empty).toEqual({ source: 'sample', csv: [], noteCount: 0, contextFields: [], contextRows: null, prior: null })
  })

  it('parses preview, generate and save receipts strictly', () => {
    const p = preview()
    expect(parsePreview(p)).toEqual(p)
    expect(parsePreview({ ...p, previous: null })).toMatchObject({ previous: null })
    const warned = parsePreview({ ...p, warnings: ['NO_CLOSE_AT_SIGNAL', 'OTHER'] })
    expect(warned).toMatchObject({ warnings: ['NO_CLOSE_AT_SIGNAL', 'OTHER'] })
    expect(warned && 'warnings' in warned ? warned.warnings : []).toEqual(['NO_CLOSE_AT_SIGNAL', 'OTHER'])
    expect('warnings' in (parsePreview(p) as object)).toBe(false)
    expect(previewWarningCodes(warned!)).toEqual(['NO_CLOSE_AT_SIGNAL', 'OTHER'])
    expect(previewWarningCodes(parsePreview(p)!)).toEqual([])
    expect(previewWarningCodes({ warnings: ['A', 'A', 'B'] })).toEqual(['A', 'B'])
    expect(parsePreview({ ...p, warnings: 'NO_CLOSE_AT_SIGNAL' })).toBeNull()
    expect(parsePreview({ ...p, warnings: [1] })).toBeNull()
    expect(previewAllChecksPassed(p)).toBe(true)
    expect(previewAllChecksPassed({ ...p, checks: PREVIEW_CHECK_CODES.slice(0, 2) })).toBe(false)
    expect(previewAllChecksPassed({ ...p, checks: [] })).toBe(false)
    for (const bad of [
      null, [], {},
      { ...p, draft_id: '' },
      { ...p, digest: 1 },
      { ...p, days: -1 },
      { ...p, days: 1.5 },
      { ...p, rows: '1' },
      { ...p, previous: { days: 1 } },
      { ...p, sample: 'nope' },
      { ...p, sample: [{ a: {} }] },
      { ...p, script: 1 },
      { ...p, previous_script: null },
      { ...p, files: [{ name: 'a' }] },
      { ...p, files: [{ name: 'a', sha256: 'b', bytes: -1 }] },
      { ...p, checks: [1] },
      { ...p, source: 2 },
    ]) expect(parsePreview(bad), JSON.stringify(bad)).toBeNull()
    expect(parseGenerateResult({ ok: true, status: 'clarify', answer: '请补充说明' })).toEqual({ ok: true, status: 'clarify', answer: '请补充说明' })
    expect(parseGenerateResult({ ok: true, status: 'cancelled', answer: '' })).toEqual({ ok: true, status: 'cancelled', answer: '' })
    expect(parseGenerateResult({ ok: true, status: 'ready', answer: 'ok', preview: p })).toEqual({ ok: true, status: 'ready', answer: 'ok', preview: p })
    for (const bad of [
      null, {}, { ok: false, status: 'ready', answer: '' }, { ok: true, status: 'weird', answer: '' },
      { ok: true, status: 'ready', answer: '', preview: null },
      { ok: true, status: 'ready', answer: 1, preview: p },
    ]) expect(parseGenerateResult(bad), JSON.stringify(bad)).toBeNull()
    const saved = { ok: true, release: { name: 'prices', kind: 'dataset', version: '1.1', release_sha256: sha('d'), tables: ['bars'] }, revision: 4 }
    expect(parseSaveResult(saved)).toEqual(saved as never)
    for (const bad of [
      null, { ok: false }, { ok: true, release: { name: 'prices' }, revision: 4 },
      { ok: true, release: saved.release, revision: '4' },
      { ok: true, release: { ...saved.release, tables: 'bars' }, revision: 4 },
    ]) expect(parseSaveResult(bad), JSON.stringify(bad)).toBeNull()
  })
})
