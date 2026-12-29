// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import Settings from '../Settings.vue'
import { command, get } from '../api'

vi.mock('../api', () => ({
  get: vi.fn(async (path: string) => {
    if (path.endsWith('/team')) return {}
    return []
  }),
  command: vi.fn(async () => ({ ok: true })),
}))
enableAutoUnmount(afterEach)
afterEach(() => vi.resetAllMocks())

const channels = [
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
    revision: 'a'.repeat(64),
    description: '本机已登录的 Codex CLI',
  },
  {
    provider: 'MYLOCAL',
    name: '本机脚本',
    mode: 'command',
    installed: false,
    auth: 'missing',
    models: [{ id: 'qwen', efforts: ['low', 'high'] }],
    revision: 'b'.repeat(64),
    description: '通过授权文件登记的本机命令',
  },
]

async function settle() {
  await flushPromises()
  await flushPromises()
}

async function open() {
  const wrapper = mount(Settings, {
    global: { plugins: [VueQueryPlugin], stubs: { RouterLink: true } },
  })
  await settle()
  return wrapper
}

it('guides environment variables and local command protocol', async () => {
  const wrapper = await open()
  const text = wrapper.text()
  expect(text).toContain('FACTORLAB_HTTP_MODELS')
  expect(text).toContain('FACTORLAB_CHANNELS_CATALOG')
  expect(text).toContain('FACTORLAB_CHANNELS_FILE')
  expect(text).toContain('{"LOCAL":[{"id":"qwen","efforts":["low","high"]}]}')
  expect(text).toContain('{"CODEX":[{"id":"gpt-6-luna","efforts":["high"]}]}')
  expect(text).toContain('增补')
  expect(text).toContain('stdin')
  expect(text).toContain('stdout')
  expect(text).toContain('{"approve":true}')
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('lists discovered channels and refreshes registration', async () => {
  let channelCalls = 0
  let current = channels
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') {
      channelCalls += 1
      return current
    }
    if (path.endsWith('/team')) return {}
    return []
  })
  const wrapper = await open()
  expect(channelCalls).toBe(1)
  const text = wrapper.text()
  expect(text).toContain('模型中心')
  expect(text).toContain('Codex CLI')
  expect(text).toContain('CODEX')
  expect(text).toContain('CLI')
  expect(text).toContain('已安装')
  expect(text).toContain('已就绪')
  expect(text).toContain('本机脚本')
  expect(text).toContain('本机命令')
  expect(text).toContain('未安装')
  expect(text).toContain('缺少凭据')
  expect(text).toContain('本机已登录的 Codex CLI')
  expect(text).toContain('gpt-6-luna')
  expect(text).toContain('high / low')
  expect(text).toContain('默认强度')
  expect(text).toContain('版本 aaaaaaaaaa')
  expect(text).toContain('版本 bbbbbbbbbb')

  const refresh = wrapper
    .findAll('button')
    .find((item) => item.text().trim() === '刷新登记')
  expect(refresh, 'refresh button should exist').toBeDefined()
  current = [
    {
      provider: 'NEWCLI',
      name: '新登记通道',
      mode: 'command',
      installed: true,
      auth: 'unknown',
      models: [{ id: 'local-model', efforts: ['mid'] }],
      revision: 'c'.repeat(64),
      description: '刷新后出现',
    },
  ]
  await refresh!.trigger('click')
  await settle()
  expect(channelCalls).toBe(2)
  expect(wrapper.text()).toContain('新登记通道')
  expect(wrapper.text()).toContain('权限未知')
  expect(wrapper.text()).not.toContain('Codex CLI')
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('creates channel model profile directly without assigning a role', async () => {
  let profilesData: Array<Record<string, unknown>> = []
  let profileCalls = 0
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return channels
    if (path === '/api/studio/profiles') {
      profileCalls += 1
      return profilesData
    }
    if (path.endsWith('/team')) return {}
    return []
  })
  vi.mocked(command).mockImplementation(
    async (resource: string, action: string, payload: object) => {
      if (resource === 'profiles' && action === 'save') {
        profilesData = [{ id: 'created12345678', ...payload }]
        return { ok: true, id: 'created12345678' }
      }
      return { ok: true }
    },
  )
  const wrapper = await open()
  expect(profileCalls).toBe(1)
  const creator = wrapper.find('.profile-creator')
  expect(creator.exists(), 'profile creator should exist').toBe(true)
  expect(creator.text()).toContain('不占用角色')
  const createButton = () =>
    creator.findAll('button').find((item) => item.text().trim() === '创建模型版本')
  expect(createButton(), 'create button should exist').toBeDefined()
  await createButton()!.trigger('click')
  await settle()
  expect(creator.text()).toContain('请选择模型通道')
  expect(command).not.toHaveBeenCalled()

  await creator.get('select[aria-label="渠道模型通道"]').setValue('CODEX')
  expect(
    creator
      .get('select[aria-label="渠道模型"]')
      .findAll('option')
      .map((item) => item.attributes('value')),
  ).toEqual(['', 'gpt-6-luna', 'gpt-6-mini'])
  await createButton()!.trigger('click')
  await settle()
  expect(creator.text()).toContain('请选择模型')
  expect(command).not.toHaveBeenCalled()

  await creator.get('select[aria-label="渠道模型"]').setValue('gpt-6-luna')
  await creator.get('select[aria-label="渠道模型强度"]').setValue('high')
  expect(creator.get('input[aria-label="渠道模型名称"]').attributes('placeholder')).toBe(
    'Codex CLI · gpt-6-luna · high',
  )
  await createButton()!.trigger('click')
  await settle()
  expect(command).toHaveBeenLastCalledWith('profiles', 'save', {
    name: 'Codex CLI · gpt-6-luna · high',
    mode: 'cli',
    provider: 'CODEX',
    model: 'gpt-6-luna',
    effort: 'high',
    revision: 'a'.repeat(64),
  })
  expect(creator.find('[role="status"]').text()).toContain('已创建模型版本')
  expect(profileCalls).toBe(2)
  expect(wrapper.text()).toContain('Codex CLI · gpt-6-luna · high')

  await creator.get('input[aria-label="渠道模型名称"]').setValue('主力模型')
  await creator.get('select[aria-label="渠道模型通道"]').setValue('MYLOCAL')
  expect(
    (creator.get('select[aria-label="渠道模型"]').element as HTMLSelectElement).value,
  ).toBe('')
  expect(
    (creator.get('select[aria-label="渠道模型强度"]').element as HTMLSelectElement).value,
  ).toBe('')
  await creator.get('select[aria-label="渠道模型"]').setValue('qwen')
  await creator.get('select[aria-label="渠道模型强度"]').setValue('low')
  vi.mocked(command).mockRejectedValueOnce(new Error('配置保存失败'))
  await createButton()!.trigger('click')
  await settle()
  expect(creator.find('[role="alert"]').text()).toContain('配置保存失败')
  expect(command).toHaveBeenLastCalledWith('profiles', 'save', {
    name: '主力模型',
    mode: 'command',
    provider: 'MYLOCAL',
    model: 'qwen',
    effort: 'low',
    revision: 'b'.repeat(64),
  })
  wrapper.unmount()
})

