// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import Settings from '../Settings.vue'
import { command, get } from '../api'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => vi.resetAllMocks())

const rev = (letter: string) => letter.repeat(64)
const DEFAULT_MODEL = '@agent-default'

async function settle() {
  await flushPromises()
  await flushPromises()
  await flushPromises()
}

function agentRow(
  provider: string,
  name: string,
  overrides: Record<string, unknown> = {},
  channelOverrides: Record<string, unknown> = {},
) {
  return {
    provider,
    name,
    mode: 'cli',
    installed: true,
    auth: 'unknown',
    models: [{ id: 'm1', efforts: ['high'] }],
    revision: rev('a'),
    description: '',
    ...channelOverrides,
    agent: {
      command: provider.toLowerCase(),
      orca_id: provider.toLowerCase(),
      adapter: 'orca',
      source: 'host',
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
      ...overrides,
    },
  }
}

interface State {
  channels: unknown[]
  profiles?: unknown[]
  team?: Record<string, string>
  teams?: unknown[]
}

async function open(state: State): Promise<VueWrapper> {
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return state.channels as never
    if (path === '/api/studio/team') return (state.team ?? {}) as never
    if (path === '/api/studio/profiles') return (state.profiles ?? []) as never
    if (path === '/api/studio/teams') return (state.teams ?? []) as never
    if (path === '/api/studio/templates') return [] as never
    return [] as never
  })
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  })
  const wrapper = mount(Settings, {
    global: {
      plugins: [[VueQueryPlugin, { queryClient: client }]],
      stubs: { RouterLink: true },
    },
  })
  await settle()
  return wrapper
}

