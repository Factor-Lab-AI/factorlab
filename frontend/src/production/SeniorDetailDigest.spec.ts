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
it('copies full version details from the expanded review', async () => {

  const previous = Object.getOwnPropertyDescriptor(navigator, 'clipboard')
  const clipboard = vi.fn()
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: clipboard  } })
  try {
    vi.mocked(api.getCollectorDetail).mockResolvedValue(detail)
    vi.mocked(api.getCollectorRows).mockResolvedValue(page)
    const wrapper = mount(Detail, { props: { pin } })
    await flushPromises()
    const expanded = wrapper.element.querySelector('[data-collector-expand-summary]')
    expect(expanded?.tagName).toBe('SUMMARY')
    await wrapper.find('[data-collector-copy-summary]').trigger('click')
    expect(clipboard).toHaveBeenCalledWith(expect.stringContaining(release))
    expect(clipboard).toHaveBeenCalledWith(expect.stringContaining('manifest.json'))
  } finally {
    if (previous) Object.defineProperty(navigator, 'clipboard', previous)
    else Reflect.deleteProperty(navigator, 'clipboard')
  }

})