it('builds a copyable local command authorization snippet', async () => {
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return []
    if (path.endsWith('/team')) return {}
    return []
  })
  const writeText = vi.fn(async (_text: string) => {})
  Object.defineProperty(navigator, 'clipboard', {
    value: { writeText },
    configurable: true,
  })
  const wrapper = await open()
  const builder = wrapper.find('.command-builder')
  expect(builder.exists(), 'command builder should exist').toBe(true)
  expect(builder.text()).toContain('仅在本机生成')
  expect(builder.text()).toContain('FACTORLAB_CHANNELS_FILE')
  expect(builder.text()).toContain('首次设置')
  expect(builder.text()).toContain('需重启')
  expect(builder.text()).toContain('原路径修改内容')
  const input = (label: string) => builder.get(`input[aria-label="${label}"]`)
  expect((input('自定义命令别名').element as HTMLInputElement).value).toBe('MYLOCAL')
  expect((input('自定义命令名称').element as HTMLInputElement).value).toBe('本机')
  expect((input('自定义命令可执行文件').element as HTMLInputElement).value).toBe('')
  expect((input('自定义命令参数').element as HTMLInputElement).value).toBe(
    '--model {model} --effort {effort}',
  )
  expect((input('自定义命令超时秒数').element as HTMLInputElement).value).toBe('60')
  expect((input('模型标识 1').element as HTMLInputElement).value).toBe('qwen')
  expect((input('模型强度 1').element as HTMLInputElement).value).toBe('low,high')
  const copyButton = () =>
    builder.findAll('button').find((item) => item.text().trim() === '复制授权文件片段')
  expect(copyButton()).toBeDefined()
  expect(copyButton()!.attributes('disabled')).toBeDefined()
  expect(builder.get('pre').text()).toContain('填写绝对路径后生成授权文件片段')

  await input('自定义命令可执行文件').setValue('/opt/tools/my-cli')
  const preview = JSON.parse(builder.get('pre').text())
  expect(preview).toEqual({
    commands: [
      {
        provider: 'MYLOCAL',
        name: '本机',
        executable: '/opt/tools/my-cli',
        args: ['--model', '{model}', '--effort', '{effort}'],
        models: [{ id: 'qwen', efforts: ['low', 'high'] }],
        timeout_s: 60,
      },
    ],
  })
  expect(copyButton()!.attributes('disabled')).toBeUndefined()
  await copyButton()!.trigger('click')
  await settle()
  expect(writeText).toHaveBeenCalledTimes(1)
  expect(JSON.parse(writeText.mock.calls[0][0] as string)).toEqual(preview)
  expect(builder.text()).toContain('已复制授权文件片段')

  const addModel = () => builder.findAll('button').find((item) => item.text().trim() === '添加模型')
  await addModel()!.trigger('click')
  await input('模型标识 2').setValue('qwen2')
  await input('模型强度 2').setValue('high mid')
  expect(JSON.parse(builder.get('pre').text()).commands[0].models).toEqual([
    { id: 'qwen', efforts: ['low', 'high'] },
    { id: 'qwen2', efforts: ['high', 'mid'] },
  ])
  await builder.get('button[aria-label="移除模型 1"]').trigger('click')
  expect(JSON.parse(builder.get('pre').text()).commands[0].models).toEqual([
    { id: 'qwen2', efforts: ['high', 'mid'] },
  ])

  await input('自定义命令别名').setValue('1BAD')
  expect(builder.text()).toContain('服务别名需为大写字母开头的字母、数字或下划线（最多 32 位）')
  expect(copyButton()!.attributes('disabled')).toBeDefined()
  expect(builder.get('pre').text()).toContain('填写绝对路径后生成授权文件片段')
  await input('自定义命令别名').setValue('codex')
  expect(builder.text()).toContain('服务别名 CODEX 为内置 CLI 保留，登记时会被跳过')
  expect(copyButton()!.attributes('disabled')).toBeDefined()
  await input('自定义命令别名').setValue('local')
  expect(JSON.parse(builder.get('pre').text()).commands[0].provider).toBe('LOCAL')
  await input('自定义命令可执行文件').setValue('relative/path')
  expect(builder.text()).toContain('可执行文件需为绝对路径（以 / 开头，不以 / 结尾，且不含 ..）')
  await input('自定义命令可执行文件').setValue('/opt/tools/my-cli')
  await input('自定义命令超时秒数').setValue('0')
  expect(builder.text()).toContain('超时秒数需为 1 到 600 之间的数字')
  await input('自定义命令超时秒数').setValue('601')
  expect(builder.text()).toContain('超时秒数需为 1 到 600 之间的数字')

  Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true })
  await input('自定义命令超时秒数').setValue('30')
  await copyButton()!.trigger('click')
  await settle()
  expect(builder.find('[role="alert"]').text()).toContain('当前浏览器不支持自动复制')
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('adjusts saved channel profile and saves new version without changing old tasks', async () => {
  const channelList = [
    {
      provider: 'CODEX',
      name: 'Codex CLI',
      mode: 'cli',
      installed: true,
      auth: 'ready',
      models: [{ id: 'gpt-6-luna', efforts: ['high', 'low'] }],
      revision: 'a'.repeat(64),
      description: 'CLI',
    },
    {
      provider: 'MYLOCAL',
      name: '本机',
      mode: 'command',
      installed: true,
      auth: 'unknown',
      models: [{ id: 'qwen', efforts: ['low', 'high'] }],
      revision: 'b'.repeat(64),
      description: '命令',
    },
    {
      provider: 'LOCAL',
      name: '本地 API',
      mode: 'compatible',
      installed: true,
      auth: 'ready',
      models: [{ id: 'local-model', efforts: ['mid'] }],
      revision: 'c'.repeat(64),
      description: '兼容',
    },
  ]
  let profilesData: Array<Record<string, unknown>> = [
    {
      id: 'oldcli000000001',
      name: '主力模型',
      mode: 'cli',
      provider: 'CODEX',
      model: 'gpt-6-luna',
      effort: 'high',
      revision: 'a'.repeat(64),
    },
    {
      id: 'oldcmd000000001',
      name: '脚本模型',
      mode: 'command',
      provider: 'MYLOCAL',
      model: 'qwen',
      effort: 'low',
      revision: 'b'.repeat(64),
    },
    {
      id: 'oldcompat00001',
      name: '目录兼容',
      mode: 'compatible',
      provider: 'LOCAL',
      model: 'local-model',
      effort: 'mid',
      revision: 'c'.repeat(64),
    },
    {
      id: 'stale0000000001',
      name: '过期模型',
      mode: 'cli',
      provider: 'CODEX',
      model: 'gpt-6-luna',
      effort: 'low',
      revision: '0'.repeat(64),
    },
    { id: 'manual000000001', name: '人工配置', mode: 'manual' },
  ]
  const calls: Array<{ resource: string; action: string; payload: Record<string, unknown> }> = []
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return channelList
    if (path === '/api/studio/profiles') return profilesData
    if (path.endsWith('/team')) return {}
    if (path === '/api/studio/teams') return []
    return []
  })
  vi.mocked(command).mockImplementation(
    async (resource: string, action: string, payload: object) => {
      const record = payload as Record<string, unknown>
      calls.push({ resource, action, payload: record })
      if (resource === 'profiles' && action === 'save') {
        profilesData = [...profilesData, { id: 'newversion00001', ...record }]
        return { ok: true, id: 'newversion00001' }
      }
      return { ok: true }
    },
  )
  const wrapper = await open()
  const adjustButtons = () =>
    wrapper
      .find('.profile-list')
      .findAll('button')
      .filter((item) => item.text().trim() === '调整')
  expect(adjustButtons()).toHaveLength(4)
  await adjustButtons()[0].trigger('click')
  await settle()
  const creator = wrapper.find('.profile-creator')
  const field = (label: string) => creator.get(`select[aria-label="${label}"]`)
  expect((field('渠道模型通道').element as HTMLSelectElement).value).toBe('CODEX')
  expect((field('渠道模型').element as HTMLSelectElement).value).toBe('gpt-6-luna')
  expect((field('渠道模型强度').element as HTMLSelectElement).value).toBe('high')
  expect(
    (creator.get('input[aria-label="渠道模型名称"]').element as HTMLInputElement).value,
  ).toBe('主力模型')
  expect(creator.text()).toContain('旧任务引用不变')

  await field('渠道模型强度').setValue('low')
  const createButton = creator
    .findAll('button')
    .find((item) => item.text().trim() === '创建模型版本')!
  await createButton.trigger('click')
  await settle()
  expect(calls).toEqual([
    {
      resource: 'profiles',
      action: 'save',
      payload: {
        name: '主力模型',
        mode: 'cli',
        provider: 'CODEX',
        model: 'gpt-6-luna',
        effort: 'low',
        revision: 'a'.repeat(64),
      },
    },
  ])
  expect(creator.text()).toContain('已创建模型版本')
  const listText = wrapper.find('.profile-list').text()
  expect(listText).toContain('主力模型')
  expect(listText).toContain('强度 high')
  expect(listText).toContain('强度 low')

  await adjustButtons()[2].trigger('click')
  await settle()
  expect((field('渠道模型通道').element as HTMLSelectElement).value).toBe('LOCAL')
  expect((field('渠道模型').element as HTMLSelectElement).value).toBe('local-model')
  expect((field('渠道模型强度').element as HTMLSelectElement).value).toBe('mid')
  expect(
    (creator.get('input[aria-label="渠道模型名称"]').element as HTMLInputElement).value,
  ).toBe('目录兼容')

  await adjustButtons()[3].trigger('click')
  await settle()
  expect(creator.find('[role="alert"]').text()).toContain('版本已更新')
  expect(calls).toHaveLength(1)
  wrapper.unmount()
})