it('test_ui_contract_orca_catalog_counts_and_sync_hint', async () => {
  const state: State = {
    channels: [
      agentRow(
        'CURSOR',
        'Cursor',
        { command: 'cursor-agent', orca_id: 'cursor', is_default: true },
        {
          models: [
            { id: 'anthropic/claude-sonnet-4:latest[1m]', efforts: ['high'] },
            { id: 'cursor-small', efforts: [] },
            { id: 'openai/gpt-5:fast', efforts: ['low', 'high'] },
          ],
          revision: rev('c'),
          description: 'Orca 同步的 Cursor 目录',
        },
      ),
    ],
  }
  vi.mocked(command).mockResolvedValue({ ok: true, id: 'cfg-2' })
  const wrapper = await open(state)
  const agents = wrapper.get('.agent-settings')
  expect(agents.text()).toContain('刷新只重读目录，不执行真实 CLI')
  expect(agents.text()).toContain('Orca 同步目录由宿主显式导入后重新同步')
  expect(agents.text()).toContain('不代表已登录或已实测可用')
  expect(agents.get('.agent-detected').text()).toContain('Cursor')
  expect(agents.get('.agent-detected').text()).not.toContain('仅识别，不支持安全调用')

  const defaultSelect = agents.get('select[aria-label="默认智能体"]')
  expect(defaultSelect.findAll('option').map((item) => item.attributes('value'))).toEqual([
    '',
    'CURSOR',
  ])
  expect((defaultSelect.element as HTMLSelectElement).value).toBe('')

  await agents.get('button[aria-label="展开 Cursor"]').trigger('click')
  const detail = agents.get('#agent-detail-CURSOR')
  expect(detail.text()).toContain('Orca 同步目录')
  expect(detail.text()).toContain('宿主 Orca 适配')
  expect(detail.text()).toContain('cursor')
  expect(detail.text()).toContain('模型候选 · 共 3 个')
  const chips = () => detail.findAll('.model-chip')
  expect(chips()).toHaveLength(3)
  expect(chips()[0].text()).toContain('anthropic/claude-sonnet-4:latest[1m]')
  expect(chips()[0].text()).toContain('high')
  expect(chips()[1].text()).toContain('cursor-small')
  expect(chips()[1].text()).toContain('默认强度')
  expect(chips()[2].text()).toContain('openai/gpt-5:fast')
  expect(detail.find('button[aria-label="展开 Cursor 模型列表"]').exists()).toBe(false)

  const channelCalls = () =>
    vi.mocked(get).mock.calls.filter(([path]) => path === '/api/studio/channels').length
  expect(channelCalls()).toBe(1)
  await agents.get('button[aria-label="重新检测智能体"]').trigger('click')
  await settle()
  expect(channelCalls()).toBe(2)
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('test_ui_contract_agent_default_saves_and_resets_without_leaking_marker', async () => {
  const channel = agentRow(
    'MIMO',
    'MiMo Code',
    {
      command: 'mimo',
      orca_id: 'mimo-code',
      catalog: 'default',
      is_default: true,
      model: '',
      effort: '',
    },
    {
      models: [{ id: DEFAULT_MODEL, efforts: [] }],
      revision: rev('m'),
    },
  )
  const state: State = { channels: [channel] }
  const calls: Array<{ resource: string; action: string; payload: Record<string, unknown> }> = []
  let counter = 1
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return state.channels as never
    if (path === '/api/studio/team') return {} as never
    if (path === '/api/studio/profiles') return [] as never
    if (path === '/api/studio/teams') return [] as never
    if (path === '/api/studio/templates') return [] as never
    return [] as never
  })
  vi.mocked(command).mockImplementation(async (resource, action, payload) => {
    const record = payload as Record<string, unknown>
    calls.push({ resource, action, payload: record })
    if (resource === 'agents' && action === 'defaults') {
      counter += 1
      const id = `cfg-${counter}`
      const current = state.channels[0] as ReturnType<typeof agentRow>
      current.agent = {
        ...current.agent,
        model: String(record.model ?? ''),
        effort: String(record.effort ?? ''),
        config_revision: id,
      }
      return { ok: true, id }
    }
    return { ok: true, id: 'cfg-x' }
  })
  const wrapper = await open(state)
  const agents = wrapper.get('.agent-settings')
  expect(agents.text()).not.toContain(DEFAULT_MODEL)

  await agents.get('button[aria-label="展开 MiMo Code"]').trigger('click')
  const detail = agents.get('#agent-detail-MIMO')
  expect(detail.text()).toContain('模型候选 · 跟随智能体默认，实际模型未知')
  expect(detail.text()).toContain('智能体默认')
  expect(detail.text()).toContain('实际模型未知')
  expect(detail.text()).toContain('按智能体自身默认')
  const modelSelect = () => agents.get('select[aria-label="MiMo Code 默认模型"]')
  const effortSelect = () => agents.get('select[aria-label="MiMo Code 默认强度"]')
  const save = () => agents.get('button[aria-label="保存 MiMo Code 默认模型"]')
  expect(modelSelect().findAll('option').map((item) => item.attributes('value'))).toEqual([
    '',
    DEFAULT_MODEL,
  ])
  expect(modelSelect().findAll('option').map((item) => item.text())).toEqual([
    '未设置',
    '跟随智能体默认（实际模型未知）',
  ])
  expect((effortSelect().element as HTMLSelectElement).disabled).toBe(true)
  await modelSelect().setValue(DEFAULT_MODEL)
  expect((effortSelect().element as HTMLSelectElement).disabled).toBe(true)
  expect(effortSelect().findAll('option').map((item) => item.text())).toEqual([
    '智能体自身决定',
  ])
  expect(save().attributes('disabled')).toBeUndefined()
  await save().trigger('click')
  await settle()
  expect(calls.at(-1)).toEqual({
    resource: 'agents',
    action: 'defaults',
    payload: {
      provider: 'MIMO',
      revision: rev('m'),
      expected_revision: 'cfg-1',
      model: DEFAULT_MODEL,
      effort: '',
    },
  })
  expect(agents.text()).not.toContain(DEFAULT_MODEL)
  expect(agents.text()).toContain('智能体默认（实际模型未知）')

  const reset = () => agents.get('button[aria-label="恢复 MiMo Code 默认"]')
  expect(reset().attributes('disabled')).toBeUndefined()
  await reset().trigger('click')
  await settle()
  expect(calls.at(-1)).toEqual({
    resource: 'agents',
    action: 'defaults',
    payload: {
      provider: 'MIMO',
      revision: rev('m'),
      expected_revision: 'cfg-2',
      model: '',
      effort: '',
    },
  })
  wrapper.unmount()
})

