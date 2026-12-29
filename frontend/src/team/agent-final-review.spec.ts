// regression: stale revision requires both non-empty values
// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import AgentSettings from './AgentSettings.vue'
import { command, get } from '../api'
import { registrationIssue } from './team'
import { normalizeAgent, profileAgentIssue, REVISION_STALE_TEXT, type AgentChannelLike } from './agent-logic'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => vi.resetAllMocks())

function channel(overrides: Record<string, unknown> = {}) {
  return {
    provider: 'CODEX',
    name: 'Codex',
    mode: 'cli',
    installed: true,
    models: [{ id: 'gpt-5', efforts: ['high'] }],
    revision: 'r-new',
    ...overrides,
    agent: normalizeAgent({
      command: 'codex',
      orca_id: 'codex',
      adapter: 'unbound',
      source: 'host',
      catalog: 'orca',
      supported: true,
      enabled: true,
      preferred: false,
      is_default: true,
      model: '',
      effort: '',
      stale: false,
      config_revision: 'cfg-1',
      calls_enabled: false,
    }),
  }
}

function profile(revision: string | undefined = 'r-old') {
  return {
    id: 'p1',
    name: '模型一',
    model: 'gpt-5',
    mode: 'cli',
    provider: 'CODEX',
    effort: 'high',
    revision,
  }
}

it('test_final_review_registration_issue_requires_both_revisions', () => {
  const current = channel() as unknown as AgentChannelLike & { provider: string; revision: string }
  expect(registrationIssue(profile('r-old'), [current])).toBe(REVISION_STALE_TEXT)
  expect(registrationIssue(profile('r-new'), [current])).toBe('')
  expect(registrationIssue({ ...profile(), revision: undefined }, [current])).toBe('')
  expect(registrationIssue(profile(''), [current])).toBe('')
  expect(
    registrationIssue(profile('r-old'), [{ ...current, revision: '' }] as never),
  ).toBe('')
  expect(
    registrationIssue(profile('r-old'), [{ ...current, revision: '   ' }] as never),
  ).toBe('')
  expect(
    registrationIssue(profile(' r-new '), [{ ...current, revision: 'r-new' }] as never),
  ).toBe('')
  expect(
    registrationIssue(profile('r-old'), [{ ...current, provider: 'OTHER' }] as never),
  ).toBe('通道未登记')
  const legacyNoMode = {
    provider: 'CODEX',
    name: 'Codex',
    installed: true,
    models: [{ id: 'gpt-5', efforts: ['high'] }],
    revision: 'r-new',
    agent: current.agent,
  }
  expect(
    profileAgentIssue(
      { mode: 'cli', provider: 'CODEX', model: 'removed', effort: '', revision: 'r-new' },
      [legacyNoMode as never],
    ),
  ).toBe('模型不在当前目录中')
})

it('test_final_review_unbound_chip_uses_informational_tone', async () => {
  vi.mocked(get).mockResolvedValue([channel()] as never)
  vi.mocked(command).mockResolvedValue({ ok: true, id: 'cfg-2' } as never)
  const wrapper = mount(AgentSettings, {
    global: {
      plugins: [[VueQueryPlugin, { queryClient: new QueryClient() }]],
    },
  })
  await flushPromises()
  const chip = wrapper.find('.agent-detected .chip.info')
  expect(chip.exists()).toBe(true)
  expect(chip.text()).toContain('需宿主绑定')
  expect(wrapper.get('select[aria-label="默认智能体"]').findAll('option').map((o) => o.attributes('value'))).toEqual([
    '',
    'CODEX',
  ])
  await wrapper.get('button[aria-label="展开 Codex"]').trigger('click')
  expect(wrapper.find('select[aria-label="Codex 默认模型"]').attributes('disabled')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()
})
