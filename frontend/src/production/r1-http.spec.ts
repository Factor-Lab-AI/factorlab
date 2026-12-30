// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { defineComponent } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import Catalog from '../Catalog.vue'
import ProductionPage from './ProductionPage.vue'
import CollectorSummaryCard from './CollectorSummaryCard.vue'
import { collectorErrorCode, parseCollectorSummary } from './collectors'
import { setLocale } from '../studio/i18n'
import wire from './fixtures/r1-http.json'
import int64 from './fixtures/r1-int64.json'
import locks from './fixtures/r2-busy-http.json'

enableAutoUnmount(afterEach)
afterEach(() => vi.unstubAllGlobals())
beforeEach(() => setLocale('zh-CN'))

const pin = wire.collector_ready.preview.pin
const legacy = wire.source_ready.preview.source_id
const transferred = wire.transfer_ready.preview.pin
const privateMessage = 'private source /test/internal-output'
const commands: { action: string; payload: Record<string, unknown>; command_id: string }[] = []
type WireError = { code: string; message: string }

function response(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function failure(body: WireError, status: number) {
  return response({ ...body, message: privateMessage }, status)
}

async function mountApp(path = '/data/produce?mode=new') {
  commands.length = 0
  const state = {
    collectorSaved: false,
    legacySaved: false,
    transferred: false,
    collectorError: null as WireError | null,
    transferError: null as WireError | null,
    detailError: null as WireError | null,
    rowsError: null as WireError | null,
    generateError: null as WireError | null,
  }
  function status(error: WireError) {
    return ['STATE_LOCKED', 'COLLECTION_BUSY', 'PRODUCTION_INVALID_DRAFT', 'ARTIFACT_UNAVAILABLE', 'ARTIFACT_INTEGRITY', 'INVALID_REQUEST'].includes(error.code)
      ? 422 : error.code === 'NOT_FOUND' ? 404 : 409
  }
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.body) {
      const request = JSON.parse(String(init.body)) as (typeof commands)[number]
      commands.push(request)
      switch (request.action) {
        case 'generate':
          if (state.generateError) return failure(state.generateError, status(state.generateError))
          return response(String(request.payload.message).includes('yfinance') ? wire.source_ready : wire.collector_ready)
        case 'save_collector':
          if (state.collectorError) return failure(state.collectorError, status(state.collectorError))
          state.collectorSaved = true
          return response(wire.collector_saved)
        case 'save_source':
          state.legacySaved = true
          return response(wire.source_saved)
        case 'preview_transfer_source': return response(wire.transfer_ready)
        case 'transfer_source':
          if (state.transferError) return failure(state.transferError, status(state.transferError))
          state.transferred = true
          return response(wire.transfer_saved)
      }
    }
    const savedMeta = state.legacySaved ? wire.legacy_meta : wire.meta
    if (url === '/api/session') return response({ csrf_token: 'synthetic' })
    if (url === '/api/studio/production') return response({ ...savedMeta, calls_enabled: false })
    if (url === '/api/studio/preferences') return response({ schema: 1, project_id: 'test', revision: 'rev', chat: {} })
    if (url === '/api/studio/channels') return response([])
    if (url === '/api/studio/options') return response({ project: 'Demo', run_id: savedMeta.run_id, framework: '0.1.0', catalog: {}, releases: {}, fills: 0 })
    if (url === '/api/artifacts') return response({ items: [], total: 0 })
    if (url === '/api/studio/collectors') return response({
      collectors: [
        ...(state.collectorSaved ? [wire.collector_saved.collector] : []),
        ...(state.transferred ? [wire.transfer_saved.collector] : []),
      ],
    })
    if (url === '/api/studio/collectors/' + pin) {
      return state.detailError ? failure(state.detailError, status(state.detailError)) : response(wire.collector_detail)
    }
    if (url === '/api/studio/collectors/' + int64.detail.pin) return response(int64.detail)
    if (url.startsWith('/api/studio/collectors/' + int64.detail.pin + '/rows?')) {
      return state.rowsError ? failure(state.rowsError, status(state.rowsError)) : response(int64.rows)
    }
    if (url === '/api/studio/collectors/' + transferred) return response(wire.transferred_detail)
    if (url === '/api/studio/production/sources/' + legacy) {
      return response(state.transferred ? wire.legacy_after : wire.legacy_before)
    }
    if (url === '/api/studio/production/' + savedMeta.current) return response(wire.not_found, 404)
    throw new Error('Unexpected fetch: ' + url)
  })
  vi.stubGlobal('fetch', fetcher)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/data/produce', component: ProductionPage }, { path: '/data', component: Catalog }],
  })
  await router.push(path)
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const wrapper = mount(defineComponent({ template: '<router-view />' }), {
    attachTo: document.body,
    global: { plugins: [router, [VueQueryPlugin, { queryClient }] as never] },
  })
  await settle()
  return { wrapper, router, state, fetcher }
}

