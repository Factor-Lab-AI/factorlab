import { beforeEach, describe, expect, it, vi } from 'vitest'
import { command, get } from '../api'
import {
  collectorErrorCode,
  getCollectorDetail,
  getCollectorRows,
  listCollectors,
  previewTransferSource,
  saveCollector,
  transferSource,
  parseCollectorPreview,
  parseCollectorSummary,
  collectorErrorPair,
  collectorStatusPair,
  isCollectorCollected,
} from './collectors'
import type { CollectorStatus, CollectorSummary } from './collector-types'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn() }))

const PIN = 'a'.repeat(64)
const SHA = 'b'.repeat(64)
const COMMAND = `.venv/bin/python -I -m factorlab collect ${PIN}`
const RUN_ID = 'run-fixture-1'
const DRAFT = 'e'.repeat(64)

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
    script_path: `production/collectors/${PIN}/collect.py`,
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
    command: COMMAND,
    ...over,
  }
}

function previewFrom(over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    kind: 'collector',
    draft_id: 'e'.repeat(64),
    revision: 3,
    pin: PIN,
    spec: makeSummary().spec,
    script: 'def collect():\n    return []\n',
    script_sha256: SHA,
    script_path: `production/collectors/${PIN}/collect.py`,
    command: COMMAND,
    ...over,
  }
}

describe('collector v10 status and error display rules', () => {
  it('derives collected from collected flag and status and never leaks unknown server text', () => {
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

    expect(isCollectorCollected({ collected: true, status: 'collected' })).toBe(true)
    expect(isCollectorCollected({ collected: true, status: 'failed' })).toBe(true)
    expect(isCollectorCollected({ collected: true, status: 'running' })).toBe(true)
    expect(isCollectorCollected({ collected: true, status: 'saved' })).toBe(true)
    expect(isCollectorCollected({ collected: false, status: 'collected' })).toBe(false)
    expect(isCollectorCollected({ collected: true, status: 'integrity_error' })).toBe(false)
    expect(isCollectorCollected({ collected: false, status: 'failed' })).toBe(false)
    expect(isCollectorCollected({ collected: false, status: 'saved' })).toBe(false)
    expect(isCollectorCollected({ collected: false, status: 'running' })).toBe(false)
    expect(isCollectorCollected({ collected: false, status: 'integrity_error' })).toBe(false)

    expect(collectorErrorPair('SOURCE_CONFLICT')).toEqual([
      '来源已变更，请刷新后重试',
      'The source has changed. Refresh and try again.',
    ])
    expect(collectorErrorPair('INVALID_RESPONSE')).toEqual([
      '服务器返回的数据不合法',
      'The server response is invalid',
    ])

    const generic = ['操作未成功', 'The operation did not succeed']
    expect(collectorErrorPair('Internal traceback: secret-path /home/user')).toEqual(generic)
    expect(collectorErrorPair('SOME_UNKNOWN_CODE')).toEqual(generic)
    expect(collectorErrorPair('')).toEqual(generic)

    // Only known controlled codes are recognized; raw text is not a code.
    const known = new Set(['INVALID_SPEC', 'INVALID_SCRIPT', 'SOURCE_CONFLICT', 'INVALID_RESPONSE', 'STALE_REVISION'])
    for (const code of known) {
      expect(collectorErrorPair(code)[0]).not.toBe(code)
    }
    expect(collectorErrorCode(Object.assign(new Error('x'), { code: 'INVALID_RESPONSE' }), 'PRODUCTION_UNAVAILABLE')).toBe(
      'INVALID_RESPONSE',
    )
    expect(collectorErrorCode(new Error('raw server sentence'), 'PRODUCTION_UNAVAILABLE')).toBe('PRODUCTION_UNAVAILABLE')
  })
})

describe('collector v10 strict response shape validation', () => {
  it('placeholder', () => {
    expect(true).toBe(true)
  })
})

