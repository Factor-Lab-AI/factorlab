// @vitest-environment jsdom
// Coverage-only supplement (not a TDD cycle): exercises SourceLibrary.vue's
// uuid() fallback branch (used when crypto.randomUUID is unavailable), which
// the retained SourceLibrary.spec.ts does not reach since jsdom provides
// crypto.randomUUID in this test environment. No behavior change; this file
// never modifies the retained spec and is not driven through tools/tdd.py.
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent, nextTick } from 'vue'
import SourceLibrary from './SourceLibrary.vue'
import { command, get } from '../api'
import { setLocale } from '../studio/i18n'
import type { SavedSource } from './types'
import type { LegacyCollectorPreview } from './collector-types'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn() }))
enableAutoUnmount(afterEach)

const PIN_A = 'a'.repeat(64)
const PIN_B = 'b'.repeat(64)
const SHA = 'c'.repeat(64)
const SHA_B = 'd'.repeat(64)
const DRAFT = 'e'.repeat(64)
const REVISION = 5
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
const LEGACY_PATH = `/api/studio/production/sources/${PIN_A}`

const LEGACY_REF: SavedSource = {
  source_id: PIN_A,
  script_sha256: SHA,
  collected: false,
  spec: { provider: 'yfinance', symbol: 'QQQ', interval: '1d', days: 10, unit: 'calendar' },
}

function makeLegacyPreview(): LegacyCollectorPreview {
  return {
    kind: 'collector',
    draft_id: DRAFT,
    revision: 7,
    legacy_pin: PIN_A,
    pin: PIN_B,
    spec: {
      version: 1, provider: 'yfinance', title: 'Legacy QQQ quotes', description: 'desc',
      dependencies: [], table: 'qqq_daily', columns: [{ name: 'day', type: 'TEXT' }],
      keys: ['day'], time_column: 'day', expected_rows: 10,
    },
    script: 'def collect():\n    return []\n',
    script_sha256: SHA_B,
    script_path: `production/collectors/${PIN_B}/collect.py`,
    command: `.venv/bin/python -I -m factorlab collect ${PIN_B}`,
  }
}

async function settle() {
  await flushPromises()
  await nextTick()
  await flushPromises()
}

async function mountLibrary() {
  const Stub = defineComponent({ template: '<div data-stub></div>' })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/data', component: Stub }, { path: '/', component: Stub }],
  })
  await router.push('/data')
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const wrapper = mount(SourceLibrary, {
    props: { sources: [LEGACY_REF], runId: 'run-1', revision: REVISION },
    attachTo: document.body,
    global: { plugins: [router, [VueQueryPlugin, { queryClient: client }] as never] },
  })
  await settle()
  return { wrapper }
}

beforeEach(() => {
  setLocale('zh-CN')
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    if (path === LEGACY_PATH) return { ...LEGACY_REF, script: 'def collect():\n    return []\n', collector: null } as never
    throw new Error('unexpected GET ' + path)
  })
  vi.mocked(command).mockReset().mockRejectedValue(new Error('unexpected command'))
  // randomUUID lives on the jsdom Crypto prototype, so plain `delete crypto.randomUUID`
  // leaves it inherited; shadow it with an own property to force the manual uuid() fallback.
  Object.defineProperty(crypto, 'randomUUID', { value: undefined, configurable: true })
})

afterEach(() => {
  setLocale('zh-CN')
  delete (crypto as { randomUUID?: unknown }).randomUUID
})

it('still produces a well-formed command id when crypto.randomUUID is unavailable', async () => {
  const { wrapper } = await mountLibrary()
  await wrapper.get('[data-saved-source]').trigger('click')
  await settle()
  vi.mocked(command).mockResolvedValueOnce({
    ok: true, status: 'collector_ready', answer: 'COLLECTOR_READY', preview: makeLegacyPreview(),
  } as never)
  await wrapper.get('[data-transfer-preview]').trigger('click')
  await settle()
  const previewCall = vi.mocked(command).mock.calls[0]
  expect(previewCall[2]).toEqual({ run_id: 'run-1', revision: REVISION, pin: PIN_A })
  expect(String(previewCall[3])).toMatch(UUID)
})
