// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import {
  enableAutoUnmount,
  flushPromises,
  mount,
  type DOMWrapper,
  type VueWrapper,
} from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import Settings from '../Settings.vue'
import { command, get } from '../api'
import { normalizeChannels, type Channel } from './settings-logic'
import type { AgentState } from './agent-logic'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => vi.resetAllMocks())

const rev = (letter: string) => letter.repeat(64)

function makeAgent(overrides: Partial<AgentState> = {}): AgentState {
  return {
    command: 'codex',
    orca_id: '',
    adapter: 'unbound',
    source: 'path',
    catalog: 'merged',
    supported: true,
    enabled: true,
    preferred: false,
    is_default: false,
    model: '',
    effort: '',
    stale: false,
    config_revision: 'cfg-1',
    calls_enabled: false,
    ...overrides,
  }
}

function cliChannel(
  provider: string,
  name: string,
  agentOverrides: Partial<AgentState> = {},
  channelOverrides: Partial<Channel> = {},
): Channel {
  return {
    provider,
    name,
    mode: 'cli',
    installed: true,
    auth: 'ready',
    models: [{ id: 'gpt-6-luna', efforts: ['high', 'low'] }],
    revision: rev('a'),
    description: '',
    ...channelOverrides,
    agent: makeAgent({ command: provider.toLowerCase(), ...agentOverrides }),
  }
}

const localHttp: Channel = {
  provider: 'LOCAL',
  name: '本地 API',
  mode: 'compatible',
  installed: true,
  auth: 'ready',
  models: [{ id: 'qwen', efforts: [] }],
  revision: rev('e'),
  description: '',
}

const localCommand: Channel = {
  provider: 'MYLOCAL',
  name: '本机脚本',
  mode: 'command',
  installed: true,
  auth: 'unknown',
  models: [{ id: 'qwen', efforts: ['low'] }],
  revision: rev('f'),
  description: '',
}

function baseChannels(): Channel[] {
  return [
    cliChannel('CODEX', 'Codex', { is_default: true }),
    cliChannel(
      'CODEBUDDY',
      'CodeBuddy',
      { command: 'codebuddy', catalog: 'builtin' },
      { models: [{ id: 'buddy-1', efforts: ['high'] }], revision: rev('b') },
    ),
    cliChannel(
      'CURSOR',
      'Cursor',
      {
        command: 'cursor-agent',
        supported: false,
        source: 'host',
      },
      {
        models: [{ id: 'cursor-auto', efforts: [] }],
        revision: rev('c'),
        auth: 'unknown',
        description: '仅发现，未验证安全非交互调用，不可用',
      },
    ),
    cliChannel(
      'CLAUDE',
      'Claude Code',
      {
        command: 'claude',
        source: 'missing',
        catalog: 'empty',
        enabled: true,
      },
      {
        installed: false,
        models: [],
        revision: rev('d'),
        auth: 'unknown',
        description: '已发现但未验证安全非交互调用，仅提示不可用',
      },
    ),
    localHttp,
    localCommand,
  ]
}

interface ApiData {
  channels?: unknown
  team?: unknown
  profiles?: unknown
  teams?: unknown
  templates?: unknown
}

async function settle() {
  await flushPromises()
  await flushPromises()
  await flushPromises()
}

function mountSettings() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  })
  return mount(Settings, {
    global: {
      plugins: [[VueQueryPlugin, { queryClient: client }]],
      stubs: { RouterLink: true },
    },
  })
}

async function open(data: ApiData = {}) {
  const resolved: ApiData = {
    channels: [],
    team: {},
    profiles: [],
    teams: [],
    templates: [],
    ...data,
  }
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return resolved.channels
    if (path === '/api/studio/team') return resolved.team
    if (path === '/api/studio/profiles') return resolved.profiles
    if (path === '/api/studio/teams') return resolved.teams
    if (path === '/api/studio/templates') return resolved.templates
    return []
  })
  vi.mocked(command).mockResolvedValue({ ok: true, id: 'cfg-2' })
  const wrapper = mountSettings()
  await settle()
  return wrapper
}

it('shows agent management above roles with detected list and collapsed undetected agents', async () => {
  const wrapper = await open({ channels: baseChannels() })
  const agents = wrapper.find('.agent-settings')
  expect(agents.exists(), 'agent settings should exist').toBe(true)
  const roles = wrapper.find('.role-settings')
  const center = wrapper.find('#model-center')
  expect(roles.exists(), 'role settings should exist').toBe(true)
  expect(center.exists(), 'model center should exist').toBe(true)
  expect(agents.element.compareDocumentPosition(roles.element) & 4).toBe(4)
  expect(roles.element.compareDocumentPosition(center.element) & 4).toBe(4)
  expect(agents.text()).toContain('智能体')
  expect(agents.text()).toContain('设置按项目保存')
  expect(agents.text()).toContain('默认智能体')
  expect(agents.get('.agent-default').text()).toContain('Codex')
  expect(agents.get('.agent-default').text()).toContain('自动')
  const detected = agents.get('.agent-detected')
  expect(detected.text()).toContain('Codex')
  expect(detected.text()).toContain('CodeBuddy')
  expect(detected.text()).toContain('Cursor')
  expect(detected.text()).not.toContain('Claude Code')
  expect(detected.text()).toContain('仅识别，不支持安全调用')
  const toggle = agents.get('button[aria-label="切换未检测到的智能体"]')
  expect(toggle.attributes('aria-expanded')).toBe('false')
  expect(agents.text()).not.toContain('Claude Code')
  await toggle.trigger('click')
  expect(toggle.attributes('aria-expanded')).toBe('true')
  expect(agents.text()).toContain('Claude Code')
  expect(agents.text()).toContain('FACTORLAB_AGENT_EXECUTABLES')
  expect(agents.text()).toContain('浏览器不会安装或执行命令')
  const expand = agents.get('button[aria-label="展开 Codex"]')
  expect(expand.attributes('aria-expanded')).toBe('false')
  await expand.trigger('click')
  expect(agents.get('button[aria-label="收起 Codex"]').attributes('aria-expanded')).toBe('true')
  const detail = agents.get('#agent-detail-CODEX')
  expect(detail.text()).toContain('codex')
  expect(detail.text()).toContain('启动 PATH')
  expect(detail.text()).toContain('合并目录')
  expect(detail.text()).toContain('已就绪')
  expect(detail.text()).toContain('未开启')

  const channelSection = wrapper.get('.channel-section')
  expect(channelSection.findAll('.channel-card')).toHaveLength(2)
  expect(channelSection.text()).toContain('本地 API')
  expect(channelSection.text()).toContain('本机脚本')
  expect(channelSection.text()).not.toContain('Cursor')
  expect(
    channelSection.findAll('button').find((item) => item.text().trim() === '刷新登记'),
  ).toBeDefined()
  expect(wrapper.find('.profile-creator').exists()).toBe(true)
  expect(wrapper.find('.command-builder').exists()).toBe(true)
  expect(wrapper.find('.profile-list').exists()).toBe(true)
  wrapper.unmount()
})

