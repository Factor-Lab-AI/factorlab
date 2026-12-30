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
it('keeps the latest result from two page clicks before repaint', async () => {

  let resolveOlder!: (value: CollectorRows) => void
  vi.mocked(api.getCollectorDetail).mockResolvedValue({ ...detail, latest: { ...detail.latest!, row_count: 11 } })
  vi.mocked(api.getCollectorRows).mockResolvedValueOnce({ ...page, total: 11, rows: [{ value: 17 }, { value: 18 }, { value: 20 }, { value: 21 }, { value: 22 }] })
    .mockReturnValueOnce(new Promise(resolve => { resolveOlder = resolve }))
    .mockResolvedValueOnce({ ...page, page: 2, total: 11, rows: [{ value: 23 }, { value: 24 }, { value: 25 }, { value: 26 }, { value: 27 }] })
  const wrapper = mount(Detail, { props: { pin } })
  await flushPromises()
  const next = wrapper.find('[data-collector-rows-next]')
  void next.trigger('click')
  void next.trigger('click')
  await flushPromises()
  resolveOlder({ ...page, page: 2, total: 11, rows: [{ value: 19 }, { value: 24 }, { value: 25 }, { value: 26 }, { value: 27 }] })
  await flushPromises()
  expect(wrapper.element.querySelector('[data-collector-rows-table]')?.textContent).toContain('23')

})
