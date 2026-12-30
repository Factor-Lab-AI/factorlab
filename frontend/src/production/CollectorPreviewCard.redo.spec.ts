// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, mount } from '@vue/test-utils'
import { setLocale } from '../studio/i18n'
import CollectorPreviewCard from './CollectorPreviewCard.vue'
import type { CollectorPreview } from './collector-types'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn() }))
enableAutoUnmount(afterEach)

const PIN = 'a'.repeat(64)
const SHA = 'b'.repeat(64)
const SCRIPT = 'import sqlite3\n# <img src=x onerror="window.__collectorXss=1">\nprint("""collect""")\n'

function makePreview(over: Partial<CollectorPreview> = {}): CollectorPreview {
  return {
    kind: 'collector',
    draft_id: 'draft-1',
    revision: 3,
    pin: PIN,
    spec: {
      version: 1,
      provider: 'vendor-feed',
      title: 'Daily quotes',
      description: 'Collects daily quotes from the vendor feed.',
      dependencies: ['requests>=2.31', 'pandas'],
      table: 'daily_quotes',
      columns: [
        { name: 'day', type: 'TEXT' },
        { name: 'close', type: 'REAL' },
        { name: 'volume', type: 'INTEGER' },
      ],
      keys: ['day', 'close'],
      time_column: 'day',
      expected_rows: 42,
    },
    script: SCRIPT,
    script_sha256: SHA,
    script_path: `production/collectors/${PIN}/collect.py`,
    command: `.venv/bin/python -I -m factorlab collect ${PIN}`,
    ...over,
  }
}

function mountCard(preview = makePreview()) {
  return mount(CollectorPreviewCard, { props: { preview } })
}

function textOf(wrapper: ReturnType<typeof mountCard>, selector: string): string {
  const node = wrapper.find(selector)
  expect(node.exists(), selector).toBe(true)
  return node.text()
}

beforeEach(() => setLocale('zh-CN'))

