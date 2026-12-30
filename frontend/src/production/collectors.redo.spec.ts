import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  COLLECTOR_REVIEW_NOTICE,
  collectorCollectedPair,
  collectorErrorCode,
  collectorErrorPair,
  collectorRangeText,
  collectorStatusPair,
  getCollectorDetail,
  getCollectorRows,
  isCollectorCollected,
  isCollectorPin,
  listCollectors,
  parseCollectorPreview,
  parseCollectorSummary,
  parseLegacySourceDetail,
  previewTransferSource,
  saveCollector,
  transferSource,
} from './collectors'
import { command, get } from '../api'
import type { CollectorRows, CollectorStatus, CollectorSummary } from './collector-types'
import type { SavedSource } from './types'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn() }))

const PIN = 'a'.repeat(64)
const SHA = 'b'.repeat(64)

function makeSummary(over: Partial<CollectorSummary> = {}): CollectorSummary {
  return {
    pin: PIN,
    spec: {
      version: 1,
      provider: 'vendor-feed',
      title: 'Daily quotes',
      description: 'Collects daily quotes.',
      dependencies: ['requests==2.32.3'],
      table: 'daily_quotes',
      columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }],
      keys: ['day'],
      time_column: 'day',
      expected_rows: 6,
    },
    script_sha256: SHA,
    script_path: `production/collectors/${over.pin ?? PIN}/collect.py`,
    collected: true,
    status: 'collected',
    last_attempt: { status: 'collected', at: '2025-01-16T08:00:00Z', error_code: null },
    latest: {
      release_sha256: SHA,
      table: 'daily_quotes',
      row_count: 6,
      columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }],
      start: '2025-01-02',
      end: '2025-01-15',
      collected_at: '2025-01-16T08:00:00Z',
      files: ['collector.sqlite'],
    },
    command: `.venv/bin/python -I -m factorlab collect ${over.pin ?? PIN}`,
    ...over,
  }
}

const LEGACY_REF: SavedSource = {
  source_id: PIN,
  script_sha256: SHA,
  collected: false,
  spec: { provider: 'yfinance', symbol: 'QQQ', interval: '1d', days: 10, unit: 'calendar' },
}

