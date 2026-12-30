import { effectScope, ref } from 'vue'
import type { EffectScope } from 'vue'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { CollectorDetail, CollectorLatest, CollectorRows } from './collector-types'
import { useCollectorDetail } from './useCollectorDetail'

const { get, command, getRows } = vi.hoisted(() => ({
  get: vi.fn(),
  command: vi.fn(),
  getRows: vi.fn(),
}))
vi.mock('../api', () => ({ get, command }))
vi.mock('./collectors', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./collectors')>()
  return { ...actual, getCollectorRows: getRows }
})

const A = 'a'.repeat(64)
const B = 'b'.repeat(64)
const VERSION = 'c'.repeat(64)
const detailsUrl = (pin = A) => '/api/studio/collectors/' + pin
const rowsUrl = (page = 1, pin = A, version = VERSION) =>
  detailsUrl(pin) + '/rows?page=' + page + '&page_size=5&release_sha256=' + version
const latest: CollectorLatest = {
  release_sha256: VERSION, table: 'samples', row_count: 7, columns: [{ name: 'value', type: 'INTEGER' }],
  start: null, end: null, collected_at: '2026-01-01', files: [],
}
const response = (overrides: Partial<CollectorDetail> = {}): CollectorDetail => ({
  pin: A,
  spec: {
    version: 1, provider: 'synthetic', title: 'Synthetic', description: 'Fixture',
    dependencies: [], table: latest.table, columns: latest.columns, keys: ['value'],
    time_column: null, expected_rows: null,
  },
  script_sha256: 'd'.repeat(64), script_path: `production/collectors/${overrides.pin ?? A}/collect.py`,
  collected: false, status: 'saved', last_attempt: null, latest: null,
  command: `.venv/bin/python -I -m factorlab collect ${overrides.pin ?? A}`,
  script: 'fixture script', ...overrides,
})
const active = (overrides: Partial<CollectorDetail> = {}) =>
  response({ status: 'collected', collected: true, latest, ...overrides })
const sample = (page = 1): CollectorRows => ({
  release_sha256: VERSION, table: latest.table, columns: latest.columns, page, page_size: 5, total: 7,
  rows: page === 1 ? [1, 2, 3, 4, 5].map(value => ({ value })) : [{ value: 6 }, { value: 7 }],
})
const scopes: EffectScope[] = []
function open(initial = A) {
  const scope = effectScope()
  scopes.push(scope)
  const pin = ref(initial)
  const onClose = vi.fn()
  const state = scope.run(() => useCollectorDetail(pin, onClose))!
  return { scope, pin, onClose, state }
}

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

const settle = async () => {
  for (let turn = 0; turn < 8; turn += 1) await Promise.resolve()
}

beforeEach(async () => {
  get.mockReset().mockRejectedValue(new Error('unexpected synthetic GET'))
  command.mockReset()
  const actual = await vi.importActual<typeof import('./collectors')>('./collectors')
  getRows.mockReset().mockImplementation(actual.getCollectorRows)
})

afterEach(() => {
  for (const scope of scopes.splice(0)) scope.stop()
  vi.unstubAllGlobals()
  expect(command).not.toHaveBeenCalled()
})

it('loads the initial detail', async () => {
  const pending = deferred<CollectorDetail>()
  get.mockReturnValueOnce(pending.promise)
  const { state } = open()
  expect(state.loading.value).toBe(true)
  pending.resolve(response())
  await settle()
  expect(get.mock.calls).toEqual([[detailsUrl()]])
  expect(state.detail.value).toEqual(response())
  expect(state.loading.value).toBe(false)
})

it('uses controlled detail errors and never automatically resends them', async () => {
  get.mockRejectedValueOnce(Object.assign(new Error('private detail'), { code: 'private code' }))
  const { state } = open()
  await settle()
  expect(state.error.value).toBe('PRODUCTION_UNAVAILABLE')
  expect(state.loading.value).toBe(false)
  expect(get).toHaveBeenCalledTimes(1)
  get.mockResolvedValueOnce(response())
  await state.refresh()
  expect(state.detail.value).toEqual(response())
  expect(state.error.value).toBe('')
})