it('saves default agent choices with version binding and prompts stale explicit defaults for reselect', async () => {
  let current = structuredClone(baseChannels())
  const calls: Array<{ resource: string; action: string; payload: Record<string, unknown> }> = []
  let counter = 1
  function applyDefault(provider: string): string {
    counter += 1
    const id = `cfg-${counter}`
    current = current.map((channel) => {
      if (!channel.agent) return channel
      const preferred = provider !== '' && channel.provider === provider
      const isDefault = provider === '' ? channel.provider === 'CODEX' : channel.provider === provider
      return {
        ...channel,
        agent: { ...channel.agent, preferred, is_default: isDefault, stale: false, config_revision: id },
      }
    })
    return id
  }
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return current
    if (path === '/api/studio/team') return {}
    return []
  })
  vi.mocked(command).mockImplementation(async (resource, action, payload) => {
    const record = payload as Record<string, unknown>
    calls.push({ resource, action, payload: record })
    if (resource === 'agents' && action === 'default') {
      return { ok: true, id: applyDefault(String(record.provider ?? '')) }
    }
    return { ok: true, id: 'cfg-x' }
  })
  const wrapper = mountSettings()
  await settle()
  const agents = () => wrapper.get('.agent-settings')
  const select = () => wrapper.find('select[aria-label="默认智能体"]')
  expect(select().exists(), 'default agent select should exist').toBe(true)
  expect((select().element as HTMLSelectElement).value).toBe('')
  expect(select().findAll('option').map((o) => o.attributes('value'))).toEqual(['', 'CODEX', 'CODEBUDDY'])
  expect(agents().get('.agent-default').text()).toContain('自动')

  await select().setValue('CODEBUDDY')
  await settle()
  expect(calls).toEqual([
    {
      resource: 'agents',
      action: 'default',
      payload: { provider: 'CODEBUDDY', revision: rev('b'), expected_revision: 'cfg-1' },
    },
  ])
  expect((select().element as HTMLSelectElement).value).toBe('CODEBUDDY')
  expect(agents().get('.agent-default').text()).toContain('CodeBuddy')
  expect(agents().text()).toContain('已保存默认智能体')

  let release!: () => void
  let pendingProvider = ''
  vi.mocked(command).mockImplementationOnce(async (resource, action, payload) => {
    const record = payload as Record<string, unknown>
    calls.push({ resource, action, payload: record })
    pendingProvider = String(record.provider ?? '')
    return new Promise<object>((resolve) => {
      release = () => resolve({ ok: true, id: applyDefault(pendingProvider) })
    })
  })
  await select().setValue('CODEX')
  expect((select().element as HTMLSelectElement).disabled).toBe(true)
  await select().setValue('')
  await settle()
  expect(calls).toHaveLength(2)
  await wrapper.get('button[aria-label="重新检测智能体"]').trigger('click')
  await settle()
  release()
  await settle()
  expect(agents().text()).not.toContain('已保存默认智能体')
  expect((select().element as HTMLSelectElement).value).toBe('CODEX')

  const autoCalls: Array<Record<string, unknown>> = []
  vi.mocked(command).mockImplementationOnce(async (resource, action, payload) => {
    autoCalls.push({ resource, action, ...(payload as Record<string, unknown>) })
    return { ok: true, id: applyDefault('') }
  })
  await select().setValue('')
  await settle()
  expect(autoCalls).toEqual([
    {
      resource: 'agents',
      action: 'default',
      provider: '',
      revision: '',
      expected_revision: 'cfg-3',
    },
  ])
  wrapper.unmount()

  current = structuredClone(baseChannels())
  const staleCodex = current.find((channel) => channel.provider === 'CODEX')!
  staleCodex.agent = { ...staleCodex.agent!, preferred: true, is_default: false, stale: true }
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return current
    if (path === '/api/studio/team') return {}
    return []
  })
  const staleWrapper = mountSettings()
  await settle()
  const staleAgents = () => staleWrapper.get('.agent-settings')
  const staleSelect = () => staleWrapper.find('select[aria-label="默认智能体"]')
  expect(staleSelect().exists(), 'stale default select should exist').toBe(true)
  expect((staleSelect().element as HTMLSelectElement).value).toBe('preferred:CODEX')
  expect(staleSelect().findAll('option').map((o) => o.attributes('value'))).toEqual([
    '',
    'preferred:CODEX',
    'CODEX',
    'CODEBUDDY',
  ])
  expect(staleAgents().text()).toContain('已指定的默认智能体已过期，请重新选择。')
  expect(staleAgents().get('.agent-default').text()).toContain('需重新选择')
  vi.mocked(command).mockRejectedValueOnce(new Error('AGENT_SETTINGS_STALE'))
  await staleSelect().setValue('CODEBUDDY')
  await settle()
  expect(staleAgents().find('[role="alert"]').text()).toContain('智能体设置已更新，请刷新后重试')
  expect((staleSelect().element as HTMLSelectElement).value).toBe('preferred:CODEX')
  vi.mocked(command).mockImplementationOnce(async (resource, action, payload) => {
    const record = payload as Record<string, unknown>
    calls.push({ resource, action, payload: record })
    return { ok: true, id: applyDefault('CODEX') }
  })
  await staleSelect().setValue('CODEX')
  await settle()
  expect(calls.at(-1)).toEqual({
    resource: 'agents',
    action: 'default',
    payload: { provider: 'CODEX', revision: rev('a'), expected_revision: 'cfg-1' },
  })
  // applyDefault resets config_revision; stale flag cleared, selected default
  expect((staleSelect().element as HTMLSelectElement).value).toBe('CODEX')
  staleWrapper.unmount()
})

