// @vitest-environment jsdom
import { mount } from "@vue/test-utils"
import { expect, it } from "vitest"
import Summary from './CollectorSummaryCard.vue'
import type { CollectorSummary } from './collector-types'
const summary: CollectorSummary = {
  pin: 'a'.repeat(64), status: 'failed', collected: true,
  last_attempt: { status: 'error', at: '2025-01-02T00:00:00Z', error_code: 'COLLECTION_FAILED' },
  script_sha256: 'b'.repeat(64), script_path: 'production/collect.py', command: 'python -I -m factorlab collect',
  spec: { version: 1, provider: 'synthetic', title: 'Synthetic readings', description: 'Local fixture.',
    dependencies: [], table: 'readings', columns: [{ name: 'value', type: 'REAL' }],
    keys: ['value'], time_column: null, expected_rows: 1 },
  latest: { release_sha256: 'c'.repeat(64), table: 'readings', row_count: 1,
    columns: [{ name: 'value', type: 'REAL' }], start: null, end: null,
    collected_at: '2025-01-01T00:00:00Z', files: ['manifest.json'] },
}

it('localizes the attempt outcome without exposing internal values', () => {
  const wrapper = mount(Summary, { props: { summary } })
  const attempt = wrapper.element.querySelector('[data-collector-attempt]')
  expect(attempt?.textContent).toContain('失败')
  expect(attempt?.textContent).not.toMatch(/\berror\b/)
  wrapper.unmount()
})