async function settle() {
  await flushPromises()
  await new Promise(resolve => setTimeout(resolve, 8))
  await flushPromises()
}

async function generate(wrapper: Awaited<ReturnType<typeof mountApp>>['wrapper'], prompt: string) {
  await wrapper.get('#prompt').setValue(prompt)
  await wrapper.get('.send').trigger('click')
  await settle()
}

it('keeps the collector preview on an actual HTTP conflict and retries only on confirmation', async () => {
  const { wrapper, router, state } = await mountApp()
  await generate(wrapper, '用 Fixture 采集一份行情')
  expect(commands.map(c => c.action)).toEqual(['generate'])
  expect(wrapper.get('[data-collector-preview-script]').text()).toBe(wire.collector_ready.preview.script.trim())
  await wrapper.get('[data-save-collector]').trigger('click')
  expect(commands).toHaveLength(1)
  state.collectorError = wire.conflict
  await wrapper.get('[data-confirm-collector]').trigger('click')
  await settle()
  expect(wrapper.find('.save-dialog [role=alert]').exists()).toBe(true)
  expect(wrapper.get('.save-dialog [role=alert]').text()).toContain('SOURCE_CONFLICT')
  expect(wrapper.text()).not.toContain(privateMessage)
  expect(commands.map(c => c.action)).toEqual(['generate', 'save_collector'])
  state.collectorError = null
  await settle()
  expect(commands).toHaveLength(2)
  await wrapper.get('[data-confirm-collector]').trigger('click')
  await settle()
  expect(commands.map(c => c.action)).toEqual(['generate', 'save_collector', 'save_collector'])
  expect(commands[2].payload).toEqual(commands[1].payload)
  expect(commands[2].command_id).not.toBe(commands[1].command_id)
  expect(router.currentRoute.value.fullPath).toBe('/data?collector=' + pin)
  expect(wrapper.get('[data-collector-detail] [data-collector-script]').text()).toBe(wire.collector_detail.script.trim())
})

it.each([wire.stale, wire.invalid_draft, wire.scope])('handles $code without an automatic save', async error => {
  const { wrapper, state } = await mountApp()
  await generate(wrapper, '用 Fixture 采集一份行情')
  await wrapper.get('[data-save-collector]').trigger('click')
  state.collectorError = error
  await wrapper.get('[data-confirm-collector]').trigger('click')
  await settle()
  const keepsDraft = error.code === 'PRODUCTION_SCOPE'
  expect(wrapper.find('[data-collector-preview]').exists()).toBe(keepsDraft)
  expect(wrapper.find('[data-confirm-collector]').exists()).toBe(keepsDraft)
  const notice = wrapper.get(keepsDraft ? '.save-dialog [role=alert]' : '.page-alert')
  expect(notice.text()).toContain(error.code)
  if (keepsDraft) expect(notice.text()).toContain('刷新')
  expect(wrapper.text()).not.toContain(privateMessage)
  expect(commands.map(c => c.action)).toEqual(['generate', 'save_collector'])
})

