import { expect, it } from 'vitest'
import { isBoundCollectorPage } from './collector-page-binding'
import type { CollectorLatest, CollectorRows } from './collector-types'

const latest: CollectorLatest = {
  release_sha256: 'a'.repeat(64), table: 'observations', row_count: 6,
  columns: [{ name: 'value', type: 'REAL' }], start: null, end: null,
  collected_at: '2025-01-01T00:00:00Z', files: ['collector.sqlite'],
}
const overPage: CollectorRows = {
  release_sha256: latest.release_sha256, table: latest.table, page: 3, page_size: 5,
  columns: latest.columns, total: 6, rows: [],
}

it('accepts a genuine beyond-end empty page with the immutable total', () => {
  expect(isBoundCollectorPage(overPage, latest, 3, 5)).toBe(true)
})

it.each([
  { total: 0 },
  { rows: [{ value: 7 }] },
  { columns: [] },
  { columns: [{ name: 'other', type: 'REAL' as const }] },
  { columns: [{ name: 'value', type: 'TEXT' as const }] },
])('rejects an over-page result with altered metadata or values ($total $rows $columns)', patch => {
  expect(isBoundCollectorPage({ ...overPage, ...patch }, latest, 3, 5)).toBe(false)
})
