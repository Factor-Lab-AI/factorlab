// @vitest-environment jsdom
import { mount } from "@vue/test-utils"
import { expect, it } from "vitest"
import { flushPromises, enableAutoUnmount } from '@vue/test-utils'
import { afterEach, vi } from 'vitest'
import Detail from './CollectorDetail.vue'
import * as api from './collectors'
import type { CollectorDetail, CollectorRows } from './collector-types'
vi.mock('./collectors', async (load) => ({
  ...await load<typeof api>(), getCollectorDetail: vi.fn(), getCollectorRows: vi.fn(),
}))
enableAutoUnmount(afterEach)
const pin = 'a'.repeat(64)
const release = 'b'.repeat(64)
const columns = [{ name: 'value', type: 'REAL' as const }]
const detail: CollectorDetail = {
  pin, status: 'collected', collected: true, last_attempt: null,
  script: '# synthetic fixture\n', script_sha256: 'c'.repeat(64), script_path: 'collect.py', command: 'collect',
  spec: { version: 1, title: 'Synthetic source', provider: 'synthetic', description: '', table: 'readings',
    columns, keys: ['value'], dependencies: [], time_column: null, expected_rows: 1 },
  latest: { release_sha256: release, table: 'readings', row_count: 1, columns, files: ['manifest.json'],
    start: null, end: null, collected_at: '2025-01-01T00:00:00Z' },
}
const page: CollectorRows = { release_sha256: release, table: 'readings', columns,
  rows: [{ value: 17 }], page: 1, page_size: 5, total: 1 }

import styles from './CollectorDetail.vue?raw'
it('lets keyboard users scroll the sample table without widening the detail panel', async () => {
  vi.mocked(api.getCollectorDetail).mockResolvedValue(detail)
  vi.mocked(api.getCollectorRows).mockResolvedValue(page)
  const style = document.createElement('style')
  style.textContent = styles.match(/<style scoped>([\s\S]*)<\/style>/)?.[1] ?? ''
  document.head.append(style)
  const wrapper = mount(Detail, { attachTo: document.body, props: { pin } })
  try {
    await flushPromises()
    const tableRegion = wrapper.element.querySelector('[tabindex="0"]')
    expect(tableRegion && getComputedStyle(tableRegion).overflowX).toBe('auto')
    expect(getComputedStyle(wrapper.element).minWidth).toBe('0')
  } finally {
    style.remove()
  }
})