it('test_ui_contract_quick_create_and_role_matrix_prefill_agent_default', async () => {
  const channel = agentRow(
    'MIMO',
    'MiMo Code',
    {
      command: 'mimo',
      orca_id: 'mimo-code',
      catalog: 'default',
      is_default: true,
      model: '',
      effort: '',
    },
    {
      models: [{ id: DEFAULT_MODEL, efforts: [] }],
      revision: rev('m'),
    },
  )
  const state: State = {
    channels: [channel],
    profiles: [
      {
        id: 'saveddefault01',
        name: 'MiMo Code · @agent-default',
        mode: 'cli',
        provider: 'MIMO',
        model: DEFAULT_MODEL,
        effort: '',
        revision: rev('x'),
      },
    ],
  }
  const calls: Array<{ resource: string; action: string; payload: Record<string, unknown> }> = []
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return state.channels as never
    if (path === '/api/studio/team') return {} as never
    if (path === '/api/studio/profiles') return state.profiles as never
    if (path === '/api/studio/teams') return [] as never
    if (path === '/api/studio/templates') return [] as never
    return [] as never
  })
  vi.mocked(command).mockImplementation(async (resource, action, payload) => {
    const record = payload as Record<string, unknown>
    calls.push({ resource, action, payload: record })
    return { ok: true, id: action === 'save' && resource === 'profiles' ? 'created00001' : 'cfg-x' }
  })
  const wrapper = await open(state)
  const creator = wrapper.get('.profile-creator')
  const field = (label: string) => creator.get(`select[aria-label="${label}"]`)
  expect((field('渠道模型通道').element as HTMLSelectElement).value).toBe('MIMO')
  expect((field('渠道模型').element as HTMLSelectElement).value).toBe(DEFAULT_MODEL)
  expect(field('渠道模型').findAll('option').map((item) => item.text())).toEqual([
    '请选择模型',
    '跟随智能体默认（实际模型未知）',
  ])
  expect((field('渠道模型强度').element as HTMLSelectElement).disabled).toBe(true)
  expect(
    creator.get('input[aria-label="渠道模型名称"]').attributes('placeholder'),
  ).toBe('MiMo Code · 智能体默认')
  expect(wrapper.text()).not.toContain(DEFAULT_MODEL)

  const create = creator
    .findAll('button')
    .find((item) => item.text().trim() === '创建模型版本')!
  await create.trigger('click')
  await settle()
  expect(calls.at(-1)).toEqual({
    resource: 'profiles',
    action: 'save',
    payload: {
      name: 'MiMo Code · 智能体默认',
      mode: 'cli',
      provider: 'MIMO',
      model: DEFAULT_MODEL,
      effort: '',
      revision: rev('m'),
    },
  })

  const roles = wrapper.get('.role-settings')
  const roleSelect = (label: string) => roles.get(`select[aria-label="${label}"]`)
  await roleSelect('角色 研究员').setValue('channel:MIMO')
  expect((roleSelect('研究员 模型').element as HTMLSelectElement).value).toBe(DEFAULT_MODEL)
  expect(roleSelect('研究员 模型').findAll('option').map((item) => item.text())).toEqual([
    '请选择模型',
    '跟随智能体默认（实际模型未知）',
  ])
  expect((roleSelect('研究员 强度').element as HTMLSelectElement).disabled).toBe(true)
  expect((roleSelect('研究员 强度').element as HTMLSelectElement).value).toBe('')
  await wrapper
    .get('.profile-list')
    .findAll('button')
    .find((item) => item.text().trim() === '试调')
  expect(wrapper.get('.profile-list').text()).not.toContain(DEFAULT_MODEL)

  await roles
    .findAll('button')
    .find((item) => item.text().trim() === '保存默认分工')!
    .trigger('click')
  await settle()
  expect(calls.some((call) => call.resource === 'profiles' && call.action === 'save')).toBe(true)
  expect(
    calls.some(
      (call) =>
        call.resource === 'profiles' &&
        call.action === 'save' &&
        call.payload.model === DEFAULT_MODEL &&
        call.payload.effort === '' &&
        call.payload.name === 'MiMo Code · 智能体默认',
    ),
  ).toBe(true)
  wrapper.unmount()
})

it('test_ui_contract_unbound_preview_is_configurable_not_banned', async () => {
  const channel = agentRow(
    'COPILOT',
    'Copilot',
    {
      preview: true,
      adapter: 'unbound',
      orca_id: 'copilot',
      command: 'copilot',
      catalog: 'orca',
      is_default: false,
    },
    {
      models: [{ id: 'gpt-4.1', efforts: [] }],
      revision: rev('p'),
    },
  )
  const state: State = { channels: [channel] }
  const calls: Array<{ resource: string; action: string; payload: Record<string, unknown> }> = []
  vi.mocked(command).mockImplementation(async (resource, action, payload) => {
    calls.push({ resource, action, payload: payload as Record<string, unknown> })
    return { ok: true, id: 'created00001' }
  })
  const wrapper = await open(state)
  const agents = wrapper.get('.agent-settings')
  expect(agents.text()).toContain('演示模式')
  expect(agents.text()).toContain('真实调用始终关闭')
  expect(agents.text()).toContain('Copilot')
  expect(agents.text()).not.toContain('仅识别，不支持安全调用')
  expect(agents.text()).not.toContain('不可安全调用')
  const defaultSelect = agents.get('select[aria-label="默认智能体"]')
  expect(defaultSelect.findAll('option').map((item) => item.attributes('value'))).toEqual([
    '',
    'COPILOT',
  ])
  await agents.get('button[aria-label="展开 Copilot"]').trigger('click')
  const detail = agents.get('#agent-detail-COPILOT')
  expect(detail.text()).toContain('需宿主绑定')
  expect(detail.text()).toContain('未绑定受控执行入口')
  expect(detail.text()).toContain('CHANNEL_ADAPTER_REQUIRED')
  expect(detail.find('select[aria-label="Copilot 默认模型"]').attributes('disabled')).toBeUndefined()

  const creator = wrapper.get('.profile-creator')
  await creator.get('select[aria-label="渠道模型通道"]').setValue('COPILOT')
  await creator.get('select[aria-label="渠道模型"]').setValue('gpt-4.1')
  const create = creator
    .findAll('button')
    .find((item) => item.text().trim() === '创建模型版本')!
  await create.trigger('click')
  await settle()
  expect(calls.at(-1)).toEqual({
    resource: 'profiles',
    action: 'save',
    payload: {
      name: 'Copilot · gpt-4.1',
      mode: 'cli',
      provider: 'COPILOT',
      model: 'gpt-4.1',
      effort: '',
      revision: rev('p'),
    },
  })
  wrapper.unmount()
})