it('toggles agent visibility as a local setting without offering unavailable agents as default', async () => {
  let current = structuredClone(baseChannels())
  const codex = current.find((channel) => channel.provider === 'CODEX')!
  codex.agent = { ...codex.agent!, preferred: true, is_default: true }
  const calls: Array<{ resource: string; action: string; payload: Record<string, unknown> }> = []
  let counter = 1
  function applyEnable(provider: string, enabled: boolean): string {
    counter += 1
    const id = `cfg-e${counter}`
    current = current.map((channel) => {
      if (!channel.agent || channel.provider !== provider) return channel
      const agent = { ...channel.agent, enabled, config_revision: id, stale: false }
      if (provider === 'CODEX' && !enabled) {
        agent.preferred = false
        agent.is_default = false
      }
      return { ...channel, agent }
    })
    if (provider === 'CODEX') {
      const pickAuto = enabled ? 'CODEX' : 'CODEBUDDY'
      current = current.map((channel) => {
        if (!channel.agent) return channel
        if (channel.provider === 'CODEX' || channel.provider === 'CODEBUDDY') {
          return {
            ...channel,
            agent: {
              ...channel.agent,
              config_revision: id,
              preferred: false,
              is_default: channel.provider === pickAuto && channel.agent.enabled,
            },
          }
        }
        return channel
      })
    }
    return id
  }
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return current
    if (path === '/api/studio/team') return {}
    return []
  })
  vi.mocked(command).mockImplementation(async (resource, action, payload) => {
    const record = payload as Record<string, unknown>
    calls.push({ resource, action, payload: record })
    if (resource === 'agents' && action === 'enable') {
      return { ok: true, id: applyEnable(String(record.provider), record.enabled === true) }
    }
    return { ok: true, id: 'cfg-x' }
  })
  const wrapper = mountSettings()
  await settle()
  const agents = () => wrapper.get('.agent-settings')
  const codexSwitch = () => wrapper.find('input[aria-label="启用 Codex"]')
  expect(codexSwitch().exists(), 'enable switch should exist').toBe(true)
  expect((codexSwitch().element as HTMLInputElement).checked).toBe(true)
  await codexSwitch().setValue(false)
  await settle()
  expect(calls).toEqual([
    {
      resource: 'agents',
      action: 'enable',
      payload: { provider: 'CODEX', revision: rev('a'), expected_revision: 'cfg-1', enabled: false },
    },
  ])
  expect((codexSwitch().element as HTMLInputElement).checked).toBe(false)
  expect(agents().get('.agent-detected').text()).toContain('已停用')
  const defaultSelect = () => agents().get('select[aria-label="默认智能体"]')
  expect((defaultSelect().element as HTMLSelectElement).value).toBe('')
  expect(defaultSelect().findAll('option').map((o) => o.attributes('value'))).toEqual(['', 'CODEBUDDY'])
  expect(agents().get('.agent-default').text()).toContain('CodeBuddy')

  await codexSwitch().setValue(true)
  await settle()
  expect(calls[1]).toEqual({
    resource: 'agents',
    action: 'enable',
    payload: { provider: 'CODEX', revision: rev('a'), expected_revision: 'cfg-e2', enabled: true },
  })
  expect((codexSwitch().element as HTMLInputElement).checked).toBe(true)
  expect(defaultSelect().findAll('option').map((o) => o.attributes('value'))).toEqual([
    '',
    'CODEX',
    'CODEBUDDY',
  ])

  let reject!: (error: Error) => void
  vi.mocked(command).mockImplementationOnce((resource, action, payload) => {
    calls.push({ resource, action, payload: payload as Record<string, unknown> })
    return new Promise<never>((_resolve, fail) => {
      reject = fail
    })
  })
  await codexSwitch().setValue(false)
  await nextTick()
  expect((codexSwitch().element as HTMLInputElement).disabled).toBe(true)
  await codexSwitch().setValue(true)
  await settle()
  expect(calls).toHaveLength(3)
  reject(new Error('启用失败'))
  await settle()
  expect(agents().find('.agent-op-error').text()).toContain('启用失败')
  expect((codexSwitch().element as HTMLInputElement).checked).toBe(true)

  const buddySwitch = () => wrapper.get('input[aria-label="启用 CodeBuddy"]')
  await buddySwitch().setValue(false)
  await settle()
  expect(calls.at(-1)).toEqual({
    resource: 'agents',
    action: 'enable',
    payload: { provider: 'CODEBUDDY', revision: rev('b'), expected_revision: 'cfg-e3', enabled: false },
  })
  expect(defaultSelect().findAll('option').map((o) => o.attributes('value'))).toEqual(['', 'CODEX'])

  const cursorSwitch = () => wrapper.find('input[aria-label="启用 Cursor"]')
  expect((cursorSwitch().element as HTMLInputElement).checked).toBe(true)
  await cursorSwitch().setValue(false)
  await settle()
  expect(calls.at(-1)).toEqual({
    resource: 'agents',
    action: 'enable',
    payload: { provider: 'CURSOR', revision: rev('c'), expected_revision: 'cfg-1', enabled: false },
  })
  expect((cursorSwitch().element as HTMLInputElement).checked).toBe(false)

  await agents().get('button[aria-label="切换未检测到的智能体"]').trigger('click')
  const claudeSwitch = () => agents().get('input[aria-label="启用 Claude Code"]')
  expect((claudeSwitch().element as HTMLInputElement).checked).toBe(true)
  await claudeSwitch().setValue(false)
  await settle()
  expect(calls.at(-1)).toEqual({
    resource: 'agents',
    action: 'enable',
    payload: { provider: 'CLAUDE', revision: rev('d'), expected_revision: 'cfg-1', enabled: false },
  })
  expect(agents().get('.agent-undetected').text()).toContain('已停用')
  wrapper.unmount()
})

