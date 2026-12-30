// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { get } from '../api'
import CollectorDetail from './CollectorDetail.vue'
import { isStrictRowsPayload, listCollectors } from './collectors'
import wire from './fixtures/r1-int64.json'
import backend from './fixtures/r1-backend-worker.json'

vi.mock('../api', () => ({ get: vi.fn() }))
enableAutoUnmount(afterEach)
const expectedPage = { page: 1, pageSize: 5 }

it('rejects an unsafe numeric INTEGER rather than rounding a key', () => {
  const invalid = { ...wire.rows, rows: [{ value: 9007199254740992, note: null }] }
  expect(isStrictRowsPayload(invalid, expectedPage)).toBe(false)
  for (const value of [-9007199254740992, 0.5, false, {}, '001', '-0', '+9007199254740992',
    '9007199254740991', '1e18', '9223372036854775808', '-9223372036854775809']) {
    expect(isStrictRowsPayload({ ...invalid, rows: [{ value, note: null }] }, expectedPage)).toBe(false)
  }
  for (const value of [null, 0, -9007199254740991, 9007199254740991, '-9223372036854775808', '9223372036854775807']) {
    expect(isStrictRowsPayload({ ...invalid, rows: [{ value, note: null }] }, expectedPage)).toBe(true)
  }
  expect(isStrictRowsPayload({ ...invalid, rows: [{ value: 0, note: '001' }] }, expectedPage)).toBe(true)
})

it('renders distinct adjacent int64 keys and signed boundaries from a real Studio GET', async () => {
  const pin = wire.cli.pin
  const endpoint = '/api/studio/collectors/' + pin
  vi.mocked(get).mockImplementation(async path => {
    if (path === endpoint) return wire.detail as never
    if (path === endpoint + '/rows?page=1&page_size=5&release_sha256=' + wire.rows.release_sha256) return wire.rows as never
    throw new Error('Unexpected GET: ' + path)
  })
  expect(wire.detail.last_attempt?.error_code).toBeNull()
  expect(wire.rows.rows.map(({ value }) => typeof value)).toEqual(['string', 'number', 'number', 'string', 'string'])
  const wrapper = mount(CollectorDetail, { props: { pin } })
  await flushPromises()
  expect(wrapper.findAll('[data-collector-rows-table] tbody tr > td:first-child').map(cell => cell.text())).toEqual([
    '-9007199254740993', '-9007199254740991', '9007199254740991', '9007199254740992', '9007199254740993',
  ])
  expect(wrapper.findAll('[data-collector-rows-table] tbody tr > td:last-child').map(cell => cell.text())).toEqual(['—', '—', '—', '—', '—'])
})

it('accepts the backend worker’s independently captured list, detail and rows', async () => {
  vi.mocked(get).mockResolvedValueOnce(backend.studio.list)
  expect(await listCollectors()).toEqual(backend.studio.list.collectors)
  expect(backend.studio.detail.last_attempt).toEqual(backend.cli.last_attempt)
  expect(isStrictRowsPayload(backend.studio.rows, { page: 1, pageSize: 50 })).toBe(true)
})