it('rejects an invalid requested pin before GET', async () => {
  const { state } = open(A + '\n')
  expect(get).not.toHaveBeenCalled()
  expect(state.error.value).toBe('INVALID_RESPONSE')
})

it('rejects a valid but unrelated response pin', async () => {
  get.mockResolvedValueOnce(response({ pin: B }))
  const { state } = open()
  await settle()
  expect(state.detail.value).toBeNull()
  expect(state.error.value).toBe('INVALID_RESPONSE')
})

it('rejects malformed release and script identifiers', async () => {
  get.mockResolvedValueOnce(active({ latest: { ...latest, release_sha256: '../history' } }))
    .mockResolvedValueOnce(response({ script_sha256: 'x' }))
    .mockResolvedValueOnce({ ...response(), script: undefined })
  const { state } = open()
  await settle()
  expect(state.detail.value).toBeNull()
  expect(state.error.value).toBe('INVALID_RESPONSE')
  await state.refresh()
  expect(state.detail.value).toBeNull()
  expect(state.error.value).toBe('INVALID_RESPONSE')
  await state.refresh()
  expect(state.detail.value).toBeNull()
  expect(state.error.value).toBe('INVALID_RESPONSE')
})

it('discards late detail success when refreshing the same pin', async () => {
  const old = deferred<CollectorDetail>()
  get.mockReturnValueOnce(old.promise).mockResolvedValueOnce(response({ script: 'fresh' }))
  const { state } = open()
  await state.refresh()
  old.resolve(response({ script: 'stale' }))
  await settle()
  expect(state.detail.value?.script).toBe('fresh')
  expect(get.mock.calls).toEqual([[detailsUrl()], [detailsUrl()]])
})

it('discards late detail failure when refreshing the same pin', async () => {
  const old = deferred<CollectorDetail>()
  const fresh = deferred<CollectorDetail>()
  get.mockReturnValueOnce(old.promise).mockReturnValueOnce(fresh.promise)
  const { state } = open()
  const refreshing = state.refresh()
  old.reject(new Error('stale detail error'))
  await settle()
  expect(state.error.value).toBe('')
  expect(state.loading.value).toBe(true)
  fresh.resolve(response())
  await refreshing
})

it('clears the displayed detail immediately on a pin change', async () => {
  const next = deferred<CollectorDetail>()
  get.mockResolvedValueOnce(response()).mockReturnValueOnce(next.promise)
  const { pin, state } = open()
  await settle()
  pin.value = B
  expect(state.detail.value).toBeNull()
  expect(state.loading.value).toBe(true)
  next.resolve(response({ pin: B }))
  await settle()
  expect(state.detail.value?.pin).toBe(B)
  pin.value = 'invalid'
  expect(state.loading.value).toBe(false)
})

it('reads integrity history only after an explicit request for its version', async () => {
  get.mockResolvedValueOnce(active({ status: 'integrity_error' })).mockResolvedValueOnce(sample())
  const { state } = open()
  await settle()
  expect(get.mock.calls).toEqual([[detailsUrl()]])
  await state.loadRows(1)
  expect(get.mock.calls).toEqual([[detailsUrl()], [rowsUrl()]])
  expect(state.rows.value).toEqual(sample())
})