describe('collector v10 strict response shape validation', () => {
  it('rejects malformed hashes paths commands scripts specs and rows shapes', () => {
    const summary = makeSummary()
    expect(parseCollectorSummary(summary)).toEqual(summary)

    // script_sha256 must be 64 lowercase hex.
    expect(parseCollectorSummary({ ...summary, script_sha256: 'x' })).toBeNull()
    expect(parseCollectorSummary({ ...summary, script_sha256: 'B'.repeat(64) })).toBeNull()
    expect(parseCollectorSummary({ ...summary, script_sha256: 'b'.repeat(63) })).toBeNull()
    expect(parseCollectorSummary({ ...summary, script_sha256: 42 })).toBeNull()
    // script_path must bind to the summary pin.
    expect(parseCollectorSummary({ ...summary, script_path: 'production/collectors/' + 'c'.repeat(64) + '/collect.py' })).toBeNull()
    expect(parseCollectorSummary({ ...summary, script_path: 'other/path.py' })).toBeNull()
    expect(parseCollectorSummary({ ...summary, script_path: 42 })).toBeNull()
    // command must strictly equal the canonical local collect command for the pin.
    expect(parseCollectorSummary({ ...summary, command: '' })).toBeNull()
    expect(parseCollectorSummary({ ...summary, command: '.venv/bin/python -I -m factorlab collect ' + 'c'.repeat(64) })).toBeNull()
    expect(parseCollectorSummary({ ...summary, command: COMMAND + ' --extra' })).toBeNull()
    expect(parseCollectorSummary({ ...summary, command: COMMAND + ' ' })).toBeNull()
    expect(parseCollectorSummary({ ...summary, command: 'python -I -m factorlab collect ' + PIN })).toBeNull()
    expect(parseCollectorSummary({ ...summary, command: 42 })).toBeNull()
    // latest.release_sha256 must be 64 lowercase hex.
    expect(parseCollectorSummary({ ...summary, latest: { ...summary.latest!, release_sha256: 'x' } })).toBeNull()
    expect(parseCollectorSummary({ ...summary, latest: { ...summary.latest!, release_sha256: 'A'.repeat(64) } })).toBeNull()
    expect(parseCollectorSummary({ ...summary, latest: { ...summary.latest!, release_sha256: 42 } })).toBeNull()
    // spec bounds.
    expect(parseCollectorSummary({ ...summary, spec: { ...summary.spec, columns: [] } })).toBeNull()
    expect(parseCollectorSummary({ ...summary, spec: { ...summary.spec, expected_rows: 0 } })).toBeNull()
    expect(parseCollectorSummary({ ...summary, spec: { ...summary.spec, expected_rows: 1.5 } })).toBeNull()
    expect(parseCollectorSummary({ ...summary, spec: { ...summary.spec, version: 2 } })).toBeNull()

    // Preview shape: hashes, script, path, command.
    const valid = previewFrom()
    expect(parseCollectorPreview(valid)).toEqual(valid)
    expect(parseCollectorPreview(previewFrom({ script_sha256: 'x' }))).toBeNull()
    expect(parseCollectorPreview(previewFrom({ script_path: 'production/collectors/' + 'c'.repeat(64) + '/collect.py' }))).toBeNull()
    expect(parseCollectorPreview(previewFrom({ command: '.venv/bin/python -I -m factorlab collect ' + 'c'.repeat(64) }))).toBeNull()
    expect(parseCollectorPreview(previewFrom({ command: COMMAND + ' && true' }))).toBeNull()
    expect(parseCollectorPreview(previewFrom({ command: COMMAND + '\n' }))).toBeNull()
    expect(parseCollectorPreview(previewFrom({ script: '' }))).toBeNull()
    expect(parseCollectorPreview(previewFrom({ script: 'x'.repeat(65537) }))).toBeNull()
    expect(parseCollectorPreview(previewFrom({ script: 'def collect():\x00\n' }))).toBeNull()
    expect(parseCollectorPreview(previewFrom({ revision: -1 }))).toBeNull()
    expect(parseCollectorPreview(previewFrom({ revision: 1.5 }))).toBeNull()
  })
})