it('saves source_ready, previews legacy transfer and shows the real transferred detail after explicit confirmation', async () => {
  const { wrapper, router, state } = await mountApp()
  await generate(wrapper, '我想创建一个新的数据源，用yfinance的接口拉取QQQ近10天的日K线记录')
  await wrapper.get('[data-save-source]').trigger('click')
  expect(commands.map(c => c.action)).toEqual(['generate'])
  await wrapper.get('[data-confirm-source]').trigger('click')
  await settle()
  expect(router.currentRoute.value.fullPath).toBe('/data?source=' + legacy)
  await wrapper.get('[data-transfer-preview]').trigger('click')
  await settle()
  expect(wrapper.get('[data-transfer-script]').text()).toBe(wire.transfer_ready.preview.script.trim())
  expect(commands.map(c => c.action)).toEqual(['generate', 'save_source', 'preview_transfer_source'])
  state.transferError = wire.stale
  await wrapper.get('[data-transfer-confirm-button]').trigger('click')
  await settle()
  expect(wrapper.find('[data-transfer-confirm-button]').exists()).toBe(false)
  expect(wrapper.get('[data-transfer-error]').text()).toContain('STALE_REVISION')
  expect(commands).toHaveLength(4)
  await wrapper.get('[data-transfer-preview]').trigger('click')
  await settle()
  state.transferError = wire.transfer_conflict
  await wrapper.get('[data-transfer-confirm-button]').trigger('click')
  await settle()
  expect(wrapper.get('[data-transfer-error]').text()).toContain('SOURCE_CONFLICT')
  expect(wrapper.text()).not.toContain(privateMessage)
  expect(wrapper.find('[data-transfer-confirm-button]').exists()).toBe(true)
  expect(commands).toHaveLength(6)
  state.transferError = null
  await settle()
  expect(commands).toHaveLength(6)
  await wrapper.get('[data-transfer-confirm-button]').trigger('click')
  await settle()
  expect(commands).toHaveLength(7)
  expect(wrapper.get('[data-legacy-collector]').text()).toContain(transferred)
  await router.push({ query: { source: legacy, collector: transferred } })
  await settle()
  expect(wrapper.get('[data-collector-detail] [data-collector-script]').text()).toBe(wire.transferred_detail.script.trim())
})

it.each([[wire.not_found, 'SOURCE_NOT_FOUND'], [wire.integrity, 'SOURCE_INTEGRITY'], [wire.ARTIFACT_INTEGRITY, 'ARTIFACT_INTEGRITY']] as const)
('clears a previously loaded detail and renders a localized %s error', async (error, code) => {
  const { wrapper, state } = await mountApp('/data?collector=' + pin)
  expect(wrapper.find('[data-collector-script]').exists()).toBe(true)
  state.detailError = error
  await wrapper.get('[data-collector-detail-refresh]').trigger('click')
  await settle()
  expect(wrapper.find('[data-collector-script]').exists()).toBe(false)
  expect(wrapper.get('[data-collector-detail-error]').text()).toContain(code)
  expect(wrapper.text()).not.toContain(privateMessage)
})

it('does not render arbitrary uppercase error text in the attempt summary', () => {
  const summary = parseCollectorSummary(wire.collector_saved.collector)!
  const wrapper = mount(CollectorSummaryCard, { props: { summary: {
    ...summary, status: 'failed', last_attempt: { status: 'failed', at: '2026-01-02T00:00:00Z', error_code: 'PRIVATE_UPSTREAM_DETAIL' },
  } } })
  expect(wrapper.get('[data-collector-attempt]').text()).not.toContain('PRIVATE_UPSTREAM_DETAIL')
})


it('restores the prompt and localizes an unknown collector generation error', async () => {
  const { wrapper, state } = await mountApp()
  const input = '用 Fixture 新建合成采集脚本'
  state.generateError = wire.PRIVATE_TEST_SENTINEL
  await generate(wrapper, input)
  expect(wrapper.get('#prompt').element).toHaveProperty('value', input)
  expect(wrapper.get('.answer.warning').text()).toContain('INVALID_REQUEST')
  expect(wrapper.text()).not.toContain(privateMessage)

  state.generateError = wire.scope
  await wrapper.get('.send').trigger('click')
  await settle()
  expect(wrapper.get('#prompt').element).toHaveProperty('value', input)
  expect(wrapper.findAll('.answer.warning').at(-1)?.text()).toContain('刷新')
  expect(wrapper.text()).not.toContain(privateMessage)
  expect(commands.map(c => c.action)).toEqual(['generate', 'generate'])
})