it('automatically reads page one for valid collected failed and running history', async () => {
  for (const status of ['collected', 'failed', 'running'] as const) {
    const version = status === 'running' ? B : VERSION
    const fixture = sample()
    fixture.release_sha256 = version
    get.mockResolvedValueOnce(active({ status, latest: { ...latest, release_sha256: version } }))
      .mockResolvedValueOnce(fixture)
    const { state, scope } = open()
    await settle()
    expect(get).toHaveBeenLastCalledWith(rowsUrl(1, A, version))
    expect(state.rows.value).toEqual(fixture)
    scope.stop()
  }
  expect(get).toHaveBeenCalledTimes(6)
  for (const fixture of [active({ status: 'saved' }), active({ latest: null })]) {
    get.mockResolvedValueOnce(fixture)
    const { state, scope } = open()
    await settle()
    await state.loadRows(1)
    expect(state.rows.value).toBeNull()
    scope.stop()
  }
  expect(get).toHaveBeenCalledTimes(8)
})

it('checks response identity through the page binding collaborator', async () => {
  // Narrowest legal boundary: getCollectorRows is mocked to return an inconsistent page object,
  // so the real isBoundCollectorPage collaborator must reject it and clear the rows.
  const wrong = { ...sample(2), release_sha256: B }
  get.mockResolvedValueOnce(active())
  getRows.mockResolvedValueOnce(sample()).mockResolvedValueOnce(wrong)
  const { state } = open()
  await settle()
  await state.loadRows(2)
  expect(getRows).toHaveBeenLastCalledWith(A, 2, 5, VERSION)
  expect(state.rows.value).toBeNull()
  expect(state.rowsError.value).toBe('INVALID_RESPONSE')
})

it('rejects an unbound rows page before the composable renders any sample', async () => {
  // Integration: the real getCollectorRows validates identity first and throws INVALID_RESPONSE.
  const wrong = { ...sample(1), release_sha256: B }
  get.mockResolvedValueOnce(active()).mockResolvedValueOnce(wrong)
  const { state } = open()
  await settle()
  expect(state.detail.value?.pin).toBe(A)
  expect(state.rows.value).toBeNull()
  expect(state.rowsError.value).toBe('INVALID_RESPONSE')
  expect(state.rowsLoading.value).toBe(false)
})

it('keeps the displayed page identity while another page loads', async () => {
  const next = deferred<CollectorRows>()
  get.mockResolvedValueOnce(active()).mockResolvedValueOnce(sample()).mockReturnValueOnce(next.promise)
  const { state } = open()
  await settle()
  const navigating = state.loadRows(2)
  expect(state.rowsLoading.value).toBe(true)
  expect(state.selectedPage.value).toBe(1)
  expect(state.rows.value).toEqual(sample())
  next.resolve(sample(2))
  await navigating
  expect(state.rowsLoading.value).toBe(false)
  expect(state.selectedPage.value).toBe(2)
  expect(state.rows.value).toEqual(sample(2))
})

it('clears the page on controlled failure and does not auto retry', async () => {
  get.mockResolvedValueOnce(active()).mockResolvedValueOnce(sample())
    .mockRejectedValueOnce(Object.assign(new Error('private sample failure'), { code: 'private code' }))
  const { state } = open()
  await settle()
  await expect(state.loadRows(2)).resolves.toBeUndefined()
  expect(state.rowsError.value).toBe('PRODUCTION_UNAVAILABLE')
  expect(state.rows.value).toBeNull()
  expect(state.rowsLoading.value).toBe(false)
  expect(get).toHaveBeenCalledTimes(3)
})

it('explicitly retries the failed page even when it was never displayed', async () => {
  get.mockResolvedValueOnce(active()).mockResolvedValueOnce(sample())
    .mockRejectedValueOnce(new Error('temporary')).mockResolvedValueOnce(sample(2))
  const { state } = open()
  await settle()
  await state.loadRows(2)
  await state.retryRows()
  expect(get.mock.calls).toEqual([[detailsUrl()], [rowsUrl()], [rowsUrl(2)], [rowsUrl(2)]])
  expect(state.rows.value).toEqual(sample(2))
  expect(state.rowsError.value).toBe('')
})