describe('collector core helpers', () => {
  it('validates pins, status/collected pairs and range text', () => {
    expect(isCollectorPin(PIN)).toBe(true)
    expect(isCollectorPin('A'.repeat(64))).toBe(false)
    expect(isCollectorPin('a'.repeat(63))).toBe(false)
    expect(isCollectorPin('a'.repeat(65))).toBe(false)
    expect(isCollectorPin('not-hex-'.repeat(8))).toBe(false)

    const statuses: Array<[CollectorStatus, string, string]> = [
      ['saved', '仅保存，未采集', 'Saved only, not collected'],
      ['running', '运行中', 'Running'],
      ['collected', '已采集', 'Collected'],
      ['failed', '上次运行失败', 'Last run failed'],
      ['integrity_error', '完整性错误', 'Integrity error'],
    ]
    for (const [status, zh, en] of statuses) {
      expect(collectorStatusPair(status)).toEqual([zh, en])
    }

    expect(collectorCollectedPair(true)).toEqual(['已采集', 'Collected'])
    expect(collectorCollectedPair(false)).toEqual(['未采集', 'Not collected'])

    expect(isCollectorCollected({ collected: true, status: 'collected' })).toBe(true)
    expect(isCollectorCollected({ collected: true, status: 'failed' })).toBe(true)
    expect(isCollectorCollected({ collected: true, status: 'running' })).toBe(true)
    expect(isCollectorCollected({ collected: false, status: 'collected' })).toBe(false)
    expect(isCollectorCollected({ collected: true, status: 'integrity_error' })).toBe(false)
    expect(isCollectorCollected({ collected: false, status: 'failed' })).toBe(false)
    expect(isCollectorCollected({ collected: false, status: 'saved' })).toBe(false)
    expect(isCollectorCollected({ collected: false, status: 'running' })).toBe(false)

    expect(collectorRangeText({ start: '2025-01-02', end: '2025-01-15' })).toBe('2025-01-02 ~ 2025-01-15')
    expect(collectorRangeText({ start: null, end: null })).toBe('— ~ —')
    expect(collectorRangeText({ start: '2025-01-02', end: null })).toBe('2025-01-02 ~ —')
  })

  it('maps known error codes bilingually and falls back safely for unknown ones', () => {
    expect(collectorErrorPair('SOURCE_INTEGRITY')[0]).toContain('完整性')
    expect(collectorErrorPair('STALE_REVISION')[0]).toContain('刷新')
    expect(collectorErrorPair('PRODUCTION_UNAVAILABLE')[0]).toContain('暂不可用')
    expect(collectorErrorPair('COLLECTION_FAILED')[0]).toContain('已保留上次有效版本')
    const [zh, en] = collectorErrorPair('SOME_UNKNOWN_CODE')
    expect(zh).toBeTruthy()
    expect(en).toBeTruthy()

    expect(collectorErrorCode(Object.assign(new Error('x'), { code: 'SOURCE_INTEGRITY' }), 'FALLBACK')).toBe('SOURCE_INTEGRITY')
    expect(collectorErrorCode(new TypeError('network'), 'FALLBACK')).toBe('FALLBACK')
    expect(collectorErrorCode(null, 'FALLBACK')).toBe('FALLBACK')
    expect(collectorErrorCode({ code: 42 }, 'FALLBACK')).toBe('FALLBACK')
  })


  it('uses a generic localized hint for every uncontrolled display code', () => {
    for (const raw of ['SOME_UNKNOWN_CODE', 'RAW_SERVER_TRACE_XYZ', 'raw output /private/fixture',
      'Internal traceback: secret-path /home/user', 'lowercase', 'A'.repeat(81), '']) {
      expect(collectorErrorPair(raw)).toEqual(['操作未成功', 'The operation did not succeed'])
    }
  })

  it('keeps the review notice bilingual and non-empty', () => {
    const [zh, en] = COLLECTOR_REVIEW_NOTICE
    expect(zh).toContain('审阅')
    expect(en).toContain('Review the script')
    expect(en).toContain('current.json')
  })

  it('parses collector summaries and rejects malformed shapes', () => {
    const summary = makeSummary()
    expect(parseCollectorSummary(summary)).toEqual(summary)
    expect(parseCollectorSummary(makeSummary({ latest: null, last_attempt: null }))).toEqual(
      makeSummary({ latest: null, last_attempt: null }),
    )
    expect(parseCollectorSummary(null)).toBeNull()
    expect(parseCollectorSummary({ ...summary, pin: 'not-a-pin' })).toBeNull()
    expect(parseCollectorSummary({ ...summary, status: 'bogus' })).toBeNull()
    expect(parseCollectorSummary({ ...summary, spec: { ...summary.spec, columns: 'nope' } })).toBeNull()
    expect(parseCollectorSummary({ ...summary, latest: { ...summary.latest, row_count: '6' } })).toBeNull()
  })

  it('parses legacy source detail, accepting a missing collector and rejecting a malformed one', () => {
    const noCollector = parseLegacySourceDetail({ ...LEGACY_REF, script: 'def collect(): pass', collector: null }, LEGACY_REF)
    expect(noCollector).toEqual({ plan: { ...LEGACY_REF, script: 'def collect(): pass' }, collector: null })

    const withCollector = makeSummary()
    const parsed = parseLegacySourceDetail({ ...LEGACY_REF, script: 'def collect(): pass', collector: withCollector }, LEGACY_REF)
    expect(parsed).toEqual({ plan: { ...LEGACY_REF, script: 'def collect(): pass' }, collector: withCollector })

    expect(parseLegacySourceDetail({ ...LEGACY_REF, script: 'def collect(): pass', collector: { bad: true } }, LEGACY_REF)).toBeNull()
    expect(parseLegacySourceDetail({ ...LEGACY_REF, script: '' }, LEGACY_REF)).toBeNull()
    expect(parseLegacySourceDetail(null, LEGACY_REF)).toBeNull()

    // The server-echoed identity must match the saved reference being requested,
    // or a stale/incorrect response could silently be treated as the requested source.
    expect(parseLegacySourceDetail(
      { ...LEGACY_REF, script: 'def collect(): pass', source_id: 'f'.repeat(64) }, LEGACY_REF,
    )).toBeNull()
    expect(parseLegacySourceDetail(
      { ...LEGACY_REF, script: 'def collect(): pass', script_sha256: 'f'.repeat(64) }, LEGACY_REF,
    )).toBeNull()
    expect(parseLegacySourceDetail(
      { ...LEGACY_REF, script: 'def collect(): pass', spec: { ...LEGACY_REF.spec, symbol: 'SPY' } }, LEGACY_REF,
    )).toBeNull()
    expect(parseLegacySourceDetail(
      { ...LEGACY_REF, script: 'def collect(): pass', spec: { ...LEGACY_REF.spec, days: 90 } }, LEGACY_REF,
    )).toBeNull()
    expect(parseLegacySourceDetail(
      { ...LEGACY_REF, script: 'def collect(): pass', spec: { ...LEGACY_REF.spec, unit: 'sessions' } }, LEGACY_REF,
    )).toBeNull()
  })
})

