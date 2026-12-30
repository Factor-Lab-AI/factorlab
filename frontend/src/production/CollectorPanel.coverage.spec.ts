// @vitest-environment jsdom
// Coverage-only supplement (not a TDD cycle): exercises CollectorPanel.vue's
// updateQuery array-value normalization branch, which the retained
// CollectorPanel.spec.ts does not reach (every route query value there is a
// plain string). No behavior change; this file never modifies the retained
// spec and is not driven through tools/tdd.py.
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent, nextTick } from 'vue'
import { command, get } from '../api'
import { setLocale } from '../studio/i18n'
import CollectorPanel from './CollectorPanel.vue'
import type { CollectorSummary } from './collector-types'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn() }))
enableAutoUnmount(afterEach)

const PIN_A = 'a'.repeat(64)

function makeSummary(): CollectorSummary {
  return {
    pin: PIN_A,
    spec: {
      version: 1, provider: 'vendor-feed', title: 'Daily quotes',
      description: 'desc', dependencies: [], table: 'daily_quotes',
      columns: [{ name: 'day', type: 'TEXT' }], keys: ['day'], time_column: 'day', expected_rows: 1,
    },
    script_sha256: 'c'.repeat(64),
    script_path: `production/collectors/${PIN_A}/collect.py`,
    collected: false, status: 'saved', last_attempt: null, latest: null,
    command: `.venv/bin/python -I -m factorlab collect ${PIN_A}`,
  }
}

async function settle() {
  await flushPromises()
  await nextTick()
  await flushPromises()
}

beforeEach(() => {
  setLocale('zh-CN')
  vi.mocked(get).mockReset()
  vi.mocked(command).mockReset()
})

afterEach(() => {
  setLocale('zh-CN')
})

it('keeps non-collector string-array query values when opening and closing a collector detail', async () => {
  vi.mocked(get).mockResolvedValue({ collectors: [makeSummary()] } as never)
  const Stub = defineComponent({ template: '<div data-stub></div>' })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/data', component: Stub }, { path: '/', component: Stub }],
  })
  // vue-router normalizes a repeated query key into a string[]; this exercises
  // the `Array.isArray(value)` branch of updateQuery's normalization loop.
  await router.push('/data?tag=a&tag=b')
  const wrapper = mount(CollectorPanel, { attachTo: document.body, global: { plugins: [router] } })
  await settle()

  expect(router.currentRoute.value.query.tag).toEqual(['a', 'b'])
  const item = wrapper.get('[data-collector-item]')
  await item.trigger('click')
  await settle()
  expect(router.currentRoute.value.query.tag).toEqual(['a', 'b'])
  expect(router.currentRoute.value.query.collector).toBe(PIN_A)

  await wrapper.get('[data-collector-open]').trigger('click')
  await settle()
  expect(router.currentRoute.value.query.tag).toEqual(['a', 'b'])
  expect(router.currentRoute.value.query.collector).toBeUndefined()
  expect(command).not.toHaveBeenCalled()
})