it('explains default-on model calls, explicit disable and project permissions', async () => {
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return []
    if (path === '/api/studio/team') return {}
    return []
  })
  const wrapper = await open()
  const text = wrapper.find('#settings-models').text()
  expect(text).toContain('按项目保存')
  expect(wrapper.find('.settings-head').text()).toContain('发送即授权本轮')
  expect(text).toContain('恢复设置不会调用模型')
  expect(wrapper.text()).not.toContain('每次模型调用仍需重新确认')
  expect(text).toContain('普通项目默认允许真实外部调用')
  expect(text).toContain('宿主可显式禁用')
  expect(text).toContain('内置演示始终关闭')
  expect(text).toContain('MODEL_CALLS_DISABLED')
  expect(text).toContain('连接测试点击后即探测')
  expect(text).toContain('只在本机复制配置片段')
  expect(text).not.toContain('默认关闭')
  expect(text).not.toContain('FACTORLAB_ENABLE_MODEL_CALLS')
  expect(text).not.toMatch(/标普|受限公式/)
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('keeps creator edits when channels refresh asynchronously', async () => {
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return channels
    if (path === '/api/studio/profiles') return []
    if (path === '/api/studio/team') return {}
    if (path === '/api/studio/teams') return []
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
  const creator = wrapper.find('.profile-creator')
  await creator.get('select[aria-label="渠道模型通道"]').setValue('CODEX')
  await creator.get('select[aria-label="渠道模型"]').setValue('gpt-6-luna')
  await creator.get('select[aria-label="渠道模型强度"]').setValue('high')
  await creator.get('input[aria-label="渠道模型名称"]').setValue('我的主力')
  await client.invalidateQueries({ queryKey: ['channels'] })
  await settle()
  expect(
    (creator.get('select[aria-label="渠道模型通道"]').element as HTMLSelectElement).value,
  ).toBe('CODEX')
  expect(
    (creator.get('select[aria-label="渠道模型"]').element as HTMLSelectElement).value,
  ).toBe('gpt-6-luna')
  expect(
    (creator.get('select[aria-label="渠道模型强度"]').element as HTMLSelectElement).value,
  ).toBe('high')
  expect(
    (creator.get('input[aria-label="渠道模型名称"]').element as HTMLInputElement).value,
  ).toBe('我的主力')
  wrapper.unmount()
})