it.each([[wire.not_found, 'SOURCE_NOT_FOUND'], [wire.integrity, 'SOURCE_INTEGRITY']] as const)
('clears a previously rendered sample on a controlled rows error %s', async (error, code) => {
  const { wrapper, state } = await mountApp('/data?collector=' + int64.detail.pin)
  expect(wrapper.find('[data-collector-rows-table]').exists()).toBe(true)
  state.rowsError = error
  await wrapper.get('[data-collector-detail-refresh]').trigger('click')
  await settle()
  expect(wrapper.find('[data-collector-rows-table]').exists()).toBe(false)
  expect(wrapper.get('[data-collector-rows-error]').text()).toContain(code)
  expect(wrapper.text()).not.toContain(privateMessage)
  expect(commands).toHaveLength(0)
  state.rowsError = null
  await wrapper.get('[data-collector-rows-error] button').trigger('click')
  await settle()
  expect(wrapper.find('[data-collector-rows-table]').exists()).toBe(true)
  expect(wrapper.find('[data-collector-rows-error]').exists()).toBe(false)
})

it('normalizes the captured public errors and keeps controlled internal codes', () => {
  for (const [body, code] of [
    [wire.conflict, 'SOURCE_CONFLICT'],
    [wire.not_found, 'SOURCE_NOT_FOUND'],
    [wire.integrity, 'SOURCE_INTEGRITY'],
    [wire.COLLECTION_BUSY, 'COLLECTION_BUSY'],
    [wire.INVALID_SPEC, 'INVALID_SPEC'],
    [wire.INVALID_SCRIPT, 'INVALID_SPEC'],
    [wire.COLLECTION_FAILED, 'COLLECTION_FAILED'],
    [wire.INVALID_OUTPUT, 'COLLECTION_FAILED'],
    [wire.INCOMPLETE_OUTPUT, 'COLLECTION_FAILED'],
    [wire.ARTIFACT_INTEGRITY, 'ARTIFACT_INTEGRITY'],
    [wire.stale, 'STALE_REVISION'],
    [wire.invalid_draft, 'PRODUCTION_INVALID_DRAFT'],
    [wire.scope, 'PRODUCTION_SCOPE'],
    [wire.PRIVATE_TEST_SENTINEL, 'INVALID_REQUEST'],
  ] as const) {
    expect(collectorErrorCode(body)).toBe(code)
    expect(collectorErrorCode({ code })).toBe(code)
  }
})

function busyResponses(captured: WireError) {
  return [captured, { ...captured, code: 'COLLECTION_BUSY' }]
}

function expectBusy(text: string) {
  expect(text).toContain('COLLECTION_BUSY')
  expect(text).toContain('系统正忙，请稍后重试')
  expect(text).not.toContain('PRODUCTION_UNAVAILABLE')
  expect(text).not.toContain('STATE_LOCKED')
}

it.each(busyResponses(locks['detail-exclusive'].body))('clears detail on HTTP $code and retries only on click', async error => {
  const { wrapper, state, fetcher } = await mountApp('/data?collector=' + pin)
  const reads = () => fetcher.mock.calls.filter(([url]) => url === '/api/studio/collectors/' + pin)
  expect(wrapper.find('[data-collector-script]').exists()).toBe(true)
  state.detailError = error
  await wrapper.get('[data-collector-detail-refresh]').trigger('click')
  await settle()
  expect(wrapper.find('[data-collector-script]').exists()).toBe(false)
  expectBusy(wrapper.get('[data-collector-detail-error]').text())
  expect(wrapper.text()).not.toContain(privateMessage)
  state.detailError = null
  await settle()
  expect(reads()).toHaveLength(2)
  await wrapper.get('[data-collector-detail-retry]').trigger('click')
  await settle()
  expect(reads()).toHaveLength(3)
  expect(wrapper.find('[data-collector-detail-error]').exists()).toBe(false)
  expect(wrapper.get('[data-collector-script]').text()).toBe(wire.collector_detail.script.trim())
  expect(commands).toHaveLength(0)
})