it('rejects invalid explicit page numbers before GET', async () => {
  get.mockResolvedValueOnce(active()).mockResolvedValueOnce(sample())
  const { state } = open()
  await settle()
  await state.retryRows()
  for (const invalid of [0, 1.5, Infinity, Number.MAX_SAFE_INTEGER + 1]) {
    await state.loadRows(invalid)
  }
  expect(get.mock.calls).toEqual([[detailsUrl()], [rowsUrl()]])
  expect(state.rows.value).toEqual(sample())
})

it('drops out-of-order success for both cross-page and repeated page requests', async () => {
  for (const stalePage of [1, 2]) {
    const old = deferred<CollectorRows>()
    get.mockResolvedValueOnce(active()).mockResolvedValueOnce(sample())
      .mockReturnValueOnce(old.promise).mockResolvedValueOnce(sample(2))
    const { state, scope } = open()
    await settle()
    const first = state.loadRows(stalePage)
    await state.loadRows(2)
    old.resolve({ ...sample(stalePage), rows: [{ value: -1 }] })
    await first
    expect(state.rows.value).toEqual(sample(2))
    expect(state.selectedPage.value).toBe(2)
    scope.stop()
  }
})

it('drops a late sample error while the subsequent page is still loading', async () => {
  const old = deferred<CollectorRows>()
  const next = deferred<CollectorRows>()
  get.mockResolvedValueOnce(active()).mockResolvedValueOnce(sample())
    .mockReturnValueOnce(old.promise).mockReturnValueOnce(next.promise)
  const { state } = open()
  await settle()
  const previous = state.loadRows(1)
  const current = state.loadRows(2)
  old.reject(new Error('stale row failure'))
  await previous
  expect(state.rowsError.value).toBe('')
  expect(state.rowsLoading.value).toBe(true)
  expect(state.rows.value).toEqual(sample())
  next.resolve(sample(2))
  await current
})

it('clears queued pages and discards late sample results across refresh or pin change', async () => {
  for (const switchPin of [false, true]) {
    const old = deferred<CollectorRows>()
    const pending = deferred<CollectorDetail>()
    get.mockResolvedValueOnce(active()).mockResolvedValueOnce(sample())
      .mockResolvedValueOnce(sample(2)).mockReturnValueOnce(old.promise).mockReturnValueOnce(pending.promise)
    const { pin, state, scope } = open()
    await settle()
    await state.loadRows(2)
    const stale = state.loadRows(1)
    const nextPin = switchPin ? B : A
    if (switchPin) pin.value = B
    else void state.refresh()
    expect(state.rows.value).toBeNull()
    expect(state.rowsLoading.value).toBe(false)
    expect(state.selectedPage.value).toBe(1)
    if (switchPin) old.reject(new Error('stale samples'))
    else old.resolve(sample())
    await stale
    expect(state.rows.value).toBeNull()
    expect(state.rowsError.value).toBe('')
    pending.resolve(response({ pin: nextPin }))
    await settle()
    await state.retryRows()
    expect(get).toHaveBeenLastCalledWith(detailsUrl(nextPin))
    scope.stop()
  }
})

it('closes once and ignores pending work or further actions', async () => {
  const old = deferred<CollectorRows>()
  get.mockResolvedValueOnce(active()).mockReturnValueOnce(old.promise)
  const { pin, state, onClose } = open()
  await settle()
  state.close()
  state.close()
  expect(onClose).toHaveBeenCalledTimes(1)
  old.resolve(sample())
  await settle()
  expect(state.detail.value).toBeNull()
  expect(state.rows.value).toBeNull()
  expect(state.rowsLoading.value).toBe(false)
  pin.value = B
  await state.refresh()
  expect(get.mock.calls).toEqual([[detailsUrl()], [rowsUrl()]])
})