it('keeps long catalogs compact without dropping any model choices', async () => {
  const models = Array.from({ length: 42 }, (_, n) => ({ id: 'item-' + n, efforts: ['low', 'high'] }))
  vi.mocked(get).mockImplementation(async (path: string) =>
    path.endsWith('/channels') ? [{ ...channels[0], models }, channels[1]] : [],
  )
  const wrapper = await open()
  const [long, short] = wrapper.findAll('.channel-card')
  expect(long.findAll('.model-chip')).toHaveLength(2)
  expect(short.find('button').exists()).toBe(false)
  const toggle = long.get('button')
  expect(toggle.attributes('aria-expanded')).toBe('false')
  expect(toggle.text()).toContain('42')
  await toggle.trigger('click')
  expect(toggle.attributes('aria-expanded')).toBe('true')
  expect(long.findAll('.model-chip')).toHaveLength(42)
  await toggle.trigger('click')
  expect(long.findAll('.model-chip')).toHaveLength(2)
  await wrapper.get('[aria-label="角色 研究员"]').setValue('channel:CODEX')
  expect(wrapper.get('[aria-label="研究员 模型"]').text()).toContain('item-7')
  expect(command).not.toHaveBeenCalled()
})

it('shows HTTP registration separately from a successful connection', async () => {
  const http = channels.map(c => ({...c, mode: 'compatible'}))
  vi.mocked(get).mockImplementation(async (path: string) => path.endsWith('/channels') ? http : [])
  const wrapper = await open()
  const [ready, missing] = wrapper.findAll('.channel-card')
  expect(ready.get('.status-line').text()).toContain('配置完整')
  expect(ready.get('.status-line').text()).toContain('未测试连接')
  expect(ready.get('.status-line').text()).not.toMatch(/已安装|已就绪|连接成功/)
  expect(missing.get('.status-line').text()).toContain('配置不完整')
  expect(missing.get('.status-line').text()).not.toMatch(/未安装|已就绪/)
  expect(command).not.toHaveBeenCalled()
})