it('configures per-agent model defaults with save reset stale and race safety', async () => {
  let current = structuredClone(baseChannels())
  const codex = current.find((channel) => channel.provider === 'CODEX')!
  codex.models = [
    { id: 'gpt-6-luna', efforts: ['high', 'low'] },
    { id: 'gpt-6-mini', efforts: [] },
  ]
  codex.agent = { ...codex.agent!, model: '', effort: '' }
  const calls: Array<{ resource: string; action: string; payload: Record<string, unknown> }> = []
  let counter = 1
  function setDefaults(model: string, effort: string): string {
    counter += 1
    const id = `cfg-d${counter}`
    current = current.map((channel) =>
      channel.provider === 'CODEX' && channel.agent
        ? { ...channel, agent: { ...channel.agent, model, effort, stale: false, config_revision: id } }
        : channel,
    )
    return id
  }
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return current
    if (path === '/api/studio/team') return {}
    return []
  })
  vi.mocked(command).mockImplementation(async (resource, action, payload) => {
    const record = payload as Record<string, unknown>
    calls.push({ resource, action, payload: record })
    if (resource === 'agents' && action === 'defaults') {
      return { ok: true, id: setDefaults(String(record.model ?? ''), String(record.effort ?? '')) }
    }
    return { ok: true, id: 'cfg-x' }
  })
  const wrapper = mountSettings()
  await settle()
  const agents = () => wrapper.get('.agent-settings')
  await agents().get('button[aria-label="展开 Codex"]').trigger('click')
  const modelSelect = () => agents().find('select[aria-label="Codex 默认模型"]')
  const effortSelect = () => agents().find('select[aria-label="Codex 默认强度"]')
  const saveButton = () => agents().find('button[aria-label="保存 Codex 默认模型"]')
  const resetButton = () => agents().find('button[aria-label="恢复 Codex 默认"]')
  expect(modelSelect().exists(), 'model default select should exist').toBe(true)
  expect((modelSelect().element as HTMLSelectElement).value).toBe('')
  expect(modelSelect().findAll('option').map((o) => o.attributes('value'))).toEqual([
    '',
    'gpt-6-luna',
    'gpt-6-mini',
  ])
  expect((effortSelect().element as HTMLSelectElement).disabled).toBe(true)
  expect(saveButton().attributes('disabled')).toBeDefined()
  expect(resetButton().attributes('disabled')).toBeDefined()

  await modelSelect().setValue('gpt-6-luna')
  expect((effortSelect().element as HTMLSelectElement).disabled).toBe(false)
  expect(effortSelect().findAll('option').map((o) => o.attributes('value'))).toEqual([
    '',
    'high',
    'low',
  ])
  await effortSelect().setValue('high')
  expect(saveButton().attributes('disabled')).toBeUndefined()
  await saveButton().trigger('click')
  await settle()
  expect(calls).toEqual([
    {
      resource: 'agents',
      action: 'defaults',
      payload: {
        provider: 'CODEX',
        revision: rev('a'),
        expected_revision: 'cfg-1',
        model: 'gpt-6-luna',
        effort: 'high',
      },
    },
  ])
  expect(agents().text()).toContain('已保存默认模型')
  expect((modelSelect().element as HTMLSelectElement).value).toBe('gpt-6-luna')
  expect((effortSelect().element as HTMLSelectElement).value).toBe('high')
  expect(saveButton().attributes('disabled')).toBeDefined()
  expect(resetButton().attributes('disabled')).toBeUndefined()

  await modelSelect().setValue('gpt-6-mini')
  expect((effortSelect().element as HTMLSelectElement).value).toBe('')
  expect(effortSelect().findAll('option').map((o) => o.attributes('value'))).toEqual([''])
  let release!: () => void
  vi.mocked(command).mockImplementationOnce(async (resource, action, payload) => {
    const record = payload as Record<string, unknown>
    calls.push({ resource, action, payload: record })
    return new Promise<object>((resolve) => {
      release = () =>
        resolve({
          ok: true,
          id: setDefaults(String(record.model ?? ''), String(record.effort ?? '')),
        })
    })
  })
  const firstSave = saveButton().trigger('click')
  await saveButton().trigger('click')
  expect(calls).toHaveLength(2)
  await modelSelect().setValue('gpt-6-luna')
  await effortSelect().setValue('low')
  release()
  await settle()
  await firstSave
  expect(agents().text()).not.toContain('已保存默认模型')
  expect((modelSelect().element as HTMLSelectElement).value).toBe('gpt-6-luna')
  expect((effortSelect().element as HTMLSelectElement).value).toBe('low')

  vi.mocked(command).mockImplementationOnce(async (resource, action, payload) => {
    const record = payload as Record<string, unknown>
    calls.push({ resource, action, payload: record })
    return new Promise<object>((resolve) => {
      release = () =>
        resolve({
          ok: true,
          id: setDefaults(String(record.model ?? ''), String(record.effort ?? '')),
        })
    })
  })
  const secondSave = saveButton().trigger('click')
  await wrapper.get('button[aria-label="重新检测智能体"]').trigger('click')
  await settle()
  release()
  await settle()
  await secondSave
  expect(agents().text()).not.toContain('已保存默认模型')

  const resetCall = () => {
    vi.mocked(command).mockImplementationOnce(async (resource, action, payload) => {
      const record = payload as Record<string, unknown>
      calls.push({ resource, action, payload: record })
      return { ok: true, id: setDefaults(String(record.model ?? ''), String(record.effort ?? '')) }
    })
  }
  resetCall()
  await resetButton().trigger('click')
  await settle()
  expect(calls.at(-1)).toEqual({
    resource: 'agents',
    action: 'defaults',
    payload: expect.objectContaining({
      provider: 'CODEX',
      revision: rev('a'),
      model: '',
      effort: '',
    }),
  })
  expect((modelSelect().element as HTMLSelectElement).value).toBe('')
  expect(resetButton().attributes('disabled')).toBeDefined()
  expect(agents().text()).toContain('已恢复默认模型')

  await modelSelect().setValue('gpt-6-luna')
  vi.mocked(command).mockResolvedValueOnce({ ok: true })
  await saveButton().trigger('click')
  await settle()
  expect(agents().find('.agent-op-error').text()).toContain(
    '未返回设置版本，请刷新后核对保存结果。',
  )
  wrapper.unmount()

  current = structuredClone(baseChannels())
  const staleAgent = current.find((channel) => channel.provider === 'CODEX')!
  staleAgent.models = [
    { id: 'gpt-6-luna', efforts: ['high', 'low'] },
    { id: 'gpt-6-mini', efforts: [] },
  ]
  staleAgent.agent = { ...staleAgent.agent!, model: 'gpt-6-luna', effort: 'high', stale: true }
  const staleWrapper = mountSettings()
  await settle()
  const staleAgents = () => staleWrapper.get('.agent-settings')
  await staleAgents().get('button[aria-label="展开 Codex"]').trigger('click')
  expect(
    (staleAgents().get('select[aria-label="Codex 默认模型"]').element as HTMLSelectElement).value,
  ).toBe('')
  expect(staleAgents().text()).toContain('指向失效版本')
  const staleReset = staleAgents().get('button[aria-label="恢复 Codex 默认"]')
  expect(staleReset.attributes('disabled')).toBeUndefined()
  resetCall()
  await staleReset.trigger('click')
  await settle()
  expect(calls.at(-1)).toEqual({
    resource: 'agents',
    action: 'defaults',
    payload: expect.objectContaining({ provider: 'CODEX', model: '', effort: '' }),
  })
  expect(staleAgents().text()).not.toContain('指向失效版本')
  await staleAgents().get('select[aria-label="Codex 默认模型"]').setValue('gpt-6-mini')
  resetCall()
  await staleAgents().get('button[aria-label="保存 Codex 默认模型"]').trigger('click')
  await settle()
  expect(calls.at(-1)).toEqual({
    resource: 'agents',
    action: 'defaults',
    payload: expect.objectContaining({ provider: 'CODEX', model: 'gpt-6-mini', effort: '' }),
  })
  staleWrapper.unmount()

  current = structuredClone(baseChannels())
  const disabled = current.find((channel) => channel.provider === 'CODEX')!
  disabled.models = [{ id: 'gpt-6-luna', efforts: ['high'] }]
  disabled.agent = { ...disabled.agent!, enabled: false, model: 'gpt-6-luna', effort: 'high' }
  const disabledWrapper = mountSettings()
  await settle()
  const disabledAgents = () => disabledWrapper.get('.agent-settings')
  await disabledAgents().get('button[aria-label="展开 Codex"]').trigger('click')
  expect(
    (disabledAgents().get('select[aria-label="Codex 默认模型"]').element as HTMLSelectElement).value,
  ).toBe('gpt-6-luna')
  expect(
    disabledAgents().get('select[aria-label="Codex 默认模型"]').attributes('disabled'),
  ).toBeDefined()
  expect(
    disabledAgents().get('button[aria-label="保存 Codex 默认模型"]').attributes('disabled'),
  ).toBeDefined()
  expect(
    disabledAgents().get('button[aria-label="恢复 Codex 默认"]').attributes('disabled'),
  ).toBeDefined()
  expect(disabledAgents().text()).toContain('已停用，启用后可修改模型偏好')
  disabledWrapper.unmount()

  current = structuredClone(baseChannels())
  const cursor = current.find((channel) => channel.provider === 'CURSOR')!
  cursor.agent = { ...cursor.agent!, stale: true, model: 'gpt-6-luna', effort: 'high' }
  const unsupportedWrapper = mountSettings()
  await settle()
  const unsupportedAgents = () => unsupportedWrapper.get('.agent-settings')
  await unsupportedAgents().get('button[aria-label="展开 Cursor"]').trigger('click')
  expect(unsupportedAgents().text()).toContain('仅用于识别，不能设为默认或交给模型执行')
  expect(unsupportedAgents().find('select[aria-label="Cursor 默认模型"]').exists()).toBe(false)
  const cursorReset = unsupportedAgents().get('button[aria-label="恢复 Cursor 默认"]')
  resetCall()
  await cursorReset.trigger('click')
  await settle()
  expect(calls.at(-1)).toEqual({
    resource: 'agents',
    action: 'defaults',
    payload: expect.objectContaining({ provider: 'CURSOR', model: '', effort: '' }),
  })
  unsupportedWrapper.unmount()
})

