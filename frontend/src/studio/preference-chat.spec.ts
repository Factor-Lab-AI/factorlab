// @vitest-environment jsdom
import { expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { createChatPreferenceController, preferenceErrorPair } from './preference-chat'
import type { ModelChoice, ModelOption } from '../production/types'

const CHOICE: ModelChoice = {
  provider: 'CODEX', mode: 'cli', model: 'gpt-a', effort: 'high', revision: 'rev-codex', local: false,
}
const OTHER: ModelChoice = {
  provider: 'LAB', mode: 'compatible', model: 'unit', effort: '', revision: 'rev-lab', local: false,
}

it('maps preference save errors to bilingual pairs without exposing raw details', () => {
  for (const code of ['STALE_PREFERENCE', 'PREFERENCE_CONFLICT', 'PREFERENCE_CORRUPT',
    'PREFERENCE_UNAVAILABLE', 'PREFERENCE_INVALID']) {
    const pair = preferenceErrorPair(Object.assign(new Error('x'), { code }))
    expect(pair[0].length).toBeGreaterThan(0)
    expect(pair[1].length).toBeGreaterThan(0)
    expect(pair[0] + pair[1]).not.toContain('PRIVATE_SENTINEL')
  }
  expect(preferenceErrorPair(new Error('unknown'))[0]).toContain('偏好未保存')
  expect(preferenceErrorPair({ code: 7 })[0]).toContain('偏好未保存')
  expect(preferenceErrorPair(null)[0]).toContain('偏好未保存')
})

it('requires a new choice when a saved preference cannot be read or its version is unsupported', () => {
  const ctrl = createChatPreferenceController('L3', {load: vi.fn(), put: vi.fn()})
  for (const response of [null, {schema:42, chat:{}}, {schema:1, project_id:'p', revision:'r', chat:{L3:{}}}]) {
    const fallback=vi.fn(()=>OTHER)
    expect(ctrl.apply(response,[],fallback).choice).toBeNull()
    expect(ctrl.resolveCurrent([],fallback).choice).toBeNull()
    expect(fallback).not.toHaveBeenCalled()
    expect(ctrl.notice.value?.[0]).toContain('无法读取')
  }
  ctrl.dispose()
})

it('controller resolves stored choices, marks stale, resets and delegates explicit picks', async () => {
  const put = vi.fn(async () => ({ ok: true, id: 'v1' }))
  const load = vi.fn(async () => null)
  const controller = createChatPreferenceController('L2', { load, put })
  const option: ModelOption = {
    key: 'CODEX::gpt-a', provider: 'CODEX', mode: 'cli', model: 'gpt-a', effort: 'high',
    revision: 'rev-codex', local: false, channelName: 'Codex', efforts: ['low', 'high'],
    available: true, issue: '', isDefault: true, preferred: false,
  }
  const snapshot = {
    schema: 1,
    project_id: 'a1'.repeat(16),
    revision: 'r'.repeat(64),
    chat: { L1: null, L2: { id: 'v-old', value: CHOICE }, L3: null, L4: null, L5: null },
    history: { chat: { L1: [], L2: [], L3: [], L4: [], L5: [] } },
  }
  const valid = controller.apply(snapshot, [option], () => OTHER)
  expect(valid.status).toBe('valid')
  expect(valid.choice).toEqual(CHOICE)
  expect(controller.notice.value).toBeNull()
  // Invalid stored choice becomes stale without falling back to the default.
  const stale = controller.apply(snapshot, [{ ...option, available: false }], () => OTHER)
  expect(stale.status).toBe('stale')
  expect(stale.choice).toBeNull()
  expect(controller.notice.value?.[0]).toContain('已失效')
  controller.markStale()
  expect(controller.notice.value?.[0]).toContain('已失效')
  const resolved = controller.resolveCurrent([option], () => OTHER)
  expect(resolved.status).toBe('valid')
  // Explicit pick reaches the saver and reports a save error.
  put.mockRejectedValueOnce(new Error('denied'))
  controller.pick(CHOICE)
  await flushPromises()
  await flushPromises()
  expect(put).toHaveBeenCalledWith('chat', expect.objectContaining({ layer: 'L2' }), expect.any(String))
  expect(controller.saveError.value?.[0]).toContain('偏好未保存')
  controller.reset()
  expect(controller.stored.value).toBeNull()
  expect(controller.notice.value).toBeNull()
  expect(controller.saveError.value).toBeNull()
  expect(controller.resolveCurrent([], () => null).status).toBe('none')
  controller.dispose()
  controller.pick(OTHER)
  expect(put).toHaveBeenCalledTimes(1)
  expect(controller.apply(snapshot, [option], () => OTHER).status).toBe('none')
})