describe('collector generate preview', () => {
  it('parses a server-validated collector draft and rejects malformed or non-collector shapes', () => {
    const draft = {
      kind: 'collector' as const,
      draft_id: 'e'.repeat(64),
      revision: 3,
      pin: PIN,
      spec: makeSummary().spec,
      script: 'def collect():\n    return []\n',
      script_sha256: SHA,
      script_path: `production/collectors/${PIN}/collect.py`,
      command: `.venv/bin/python -I -m factorlab collect ${PIN}`,
    }
    expect(parseCollectorPreview(draft)).toEqual(draft)
    expect(parseCollectorPreview({ ...draft, kind: 'other' })).toBeNull()
    expect(parseCollectorPreview({ ...draft, pin: 'not-a-pin' })).toBeNull()
    expect(parseCollectorPreview({ ...draft, spec: { ...draft.spec, columns: 'nope' } })).toBeNull()
    expect(parseCollectorPreview({ ...draft, revision: '3' })).toBeNull()
    expect(parseCollectorPreview(null)).toBeNull()
    expect(parseCollectorPreview('plain string')).toBeNull()
  })
})

const PIN_B = 'b'.repeat(64)
const DRAFT = 'e'.repeat(64)
const RUN_ID = 'run-fixture-1'

const readyEnvelope = <T>(value: T) => ({ ok: true, status: 'collector_ready', answer: 'COLLECTOR_READY', preview: value })
const savedEnvelope = <T>(value: T) => ({ ok: true, status: 'collector_saved', answer: 'COLLECTOR_SAVED', collector: value })

function makeDetail(over: Partial<CollectorSummary> = {}) {
  return { ...makeSummary(over), script: 'def collect():\n    return []\n' }
}

function makeRows() {
  return {
    release_sha256: SHA,
    table: 'daily_quotes',
    columns: [{ name: 'day', type: 'TEXT' as const }],
    rows: [{ day: '2025-01-02' }],
    page: 1,
    page_size: 5,
    total: 1,
  }
}

function makeLegacyPreview() {
  return {
    kind: 'collector' as const,
    draft_id: DRAFT,
    revision: 3,
    legacy_pin: PIN,
    pin: PIN_B,
    spec: makeSummary().spec,
    script: 'def collect():\n    return []\n',
    script_sha256: SHA,
    script_path: `production/collectors/${PIN_B}/collect.py`,
    command: `.venv/bin/python -I -m factorlab collect ${PIN_B}`,
  }
}