it('test_ui_contract_invalid_catalog_blocks_default_save_and_roles', async () => {
  const invalid = agentRow(
    'CURSOR',
    'Cursor',
    {
      catalog: 'invalid',
      adapter: 'orca',
      orca_id: 'cursor',
      command: 'cursor-agent',
      preferred: true,
    },
    {
      models: [{ id: 'cursor-auto', efforts: [] }],
      revision: rev('c'),
    },
  )
  const valid = agentRow(
    'CODEX',
    'Codex',
    { is_default: true },
    { models: [{ id: 'gpt-5', efforts: ['high'] }], revision: rev('d') },
  )
  const wrapper = await open({ channels: [invalid, valid] })
  const agents = wrapper.get('.agent-settings')
  expect(agents.text()).toContain('CHANNEL_CATALOG_INVALID')
  expect(agents.text()).toContain('宿主同步目录无效')
  const defaultSelect = agents.get('select[aria-label="默认智能体"]')
  expect(defaultSelect.findAll('option').map((item) => item.attributes('value'))).toEqual([
    '',
    'preferred:CURSOR',
    'CODEX',
  ])
  expect(agents.text()).toContain('已指定的默认智能体不可用：宿主同步目录无效（CHANNEL_CATALOG_INVALID）')
  await agents.get('button[aria-label="展开 Cursor"]').trigger('click')
  const detail = agents.get('#agent-detail-CURSOR')
  expect(detail.text()).toContain('同步目录无效，请宿主重新同步')
  expect(detail.text()).toContain('CHANNEL_CATALOG_INVALID')
  expect(detail.find('select[aria-label="Cursor 默认模型"]').attributes('disabled')).toBeDefined()
  expect(
    detail.find('button[aria-label="保存 Cursor 默认模型"]').attributes('disabled'),
  ).toBeDefined()
  const roles = wrapper.get('.role-settings')
  expect(
    roles
      .get('select[aria-label="角色 负责人"]')
      .findAll('option')
      .map((item) => item.attributes('value')),
  ).toEqual(['', 'manual', 'channel:CODEX'])
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('test_ui_contract_undetected_rows_are_searchable_with_source_help_and_not_configurable', async () => {
  const missing = agentRow(
    'CLAUDE',
    'Claude Code',
    {
      source: 'missing',
      catalog: 'orca',
      adapter: 'unbound',
      orca_id: 'claude',
      command: 'claude',
    },
    {
      installed: false,
      models: [{ id: 'claude-sonnet-4[1m]', efforts: [] }],
      revision: rev('e'),
    },
  )
  const detected = agentRow(
    'MIMO',
    'Agent X',
    {
      command: 'x',
      orca_id: 'mimo-code',
      catalog: 'orca',
      is_default: true,
    },
    {
      models: [{ id: 'named-model', efforts: ['high'] }],
      revision: rev('m'),
    },
  )
  const wrapper = await open({ channels: [missing, detected] })
  const agents = wrapper.get('.agent-settings')
  expect(agents.get('.agent-detected').text()).not.toContain('Claude Code')
  const search = agents.get('input[aria-label="搜索智能体"]')
  await search.setValue('mimo-code')
  expect(agents.get('.agent-detected').text()).toContain('Agent X')
  expect(agents.get('.agent-detected').text()).not.toContain('Claude Code')
  await search.setValue('claude')
  expect(agents.get('.agent-undetected').text()).toContain('Claude Code')
  expect(agents.get('.agent-undetected').text()).toContain('未找到')
  expect(agents.get('.agent-undetected').text()).toContain('命令位置')
  const defaultValues = agents
    .get('select[aria-label="默认智能体"]')
    .findAll('option')
    .map((item) => item.attributes('value'))
  expect(defaultValues).not.toContain('CLAUDE')
  expect(defaultValues).toContain('MIMO')
  expect(agents.find('select[aria-label="Claude Code 默认模型"]').exists()).toBe(false)
  wrapper.unmount()
})
