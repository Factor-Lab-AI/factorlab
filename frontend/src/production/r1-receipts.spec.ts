// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { get } from '../api'
import CollectorPanel from './CollectorPanel.vue'
import { parseCollectorSummary, parseLegacySourceDetail } from './collectors'
import receipts from './fixtures/r1-receipts.json'
import seniorList from './fixtures/r1-senior-collectors.json'
import type { SavedSource } from './types'

vi.mock('../api', () => ({ get: vi.fn() }))
enableAutoUnmount(afterEach)

it('opens a successful CLI collection in the real collector panel', async () => {
  const { saved, running, collected, failed, cli, rows } = receipts
  const pin = cli.pin
  expect(collected.detail.last_attempt?.error_code).toBeNull()
  expect(collected.detail.latest).toEqual(cli.latest)
  let current: typeof saved | typeof running | typeof collected | typeof failed = collected
  vi.mocked(get).mockImplementation(async path => {
    if (path.endsWith('/collectors')) return current.list as never
    if (path.endsWith(pin)) return current.detail as never
    if (path.includes('/rows?')) return rows as never
    throw new Error('Unexpected GET: ' + path)
  })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/data', component: CollectorPanel }],
  })
  await router.push('/data')
  const wrapper = mount(CollectorPanel, { global: { plugins: [router] } })
  await flushPromises()
  expect(wrapper.find('[data-collector-item]').exists()).toBe(true)
  await wrapper.get('[data-collector-open]').trigger('click')
  await flushPromises()
  const detail = wrapper.get('[data-collector-detail]')
  expect(detail.get('[data-collector-script]').text()).toBe(collected.detail.script.trim())
  expect(detail.get('[data-collector-attempt]').text()).toContain('成功')
  expect(detail.get('[data-collector-attempt] time').text()).toBe(collected.detail.last_attempt?.at)
  expect(detail.find('[data-collector-attempt-hint]').exists()).toBe(false)

  for (const [receipt, label] of [[running, '运行中'], [failed, '失败'], [saved, '暂无运行记录']] as const) {
    current = receipt
    await wrapper.get('[data-collector-refresh]').trigger('click')
    await wrapper.get('[data-collector-detail-refresh]').trigger('click')
    await flushPromises()
    expect(detail.get('[data-collector-attempt]').text()).toContain(label)
    expect(detail.find('[data-collector-latest]').exists()).toBe(receipt.detail.latest !== null)
    expect(detail.find('[data-collector-attempt-hint]').exists()).toBe(receipt === failed)
  }
})

it('accepts the installed Studio list and the same real projection in a legacy mapping', () => {
  const summary = seniorList.collectors[0]
  expect(parseCollectorSummary(summary)).toEqual(summary)
  const ref: SavedSource = {
    source_id: '1'.repeat(64), script_sha256: '2'.repeat(64), collected: false,
    spec: { provider: 'yfinance', symbol: 'QQQ', interval: '1d', days: 10, unit: 'sessions' },
  }
  expect(parseLegacySourceDetail({ ...ref, script: '# synthetic', collector: summary }, ref)?.collector).toEqual(summary)
})

it('requires an explicit null for a non-failed attempt and a controlled code for a failure', () => {
  const summary = receipts.collected.list.collectors[0]
  const attempt = summary.last_attempt!
  for (const error_code of [undefined, '', 1, {}, 'SECRET_UPSTREAM_CODE', 'COLLECTION_FAILED']) {
    expect(parseCollectorSummary({ ...summary, last_attempt: { ...attempt, error_code } })).toBeNull()
  }
  const failure = receipts.failed.list.collectors[0]
  for (const error_code of [null, 'SECRET_UPSTREAM_CODE']) {
    expect(parseCollectorSummary({ ...failure, last_attempt: { ...failure.last_attempt, error_code } })).toBeNull()
  }
  expect(parseCollectorSummary({ ...summary, last_attempt: { ...attempt, at: '' } })).toBeNull()
  expect(parseCollectorSummary({ ...summary, last_attempt: { ...attempt, status: 'unknown' } })).toBeNull()
})