it('keeps the next version name if the previous save response arrives later', async () => {
  vi.mocked(get).mockImplementation(async (path: string) => path.endsWith('/channels') ? channels : [])
  const wrapper = await open()
  const creator = wrapper.get('.profile-creator')
  let complete!: (result: object) => void
  vi.mocked(command).mockImplementationOnce(() => new Promise(resolve => {complete = resolve}))
  await creator.get('[aria-label="渠道模型通道"]').setValue('CODEX')
  await creator.get('[aria-label="渠道模型"]').setValue('gpt-6-mini')
  const name = creator.get('[aria-label="渠道模型名称"]')
  await name.setValue('早期版本')
  await creator.get('button.btn.primary').trigger('click')
  await name.setValue('新的版本')
  complete({ok:true, id:'first-profile'})
  await settle()
  expect((name.element as HTMLInputElement).value).toBe('新的版本')
  expect(creator.text()).toContain('first-prof')
})

it('rejects adjusting a removed channel, model or effort without creating a new profile', async () => {
  const base = {
    name: '取回配置', provider: 'CODEX', model: 'gpt-6-luna', effort: 'high',
    mode: 'cli', revision: channels[0].revision,
  }
  const invalid = [
    { ...base, id: 'gone-channel', provider: 'DISABLED' },
    { ...base, id: 'gone-model', model: 'removed' },
    { ...base, id: 'gone-effort', effort: 'removed' },
  ]
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path.endsWith('/channels')) return channels
    if (path.endsWith('/profiles')) return invalid
    return path.endsWith('/team') ? {} : []
  })
  const wrapper = await open()
  const buttons = wrapper.findAll('.profile-list button').filter(b => b.text() === '调整')
  expect(buttons).toHaveLength(3)
  for (const [index, message] of ['未找到对应', '模型已不在', '强度已不在'].entries()) {
    await buttons[index].trigger('click')
    expect(wrapper.get('.profile-creator [role="alert"]').text()).toContain(message)
  }
  expect(command).not.toHaveBeenCalled()
})

