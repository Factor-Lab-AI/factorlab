// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { enableAutoUnmount, mount } from '@vue/test-utils'
import { setLocale } from '../studio/i18n'
import CollectorSummaryCard from './CollectorSummaryCard.vue'
import type { CollectorSummary } from './collector-types'

enableAutoUnmount(afterEach)

const PIN = 'a'.repeat(64)
const SHA = 'b'.repeat(64)
const REL = 'c'.repeat(64)

function makeSummary(over: Partial<CollectorSummary> = {}): CollectorSummary {
  return {
    pin: PIN,
    spec: {
      version: 1,
      provider: 'vendor-feed',
      title: 'Daily quotes',
      description: 'Collects daily quotes.',
      dependencies: [],
      table: 'daily_quotes',
      columns: [{ name: 'day', type: 'TEXT' }, { name: 'close', type: 'REAL' }],
      keys: ['day'],
      time_column: 'day',
      expected_rows: 6,
    },
    script_sha256: SHA,
    script_path: `production/collectors/${PIN}/collect.py`,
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
      files: ['collector.sqlite'],
    },
    command: `.venv/bin/python -I -m factorlab collect ${PIN}`,
    ...over,
  }
}

function textOf(wrapper: ReturnType<typeof mount>, selector: string): string {
  const node = wrapper.find(selector)
  expect(node.exists(), selector).toBe(true)
  return node.text()
}

beforeEach(() => setLocale('zh-CN'))

describe('collector summary card collected rule', () => {
  it('treats failed or running summaries with collected true as collected and integrity errors as not collected', () => {
    const failed = mount(CollectorSummaryCard, {
      props: {
        summary: makeSummary({
          status: 'failed',
          collected: true,
          last_attempt: { status: 'error', at: '2025-01-17T09:30:00Z', error_code: 'COLLECTION_FAILED' },
        }),
      },
    })
    expect(textOf(failed, '[data-collector-collected]')).toBe('已采集')
    expect(textOf(failed, '[data-collector-status]')).toBe('上次运行失败')
    expect(textOf(failed, '[data-collector-attempt]')).toContain('COLLECTION_FAILED')
    expect(textOf(failed, '[data-collector-latest]')).toContain('daily_quotes')
    failed.unmount()

    const running = mount(CollectorSummaryCard, {
      props: { summary: makeSummary({ status: 'running', collected: true, last_attempt: null }) },
    })
    expect(textOf(running, '[data-collector-collected]')).toBe('已采集')
    running.unmount()

    const saved = mount(CollectorSummaryCard, {
      props: { summary: makeSummary({ status: 'saved', collected: false, last_attempt: null, latest: null }) },
    })
    expect(textOf(saved, '[data-collector-collected]')).toBe('未采集')
    saved.unmount()

    const integrity = mount(CollectorSummaryCard, {
      props: {
        summary: makeSummary({
          status: 'integrity_error',
          collected: true,
          last_attempt: { status: 'error', at: '2025-01-18T10:00:00Z', error_code: 'ARTIFACT_INTEGRITY' },
        }),
      },
    })
    expect(textOf(integrity, '[data-collector-collected]')).toBe('未采集')
    const notice = textOf(integrity, '[data-collector-integrity]')
    expect(notice).toContain('本次产出物校验失败')
    expect(notice).toContain('ARTIFACT_INTEGRITY')
    expect(notice).toContain('损坏')
    expect(notice).toContain('拒绝读取')
    expect(notice).not.toContain('操作未成功')
    expect(textOf(integrity, '[data-collector-attempt]')).toContain('2025-01-18T10:00:00Z')
  })

  it('shows only controlled error codes and localized hints and switches the labels to English', () => {
    setLocale('en')
    const card = mount(CollectorSummaryCard, {
      props: {
        summary: makeSummary({
          status: 'failed',
          collected: false,
          last_attempt: { status: 'error', at: '2025-01-17T09:30:00Z', error_code: 'RAW_SERVER_TRACE_XYZ' },
        }),
      },
    })
    expect(textOf(card, '[data-collector-collected]')).toBe('Not collected')
    expect(textOf(card, '[data-collector-attempt]')).not.toContain('RAW_SERVER_TRACE_XYZ')
    expect(textOf(card, '[data-collector-attempt]')).toContain('COLLECTION_FAILED')
    expect(textOf(card, '[data-collector-latest]')).toContain('Last valid snapshot')
  })
})
