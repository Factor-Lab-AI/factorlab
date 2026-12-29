// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import ProfileList from './ProfileList.vue'
import { command } from '../api'
import { errorMessage } from './team'
import {
  normalizeAgent,
  profileAgentIssue,
  type AgentChannelLike,
} from './agent-logic'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => vi.resetAllMocks())

const DEFAULT_MODEL = '@agent-default'

function channel(models: Array<{ id: string; efforts?: string[] }>): AgentChannelLike {
  return {
    provider: 'CODEX',
    name: 'Codex',
    mode: 'cli',
    installed: true,
    models,
    revision: 'rev-1',
    agent: normalizeAgent({
      command: 'codex',
      orca_id: 'codex',
      adapter: 'orca',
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

it('test_final_error_message_translates_new_channel_codes', () => {
  expect(errorMessage(new Error('CHANNEL_ADAPTER_REQUIRED'))).toBe(
    '未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）',
  )
  expect(errorMessage('CHANNEL_CATALOG_INVALID: /private/host')).toBe(
    '宿主同步目录无效（CHANNEL_CATALOG_INVALID）',
  )
  expect(errorMessage('未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）')).toBe(
    '未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）',
  )
  expect(errorMessage(new Error('保存失败'))).toBe('保存失败')
  expect(errorMessage('')).toBe('请求失败')
})

it('test_final_profile_issue_detects_removed_model_and_effort', () => {
  const active = channel([{ id: 'm1', efforts: ['high'] }])
  expect(
    profileAgentIssue(
      { mode: 'cli', provider: 'CODEX', model: 'm1', effort: 'high' },
      [active],
    ),
  ).toBe('')
  expect(
    profileAgentIssue(
      { mode: 'cli', provider: 'CODEX', model: 'removed', effort: '' },
      [active],
    ),
  ).not.toBe('')
  expect(
    profileAgentIssue(
      { mode: 'cli', provider: 'CODEX', model: 'm1', effort: 'low' },
      [active],
    ),
  ).not.toBe('')

  const defaultOnly = channel([{ id: DEFAULT_MODEL, efforts: [] }])
  expect(
    profileAgentIssue(
      { mode: 'cli', provider: 'CODEX', model: DEFAULT_MODEL, effort: '' },
      [defaultOnly],
    ),
  ).toBe('')
  expect(
    profileAgentIssue(
      { mode: 'cli', provider: 'CODEX', model: DEFAULT_MODEL, effort: 'high' },
      [defaultOnly],
    ),
  ).not.toBe('')
})

it('test_final_profile_list_translates_raw_channel_error', async () => {
  const profiles = [
    {
      id: 'abcdefghijklmnop',
      name: 'CLI 本机',
      model: 'm1',
      mode: 'cli',
      provider: 'CODEX',
      effort: 'high',
    },
  ]
  const channels = [channel([{ id: 'm1', efforts: ['high'] }])]
  vi.mocked(command).mockRejectedValueOnce(new Error('CHANNEL_ADAPTER_REQUIRED'))
  const wrapper = mount(ProfileList, { props: { profiles, channels } })
  const check = wrapper
    .findAll('button')
    .find((item) => item.text().trim() === '静态检查')!
  await check.trigger('click')
  await flushPromises()
  expect(wrapper.find('[role="alert"]').text()).toContain(
    '未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）',
  )
  wrapper.unmount()
})