it.each(busyResponses(locks['rows-exclusive'].body))('clears samples on HTTP $code and retries only on click', async error => {
  const { wrapper, state, fetcher } = await mountApp('/data?collector=' + int64.detail.pin)
  const reads = () => fetcher.mock.calls.filter(([url]) => url.includes('/rows?'))
  expect(wrapper.find('[data-collector-rows-table]').exists()).toBe(true)
  state.rowsError = error
  await wrapper.get('[data-collector-detail-refresh]').trigger('click')
  await settle()
  expect(wrapper.find('[data-collector-rows-table]').exists()).toBe(false)
  expect(wrapper.find('[data-collector-script]').exists()).toBe(true)
  expectBusy(wrapper.get('[data-collector-rows-error]').text())
  expect(wrapper.text()).not.toContain(privateMessage)
  state.rowsError = null
  await settle()
  expect(reads()).toHaveLength(2)
  await wrapper.get('[data-collector-rows-error] button').trigger('click')
  await settle()
  expect(reads()).toHaveLength(3)
  expect(reads()[2][0]).toBe(reads()[1][0])
  expect(wrapper.find('[data-collector-rows-error]').exists()).toBe(false)
  expect(wrapper.find('[data-collector-rows-table]').exists()).toBe(true)
  expect(commands).toHaveLength(0)
})

it.each(busyResponses(locks['save-exclusive'].body))('preserves the save draft on HTTP $code until manual confirmation', async error => {
  const { wrapper, router, state } = await mountApp()
  await generate(wrapper, '用 Fixture 采集一份行情')
  await wrapper.get('[data-save-collector]').trigger('click')
  state.collectorError = error
  await wrapper.get('[data-confirm-collector]').trigger('click')
  await settle()
  expectBusy(wrapper.get('.save-dialog [role=alert]').text())
  expect(wrapper.text()).not.toContain(privateMessage)
  expect(wrapper.get('[data-collector-preview-script]').text()).toBe(wire.collector_ready.preview.script.trim())
  state.collectorError = null
  await settle()
  expect(commands.map(c => c.action)).toEqual(['generate', 'save_collector'])
  await wrapper.get('[data-confirm-collector]').trigger('click')
  await settle()
  expect(commands.map(c => c.action)).toEqual(['generate', 'save_collector', 'save_collector'])
  expect(commands[2].payload).toEqual(commands[1].payload)
  expect(commands[2].command_id).not.toBe(commands[1].command_id)
  expect(router.currentRoute.value.fullPath).toBe('/data?collector=' + pin)
})

it.each(busyResponses(locks['transfer-exclusive'].body))('preserves the transfer draft on HTTP $code until manual confirmation', async error => {
  const { wrapper, state } = await mountApp()
  await generate(wrapper, '我想创建一个新的数据源，用yfinance的接口拉取QQQ近10天的日K线记录')
  await wrapper.get('[data-save-source]').trigger('click')
  await wrapper.get('[data-confirm-source]').trigger('click')
  await settle()
  await wrapper.get('[data-transfer-preview]').trigger('click')
  await settle()
  state.transferError = error
  await wrapper.get('[data-transfer-confirm-button]').trigger('click')
  await settle()
  expectBusy(wrapper.get('[data-transfer-error]').text())
  expect(wrapper.text()).not.toContain(privateMessage)
  expect(wrapper.get('[data-transfer-script]').text()).toBe(wire.transfer_ready.preview.script.trim())
  state.transferError = null
  await settle()
  const actions = ['generate', 'save_source', 'preview_transfer_source', 'transfer_source']
  expect(commands.map(c => c.action)).toEqual(actions)
  await wrapper.get('[data-transfer-confirm-button]').trigger('click')
  await settle()
  expect(commands.map(c => c.action)).toEqual([...actions, 'transfer_source'])
  expect(commands[4].payload).toEqual(commands[3].payload)
  expect(commands[4].command_id).not.toBe(commands[3].command_id)
  expect(wrapper.get('[data-legacy-collector]').text()).toContain(transferred)
})