it('links agent preferences into role and quick create choices without overriding manual picks or bypassing disabled agents', async () => {
  let current = structuredClone(baseChannels())
  const codex = current.find((channel) => channel.provider === 'CODEX')!
  codex.models = [
    { id: 'gpt-6-luna', efforts: ['high', 'low'] },
    { id: 'gpt-6-mini', efforts: [] },
  ]
  codex.agent = { ...codex.agent!, model: 'gpt-6-luna', effort: 'high' }
  const buddy = current.find((channel) => channel.provider === 'CODEBUDDY')!
  buddy.agent = { ...buddy.agent!, enabled: false }
  const profiles = [
    {
      id: 'savedcodex0001',
      name: '已存主力',
      mode: 'cli',
      provider: 'CODEX',
      model: 'gpt-6-luna',
      effort: 'high',
      revision: rev('a'),
    },
  ]
  const calls: Array<{ resource: string; action: string; payload: Record<string, unknown> }> = []
  let team: Record<string, string> = {}
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return current
    if (path === '/api/studio/profiles') return profiles
    if (path === '/api/studio/team') return team
    if (path === '/api/studio/teams') return []
    if (path === '/api/studio/templates') return []
    return []
  })
  vi.mocked(command).mockImplementation(async (resource, action, payload) => {
    calls.push({ resource, action, payload: payload as Record<string, unknown> })
    return { ok: true, id: 'created000001' }
  })
  const scrolled: string[] = []
  const original = HTMLElement.prototype.scrollIntoView
  HTMLElement.prototype.scrollIntoView = function (this: HTMLElement) {
    scrolled.push(this.id)
  }
  try {
    const wrapper = mountSettings()
    await settle()
    const roles = () => wrapper.get('.role-settings')
    const roleSelect = (label: string) => roles().get(`select[aria-label="${label}"]`)
    const wayValues = () =>
      roleSelect('角色 负责人')
        .findAll('option')
        .map((option) => option.attributes('value'))
    expect(wayValues()).toEqual([
      '',
      'manual',
      'channel:CODEX',
      'channel:LOCAL',
      'channel:MYLOCAL',
      'savedcodex0001',
    ])
    await roleSelect('角色 研究员').setValue('channel:CODEX')
    expect((roleSelect('研究员 模型').element as HTMLSelectElement).value).toBe('gpt-6-luna')
    expect((roleSelect('研究员 强度').element as HTMLSelectElement).value).toBe('high')
    expect(calls).toHaveLength(0)
    await roleSelect('研究员 模型').setValue('gpt-6-mini')
    expect((roleSelect('研究员 强度').element as HTMLSelectElement).value).toBe('')
    await wrapper.get('button[aria-label="重新检测智能体"]').trigger('click')
    await settle()
    expect((roleSelect('研究员 模型').element as HTMLSelectElement).value).toBe('gpt-6-mini')

    const creator = () => wrapper.get('.profile-creator')
    expect(
      creator()
        .get('select[aria-label="渠道模型通道"]')
        .findAll('option')
        .map((option) => option.attributes('value')),
    ).toEqual(['', 'CODEX', 'LOCAL', 'MYLOCAL'])
    await creator().get('select[aria-label="渠道模型通道"]').setValue('CODEX')
    expect((creator().get('select[aria-label="渠道模型"]').element as HTMLSelectElement).value).toBe(
      'gpt-6-luna',
    )
    expect(
      (creator().get('select[aria-label="渠道模型强度"]').element as HTMLSelectElement).value,
    ).toBe('high')
    await creator().get('select[aria-label="渠道模型"]').setValue('gpt-6-mini')
    await wrapper.get('button[aria-label="重新检测智能体"]').trigger('click')
    await settle()
    expect((creator().get('select[aria-label="渠道模型"]').element as HTMLSelectElement).value).toBe(
      'gpt-6-mini',
    )

    await wrapper.get('.agent-settings').get('button[aria-label="展开 Codex"]').trigger('click')
    await wrapper
      .get('.agent-settings')
      .get('button[aria-label="带入快速创建 Codex"]')
      .trigger('click')
    await settle()
    expect(
      (creator().get('select[aria-label="渠道模型通道"]').element as HTMLSelectElement).value,
    ).toBe('CODEX')
    expect((creator().get('select[aria-label="渠道模型"]').element as HTMLSelectElement).value).toBe(
      'gpt-6-luna',
    )
    expect(
      (creator().get('select[aria-label="渠道模型强度"]').element as HTMLSelectElement).value,
    ).toBe('high')
    expect(scrolled).toContain('model-center')
    expect(calls).toHaveLength(0)

    current = current.map((channel) =>
      channel.provider === 'CODEX' && channel.agent
        ? {
            ...channel,
            agent: { ...channel.agent, enabled: false, preferred: false, is_default: false },
          }
        : channel,
    )
    await wrapper.get('button[aria-label="重新检测智能体"]').trigger('click')
    await settle()
    expect((roleSelect('角色 研究员').element as HTMLSelectElement).value).toBe('channel:CODEX')
    expect(roles().find('[role="alert"]').text()).toContain(
      '「研究员」的模型通道不可用，请重新选择',
    )
    expect(
      (creator().get('select[aria-label="渠道模型通道"]').element as HTMLSelectElement).value,
    ).toBe('')
    expect(creator().text()).toContain('已选通道在登记刷新后不可用，请重新选择。')
    const saveRoles = roles()
      .findAll('button')
      .find((item) => item.text().trim() === '保存默认分工')!
    await saveRoles.trigger('click')
    await settle()
    expect(calls).toHaveLength(0)
    expect(wrapper.get('.profile-list').text()).toContain('通道已停用')
    const trial = wrapper
      .get('.profile-list')
      .findAll('button')
      .find((item) => item.text().trim() === '试调')!
    expect(trial.attributes('disabled')).toBeDefined()
    await wrapper
      .get('.profile-list')
      .findAll('button')
      .find((item) => item.text().trim() === '调整')!
      .trigger('click')
    await settle()
    expect(creator().find('[role="alert"]').text()).toContain('无法调整：该模型通道当前不可用')
    expect(calls).toHaveLength(0)
    wrapper.unmount()

    team = { lead: 'savedcodex0001' }
    const profileWrapper = mountSettings()
    await settle()
    const profileRoles = profileWrapper.get('.role-settings')
    expect(
      (profileRoles.get('select[aria-label="角色 负责人"]').element as HTMLSelectElement).value,
    ).toBe('savedcodex0001')
    expect(profileRoles.find('[role="alert"]').text()).toContain(
      '「负责人」的模型配置不可用，请重新选择',
    )
    const profileSave = profileRoles
      .findAll('button')
      .find((item) => item.text().trim() === '保存默认分工')!
    await profileSave.trigger('click')
    await settle()
    await profileRoles.get('input[aria-label="团队模板名称"]').setValue('停用模板')
    const templateSave = profileRoles
      .findAll('button')
      .find((item) => item.text().trim() === '存为团队模板')!
    await templateSave.trigger('click')
    await settle()
    expect(calls).toHaveLength(0)
    profileWrapper.unmount()

    team = {}
    const staleChannels = structuredClone(baseChannels())
    const staleCodex = staleChannels.find((channel) => channel.provider === 'CODEX')!
    staleCodex.models = [
      { id: 'gpt-6-luna', efforts: ['high', 'low'] },
      { id: 'gpt-6-mini', efforts: [] },
    ]
    staleCodex.agent = {
      ...staleCodex.agent!,
      model: 'gpt-6-luna',
      effort: 'high',
      stale: true,
    }
    current = staleChannels
    const staleWrapper = mountSettings()
    await settle()
    const staleRoles = staleWrapper.get('.role-settings')
    await staleRoles.get('select[aria-label="角色 负责人"]').setValue('channel:CODEX')
    expect(
      (staleRoles.get('select[aria-label="负责人 模型"]').element as HTMLSelectElement).value,
    ).toBe('')
    expect(
      (staleRoles.get('select[aria-label="负责人 强度"]').element as HTMLSelectElement).value,
    ).toBe('')
    const staleCreator = staleWrapper.get('.profile-creator')
    await staleCreator.get('select[aria-label="渠道模型通道"]').setValue('CODEX')
    expect(
      (staleCreator.get('select[aria-label="渠道模型"]').element as HTMLSelectElement).value,
    ).toBe('')
    expect(
      (staleCreator.get('select[aria-label="渠道模型强度"]').element as HTMLSelectElement).value,
    ).toBe('')
    await staleCreator.get('select[aria-label="渠道模型"]').setValue('gpt-6-mini')
    await staleWrapper.get('.agent-settings').get('button[aria-label="展开 Codex"]').trigger('click')
    await staleWrapper
      .get('.agent-settings')
      .get('button[aria-label="带入快速创建 Codex"]')
      .trigger('click')
    await settle()
    expect(
      (staleCreator.get('select[aria-label="渠道模型"]').element as HTMLSelectElement).value,
    ).toBe('')
    expect(staleCreator.text()).toContain('请选择模型与强度后创建模型版本')
    expect(calls).toHaveLength(0)
    staleWrapper.unmount()
  } finally {
    if (original) HTMLElement.prototype.scrollIntoView = original
    else delete (HTMLElement.prototype as unknown as Record<string, unknown>).scrollIntoView
  }
})

