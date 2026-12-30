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

it('distinguishes artifact damage from the latest attempt error', () => {
  const wrapper = mount(Summary, { props: { summary: { ...summary, status: 'integrity_error' } } })
  const integrity = wrapper.element.querySelector('[data-collector-integrity]')
  const attempt = wrapper.element.querySelector('[data-collector-attempt]')
  expect(integrity?.textContent).toContain('ARTIFACT_INTEGRITY')
  expect(integrity?.textContent).not.toContain('COLLECTION_FAILED')
  expect(attempt?.textContent).toContain('COLLECTION_FAILED')
  expect(attempt?.querySelector('[data-collector-attempt-hint]')?.textContent).toContain('重试')
  wrapper.unmount()
})