it('disposes without closing and drops in-flight detail rejection', async () => {
  const pending = deferred<CollectorDetail>()
  get.mockReturnValueOnce(pending.promise)
  const { pin, state, scope, onClose } = open()
  scope.stop()
  expect(state.loading.value).toBe(false)
  pending.reject(new Error('after disposal'))
  await settle()
  expect(state.error.value).toBe('')
  pin.value = B
  await state.refresh()
  expect(get).toHaveBeenCalledTimes(1)
  expect(onClose).not.toHaveBeenCalled()
})

it('writes the complete summary only on explicit copy', async () => {
  const writeText = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  get.mockResolvedValueOnce(response()).mockResolvedValueOnce(response())
  const { state } = open()
  await settle()
  await state.refresh()
  expect(writeText).not.toHaveBeenCalled()
  const summary = ' Synthetic title\nSource: fixture\nVersion: ' + VERSION + '\n'
  await state.copySummary(summary)
  expect(writeText.mock.calls).toEqual([[summary]])
  expect(state.copyState.value).toBe('copied')
})

it('reports rejected copy without leaking the clipboard error', async () => {
  const writeText = vi.fn().mockRejectedValue(new Error('private clipboard error'))
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  get.mockResolvedValueOnce(response())
  const { state } = open()
  await settle()
  await expect(state.copySummary('summary')).resolves.toBeUndefined()
  expect(state.copyState.value).toBe('failed')
  expect(writeText).toHaveBeenCalledTimes(1)
  vi.stubGlobal('navigator', {})
  await state.copySummary('summary')
  expect(state.copyState.value).toBe('failed')
})

it('clears copy feedback across refresh and ignores old clipboard completions', async () => {
  const prior = deferred<void>()
  const staleFailure = deferred<void>()
  const writeText = vi.fn().mockResolvedValueOnce(undefined)
    .mockReturnValueOnce(prior.promise).mockReturnValueOnce(staleFailure.promise)
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  get.mockResolvedValueOnce(response()).mockResolvedValueOnce(response()).mockResolvedValueOnce(response({ pin: B }))
  const { pin, state } = open()
  await settle()
  await state.copySummary('initial')
  await state.refresh()
  expect(state.copyState.value).toBe('ready')
  const old = state.copySummary('old pin')
  pin.value = B
  prior.resolve()
  await old
  expect(state.copyState.value).toBe('ready')
  const closing = state.copySummary('before close')
  state.close()
  staleFailure.reject(new Error('after close'))
  await closing
  expect(state.copyState.value).toBe('ready')
  await state.copySummary('closed')
  expect(writeText).toHaveBeenCalledTimes(3)
})

it('preserves the controlled missing-source detail error', async () => {
  get.mockRejectedValueOnce(Object.assign(new Error('private detail path'), { code: 'SOURCE_NOT_FOUND' }))
  const { state } = open()
  await settle()
  expect(state.error.value).toBe('SOURCE_NOT_FOUND')
  expect(state.detail.value).toBeNull()
  expect(get).toHaveBeenCalledTimes(1)
})

it('preserves controlled integrity failures when loading and retrying samples', async () => {
  get.mockResolvedValueOnce(active())
    .mockRejectedValueOnce(Object.assign(new Error('private sample path'), { code: 'SOURCE_INTEGRITY' }))
    .mockRejectedValueOnce(Object.assign(new Error('private artifact path'), { code: 'ARTIFACT_INTEGRITY' }))
    .mockRejectedValueOnce(Object.assign(new Error('private trace'), { code: 'UNKNOWN_PRIVATE_CODE' }))
  const { state } = open()
  await settle()
  expect(state.rowsError.value).toBe('SOURCE_INTEGRITY')
  expect(state.rows.value).toBeNull()
  await state.retryRows()
  expect(state.rowsError.value).toBe('ARTIFACT_INTEGRITY')
  await state.retryRows()
  expect(state.rowsError.value).toBe('PRODUCTION_UNAVAILABLE')
  expect(get.mock.calls).toEqual([[detailsUrl()], [rowsUrl()], [rowsUrl()], [rowsUrl()]])
})