describe('collector command helpers', () => {
  beforeEach(() => {
    vi.mocked(get).mockReset()
    vi.mocked(command).mockReset()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('lists collectors over GET, validating shape and rejecting malformed entries', async () => {
    const summary = makeSummary()
    vi.mocked(get).mockResolvedValueOnce({ collectors: [summary] })
    await expect(listCollectors()).resolves.toEqual([summary])
    expect(get).toHaveBeenCalledWith('/api/studio/collectors')
    expect(command).not.toHaveBeenCalled()

    vi.mocked(get).mockResolvedValueOnce({ collectors: [{ bad: true }] })
    await expect(listCollectors()).rejects.toThrow('INVALID_RESPONSE')

    vi.mocked(get).mockResolvedValueOnce({ collectors: 'nope' } as never)
    await expect(listCollectors()).rejects.toThrow('INVALID_RESPONSE')
  })

  it('bounds listCollectors with an optional timeout that rejects with a controlled code', async () => {
    vi.useFakeTimers()
    vi.mocked(get).mockReturnValueOnce(new Promise(() => {}))
    const pending = listCollectors(50)
    const assertion = expect(pending).rejects.toMatchObject({ code: 'PRODUCTION_UNAVAILABLE' })
    await vi.advanceTimersByTimeAsync(50)
    await assertion
  })

  it('fetches collector detail and rejects a malformed response', async () => {
    const detail = makeDetail()
    vi.mocked(get).mockResolvedValueOnce(detail)
    await expect(getCollectorDetail(PIN)).resolves.toEqual(detail)
    expect(get).toHaveBeenCalledWith(`/api/studio/collectors/${PIN}`)

    vi.mocked(get).mockResolvedValueOnce({ ...detail, script: 42 } as never)
    await expect(getCollectorDetail(PIN)).rejects.toThrow('INVALID_RESPONSE')
  })

  it('rejects non-canonical detail script_path and command', async () => {
    const detail = makeDetail()
    vi.mocked(get).mockResolvedValueOnce(detail)
    await expect(getCollectorDetail(PIN)).resolves.toEqual(detail)
    const hostile: Partial<CollectorSummary>[] = [
      { script_path: 'fixture.py' },
      { script_path: 'production/collectors/' + 'b'.repeat(64) + '/collect.py' },
      { script_path: `production/collectors/${PIN}/nested/collect.py` },
      { script_path: `production/collectors/${PIN}/collect.py\n` },
      { script_path: `production/collectors/${PIN}/collect.py --note x` },
      { command: 'fixture command' },
      { command: `.venv/bin/python -I -m factorlab collect ${'b'.repeat(64)}` },
      { command: `.venv/bin/python -I -m factorlab collect ${PIN} --extra` },
      { command: `.venv/bin/python -I -m factorlab collect ${PIN} ` },
      { command: `.venv/bin/python -I -m factorlab collect ${PIN} && echo x` },
      { command: `python -I -m factorlab collect ${PIN}` },
      { command: `production/collectors/${PIN}/collect.py` },
    ]
    for (const over of hostile) {
      vi.mocked(get).mockResolvedValueOnce(makeDetail(over))
      await expect(getCollectorDetail(PIN)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    }
    // Echoed pin must still equal the requested pin even with canonical path/command for its own pin.
    vi.mocked(get).mockResolvedValueOnce(makeSummary({ pin: 'b'.repeat(64) }) as never)
    await expect(getCollectorDetail(PIN)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
  })

  it('fetches rows with an explicit release_sha256 and rejects malformed pages', async () => {
    const rows = makeRows()
    vi.mocked(get).mockResolvedValueOnce(rows)
    await expect(getCollectorRows(PIN, 1, 5, SHA)).resolves.toEqual(rows)
    expect(get).toHaveBeenCalledWith(`/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${SHA}`)

    vi.mocked(get).mockResolvedValueOnce({ ...rows, page: 2, page_size: 10, release_sha256: 'c'.repeat(64) })
    await expect(getCollectorRows(PIN, 2, 10)).resolves.toMatchObject({ page: 2, page_size: 10 })
    expect(get).toHaveBeenLastCalledWith(`/api/studio/collectors/${PIN}/rows?page=2&page_size=10`)

    vi.mocked(get).mockResolvedValueOnce({ ...rows, total: 'six' } as never)
    await expect(getCollectorRows(PIN, 1, 5)).rejects.toThrow('INVALID_RESPONSE')

    // Response identity must match the request: mismatched page, page_size or release is rejected.
    vi.mocked(get).mockResolvedValueOnce({ ...rows, page: 2, page_size: 5 })
    await expect(getCollectorRows(PIN, 1, 5, SHA)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    vi.mocked(get).mockResolvedValueOnce({ ...rows, page: 1, page_size: 10 })
    await expect(getCollectorRows(PIN, 1, 5, SHA)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    vi.mocked(get).mockResolvedValueOnce({ ...rows, release_sha256: 'c'.repeat(64) })
    await expect(getCollectorRows(PIN, 1, 5, SHA)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
  })

  it('rejects rows whose identity does not match the requested release, page or page_size', async () => {
    const rows = makeRows()
    const mismatches: Partial<CollectorRows>[] = [
      { release_sha256: 'c'.repeat(64) },
      { page: 2 },
      { page_size: 10 },
    ]
    for (const over of mismatches) {
      vi.mocked(get).mockResolvedValueOnce({ ...rows, ...over })
      await expect(getCollectorRows(PIN, 1, 5, SHA)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    }
    vi.mocked(get).mockResolvedValueOnce(rows)
    await expect(getCollectorRows(PIN, 1, 5, SHA)).resolves.toEqual(rows)
  })

  it('previews a legacy transfer with a strict {run_id, revision, pin} body and rejects a malformed preview', async () => {
    const preview = makeLegacyPreview()
    vi.mocked(command).mockResolvedValueOnce(readyEnvelope(preview))
    await expect(previewTransferSource({ run_id: RUN_ID, revision: 3, pin: PIN }, 'cmd-1')).resolves.toEqual(preview)
    expect(command).toHaveBeenCalledWith('production', 'preview_transfer_source', { run_id: RUN_ID, revision: 3, pin: PIN }, 'cmd-1')
    expect(Object.keys(vi.mocked(command).mock.calls[0][2] as object).sort()).toEqual(['pin', 'revision', 'run_id'])

    vi.mocked(command).mockResolvedValueOnce({ bad: true } as never)
    await expect(previewTransferSource({ run_id: RUN_ID, revision: 3, pin: PIN })).rejects.toThrow('INVALID_RESPONSE')
    vi.mocked(command).mockResolvedValueOnce(readyEnvelope({ ...preview, legacy_pin: 'c'.repeat(64) }))
    await expect(previewTransferSource({ run_id: RUN_ID, revision: 3, pin: PIN })).rejects.toThrow('INVALID_RESPONSE')
    vi.mocked(command).mockResolvedValueOnce(preview as never)
    await expect(previewTransferSource({ run_id: RUN_ID, revision: 3, pin: PIN })).rejects.toThrow('INVALID_RESPONSE')
  })

  it('transfers a legacy source with a strict body stripped of script, spec and path', async () => {
    const summary = makeSummary({ pin: PIN_B })
    const saved = { ok: true, status: 'collector_saved', answer: 'COLLECTOR_SAVED', legacy_pin: PIN, collector: summary }
    vi.mocked(command).mockResolvedValueOnce(saved)
    await expect(
      transferSource({ run_id: RUN_ID, draft_id: DRAFT, revision: 3, pin: PIN_B, legacy_pin: PIN }, 'cmd-2'),
    ).resolves.toEqual({ legacy_pin: PIN, collector: summary })
    const call = vi.mocked(command).mock.calls[0]
    expect(call[0]).toBe('production')
    expect(call[1]).toBe('transfer_source')
    expect(call[2]).toEqual({ run_id: RUN_ID, draft_id: DRAFT, revision: 3, pin: PIN_B, legacy_pin: PIN })
    expect(Object.keys(call[2] as object).sort()).toEqual(['draft_id', 'legacy_pin', 'pin', 'revision', 'run_id'])
    expect(JSON.stringify(call[2])).not.toContain('script')
    expect(JSON.stringify(call[2])).not.toContain('spec')
    expect(JSON.stringify(call[2])).not.toContain('path')
    expect(call[3]).toBe('cmd-2')

    vi.mocked(command).mockResolvedValueOnce({ kind: 'wrong' } as never)
    await expect(transferSource({ run_id: RUN_ID, draft_id: DRAFT, revision: 3, pin: PIN_B, legacy_pin: PIN })).rejects.toThrow('INVALID_RESPONSE')
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'collector_saved', answer: 'COLLECTOR_SAVED', legacy_pin: 'c'.repeat(64), collector: summary })
    await expect(transferSource({ run_id: RUN_ID, draft_id: DRAFT, revision: 3, pin: PIN_B, legacy_pin: PIN })).rejects.toThrow('INVALID_RESPONSE')
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'collector_saved', answer: 'COLLECTOR_SAVED', legacy_pin: PIN, collector: { ...summary, command: summary.command + ' --x' } })
    await expect(transferSource({ run_id: RUN_ID, draft_id: DRAFT, revision: 3, pin: PIN_B, legacy_pin: PIN })).rejects.toThrow('INVALID_RESPONSE')
  })

  it('saves a collector with a strict {run_id, revision, draft_id, pin} body and rejects a malformed result', async () => {
    const summary = makeSummary()
    vi.mocked(command).mockResolvedValueOnce(savedEnvelope(summary))
    await expect(
      saveCollector({ run_id: RUN_ID, draft_id: DRAFT, revision: 1, pin: PIN }, 'cmd-3'),
    ).resolves.toEqual(summary)
    const call = vi.mocked(command).mock.calls[0]
    expect(call[0]).toBe('production')
    expect(call[1]).toBe('save_collector')
    expect(call[2]).toEqual({ run_id: RUN_ID, draft_id: DRAFT, revision: 1, pin: PIN })
    expect(Object.keys(call[2] as object).sort()).toEqual(['draft_id', 'pin', 'revision', 'run_id'])
    expect(call[3]).toBe('cmd-3')

    vi.mocked(command).mockResolvedValueOnce({ kind: 'collector', bad: true } as never)
    await expect(saveCollector({ run_id: RUN_ID, draft_id: DRAFT, revision: 1, pin: PIN })).rejects.toThrow('INVALID_RESPONSE')
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'collector_saved', answer: 'COLLECTOR_SAVED', collector: { ...summary, pin: PIN_B } })
    await expect(saveCollector({ run_id: RUN_ID, draft_id: DRAFT, revision: 1, pin: PIN })).rejects.toThrow('INVALID_RESPONSE')
    vi.mocked(command).mockResolvedValueOnce({ kind: 'collector', ...summary })
    await expect(saveCollector({ run_id: RUN_ID, draft_id: DRAFT, revision: 1, pin: PIN })).rejects.toThrow('INVALID_RESPONSE')
  })
})