it('ignores repeated create clicks while a model version save is pending', async () => {
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path.endsWith('/channels')) return channels
    if (path.endsWith('/profiles')) return []
    if (path.endsWith('/team')) return {}
    return []
  })
  let finish!: () => void
  const pending = new Promise((resolve) => {
    finish = () => resolve({ ok: true, id: 'created12345678' })
  })
  vi.mocked(command).mockImplementation(() => pending as never)
  const wrapper = await open()
  const creator = wrapper.get('.profile-creator')
  await creator.get('[aria-label="渠道模型通道"]').setValue('CODEX')
  await creator.get('[aria-label="渠道模型"]').setValue('gpt-6-luna')
  const createButton = () =>
    creator.findAll('button').find((item) => item.text().trim() === '创建模型版本')!
  const first = createButton().trigger('click')
  const second = createButton().trigger('click')
  await Promise.all([first, second])
  expect(command).toHaveBeenCalledTimes(1)
  finish()
  await settle()
  expect(creator.text()).toContain('已创建模型版本')
  wrapper.unmount()
})

it('does not show an old create result for a new selection', async () => {
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path.endsWith('/channels')) return channels
    if (path.endsWith('/profiles')) return []
    if (path.endsWith('/team')) return {}
    return []
  })
  const wrapper = await open()
  const creator = wrapper.get('.profile-creator')
  const createButton = () =>
    creator.findAll('button').find((item) => item.text().trim() === '创建模型版本')!
  await creator.get('[aria-label="渠道模型通道"]').setValue('CODEX')
  await creator.get('[aria-label="渠道模型"]').setValue('gpt-6-luna')
  await creator.get('[aria-label="渠道模型强度"]').setValue('high')
  await creator.get('[aria-label="渠道模型名称"]').setValue('第一版')

  let finish!: (value: object) => void
  vi.mocked(command).mockImplementationOnce(
    () => new Promise((resolve) => { finish = resolve }),
  )
  await createButton().trigger('click')
  await creator.get('[aria-label="渠道模型"]').setValue('gpt-6-mini')
  finish({ ok: true, id: 'created12345678' })
  await settle()
  expect(creator.text()).not.toContain('已创建模型版本')
  expect(creator.text()).not.toContain('created123')

  let fail!: (error: Error) => void
  vi.mocked(command).mockImplementationOnce(
    () => new Promise((_resolve, reject) => { fail = reject }),
  )
  await creator.get('[aria-label="渠道模型"]').setValue('gpt-6-luna')
  await creator.get('[aria-label="渠道模型强度"]').setValue('high')
  await createButton().trigger('click')
  await creator.get('[aria-label="渠道模型"]').setValue('gpt-6-mini')
  fail(new Error('旧失败'))
  await settle()
  expect(creator.text()).not.toContain('旧失败')

  vi.mocked(command).mockResolvedValueOnce({ ok: true, id: 'version000000001' })
  await createButton().trigger('click')
  await settle()
  expect(creator.text()).toContain('已创建模型版本（version000）')
  await creator.get('[aria-label="渠道模型"]').setValue('gpt-6-luna')
  expect(creator.text()).not.toContain('已创建模型版本')
  wrapper.unmount()
})

