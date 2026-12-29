// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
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

vi.mock('../api', () => ({
  get: vi.fn(),
  command: vi.fn(async () => ({ ok: true })),
}))
enableAutoUnmount(afterEach)
afterEach(() => vi.resetAllMocks())

const rev = (letter: string) => letter.repeat(64)
const CHANNELS = [
  {
    provider: 'CODEX',
    name: 'Codex CLI',
    mode: 'cli',
    installed: true,
    auth: 'ready',
    models: [
      { id: 'gpt-6-luna', efforts: ['high', 'low'] },
      { id: 'gpt-6-mini', efforts: [] },
    ],
    revision: rev('a'),
    description: '已登录',
  },
  {
    provider: 'OTHER',
    name: '另一通道',
    mode: 'command',
    installed: true,
    auth: 'unknown',
    models: [{ id: 'gpt-6-luna', efforts: ['low'] }],
    revision: rev('b'),
    description: '',
  },
  {
    provider: 'LOCAL',
    name: '本地 HTTP',
    mode: 'compatible',
    installed: true,
    auth: 'ready',
    models: [{ id: 'qwen', efforts: [] }],
    revision: rev('c'),
    description: '',
  },
]

async function settle() {
  await flushPromises()
  await flushPromises()
  await flushPromises()
}

interface ApiData {
  team?: unknown
  profiles?: unknown
  channels?: unknown
  teams?: unknown
  templates?: unknown
}