it('filters agents and exposes loading empty error and refresh states', async () => {
  let mode: 'pending' | 'error' | 'data' = 'pending'
  let release!: (value: unknown) => void
  let current: Channel[] = structuredClone(baseChannels())
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') {
      if (mode === 'error') throw new Error('通道目录不可用')
      if (mode === 'pending') {
        return new Promise((resolve) => {
          release = resolve
        })
      }
      return current
    }
    if (path === '/api/studio/team') return {}
    if (path === '/api/studio/profiles') return []
    if (path === '/api/studio/teams') return []
    if (path === '/api/studio/templates') return []
    return []
  })
  vi.mocked(command).mockResolvedValue({ ok: true, id: 'cfg-2' })
  const wrapper = mountSettings()
  await flushPromises()
  const agents = () => wrapper.find('.agent-settings')
  expect(agents().exists(), 'agent panel should exist while detecting').toBe(true)
  expect(agents().text()).toContain('正在检测本机智能体…')
  expect(wrapper.get('button[aria-label="重新检测智能体"]').attributes('disabled')).toBeDefined()
  expect(wrapper.get('button[aria-label="重新检测智能体"]').text()).toContain('检测中…')
  mode = 'data'
  release(structuredClone(baseChannels()))
  await settle()
  expect(agents().text()).not.toContain('正在检测本机智能体…')
  expect(agents().text()).toContain('预填不代表授权调用')
  const search = () => agents().find('input[aria-label="搜索智能体"]')
  expect(search().exists(), 'agent search should exist').toBe(true)
  await search().setValue('cursor')
  expect(agents().get('.agent-detected').text()).toContain('Cursor')
  expect(agents().get('.agent-detected').text()).not.toContain('Codex')
  expect(agents().text()).not.toContain('Claude Code')
  await search().setValue('claude')
  expect(
    agents().get('button[aria-label="切换未检测到的智能体"]').attributes('aria-expanded'),
  ).toBe('true')
  expect(agents().get('.agent-undetected').text()).toContain('Claude Code')
  await search().setValue('nothing-matches')
  expect(agents().text()).toContain('没有匹配的已检测智能体')
  expect(agents().text()).toContain('没有匹配的未检测智能体')
  await search().setValue('')
  expect(agents().get('.agent-undetected').text()).not.toContain('Claude Code')
  expect(
    agents().get('button[aria-label="切换未检测到的智能体"]').attributes('aria-expanded'),
  ).toBe('false')

  mode = 'error'
  await wrapper.get('button[aria-label="重新检测智能体"]').trigger('click')
  await settle()
  expect(agents().find('.agent-error').text()).toContain('检测失败：通道目录不可用')
  expect(agents().get('.agent-detected').text()).toContain('Codex')
  mode = 'data'
  await agents().find('.agent-error').find('button').trigger('click')
  await settle()
  expect(agents().find('.agent-error').exists()).toBe(false)
  expect(agents().get('.agent-detected').text()).toContain('Codex')

  await agents().get('select[aria-label="默认智能体"]').setValue('CODEBUDDY')
  await settle()
  expect(agents().text()).toContain('已保存默认智能体')
  mode = 'pending'
  await wrapper.get('button[aria-label="重新检测智能体"]').trigger('click')
  await flushPromises()
  expect(agents().text()).not.toContain('已保存默认智能体')
  expect(agents().text()).toContain('正在重新检测本机智能体…')
  mode = 'data'
  release(structuredClone(baseChannels()))
  await settle()
  wrapper.unmount()

  mode = 'error'
  const errorWrapper = mountSettings()
  await settle()
  expect(errorWrapper.get('.agent-settings').find('.agent-error').text()).toContain(
    '检测失败：通道目录不可用',
  )
  mode = 'data'
  current = structuredClone(baseChannels())
  await errorWrapper.get('.agent-settings').find('.agent-error').find('button').trigger('click')
  await settle()
  expect(errorWrapper.get('.agent-settings').get('.agent-detected').text()).toContain('Codex')
  errorWrapper.unmount()

  current = [
    cliChannel(
      'CLAUDE',
      'Claude Code',
      { command: 'claude', source: 'missing', catalog: 'empty', supported: false, enabled: false },
      { installed: false, models: [], auth: 'unknown', revision: rev('d') },
    ),
    cliChannel(
      'GEMINI',
      'Gemini CLI',
      {
        command: 'gemini',
        source: 'missing',
        catalog: 'builtin',
        stale: true,
        model: 'gpt-6-luna',
        effort: 'high',
      },
      {
        installed: false,
        models: [{ id: 'gpt-6-luna', efforts: ['high'] }],
        auth: 'unknown',
        revision: rev('g'),
      },
    ),
  ]
  const emptyWrapper = mountSettings()
  await settle()
  expect(emptyWrapper.get('.agent-settings').text()).toContain('未检测到已安装的智能体。')
  expect(emptyWrapper.get('.agent-default').text()).toContain('暂无可用默认')
  expect(
    emptyWrapper
      .get('select[aria-label="默认智能体"]')
      .findAll('option')
      .map((option) => option.attributes('value')),
  ).toEqual([''])
  await emptyWrapper.get('button[aria-label="切换未检测到的智能体"]').trigger('click')
  const undetected = emptyWrapper.get('.agent-undetected')
  expect(undetected.text()).toContain('Claude Code')
  expect(undetected.text()).toContain('已停用')
  expect(undetected.text()).toContain('Gemini CLI')
  const resetCalls: Array<Record<string, unknown>> = []
  vi.mocked(command).mockImplementationOnce(async (resource, action, payload) => {
    resetCalls.push({ resource, action, ...(payload as Record<string, unknown>) })
    return { ok: true, id: 'cfg-g2' }
  })
  await undetected.get('button[aria-label="恢复 Gemini CLI 默认"]').trigger('click')
  await settle()
  expect(resetCalls).toEqual([
    {
      resource: 'agents',
      action: 'defaults',
      provider: 'GEMINI',
      revision: rev('g'),
      expected_revision: 'cfg-1',
      model: '',
      effort: '',
    },
  ])
  emptyWrapper.unmount()

  current = structuredClone(baseChannels())
  const codex = current.find((channel) => channel.provider === 'CODEX')!
  codex.agent = { ...codex.agent!, source: 'standard', catalog: 'cache', calls_enabled: true }
  codex.description = '本机缓存说明'
  const metaWrapper = mountSettings()
  await settle()
  await metaWrapper.get('.agent-settings').get('button[aria-label="展开 Codex"]').trigger('click')
  const detail = metaWrapper.get('#agent-detail-CODEX')
  expect(detail.text()).toContain('标准目录')
  expect(detail.text()).toContain('本机缓存')
  expect(detail.text()).toContain('本机调用已开启')
  expect(detail.text()).toContain('本机缓存说明')
  metaWrapper.unmount()
})

