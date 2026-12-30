// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { command, get } from '../api'
import CollectorDetail from './CollectorDetail.vue'
import type { CollectorDetail as CollectorDetailType } from './collector-types'
import SOURCE from './CollectorDetail.vue?raw'
import SHARED_SOURCE from './CollectorReviewFields.vue?raw'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn() }))
enableAutoUnmount(afterEach)

const PIN = 'a'.repeat(64)
const SHA = 'b'.repeat(64)
const REL = 'c'.repeat(64)
const SCRIPT_PATH = `production/collectors/${PIN}/collect.py`
const COMMAND = `.venv/bin/python -I -m factorlab collect ${PIN}`
const LONG_PATH = 'nested/'.repeat(40) + 'collector.sqlite'

function makeDetail(): CollectorDetailType {
  return {
    pin: PIN,
    spec: {
      version: 1,
      provider: 'vendor-feed',
      title: 'Daily quotes',
      description: 'Collects daily quotes.',
      dependencies: ['requests>=2.31'],
      table: 'daily_quotes',
      columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }],
      keys: ['day'],
      time_column: 'day',
      expected_rows: 6,
    },
    script_sha256: SHA,
    script_path: SCRIPT_PATH,
    collected: true,
    status: 'collected',
    last_attempt: { status: 'collected', at: '2025-01-16T08:00:00Z', error_code: null },
    latest: {
      release_sha256: REL,
      table: 'daily_quotes',
      row_count: 6,
      columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }],
      start: '2025-01-02',
      end: '2025-01-15',
      collected_at: '2025-01-16T08:00:00Z',
      files: ['collector.sqlite', LONG_PATH],
    },
    command: COMMAND,
    script: `# ${LONG_PATH}\nreturn []\n`,
  }
}

async function settle() {
  await flushPromises()
  await flushPromises()
}

describe('collector detail narrow layout', () => {
  it('declares wrapping rules for every long detail value and renders them intact', async () => {
    vi.mocked(get).mockImplementation(async (path: string) => {
      if (path === `/api/studio/collectors/${PIN}`) return makeDetail()
      if (path === `/api/studio/collectors/${PIN}/rows?page=1&page_size=5&release_sha256=${REL}`) {
        return { release_sha256: REL, table: 'daily_quotes', columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }], rows: [{ day: '2025-01-02', close: 1.5 }, ...Array.from({ length: 4 }, (_, i) => ({ day: `2025-01-0${i + 4}`, close: i + 2 }))], page: 1, page_size: 5, total: 6 }
      }
      throw new Error('unexpected GET ' + path)
    })
    const wrapper = mount(CollectorDetail, { props: { pin: PIN }, attachTo: document.body })
    expect(vi.mocked(command)).not.toHaveBeenCalled()
    await settle()
    const root = wrapper.find('[data-collector-detail]')
    expect(root.exists()).toBe(true)
    expect(root.classes()).toContain('collector-detail')
    expect(wrapper.find('[data-collector-full-summary]').text()).toContain(LONG_PATH)
    expect(wrapper.find('[data-collector-command]').text()).toBe(COMMAND)
    expect(wrapper.find('[data-collector-script-path]').text()).toBe(SCRIPT_PATH)
    const values = wrapper.find('[data-collector-summary-values]')
    expect(values.element).toBeInstanceOf(HTMLTextAreaElement)
    expect((values.element as HTMLTextAreaElement).value).toContain(LONG_PATH)
    expect(wrapper.find('[data-collector-readable-summary]').text()).toContain('共 6 行')

    expect(wrapper.findAll('[data-collector-rows-table] tbody tr')).toHaveLength(5)
    const style = SOURCE.slice(SOURCE.indexOf('<style scoped>')) + SHARED_SOURCE.slice(SHARED_SOURCE.indexOf('<style scoped>'))
    for (const rule of [
      '.collector-detail { display: flex; flex-direction: column; gap: 10px; min-width: 0;',
      '.collector-summary-values { box-sizing: border-box; width: 100%; max-width: 100%; min-width: 0;',
      'white-space: pre-wrap; overflow-wrap: anywhere;',
      '.collector-facts code { overflow-wrap: anywhere;',
      '.collector-command code { flex: 1 1 200px; min-width: 0;',
      'table[data-collector-rows-table] th, table[data-collector-rows-table] td { border: 1px solid var(--line); padding: 4px 6px; text-align: left; overflow-wrap: anywhere; }',
    ]) {
      expect(style, rule).toContain(rule)
    }
    expect(vi.mocked(command)).not.toHaveBeenCalled()
  })
})
