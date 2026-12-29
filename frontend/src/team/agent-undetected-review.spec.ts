// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import AgentSettings from './AgentSettings.vue'
import { command, get } from '../api'
import { normalizeAgent } from './agent-logic'
import type { Channel } from './settings-logic'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => vi.resetAllMocks())

const DEFAULT_MODEL = '@agent-default'

function missingRow(
  provider: string,
  name: string,
  agentOverrides: Record<string, unknown>,
  channelOverrides: Record<string, unknown> = {},
): Channel {
  return {
    provider,
    name,
    mode: 'cli',
    installed: false,
    auth: 'unknown',
    models: [],
    revision: 'r',
    description: '',
    ...channelOverrides,
    agent: normalizeAgent({
      command: provider.toLowerCase(),
      orca_id: provider.toLowerCase(),
      adapter: 'unbound',
      source: 'missing',
      catalog: 'orca',
      supported: true,
      enabled: true,
      preferred: false,
      is_default: false,
      model: '',
      effort: '',
      stale: false,
      config_revision: 'cfg-1',
      calls_enabled: false,
      ...agentOverrides,
    })!,
  }
}

async function open(channels: Channel[]) {
  vi.mocked(get).mockResolvedValue(channels as never)
  vi.mocked(command).mockResolvedValue({ ok: true, id: 'cfg-2' } as never)
  const wrapper = mount(AgentSettings, {
    global: {
      plugins: [[VueQueryPlugin, { queryClient: new QueryClient() }]],
    },
  })
  await flushPromises()
  return wrapper
}

it('test_undetected_rows_expose_readonly_candidates_and_default_line', async () => {
  const defaultOnly = missingRow(
    'MIMO',
    'MiMo Code',
    {
      command: 'mimo',
      orca_id: 'mimo-code',
      adapter: 'orca',
      catalog: 'default',
    },
    { models: [{ id: DEFAULT_MODEL, efforts: [] }] },
  )
  const named = missingRow(
    'CURSOR',
    'Cursor',
    {
      command: 'cursor-agent',
      orca_id: 'cursor',
      catalog: 'orca',
      source: 'missing',
    },
    {
      models: [
        { id: 'anthropic/claude-sonnet-4:latest[1m]', efforts: ['high'] },
        { id: 'cursor-small', efforts: [] },
        { id: 'openai/gpt-5:fast', efforts: ['low', 'high'] },
      ],
    },
  )
  const wrapper = await open([defaultOnly, named])
  await wrapper.get('button[aria-label="切换未检测到的智能体"]').trigger('click')
  const undetected = wrapper.get('.agent-undetected')
  expect(undetected.text()).toContain('MiMo Code')
  expect(undetected.text()).toContain('Cursor')
  expect(undetected.text()).toContain('未安装')
  expect(undetected.text()).not.toContain(DEFAULT_MODEL)

  const mimoRow = undetected.get('[data-provider="MIMO"]')
  expect(mimoRow.text()).toContain('命令位置')
  const mimoToggle = mimoRow.get('button[aria-label="展开 MiMo Code 候选"]')
  expect(mimoToggle.attributes('aria-expanded')).toBe('false')
  await mimoToggle.trigger('click')
  const mimoCandidates = mimoRow.get('.undetected-candidates')
  expect(mimoCandidates.text()).toContain('跟随智能体默认，实际模型未知')
  expect(mimoCandidates.text()).not.toContain(DEFAULT_MODEL)
  expect(mimoCandidates.findAll('.model-chip')).toHaveLength(0)
  expect(mimoCandidates.find('select').exists()).toBe(false)
  expect(mimoCandidates.find('input').exists()).toBe(false)
  expect(mimoCandidates.find('button').exists()).toBe(false)
  expect(
    mimoRow.get('button[aria-label="收起 MiMo Code 候选"]').attributes('aria-expanded'),
  ).toBe('true')
  await mimoRow.get('button[aria-label="收起 MiMo Code 候选"]').trigger('click')
  expect(mimoRow.find('.undetected-candidates').exists()).toBe(false)

  const cursorRow = undetected.get('[data-provider="CURSOR"]')
  const cursorToggle = cursorRow.get('button[aria-label="展开 Cursor 候选"]')
  await cursorToggle.trigger('click')
  const cursorCandidates = cursorRow.get('.undetected-candidates')
  expect(cursorCandidates.text()).toContain('模型候选 · 共 3 个')
  expect(cursorCandidates.findAll('.model-chip')).toHaveLength(3)
  expect(cursorCandidates.text()).toContain('anthropic/claude-sonnet-4:latest[1m]')
  expect(cursorCandidates.text()).toContain('cursor-small')
  expect(cursorCandidates.find('select').exists()).toBe(false)
  expect(cursorCandidates.find('input').exists()).toBe(false)
  expect(cursorCandidates.find('button').exists()).toBe(false)
  expect(cursorRow.text()).toContain('FACTORLAB_AGENT_PATH')
  expect(cursorRow.text()).toContain('安装后把')

  const defaultValues = wrapper
    .get('select[aria-label="默认智能体"]')
    .findAll('option')
    .map((item) => item.attributes('value'))
  expect(defaultValues).not.toContain('MIMO')
  expect(defaultValues).not.toContain('CURSOR')
  expect(wrapper.find('select[aria-label="Cursor 默认模型"]').exists()).toBe(false)
  expect(wrapper.find('button[aria-label="保存 Cursor 默认模型"]').exists()).toBe(false)
  expect(wrapper.find('button[aria-label="保存 MiMo Code 默认模型"]').exists()).toBe(false)
  expect(command).not.toHaveBeenCalled()

  const search = wrapper.get('input[aria-label="搜索智能体"]')
  await search.setValue('mimo-code')
  expect(wrapper.get('.agent-undetected').text()).toContain('MiMo Code')
  expect(wrapper.get('.agent-undetected').text()).not.toContain('Cursor')
  expect(wrapper.get('.agent-detected').text()).not.toContain('MiMo Code')
  wrapper.unmount()
})