it('clears creator results on registration refresh and reports a removed channel', async () => {
  let current = [
    {
      ...channels[0],
      models: channels[0].models.map((model) => ({
        id: model.id,
        efforts: [...model.efforts],
      })),
    },
    channels[1],
  ]
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path.endsWith('/channels')) return current
    if (path.endsWith('/profiles')) return []
    if (path.endsWith('/team')) return {}
    return []
  })
  vi.mocked(command).mockResolvedValue({
    ok: true,
    id: 'version000000001',
  })
  const wrapper = await open()
  const creator = wrapper.get('.profile-creator')
  await creator.get('[aria-label="渠道模型通道"]').setValue('CODEX')
  await creator.get('[aria-label="渠道模型"]').setValue('gpt-6-luna')
  await creator.get('[aria-label="渠道模型强度"]').setValue('high')
  await creator.get('[aria-label="渠道模型名称"]').setValue('当前版本')
  await creator
    .findAll('button')
    .find((item) => item.text().trim() === '创建模型版本')!
    .trigger('click')
  await settle()
  expect(creator.text()).toContain('已创建模型版本')

  const refresh = () =>
    wrapper.findAll('button').find((item) => item.text().trim() === '刷新登记')!
  current = [
    {
      ...channels[0],
      revision: 'd'.repeat(64),
      models: [{ id: 'gpt-6-luna', efforts: ['low'] }],
    },
    channels[1],
  ]
  await refresh().trigger('click')
  await settle()
  expect(
    (creator.get('[aria-label="渠道模型通道"]').element as HTMLSelectElement).value,
  ).toBe('CODEX')
  expect(
    (creator.get('[aria-label="渠道模型"]').element as HTMLSelectElement).value,
  ).toBe('gpt-6-luna')
  expect(
    (creator.get('[aria-label="渠道模型强度"]').element as HTMLSelectElement).value,
  ).toBe('')
  expect(creator.text()).not.toContain('已创建模型版本')

  current = [channels[1]]
  await refresh().trigger('click')
  await settle()
  expect(
    (creator.get('[aria-label="渠道模型通道"]').element as HTMLSelectElement).value,
  ).toBe('')
  expect(creator.text()).toContain('已选通道在登记刷新后不可用，请重新选择')
  expect(creator.text()).not.toContain('已创建模型版本')
  wrapper.unmount()
})

it('clears profile confirmations and stale results when registration refreshes', async () => {
  const savedProfile = {
    id: 'profile00000001',
    name: '主力',
    mode: 'cli',
    provider: 'CODEX',
    model: 'gpt-6-luna',
    effort: 'high',
    revision: 'a'.repeat(64),
  }
  let current = [channels[0], channels[1]]
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path.endsWith('/channels')) return current
    if (path.endsWith('/profiles')) return [savedProfile]
    if (path.endsWith('/team')) return {}
    return []
  })
  vi.mocked(command).mockResolvedValueOnce({
    ok: true,
    ready: true,
    reason: 'TEST_PASSED',
  })
  const wrapper = await open()
  const list = wrapper.find('.profile-list')
  const trial = () =>
    list.findAll('button').find((item) => item.text().trim() === '试调')!
  await trial().trigger('click')
  expect(wrapper.find('.trial-confirm').exists()).toBe(true)
  await wrapper
    .find('.trial-confirm')
    .findAll('button')
    .find((item) => item.text().trim() === '确认试调')!
    .trigger('click')
  await settle()
  expect(list.text()).toContain('实际试调通过：试调成功')

  await trial().trigger('click')
  expect(wrapper.find('.trial-confirm').exists()).toBe(true)
  current = [{ ...channels[0], revision: 'd'.repeat(64) }, channels[1]]
  await wrapper
    .findAll('button')
    .find((item) => item.text().trim() === '刷新登记')!
    .trigger('click')
  await settle()
  expect(wrapper.find('.trial-confirm').exists()).toBe(false)
  expect(list.text()).not.toContain('实际试调通过')
  wrapper.unmount()
})