describe('collector preview card evidence', () => {
  it('shows every server-validated draft field verbatim and keeps the card display only', async () => {
    const { command, get } = await import('../api')
    const preview = makePreview()
    const wrapper = mountCard(preview)
    const text = wrapper.text()
    expect(wrapper.find('[data-collector-preview]').exists()).toBe(true)
    expect(textOf(wrapper, '[data-collector-preview-pin]')).toContain(PIN)
    expect(textOf(wrapper, '[data-collector-preview-sha]')).toContain(SHA)
    expect(textOf(wrapper, '[data-collector-preview-path]')).toContain(preview.script_path)
    expect(textOf(wrapper, '[data-collector-preview-command]')).toContain(preview.command)
    expect((wrapper.find('[data-collector-preview-script]').exists() ? wrapper.get('[data-collector-preview-script]').element.textContent : null)).toBe(SCRIPT)
    expect(text).toContain('day')
    expect(text).toContain('TEXT')
    expect(text).toContain('close')
    expect(text).toContain('REAL')
    expect(text).toContain('volume')
    expect(text).toContain('INTEGER')
    expect(textOf(wrapper, '[data-collector-preview-time-column]')).toContain('day')
    expect(textOf(wrapper, '[data-collector-preview-expected-rows]')).toContain('42')
    expect(textOf(wrapper, '[data-collector-preview-deps]')).toContain('requests>=2.31')
    expect(textOf(wrapper, '[data-collector-preview-deps]')).toContain('pandas')
    expect(textOf(wrapper, '[data-collector-preview-warning]')).toContain('脚本由你在本机运行')
    expect(textOf(wrapper, '[data-collector-preview-warning]')).toContain('非沙箱')
    expect(textOf(wrapper, '[data-collector-preview-warning]')).toContain('网络')
    expect(textOf(wrapper, '[data-collector-preview-warning]')).toContain('本机')
    expect(textOf(wrapper, '[data-collector-preview-warning]')).toContain('安装所需依赖')
    expect(wrapper.findAll('button, input, select, textarea')).toHaveLength(0)
    expect(wrapper.find('form').exists()).toBe(false)
    expect(wrapper.find('[data-collector-preview-script]').find('img').exists()).toBe(false)
    expect(wrapper.text()).toContain('<img src=x onerror="window.__collectorXss=1">')
    expect((window as unknown as { __collectorXss?: number }).__collectorXss).toBeUndefined()
    expect(command).not.toHaveBeenCalled()
    expect(get).not.toHaveBeenCalled()
  })

  it('escapes hostile business text in every field and keeps the original preview untouched', () => {
    const hostile = '<script>alert(1)</script><b>bold</b>'
    const preview = makePreview({
      pin: 'c'.repeat(64),
      script_path: `production/collectors/${'c'.repeat(64)}/${hostile}`,
      command: `.venv/bin/python -I -m factorlab collect ${'c'.repeat(64)} --note "${hostile}"`,
      script: `print("${hostile}")\n`,
      spec: {
        ...makePreview().spec,
        title: hostile,
        description: hostile,
        provider: hostile,
        table: hostile,
        dependencies: [hostile],
        keys: [hostile],
        time_column: hostile,
      },
    })
    const before = JSON.stringify(preview)
    const wrapper = mountCard(preview)
    expect(wrapper.find('script').exists()).toBe(false)
    expect(wrapper.find('b').exists()).toBe(false)
    expect(wrapper.findAll('img')).toHaveLength(0)
    expect(textOf(wrapper, '[data-collector-preview-pin]')).toContain('c'.repeat(64))
    expect(textOf(wrapper, '[data-collector-preview-path]')).toContain(hostile)
    expect(textOf(wrapper, '[data-collector-preview-command]')).toContain(hostile)
    expect(textOf(wrapper, '[data-collector-preview-deps]')).toContain(hostile)
    expect(textOf(wrapper, '[data-collector-preview-warning]')).not.toContain(hostile)
    expect(wrapper.text()).toContain(hostile)
    expect(JSON.stringify(preview)).toBe(before)
  })

  it('renders null schema fields and empty dependencies as explicit empty values in English', () => {
    setLocale('en')
    const preview = makePreview({
      spec: {
        ...makePreview().spec,
        dependencies: [],
        columns: [{ name: 'day', type: 'TEXT' }],
        keys: [],
        time_column: null,
        expected_rows: null,
      },
      pin: 'd'.repeat(64),
      script_sha256: 'e'.repeat(64),
      script_path: `production/collectors/${'d'.repeat(64)}/collect.py`,
      command: `.venv/bin/python -I -m factorlab collect ${'d'.repeat(64)}`,
    })
    const wrapper = mountCard(preview)
    expect(textOf(wrapper, '[data-collector-preview-pin]')).toContain('d'.repeat(64))
    expect(textOf(wrapper, '[data-collector-preview-sha]')).toContain('e'.repeat(64))
    expect(textOf(wrapper, '[data-collector-preview-time-column]')).toContain('—')
    expect(textOf(wrapper, '[data-collector-preview-expected-rows]')).toContain('—')
    expect(textOf(wrapper, '[data-collector-preview-deps]')).toContain('No third-party dependencies')
    const text = wrapper.text()
    for (const label of ['Collector draft preview', 'Pin', 'Script SHA-256', 'Script path', 'Run command', 'Table schema', 'Expected rows', 'Review the script']) {
      expect(text).toContain(label)
    }
    expect(textOf(wrapper, '[data-collector-preview-warning]')).toContain('trusted local code')
    expect(textOf(wrapper, '[data-collector-preview-warning]')).toContain('non-sandboxed')
    expect(textOf(wrapper, '[data-collector-preview-warning]')).toContain('network')
    expect(textOf(wrapper, '[data-collector-preview-warning]')).toContain('local files')
    expect(textOf(wrapper, '[data-collector-preview-warning]')).toContain('install')
  })
})