it('keeps detected rows compact with details and model catalog on demand', async () => {
  const channels = structuredClone(baseChannels())
  const codex = channels.find((channel) => channel.provider === 'CODEX')!
  codex.models = Array.from({ length: 10 }, (_, index) => ({
    id: `model-${index + 1}`,
    efforts: index === 0 ? ['high', 'low'] : [],
  }))
  codex.agent = { ...codex.agent!, model: 'model-1', effort: 'high' }
  const wrapper = await open({ channels })
  const agents = () => wrapper.get('.agent-settings')
  const detected = agents().get('.agent-detected')
  expect(detected.text()).toContain('已检测')
  expect(detected.text()).not.toContain('启动 PATH')
  expect(detected.text()).not.toContain('模型目录')
  const codexRow = detected.get('[data-provider="CODEX"]')
  expect(codexRow.text()).toContain('Codex')
  expect(codexRow.text()).not.toContain('CODEX')
  expect(codexRow.text()).not.toContain('codex')
  expect(codexRow.text()).toContain('默认模型 model-1 · high')
  const buddyRow = detected.get('[data-provider="CODEBUDDY"]')
  expect(buddyRow.text()).toContain('默认模型未设置')
  const callsNote = agents().findAll('.agent-calls-note')
  expect(callsNote).toHaveLength(1)
  expect(callsNote[0].text()).toContain('本机模型调用已由宿主显式禁用')
  expect(callsNote[0].text()).toContain('重新启用并重启 Studio 前不会发起调用')
  expect(callsNote[0].text()).not.toContain('FACTORLAB_ENABLE_MODEL_CALLS')
  expect(agents().text().split('本机模型调用已由宿主显式禁用')).toHaveLength(2)
  expect(agents().text().split('已检测 3 个')).toHaveLength(2)
  expect(agents().get('.agent-controls').text()).not.toContain('已检测')
  await agents().get('button[aria-label="展开 Codex"]').trigger('click')
  const detail = agents().get('#agent-detail-CODEX')
  expect(detail.text()).toContain('codex')
  expect(detail.text()).toContain('启动 PATH')
  expect(detail.text()).toContain('模型目录')
  const chips = () => detail.findAll('.model-chip')
  expect(chips()).toHaveLength(2)
  expect(chips()[0].text()).toContain('model-1 · high / low')
  const more = detail.find('button[aria-label="展开 Codex 模型列表"]')
  expect(more.exists(), 'model catalog toggle should exist').toBe(true)
  expect(more.attributes('aria-expanded')).toBe('false')
  expect(more.text()).toContain('10')
  await more.trigger('click')
  expect(chips()).toHaveLength(10)
  expect(
    detail.get('button[aria-label="收起 Codex 模型列表"]').attributes('aria-expanded'),
  ).toBe('true')
  await detail.get('button[aria-label="收起 Codex 模型列表"]').trigger('click')
  expect(chips()).toHaveLength(2)
  wrapper.unmount()
})