it('cancels confirmations as soon as registration refresh starts and checks the returned revision', async () => {
  const saved = { id:'P1', name:'原配置', mode:'cli', provider:'CODEX', model:'gpt-6-luna',
    effort:'high', revision:channels[0].revision }
  let catalogue:unknown = channels
  vi.mocked(get).mockImplementation(async path => {
    if (path.endsWith('/channels')) return catalogue
    if (path.endsWith('/profiles')) return [saved]
    if (path.endsWith('/team')) return {}
    return []
  })
  const client=new QueryClient({defaultOptions:{queries:{retry:false}}})
  const view=mount(Settings,{global:{plugins:[[VueQueryPlugin,{queryClient:client}]],stubs:{RouterLink:true}}})
  await settle()
  const button=(label:string) => view.findAll('button').find(b=>b.text().trim()===label)!
  const trial=()=>button('试调')
  const refresh=async () => { await button('刷新登记').trigger('click'); await settle() }
  await trial().trigger('click')
  expect(view.find('.trial-confirm').exists()).toBe(true)
  let reject!: (error:Error)=>void
  catalogue=new Promise((_,fail)=>{reject=fail})
  await refresh()
  expect(view.find('.trial-confirm').exists()).toBe(false)
  expect(trial().attributes('disabled')).toBeDefined()
  reject(new Error('登记未读取'))
  await settle()
  expect(view.text()).toContain('登记未读取')
  expect(trial().attributes('disabled')).toBeDefined()
  expect(button('创建模型版本').attributes('disabled')).toBeDefined()
  catalogue=[]
  await refresh()
  expect(view.get('.profile-list').text()).toContain('通道未登记')
  expect(trial().attributes('disabled')).toBeDefined()
  catalogue=[{...channels[0],revision:'b'.repeat(64)}]
  await refresh()
  expect(view.get('.profile-list').text()).toContain('通道版本已变化')
  expect(trial().attributes('disabled')).toBeDefined()
  catalogue=channels
  await refresh()
  expect(trial().attributes('disabled')).toBeUndefined()
  expect(view.find('.trial-confirm').exists()).toBe(false)
  await trial().trigger('click')
  expect(view.find('.trial-confirm').exists()).toBe(true)
  expect(command).not.toHaveBeenCalled()
  view.unmount()
})

it('identifies the saved name when the draft changes and drops version notices on further edits', async () => {
  let available = true
  vi.mocked(get).mockImplementation(async (path: string) =>
    path.endsWith('/channels') && available ? channels : [])
  const wrapper = await open()
  const creator = wrapper.get('.profile-creator')
  await creator.get('[aria-label="渠道模型通道"]').setValue('CODEX')
  await creator.get('[aria-label="渠道模型"]').setValue('gpt-6-mini')
  const name = creator.get('[aria-label="渠道模型名称"]')
  const save = async () => {
    let done!: (result: object) => void
    vi.mocked(command).mockImplementationOnce(() => new Promise(resolve => { done = resolve }))
    await creator.get('button.btn.primary').trigger('click')
    return done
  }
  await name.setValue('保存版本一')
  const first = await save()
  await name.setValue('编辑版本二')
  first({ok:true,id:'saved-id-1'})
  await settle()
  expect(creator.text()).toContain('saved-id-1')
  expect(creator.text()).toContain('「保存版本一」')
  expect(creator.text()).toContain('当前名称尚未保存')
  expect((name.element as HTMLInputElement).value).toBe('编辑版本二')
  await name.setValue('编辑版本三')
  expect(creator.text()).not.toContain('saved-id-1')
  const second = await save()
  available = false
  await wrapper.findAll('button').find(b => b.text().trim() === '刷新登记')!.trigger('click')
  await settle()
  second({ok:true,id:'saved-id-2'})
  await settle()
  expect(creator.text()).toContain('已选通道在登记刷新后不可用')
  expect(creator.text()).not.toContain('saved-id-2')
  expect((name.element as HTMLInputElement).value).toBe('编辑版本三')
  expect(command).toHaveBeenCalledTimes(2)
  wrapper.unmount()
})