async function open(data: ApiData = {}) {
  const resolved: ApiData = {
    team: {},
    profiles: [],
    channels: CHANNELS,
    teams: [],
    templates: [],
    ...data,
  }
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/team') return resolved.team
    if (path === '/api/studio/profiles') return resolved.profiles
    if (path === '/api/studio/channels') return resolved.channels
    if (path === '/api/studio/teams') return resolved.teams
    if (path === '/api/studio/templates') return resolved.templates
    return []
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

function select(scope: VueWrapper | DOMWrapper<Element>, label: string) {
  return scope.get(`select[aria-label="${label}"]`)
}

it('links way model and effort while clearing invalid selections', async () => {
  const wrapper = await open()
  const roles = wrapper.find('.role-settings')
  expect(roles.exists(), 'role settings should exist').toBe(true)
  expect(wrapper.html().indexOf('研究角色默认')).toBeLessThan(wrapper.html().indexOf('模型中心'))
  expect(roles.findAll('.matrix-row')).toHaveLength(5)
  const leadWay = () => select(roles, '角色 负责人')
  expect(leadWay().findAll('option').map((item) => item.attributes('value'))).toEqual([
    '',
    'manual',
    'channel:CODEX',
    'channel:OTHER',
    'channel:LOCAL',
  ])
  expect(leadWay().findAll('option').map((item) => item.text())).toEqual([
    '脚本（默认）',
    '人工交接',
    'Codex CLI · CLI · CODEX',
    '另一通道 · 本机命令 · OTHER',
    '本地 HTTP · 兼容服务 · LOCAL',
  ])
  expect(roles.find('input[aria-label="角色上限 负责人"]').attributes('placeholder')).toBe('默认')

  await leadWay().setValue('channel:CODEX')
  const model = () => select(roles, '负责人 模型')
  const effort = () => select(roles, '负责人 强度')
  expect(model().findAll('option').map((item) => item.attributes('value'))).toEqual([
    '',
    'gpt-6-luna',
    'gpt-6-mini',
  ])
  expect((effort().element as HTMLSelectElement).disabled).toBe(true)
  expect(effort().findAll('option').map((item) => item.attributes('value'))).toEqual([''])
  await model().setValue('gpt-6-luna')
  expect((effort().element as HTMLSelectElement).disabled).toBe(false)
  expect(effort().findAll('option').map((item) => item.attributes('value'))).toEqual([
    '',
    'high',
    'low',
  ])
  await effort().setValue('high')
  await model().setValue('gpt-6-mini')
  expect((effort().element as HTMLSelectElement).value).toBe('')
  await model().setValue('gpt-6-luna')
  await effort().setValue('high')
  expect((effort().element as HTMLSelectElement).value).toBe('high')
  await leadWay().setValue('channel:OTHER')
  expect((model().element as HTMLSelectElement).value).toBe('gpt-6-luna')
  expect((effort().element as HTMLSelectElement).value).toBe('')
  await effort().setValue('low')
  await leadWay().setValue('channel:CODEX')
  expect((model().element as HTMLSelectElement).value).toBe('gpt-6-luna')
  expect((effort().element as HTMLSelectElement).value).toBe('low')

  await select(roles, '角色 研究员').setValue('channel:LOCAL')
  expect(select(roles, '研究员 模型').findAll('option').map((item) => item.attributes('value'))).toEqual([
    '',
    'qwen',
  ])
  await select(roles, '研究员 模型').setValue('qwen')
  expect(
    select(roles, '角色 负责人').findAll('option').map((item) => item.attributes('value')).length,
  ).toBe(5)
  await leadWay().setValue('manual')
  expect(roles.find('select[aria-label="负责人 模型"]').exists()).toBe(false)
  expect(roles.find('select[aria-label="负责人 强度"]').exists()).toBe(false)
  expect((leadWay().element as HTMLSelectElement).value).toBe('manual')
  expect(roles.text()).toContain('人工回复')
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('preserves a missing role channel after refresh and requires reselection', async () => {
  let channelCalls = 0
  let current = CHANNELS
  const saved = { id: 'savedprofile00001', name: '已存版本', mode: 'manual' }
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') {
      channelCalls += 1
      return current
    }
    if (path.endsWith('/team')) return { reviewer: saved.id }
    if (path.endsWith('/profiles')) return [saved]
    if (path.endsWith('/teams') || path.endsWith('/templates')) return []
    return []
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
  const roles = wrapper.find('.role-settings')
  await select(roles, '角色 负责人').setValue('channel:CODEX')
  await select(roles, '负责人 模型').setValue('gpt-6-luna')
  await select(roles, '负责人 强度').setValue('high')
  await select(roles, '角色 研究员').setValue('channel:OTHER')
  await select(roles, '研究员 模型').setValue('gpt-6-luna')
  await select(roles, '研究员 强度').setValue('low')
  await select(roles, '角色 算法').setValue('channel:LOCAL')
  await select(roles, '算法 模型').setValue('qwen')

  current = [
    {
      provider: 'CODEX',
      name: 'Codex CLI',
      mode: 'cli',
      installed: true,
      auth: 'ready',
      models: [{ id: 'gpt-6-mini', efforts: ['mid'] }],
      revision: rev('d'),
      description: '',
    },
    CHANNELS[2],
  ]
  const refresh = wrapper.findAll('button').find((item) => item.text().trim() === '刷新登记')
  expect(refresh, 'refresh button should exist').toBeDefined()
  await refresh!.trigger('click')
  await settle()
  expect(channelCalls).toBe(2)
  expect((select(roles, '角色 负责人').element as HTMLSelectElement).value).toBe(
    'channel:CODEX',
  )
  expect((select(roles, '负责人 模型').element as HTMLSelectElement).value).toBe('')
  expect((select(roles, '负责人 强度').element as HTMLSelectElement).value).toBe('')
  expect((select(roles, '角色 研究员').element as HTMLSelectElement).value).toBe(
    'channel:OTHER',
  )
  expect(
    select(roles, '角色 研究员')
      .findAll('option')
      .find((item) => item.attributes('value') === 'channel:OTHER')
      ?.text(),
  ).toBe('不可用的模型通道')
  expect(roles.find('select[aria-label="研究员 模型"]').exists()).toBe(false)
  expect(roles.findAll('.matrix-row')[1].text()).toContain('通道不可用')
  expect(roles.find('[role="alert"]').text()).toContain(
    '「研究员」的模型通道不可用，请重新选择',
  )
  expect((select(roles, '算法 模型').element as HTMLSelectElement).value).toBe('qwen')
  expect((select(roles, '角色 审查').element as HTMLSelectElement).value).toBe(saved.id)
  expect(roles.findAll('.matrix-row')[3].text()).toContain('已存版本')

  const saveButton = roles
    .findAll('button')
    .find((item) => item.text().trim() === '保存默认分工')!
  await saveButton.trigger('click')
  await settle()
  expect(command).not.toHaveBeenCalled()
  expect(roles.find('[role="alert"]').text()).toContain(
    '「研究员」的模型通道不可用，请重新选择',
  )
  wrapper.unmount()
})

it('creates and reuses profiles when saving channel combinations', async () => {
  const existing = {
    id: 'existingprofile0001',
    name: '已存命令模型',
    mode: 'command',
    provider: 'OTHER',
    model: 'gpt-6-luna',
    effort: 'low',
    revision: rev('b'),
  }
  let profileCreates = 0
  const calls: Array<{ resource: string; action: string; payload: Record<string, unknown> }> = []
  vi.mocked(command).mockImplementation(
    async (resource: string, action: string, payload: object) => {
      const record = payload as Record<string, unknown>
      calls.push({ resource, action, payload: record })
      if (resource === 'profiles' && action === 'save') {
        profileCreates += 1
        return { ok: true, id: `newprofile0000${profileCreates}` }
      }
      return { ok: true }
    },
  )
  const wrapper = await open({ profiles: [existing] })
  const roles = wrapper.find('.role-settings')
  await select(roles, '角色 负责人').setValue('channel:CODEX')
  await select(roles, '负责人 模型').setValue('gpt-6-luna')
  await select(roles, '负责人 强度').setValue('high')
  await select(roles, '角色 审查').setValue('channel:CODEX')
  await select(roles, '审查 模型').setValue('gpt-6-luna')
  await select(roles, '审查 强度').setValue('high')
  await select(roles, '角色 研究员').setValue('channel:OTHER')
  await select(roles, '研究员 模型').setValue('gpt-6-luna')
  await select(roles, '研究员 强度').setValue('low')
  await select(roles, '角色 算法').setValue('channel:LOCAL')
  await select(roles, '算法 模型').setValue('qwen')
  await select(roles, '角色 复盘').setValue('existingprofile0001')

  const saveButton = roles.findAll('button').find((item) => item.text().trim() === '保存默认分工')
  expect(saveButton, 'save button should exist').toBeDefined()
  await saveButton!.trigger('click')
  await settle()

  expect(calls).toEqual([
    {
      resource: 'profiles',
      action: 'save',
      payload: {
        name: 'Codex CLI · gpt-6-luna · high',
        mode: 'cli',
        provider: 'CODEX',
        model: 'gpt-6-luna',
        effort: 'high',
        revision: rev('a'),
      },
    },
    {
      resource: 'profiles',
      action: 'save',
      payload: {
        name: '本地 HTTP · qwen',
        mode: 'compatible',
        provider: 'LOCAL',
        model: 'qwen',
        effort: '',
        revision: rev('c'),
      },
    },
    {
      resource: 'team',
      action: 'save',
      payload: {
        roles: {
          lead: 'newprofile00001',
          researcher: 'existingprofile0001',
          engineer: 'newprofile00002',
          reviewer: 'newprofile00001',
          analyst: 'existingprofile0001',
        },
      },
    },
  ])
  expect(roles.text()).toContain('已保存角色默认')
  expect((select(roles, '角色 负责人').element as HTMLSelectElement).value).toBe(
    'newprofile00001',
  )
  expect((select(roles, '角色 审查').element as HTMLSelectElement).value).toBe(
    'newprofile00001',
  )
  expect((select(roles, '角色 研究员').element as HTMLSelectElement).value).toBe(
    'existingprofile0001',
  )
  expect(
    select(roles, '角色 负责人')
      .findAll('option')
      .map((item) => item.text()),
  ).toContain('Codex CLI · gpt-6-luna · high')
  expect(roles.find('select[aria-label="负责人 模型"]').exists()).toBe(false)
  wrapper.unmount()
})

it('shows role limit validation and keeps legacy default save roles-only', async () => {
  const wrapper = await open()
  const roles = wrapper.find('.role-settings')
  const limit = () => roles.get('input[aria-label="角色上限 负责人"]')
  expect(roles.find('.limit-error').exists()).toBe(false)
  await limit().setValue('10001')
  expect(roles.text()).toContain('需为 0 到 10000 的整数')
  expect(roles.find('.limit-error').exists()).toBe(true)
  await limit().setValue('1.5')
  expect(roles.find('.limit-error').exists()).toBe(true)
  await limit().setValue('10000')
  expect(roles.find('.limit-error').exists()).toBe(false)
  await limit().setValue('0')
  expect(roles.find('.limit-error').exists()).toBe(false)
  expect(roles.find('[role="status"]').text()).not.toContain('保存')

  await limit().setValue('10001')
  await select(roles, '角色 审查').setValue('manual')
  vi.mocked(command).mockResolvedValueOnce({ ok: true })
  const saveButton = roles.findAll('button').find((item) => item.text().trim() === '保存默认分工')
  await saveButton!.trigger('click')
  await settle()
  expect(command).toHaveBeenLastCalledWith('team', 'save', {
    roles: {
      lead: '',
      researcher: '',
      engineer: '',
      reviewer: 'manual',
      analyst: '',
    },
  })
  expect(roles.find('[role="status"]').text()).toContain('已保存角色默认')
  wrapper.unmount()
})

it('blocks save without a model and recovers after profile creation failure', async () => {
  const wrapper = await open()
  const roles = wrapper.find('.role-settings')
  const saveButton = () =>
    roles.findAll('button').find((item) => item.text().trim() === '保存默认分工')!
  await select(roles, '角色 负责人').setValue('channel:CODEX')
  await saveButton().trigger('click')
  await settle()
  expect(roles.find('[role="alert"]').text()).toContain('请为「负责人」选择模型')
  expect(command).not.toHaveBeenCalled()

  await select(roles, '负责人 模型').setValue('gpt-6-luna')
  vi.mocked(command).mockResolvedValueOnce({ ok: true })
  await saveButton().trigger('click')
  await settle()
  expect(roles.find('[role="alert"]').text()).toContain('未返回版本标识')
  expect(command).toHaveBeenCalledTimes(1)

  vi.mocked(command).mockRejectedValueOnce(new Error('创建失败'))
  await saveButton().trigger('click')
  await settle()
  expect(roles.find('[role="alert"]').text()).toContain('创建失败')
  expect(command).toHaveBeenCalledTimes(2)

  vi.mocked(command)
    .mockResolvedValueOnce({ ok: true, id: 'newprofile00001' })
    .mockRejectedValueOnce(new Error('角色保存失败'))
  await saveButton().trigger('click')
  await settle()
  expect(roles.find('[role="alert"]').text()).toContain('角色保存失败')
  expect(command).toHaveBeenCalledTimes(4)
  expect((select(roles, '角色 负责人').element as HTMLSelectElement).value).toBe(
    'newprofile00001',
  )

  vi.mocked(command).mockResolvedValueOnce({ ok: true })
  await saveButton().trigger('click')
  await settle()
  expect(command).toHaveBeenCalledTimes(5)
  expect(command).toHaveBeenLastCalledWith('team', 'save', {
    roles: {
      lead: 'newprofile00001',
      researcher: '',
      engineer: '',
      reviewer: '',
      analyst: '',
    },
  })
  expect(roles.text()).toContain('已保存角色默认')
  wrapper.unmount()
})

it('puts the role matrix on the first screen before guide and model center', async () => {
  const wrapper = await open()
  const role = wrapper.find('.role-settings')
  const guide = wrapper.find('.guide')
  const center = wrapper.find('#model-center')
  expect(role.exists()).toBe(true)
  expect(guide.exists()).toBe(true)
  expect(center.exists()).toBe(true)
  expect(role.element.compareDocumentPosition(guide.element) & 4).toBe(4)
  expect(guide.element.compareDocumentPosition(center.element) & 4).toBe(4)
  wrapper.unmount()
})

it('keeps role matrix usable while channels fail and recovers on refresh', async () => {
  let channelCalls = 0
  let resolveChannels: ((value: unknown) => void) | undefined
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/team') return {}
    if (path === '/api/studio/profiles') return []
    if (path === '/api/studio/teams') return []
    if (path === '/api/studio/templates') return []
    if (path === '/api/studio/channels') {
      channelCalls += 1
      if (channelCalls === 1) {
        return new Promise((resolve) => {
          resolveChannels = resolve
        })
      }
      if (channelCalls === 2) throw new Error('通道读取失败')
      return []
    }
    return []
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
  await flushPromises()
  await flushPromises()
  expect(wrapper.find('.channel-section').text()).toContain('正在读取模型通道…')
  resolveChannels!([])
  await settle()
  const refresh = wrapper
    .findAll('button')
    .find((item) => item.text().trim() === '刷新登记')
  expect(refresh, 'refresh button should exist').toBeDefined()
  await refresh!.trigger('click')
  await settle()
  expect(channelCalls).toBe(2)
  expect(wrapper.find('.channel-section').text()).toContain('读取失败：通道读取失败')
  expect(wrapper.find('.role-settings').text()).toContain('模型通道读取失败')
  expect(wrapper.find('.role-settings').findAll('.matrix-row')).toHaveLength(5)
  const retry = wrapper
    .find('.channel-section')
    .findAll('button')
    .find((item) => item.text().trim() === '重试')
  expect(retry, 'retry button should exist').toBeDefined()
  await retry!.trigger('click')
  await settle()
  expect(channelCalls).toBe(3)
  expect(wrapper.find('.channel-section').text()).toContain('尚未发现模型通道')
  expect(wrapper.find('.role-settings').text()).not.toContain('模型通道读取失败')
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('marks unavailable channels before selection and in model center cards', async () => {
  const channelList = [
    {
      provider: 'CODEX',
      name: 'Codex CLI',
      mode: 'cli',
      installed: true,
      auth: 'ready',
      models: [{ id: 'gpt-6-luna', efforts: ['high'] }],
      revision: rev('a'),
      description: '可用 CLI',
    },
    {
      provider: 'CURSOR',
      name: 'Cursor Agent',
      mode: 'cli',
      installed: true,
      auth: 'unknown',
      models: [{ id: 'anything', efforts: [] }],
      revision: rev('b'),
      description: '仅发现，未验证安全非交互调用，不可用',
    },
    {
      provider: 'CLAUDE',
      name: 'Claude Code',
      mode: 'cli',
      installed: false,
      auth: 'unknown',
      models: [],
      revision: rev('c'),
      description: '已发现但未验证安全非交互调用，仅提示不可用',
    },
    {
      provider: 'LOCAL',
      name: '本地 API',
      mode: 'compatible',
      installed: false,
      auth: 'missing',
      models: [{ id: 'qwen', efforts: [] }],
      revision: rev('d'),
      description: '兼容服务 · 仅检查本机配置',
    },
  ]
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/team') return {}
    if (path === '/api/studio/profiles') return []
    if (path === '/api/studio/channels') return channelList
    if (path === '/api/studio/teams') return []
    if (path === '/api/studio/templates') return []
    return []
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
  const ways = select(wrapper.find('.role-settings'), '角色 负责人')
    .findAll('option')
    .map((item) => [item.attributes('value'), item.text()])
  expect(ways).toEqual([
    ['', '脚本（默认）'],
    ['manual', '人工交接'],
    ['channel:CODEX', 'Codex CLI · CLI · CODEX'],
    ['channel:CURSOR', 'Cursor Agent · CLI · CURSOR（不可安全调用）'],
    ['channel:CLAUDE', 'Claude Code · CLI · CLAUDE（未安装）'],
    ['channel:LOCAL', '本地 API · 兼容服务 · LOCAL（缺少凭据）'],
  ])
  const creator = wrapper.find('.profile-creator')
  expect(
    creator
      .get('select[aria-label="渠道模型通道"]')
      .findAll('option')
      .map((item) => item.text()),
  ).toContain('Cursor Agent · CLI · CURSOR（不可安全调用）')
  expect(wrapper.find('.channel-section').text()).toContain('不可安全调用')
  wrapper.unmount()
})

it('keeps unsaved role edits when server data refreshes asynchronously', async () => {
  let teamCalls = 0
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/team') {
      teamCalls += 1
      if (teamCalls === 1) return {}
      return { lead: 'manual', researcher: '', engineer: '', reviewer: '', analyst: '' }
    }
    if (path === '/api/studio/profiles') return []
    if (path === '/api/studio/channels') return CHANNELS
    if (path === '/api/studio/teams') return []
    if (path === '/api/studio/templates') return []
    return []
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
  const roles = wrapper.find('.role-settings')
  expect((select(roles, '角色 负责人').element as HTMLSelectElement).value).toBe('')
  await select(roles, '角色 负责人').setValue('channel:CODEX')
  await select(roles, '负责人 模型').setValue('gpt-6-luna')
  await select(roles, '负责人 强度').setValue('high')
  await roles.get('input[aria-label="角色上限 负责人"]').setValue('7')
  await client.invalidateQueries({ queryKey: ['team'] })
  await settle()
  expect(teamCalls).toBeGreaterThanOrEqual(2)
  expect((select(roles, '角色 负责人').element as HTMLSelectElement).value).toBe('channel:CODEX')
  expect((select(roles, '负责人 模型').element as HTMLSelectElement).value).toBe('gpt-6-luna')
  expect((select(roles, '负责人 强度').element as HTMLSelectElement).value).toBe('high')
  expect(
    (roles.get('input[aria-label="角色上限 负责人"]').element as HTMLInputElement).value,
  ).toBe('7')
  wrapper.unmount()
})

it('shows saved CLI model and effort after refresh', async () => {
  const saved = {
    id: 'savedcli00000001',
    name: '主力模型',
    mode: 'cli',
    provider: 'CODEX',
    model: 'gpt-6-luna',
    effort: 'high',
    revision: rev('a'),
  }
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/team') {
      return { lead: saved.id, researcher: '', engineer: '', reviewer: '', analyst: '' }
    }
    if (path === '/api/studio/profiles') return [saved]
    if (path === '/api/studio/channels') return CHANNELS
    if (path === '/api/studio/teams') return []
    if (path === '/api/studio/templates') return []
    return []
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
  const roles = wrapper.find('.role-settings')
  expect((select(roles, '角色 负责人').element as HTMLSelectElement).value).toBe(saved.id)
  const row = roles.findAll('.matrix-row')[0]
  expect(row.findAll('.matrix-static')[0].text()).toContain('gpt-6-luna')
  expect(row.findAll('.matrix-static')[1].text()).toContain('high')
  expect(wrapper.find('.profile-list').text()).toContain(
    'gpt-6-luna · CODEX · CLI · 强度 high',
  )
  wrapper.unmount()
})

it('updates role defaults when server data changes before any user edit', async () => {
  let teamCalls = 0
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/team') {
      teamCalls += 1
      if (teamCalls === 1) return {}
      return { lead: 'manual', researcher: '', engineer: '', reviewer: '', analyst: '' }
    }
    if (path === '/api/studio/profiles') return []
    if (path === '/api/studio/channels') return CHANNELS
    if (path === '/api/studio/teams') return []
    if (path === '/api/studio/templates') return []
    return []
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
  const roles = wrapper.find('.role-settings')
  expect((select(roles, '角色 负责人').element as HTMLSelectElement).value).toBe('')
  await client.invalidateQueries({ queryKey: ['team'] })
  await settle()
  expect(teamCalls).toBeGreaterThanOrEqual(2)
  expect((select(roles, '角色 负责人').element as HTMLSelectElement).value).toBe('manual')
  wrapper.unmount()
})

it('preserves a newer role choice while an earlier version is being saved', async () => {
  const wrapper = await open()
  let resolve!: (answer: { ok: true; id: string }) => void
  const pending = new Promise<{ok: true; id: string}>(finish => { resolve = finish })
  vi.mocked(command).mockImplementationOnce(() => pending)
  const role = () => select(wrapper, '角色 研究员')
  await role().setValue('channel:CODEX')
  await select(wrapper, '研究员 模型').setValue('gpt-6-luna')
  const button = (s: string) => wrapper.findAll('button').find(b => b.text() === s)!
  await button('保存默认分工').trigger('click')
  await role().setValue('manual')
  resolve({ok:true, id:'earlier-model'})
  await settle()
  expect((role().element as HTMLSelectElement).value).toBe('manual')
  expect(command).toHaveBeenLastCalledWith('team', 'save', {
    roles: expect.objectContaining({ researcher: 'earlier-model' }),
  })
  expect(wrapper.text()).toContain('仍有未保存的修改')
})

it('merges untouched roles from a delayed initial load and prevents partial saves', async () => {
  let resolve!: (answer: object) => void
  const wrapper = await open({team: new Promise<object>(finish => { resolve = finish })})
  const button = (s: string) => wrapper.findAll('button').find(b => b.text() === s)!
  await select(wrapper, '角色 研究员').setValue('manual')
  expect(button('保存默认分工').attributes('disabled')).toBeDefined()
  resolve({ researcher: '', lead:'manual', analyst:'', engineer:'', reviewer:'previous' })
  await settle()
  expect((select(wrapper, '角色 研究员').element as HTMLSelectElement).value).toBe('manual')
  expect((select(wrapper, '角色 审查').element as HTMLSelectElement).value).toBe('previous')
  let finish!: () => void
  vi.mocked(command).mockImplementationOnce(() => new Promise(resolve => { finish = () => resolve({ok:true}) }))
  await button('保存默认分工').trigger('click')
  await settle()
  expect(button('存为团队模板').attributes('disabled')).toBeDefined()
  finish()
  await settle()
  expect(command).toHaveBeenCalledTimes(1)
  expect(button('存为团队模板').attributes('disabled')).toBeUndefined()
})

it('resumes background team sync after saved defaults while keeping edits made during save', async () => {
  let team = { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' }
  let teamCalls = 0
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/team') {
      teamCalls += 1
      return team
    }
    if (path === '/api/studio/profiles') return []
    if (path === '/api/studio/channels') return CHANNELS
    if (path === '/api/studio/teams') return []
    if (path === '/api/studio/templates') return []
    return []
  })
  let finish!: () => void
  vi.mocked(command).mockImplementationOnce(
    () => new Promise((resolve) => { finish = () => resolve({ ok: true, roles: {} }) }),
  )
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
  const roles = wrapper.find('.role-settings')
  const button = (label: string) =>
    roles.findAll('button').find((item) => item.text().trim() === label)!
  await select(roles, '角色 负责人').setValue('manual')
  await button('保存默认分工').trigger('click')
  await settle()
  expect(teamCalls).toBeGreaterThanOrEqual(1)
  await select(roles, '角色 研究员').setValue('manual')
  team = { lead: 'manual', researcher: '', engineer: '', reviewer: '', analyst: '' }
  finish()
  await settle()
  expect((select(roles, '角色 负责人').element as HTMLSelectElement).value).toBe('manual')
  expect((select(roles, '角色 研究员').element as HTMLSelectElement).value).toBe('manual')
  expect(roles.text()).toContain('仍有未保存的修改')

  team = { lead: 'manual', researcher: '', engineer: 'manual', reviewer: '', analyst: '' }
  await client.invalidateQueries({ queryKey: ['team'] })
  await settle()
  expect((select(roles, '角色 负责人').element as HTMLSelectElement).value).toBe('manual')
  expect((select(roles, '角色 算法').element as HTMLSelectElement).value).toBe('manual')
  expect((select(roles, '角色 研究员').element as HTMLSelectElement).value).toBe('manual')
  wrapper.unmount()
})