it('prefills untouched quick create from the resolved default agent and keeps edited choices', async () => {
  function defaultChannels() {
    const channels = structuredClone(baseChannels())
    const codex = channels.find((channel) => channel.provider === 'CODEX')!
    codex.models = [
      { id: 'gpt-6-luna', efforts: ['high', 'low'] },
      { id: 'gpt-6-mini', efforts: [] },
    ]
    codex.agent = { ...codex.agent!, model: 'gpt-6-luna', effort: 'high', is_default: true }
    const buddy = channels.find((channel) => channel.provider === 'CODEBUDDY')!
    buddy.models = [{ id: 'buddy-1', efforts: ['mid'] }]
    buddy.agent = { ...buddy.agent!, model: 'buddy-1', effort: 'mid', is_default: false }
    return channels
  }
  let current = defaultChannels()
  let defaultRevision = 1
  const calls: Array<{ resource: string; action: string; payload: Record<string, unknown> }> = []
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return current
    if (path === '/api/studio/team') return {}
    if (path === '/api/studio/profiles') return []
    return []
  })
  vi.mocked(command).mockImplementation(async (resource, action, payload) => {
    const record = payload as Record<string, unknown>
    calls.push({ resource, action, payload: record })
    if (resource === 'agents' && action === 'default') {
      defaultRevision += 1
      const id = `cfg-${defaultRevision}`
      const target = String(record.provider ?? '')
      current = current.map((channel) => {
        if (!channel.agent) return channel
        return {
          ...channel,
          agent: {
            ...channel.agent,
            preferred: target !== '' && channel.provider === target,
            is_default: channel.provider === target,
            stale: false,
            config_revision: id,
          },
        }
      })
      return { ok: true, id }
    }
    return { ok: true, id: 'cfg-x' }
  })
  const wrapper = mountSettings()
  await settle()
  const creator = () => wrapper.get('.profile-creator')
  const field = (label: string) => creator().get(`select[aria-label="${label}"]`)
  expect((field('渠道模型通道').element as HTMLSelectElement).value).toBe('CODEX')
  expect((field('渠道模型').element as HTMLSelectElement).value).toBe('gpt-6-luna')
  expect((field('渠道模型强度').element as HTMLSelectElement).value).toBe('high')
  expect(
    (creator().get('input[aria-label="渠道模型名称"]').element as HTMLInputElement).value,
  ).toBe('')
  expect(calls).toHaveLength(0)

  await wrapper.get('select[aria-label="默认智能体"]').setValue('CODEBUDDY')
  await settle()
  expect((field('渠道模型通道').element as HTMLSelectElement).value).toBe('CODEBUDDY')
  expect((field('渠道模型').element as HTMLSelectElement).value).toBe('buddy-1')
  expect((field('渠道模型强度').element as HTMLSelectElement).value).toBe('mid')

  current = current.map((channel) =>
    channel.provider === 'CODEBUDDY' && channel.agent
      ? { ...channel, agent: { ...channel.agent, stale: true } }
      : channel,
  )
  await wrapper.get('button[aria-label="重新检测智能体"]').trigger('click')
  await settle()
  expect((field('渠道模型通道').element as HTMLSelectElement).value).toBe('CODEBUDDY')
  expect((field('渠道模型').element as HTMLSelectElement).value).toBe('')
  expect((field('渠道模型强度').element as HTMLSelectElement).value).toBe('')
  wrapper.unmount()

  current = defaultChannels()
  const manualWrapper = mountSettings()
  await settle()
  const manualCreator = () => manualWrapper.get('.profile-creator')
  const manualField = (label: string) => manualCreator().get(`select[aria-label="${label}"]`)
  await manualField('渠道模型').setValue('gpt-6-mini')
  await manualWrapper.get('select[aria-label="默认智能体"]').setValue('CODEBUDDY')
  await settle()
  expect((manualField('渠道模型通道').element as HTMLSelectElement).value).toBe('CODEX')
  expect((manualField('渠道模型').element as HTMLSelectElement).value).toBe('gpt-6-mini')
  await manualWrapper
    .get('.agent-settings')
    .get('button[aria-label="展开 CodeBuddy"]')
    .trigger('click')
  await manualWrapper
    .get('.agent-settings')
    .get('button[aria-label="带入快速创建 CodeBuddy"]')
    .trigger('click')
  await settle()
  expect((manualField('渠道模型通道').element as HTMLSelectElement).value).toBe('CODEBUDDY')
  expect((manualField('渠道模型').element as HTMLSelectElement).value).toBe('buddy-1')
  expect((manualField('渠道模型强度').element as HTMLSelectElement).value).toBe('mid')
  await manualWrapper.get('select[aria-label="默认智能体"]').setValue('CODEX')
  await settle()
  expect((manualField('渠道模型通道').element as HTMLSelectElement).value).toBe('CODEBUDDY')
  expect((manualField('渠道模型').element as HTMLSelectElement).value).toBe('buddy-1')
  manualWrapper.unmount()

  current = defaultChannels()
  const savedProfile = {
    id: 'savedcodex0001',
    name: '已存主力',
    mode: 'cli',
    provider: 'CODEX',
    model: 'gpt-6-luna',
    effort: 'low',
    revision: rev('a'),
  }
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return current
    if (path === '/api/studio/profiles') return [savedProfile]
    if (path === '/api/studio/team') return {}
    if (path === '/api/studio/teams') return []
    if (path === '/api/studio/templates') return []
    return []
  })
  const adjustWrapper = mountSettings()
  await settle()
  await adjustWrapper
    .get('.profile-list')
    .findAll('button')
    .find((item) => item.text().trim() === '调整')!
    .trigger('click')
  await settle()
  const adjustCreator = adjustWrapper.get('.profile-creator')
  expect(
    (adjustCreator.get('select[aria-label="渠道模型"]').element as HTMLSelectElement).value,
  ).toBe('gpt-6-luna')
  expect(
    (adjustCreator.get('select[aria-label="渠道模型强度"]').element as HTMLSelectElement).value,
  ).toBe('low')
  await adjustWrapper.get('select[aria-label="默认智能体"]').setValue('CODEBUDDY')
  await settle()
  expect(
    (adjustCreator.get('select[aria-label="渠道模型通道"]').element as HTMLSelectElement).value,
  ).toBe('CODEX')
  expect(
    (adjustCreator.get('select[aria-label="渠道模型强度"]').element as HTMLSelectElement).value,
  ).toBe('low')
  expect(
    (adjustCreator.get('input[aria-label="渠道模型名称"]').element as HTMLInputElement).value,
  ).toBe('已存主力')
  adjustWrapper.unmount()

  const cached = defaultChannels()
  const cacheClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  })
  cacheClient.setQueryData(['channels'], normalizeChannels(cached))
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return new Promise(() => {})
    if (path === '/api/studio/team') return {}
    return []
  })
  const cachedWrapper = mount(Settings, {
    global: {
      plugins: [[VueQueryPlugin, { queryClient: cacheClient }]],
      stubs: { RouterLink: true },
    },
  })
  await flushPromises()
  const cachedCreator = cachedWrapper.get('.profile-creator')
  expect(
    (cachedCreator.get('select[aria-label="渠道模型通道"]').element as HTMLSelectElement).value,
  ).toBe('CODEX')
  expect(
    (cachedCreator.get('select[aria-label="渠道模型"]').element as HTMLSelectElement).value,
  ).toBe('gpt-6-luna')
  expect(
    (cachedCreator.get('select[aria-label="渠道模型强度"]').element as HTMLSelectElement).value,
  ).toBe('high')
  cachedWrapper.unmount()

  current = defaultChannels()
  const emptyCodex = current.find((channel) => channel.provider === 'CODEX')!
  emptyCodex.models = []
  emptyCodex.agent = { ...emptyCodex.agent!, is_default: true }
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return current
    if (path === '/api/studio/team') return {}
    return []
  })
  const emptyWrapper = mountSettings()
  await settle()
  const emptyAgents = emptyWrapper.get('.agent-settings')
  expect(emptyAgents.get('.agent-default').text()).toContain('暂无可用默认')
  expect(
    emptyAgents
      .get('select[aria-label="默认智能体"]')
      .findAll('option')
      .map((option) => option.attributes('value')),
  ).toEqual(['', 'CODEBUDDY'])
  const emptyCreator = emptyWrapper.get('.profile-creator')
  expect(
    (emptyCreator.get('select[aria-label="渠道模型通道"]').element as HTMLSelectElement).value,
  ).toBe('')
  expect(
    (emptyCreator.get('select[aria-label="渠道模型"]').element as HTMLSelectElement).value,
  ).toBe('')
  await emptyAgents.get('select[aria-label="默认智能体"]').setValue('CODEBUDDY')
  await settle()
  expect(
    (emptyCreator.get('select[aria-label="渠道模型通道"]').element as HTMLSelectElement).value,
  ).toBe('CODEBUDDY')
  expect(
    (emptyCreator.get('select[aria-label="渠道模型"]').element as HTMLSelectElement).value,
  ).toBe('buddy-1')
  emptyWrapper.unmount()
})

it('uses the visible draft for quick creation without saving or changing the role default', async()=>{
  const view = await open({channels:baseChannels()})
  const pane = view.get('.agent-settings')
  await pane.get('button[aria-label="展开 Codex"]').trigger('click')
  await pane.get('select[aria-label="Codex 默认模型"]').setValue('gpt-6-luna')
  await pane.get('select[aria-label="Codex 默认强度"]').setValue('low')
  await pane.get('button[aria-label="带入快速创建 Codex"]').trigger('click')
  const creator = view.get('.profile-creator')
  expect((creator.get('select[aria-label="渠道模型"]').element as HTMLSelectElement).value).toBe('gpt-6-luna')
  expect((creator.get('select[aria-label="渠道模型强度"]').element as HTMLSelectElement).value).toBe('low')
  expect(creator.text()).toContain('本次选择')
  expect(command).not.toHaveBeenCalled()
  await view.get('select[aria-label="角色 负责人"]').setValue('channel:CODEX')
  expect((view.get('select[aria-label="负责人 模型"]').element as HTMLSelectElement).value).toBe('')
  view.unmount()
})
