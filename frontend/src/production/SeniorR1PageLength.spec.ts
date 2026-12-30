// @vitest-environment jsdom
import { mount } from "@vue/test-utils"
import { expect, it } from "vitest"

import { isBoundCollectorPage } from './collector-page-binding'
import type { CollectorLatest, CollectorRows } from './collector-types'
it('rejects undersized in-range pages even when metadata agrees', () => {
  const latest: CollectorLatest = { release_sha256: 'a'.repeat(64), table: 'quotes', row_count: 6,
    columns: [{ name: 'close', type: 'REAL' }], start: null, end: null, collected_at: '', files: [] }
  const page: CollectorRows = { release_sha256: latest.release_sha256, table: latest.table, page: 1,
    page_size: 5, columns: latest.columns, total: 6, rows: [] }
  expect(isBoundCollectorPage(page, latest, 1, 5)).toBe(false)
  expect(isBoundCollectorPage({ ...page, rows: [{ close: 17 }] }, latest, 1, 5)).toBe(false)
  expect(isBoundCollectorPage({ ...page, rows: Array.from({ length: 5 }, (_, close) => ({ close })) }, latest, 1, 5)).toBe(true)
})
