// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import SourceLibrary from './SourceLibrary.vue'
import type { SavedSource } from './types'
import wire from './fixtures/r1-legacy-refresh.json'

enableAutoUnmount(afterEach)
afterEach(() => vi.unstubAllGlobals())
const runId = wire.legacy_meta.run_id
const source = wire.legacy_meta.sources[0] as SavedSource
const privateText = 'private transport details'
const json = (value: unknown) => new Response(JSON.stringify(value))

async function setup() {
  const commands: { action: string; command_id: string }[] = []
  const state = { detail: wire.legacy_before as unknown, disconnect: false, disconnectPreview: false, reads: 0, receipt: Promise.resolve(wire.transfer_saved) }
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    if (path === '/api/session') return json({ csrf_token: 'synthetic' })
    if (path.endsWith(source.source_id)) {
      state.reads++
      return json(await state.detail)
    }
    const body = JSON.parse(String(init?.body))
    commands.push(body)
    if (body.action === 'preview_transfer_source') {
      if (state.disconnectPreview) throw new TypeError(privateText)
      return json(wire.transfer_ready)
    }
    if (state.disconnect) throw new TypeError(privateText)
    return json(await state.receipt)
  }))
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/data', component: SourceLibrary }] })
  await router.push('/data?source=' + source.source_id)
  const queryClient = new QueryClient()
  const wrapper = mount(SourceLibrary, {
    props: { sources: [source], runId, revision: wire.legacy_meta.revision },
    global: { plugins: [router, [VueQueryPlugin, { queryClient }] as never] },
  })
  await vi.waitFor(() => expect(wrapper.find('[data-transfer-preview]').exists()).toBe(true))
  return { wrapper, state, commands, queryClient }
}

it('replaces the transfer receipt with the collected HTTP projection on reopen', async () => {
  const { wrapper, state } = await setup()
  await wrapper.get('[data-transfer-preview]').trigger('click')
  await vi.waitFor(() => expect(wrapper.find('[data-transfer-confirm-button]').exists()).toBe(true))
  await wrapper.get('[data-transfer-confirm-button]').trigger('click')
  await vi.waitFor(() => expect(wrapper.get('[data-legacy-collector] [data-collector-collected]').text()).toBe('未采集'))
  state.detail = wire.legacy_collected
  await wrapper.get('[data-saved-source]').trigger('click')
  await wrapper.get('[data-saved-source]').trigger('click')
  await vi.waitFor(() => expect(state.reads).toBe(2))
  await vi.waitFor(() => expect(wrapper.get('[data-legacy-collector] [data-collector-collected]').text()).toBe('已采集'))
  expect(wrapper.get('[data-collector-latest]').text()).toContain(String(wire.legacy_collected.collector.latest.row_count))
  state.detail = wire.legacy_before
  await wrapper.setProps({ runId: 'other-run' })
  await vi.waitFor(() => expect(wrapper.find('[data-transfer-preview]').exists()).toBe(true))
  expect(wrapper.find('[data-legacy-collector]').exists()).toBe(false)
})

it('reports a disconnected transfer as unknown and retries manually with the same command ID', async () => {
  const { wrapper, state, commands } = await setup()
  state.disconnectPreview = true
  await wrapper.get('[data-transfer-preview]').trigger('click')
  await vi.waitFor(() => expect(wrapper.get('[data-transfer-error]').text()).toContain('PRODUCTION_UNKNOWN'))
  expect(commands).toHaveLength(1)
  expect(wrapper.text()).not.toContain(privateText)
  state.disconnectPreview = false
  await wrapper.get('[data-transfer-preview]').trigger('click')
  await vi.waitFor(() => expect(wrapper.find('[data-transfer-confirm-button]').exists()).toBe(true))
  expect(commands[1].command_id).toBe(commands[0].command_id)

  state.disconnect = true
  await wrapper.get('[data-transfer-confirm-button]').trigger('click')
  await vi.waitFor(() => expect(wrapper.get('[data-transfer-error]').text()).toContain('请先核对来源记录'))
  expect(wrapper.get('[data-transfer-error]').text()).not.toContain('PRODUCTION_UNAVAILABLE')
  expect(wrapper.text()).not.toContain(privateText)
  await wrapper.get('[data-transfer-check]').trigger('click')
  await vi.waitFor(() => expect(state.reads).toBe(2))
  expect(commands).toHaveLength(3)

  state.disconnect = false
  await wrapper.get('[data-transfer-confirm-button]').trigger('click')
  await vi.waitFor(() => expect(wrapper.find('[data-legacy-collector]').exists()).toBe(true))
  expect(commands).toHaveLength(4)
  expect(commands[3].command_id).toBe(commands[2].command_id)
})

it('replaces an in-flight read when the source is closed and reopened', async () => {
  const { wrapper, state, queryClient } = await setup()
  let finishOld!: (value: unknown) => void
  state.detail = new Promise(resolve => { finishOld = resolve })
  const oldRead = queryClient.invalidateQueries({ queryKey: ['source-definition', runId, source.source_id] })
  await vi.waitFor(() => expect(state.reads).toBe(2))
  await wrapper.get('[data-saved-source]').trigger('click')
  state.detail = wire.legacy_collected
  await wrapper.get('[data-saved-source]').trigger('click')
  try {
    await vi.waitFor(() => expect(state.reads).toBe(3))
    await vi.waitFor(() => expect(wrapper.get('[data-legacy-collector] [data-collector-collected]').text()).toBe('已采集'))
  } finally {
    finishOld(wire.legacy_before)
    await oldRead
  }
  expect(wrapper.get('[data-legacy-collector] [data-collector-collected]').text()).toBe('已采集')
})


it('does not overwrite a collected GET with a later transfer receipt', async () => {
  const { wrapper, state, commands, queryClient } = await setup()
  let finish!: (value: typeof wire.transfer_saved) => void
  state.receipt = new Promise(resolve => { finish = resolve })
  await wrapper.get('[data-transfer-preview]').trigger('click')
  await vi.waitFor(() => expect(wrapper.find('[data-transfer-confirm-button]').exists()).toBe(true))
  await wrapper.get('[data-transfer-confirm-button]').trigger('click')
  await vi.waitFor(() => expect(commands).toHaveLength(2))
  state.detail = wire.legacy_collected
  await queryClient.invalidateQueries({ queryKey: ['source-definition', runId, source.source_id] })
  expect(wrapper.get('[data-legacy-collector] [data-collector-collected]').text()).toBe('已采集')
  finish(wire.transfer_saved)
  await new Promise(resolve => setTimeout(resolve, 30))
  expect(wrapper.get('[data-legacy-collector] [data-collector-collected]').text()).toBe('已采集')
})