describe('collector v10 API identity and row validation', () => {
  beforeEach(() => {
    vi.mocked(get).mockReset()
    vi.mocked(command).mockReset()
  })

  it('enforces pin page release and payload identity while blocking illegal requests', async () => {
    const summary = makeSummary()
    const detail = { ...summary, script: 'def collect():\n    return []\n' }
    const rowsFor = (page: number, pageSize: number, release = SHA) => ({
      release_sha256: release,
      table: 'daily_quotes',
      columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }],
      rows: [{ day: '2025-01-02', close: 1.5 }],
      page,
      page_size: pageSize,
      total: 6,
    })

    // List: entries are strictly validated.
    vi.mocked(get).mockResolvedValueOnce({ collectors: [summary] })
    await expect(listCollectors()).resolves.toEqual([summary])
    expect(command).not.toHaveBeenCalled()
    vi.mocked(get).mockResolvedValueOnce({ collectors: [{ ...summary, script_sha256: 'x' }] })
    await expect(listCollectors()).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    vi.mocked(get).mockResolvedValueOnce({ collectors: [{ ...summary, latest: { ...summary.latest!, release_sha256: 'x' } }] })
    await expect(listCollectors()).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })

    // Detail: returned pin must equal the requested pin.
    vi.mocked(get).mockResolvedValueOnce(detail)
    await expect(getCollectorDetail(PIN)).resolves.toEqual(detail)
    vi.mocked(get).mockResolvedValueOnce({ ...detail, pin: 'b'.repeat(64), script_path: `production/collectors/${'b'.repeat(64)}/collect.py` })
    await expect(getCollectorDetail(PIN)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    vi.mocked(get).mockResolvedValueOnce({ ...detail, script: '' })
    await expect(getCollectorDetail(PIN)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    vi.mocked(get).mockResolvedValueOnce({ ...detail, script_sha256: 'x' })
    await expect(getCollectorDetail(PIN)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    await expect(getCollectorDetail('not-a-pin')).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    expect(get).toHaveBeenCalledTimes(7)

    // Rows: page, page_size and release must match the request; rows must be objects with scalar values.
    vi.mocked(get).mockResolvedValueOnce(rowsFor(2, 10))
    await expect(getCollectorRows(PIN, 2, 10, SHA)).resolves.toMatchObject({ page: 2, page_size: 10 })
    expect(get).toHaveBeenLastCalledWith(`/api/studio/collectors/${PIN}/rows?page=2&page_size=10&release_sha256=${SHA}`)
    const badRows: unknown[] = [
      rowsFor(1, 10),
      rowsFor(2, 5),
      rowsFor(2, 10, 'c'.repeat(64)),
      rowsFor(2, 10, 'x'),
      { ...rowsFor(2, 10), rows: 'nope' },
      { ...rowsFor(2, 10), rows: [null] },
      { ...rowsFor(2, 10), rows: [['a']] },
      { ...rowsFor(2, 10), rows: [{ day: { nested: true } }] },
      { ...rowsFor(2, 10), columns: [] },
      { ...rowsFor(2, 10), total: 1.5 },
      { ...rowsFor(2, 10), page_size: 0 },
    ]
    for (const bad of badRows) {
      vi.mocked(get).mockResolvedValueOnce(bad)
      await expect(getCollectorRows(PIN, 2, 10, SHA)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    }
    await expect(getCollectorRows('not-a-pin', 1, 5)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    await expect(getCollectorRows(PIN, 0, 5)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    await expect(getCollectorRows(PIN, 1, 0)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    await expect(getCollectorRows(PIN, 1, 5, 'x')).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    const getsAfterRows = vi.mocked(get).mock.calls.length
    expect(getsAfterRows).toBe(3 + 4 + 1 + 11)

    // Preview transfer: illegal legacy pin never sends a command; response echo must match.
    await expect(previewTransferSource({ run_id: RUN_ID, revision: 1, pin: 'not-a-pin' }, 'cmd-x')).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    expect(command).not.toHaveBeenCalled()
    const preview = {
      kind: 'collector', draft_id: DRAFT, revision: 1, legacy_pin: PIN, pin: 'b'.repeat(64),
      spec: summary.spec, script: 'def collect():\n    return []\n', script_sha256: SHA,
      script_path: `production/collectors/${'b'.repeat(64)}/collect.py`,
      command: `.venv/bin/python -I -m factorlab collect ${'b'.repeat(64)}`,
    }
    const readyEnvelope = <T>(value: T) => ({ ok: true, status: 'collector_ready', answer: 'COLLECTOR_READY', preview: value })
    const savedEnvelope = <T>(value: T) => ({ ok: true, status: 'collector_saved', answer: 'COLLECTOR_SAVED', collector: value })
    vi.mocked(command).mockResolvedValueOnce(readyEnvelope(preview))
    await expect(previewTransferSource({ run_id: RUN_ID, revision: 1, pin: PIN }, 'cmd-1')).resolves.toEqual(preview)
    expect(vi.mocked(command).mock.calls.at(-1)).toEqual([
      'production', 'preview_transfer_source', { run_id: RUN_ID, revision: 1, pin: PIN }, 'cmd-1',
    ])
    expect(Object.keys(vi.mocked(command).mock.calls.at(-1)![2] as object).sort()).toEqual(['pin', 'revision', 'run_id'])
    vi.mocked(command).mockResolvedValueOnce(readyEnvelope({ ...preview, legacy_pin: 'c'.repeat(64) }))
    await expect(previewTransferSource({ run_id: RUN_ID, revision: 1, pin: PIN })).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    vi.mocked(command).mockResolvedValueOnce(readyEnvelope({ ...preview, script_sha256: 'x' }))
    await expect(previewTransferSource({ run_id: RUN_ID, revision: 1, pin: PIN })).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    vi.mocked(command).mockResolvedValueOnce(preview)
    await expect(previewTransferSource({ run_id: RUN_ID, revision: 1, pin: PIN })).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })

    // Save: returned pin must equal the draft pin; illegal payload never sends a command.
    const commandsBeforeSave = vi.mocked(command).mock.calls.length
    await expect(saveCollector({ run_id: RUN_ID, draft_id: DRAFT, revision: 1, pin: 'x' }, 'cmd-bad')).rejects.toMatchObject({
      code: 'INVALID_RESPONSE',
    })
    expect(vi.mocked(command).mock.calls.length).toBe(commandsBeforeSave)
    vi.mocked(command).mockResolvedValueOnce(savedEnvelope(summary))
    await expect(saveCollector({ run_id: RUN_ID, draft_id: DRAFT, revision: 1, pin: PIN }, 'cmd-3')).resolves.toEqual(summary)
    expect(vi.mocked(command).mock.calls.at(-1)).toEqual([
      'production', 'save_collector', { run_id: RUN_ID, revision: 1, draft_id: DRAFT, pin: PIN }, 'cmd-3',
    ])
    expect(Object.keys(vi.mocked(command).mock.calls.at(-1)![2] as object).sort()).toEqual(['draft_id', 'pin', 'revision', 'run_id'])
    vi.mocked(command).mockResolvedValueOnce(savedEnvelope({ ...summary, pin: 'b'.repeat(64) }))
    await expect(saveCollector({ run_id: RUN_ID, draft_id: DRAFT, revision: 1, pin: PIN })).rejects.toMatchObject({
      code: 'INVALID_RESPONSE',
    })
    vi.mocked(command).mockResolvedValueOnce({ kind: 'collector', ...summary })
    await expect(saveCollector({ run_id: RUN_ID, draft_id: DRAFT, revision: 1, pin: PIN })).rejects.toMatchObject({
      code: 'INVALID_RESPONSE',
    })

    // Transfer: legacy_pin and collector.pin must match the request.
    const pinB = 'b'.repeat(64)
    const summaryB = makeSummary({ pin: pinB, script_path: `production/collectors/${pinB}/collect.py`, command: `.venv/bin/python -I -m factorlab collect ${pinB}` })
    const transferPayload = { run_id: RUN_ID, draft_id: DRAFT, revision: 1, pin: pinB, legacy_pin: PIN }
    const savedTransfer = (value: unknown, legacyPin: string) => ({
      ok: true, status: 'collector_saved', answer: 'COLLECTOR_SAVED', legacy_pin: legacyPin, collector: value,
    })
    vi.mocked(command).mockResolvedValueOnce(savedTransfer(summaryB, PIN))
    await expect(transferSource(transferPayload)).resolves.toEqual({ legacy_pin: PIN, collector: summaryB })
    expect(vi.mocked(command).mock.calls.at(-1)).toEqual([
      'production', 'transfer_source',
      { run_id: RUN_ID, revision: 1, draft_id: DRAFT, pin: pinB, legacy_pin: PIN }, undefined,
    ])
    expect(Object.keys(vi.mocked(command).mock.calls.at(-1)![2] as object).sort()).toEqual(['draft_id', 'legacy_pin', 'pin', 'revision', 'run_id'])
    vi.mocked(command).mockResolvedValueOnce(savedTransfer(summaryB, 'c'.repeat(64)))
    await expect(transferSource(transferPayload)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    vi.mocked(command).mockResolvedValueOnce(savedTransfer(summary, PIN))
    await expect(transferSource(transferPayload)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    vi.mocked(command).mockResolvedValueOnce({ kind: 'collector', legacy_pin: PIN, ...summaryB })
    await expect(transferSource(transferPayload)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    const commandsBeforeBadTransfer = vi.mocked(command).mock.calls.length
    await expect(transferSource({ ...transferPayload, legacy_pin: 'x' })).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    await expect(transferSource({ ...transferPayload, pin: 'x' })).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    await expect(transferSource({ ...transferPayload, run_id: '' })).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    expect(vi.mocked(command).mock.calls.length).toBe(commandsBeforeBadTransfer)
  })
})
