// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import Settings from '../Settings.vue'
import { command, get } from '../api'
import { setLocale } from '../studio/i18n'
import { closeHelp, help } from '../studio/guide'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => {
  setLocale('zh-CN')
  closeHelp()
  vi.resetAllMocks()
})

const rev = (letter: string) => letter.repeat(64)

function agentRow(provider: string, name: string, overrides: Record<string, unknown> = {}) {
  return {
    provider,
    name,
    mode: 'cli',
    installed: true,
    auth: 'unknown',
    models: [{ id: 'm1', efforts: ['high'] }],
    revision: rev('a'),
    description: '',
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

const channels = [
  agentRow('CODEX', 'Codex', { is_default: true }),
  agentRow('CURSOR', 'Cursor'),
  {
    provider: 'DEMO',
    name: '演示通道',
    mode: 'compatible',
    installed: true,
    auth: 'unknown',
    models: [{ id: 'demo-large', efforts: ['high', 'low'] }],
    revision: rev('b'),
    description: '',
  },
]
const profiles = [
  {
    id: 'abcdefghijklmnop',
    name: '模型甲',
    model: 'qwen2.5-7b',
    mode: 'compatible',
    provider: 'EXAMPLE',
  },
]
const teamRoles = { lead: '', researcher: 'manual', engineer: '', reviewer: '', analyst: '' }
const templates = [
  { id: 'template-1', name: '模板一', config: { layer: 'L2', generations: 3, budget: 12 } },
]

async function settle() {
  await flushPromises()
  await flushPromises()
  await flushPromises()
}

async function open(): Promise<VueWrapper> {
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return channels as never
    if (path === '/api/studio/profiles') return profiles as never
    if (path === '/api/studio/team') return teamRoles as never
    if (path === '/api/studio/teams') return [] as never
    if (path === '/api/studio/templates') return templates as never
    return [] as never
  })
  vi.mocked(command).mockResolvedValue({ ok: true, id: 'profile0000001' })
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

const sections = ['agents', 'roles', 'models', 'templates', 'handoff', 'history']

it('exposes every configuration section through a section nav without unmounting any section', async () => {
  const wrapper = await open()
  const nav = wrapper.get('[data-settings-nav]')
  expect(nav.findAll('button[data-section]').map((item) => item.attributes('data-section'))).toEqual(
    sections,
  )
  for (const key of sections) {
    const section = wrapper.get(`section[data-guide-target="${key}"]`)
    expect(section.attributes('id')).toBe(`settings-${key}`)
  }
  expect(wrapper.find('[data-guide-target="models"] #model-center').exists()).toBe(true)
  expect(wrapper.find('[data-guide-target="roles"] .role-settings').exists()).toBe(true)
  expect(wrapper.find('[data-guide-target="agents"] .agent-settings').exists()).toBe(true)
  expect(wrapper.find('[data-guide-target="templates"] .template-list').exists()).toBe(true)
  expect(wrapper.find('[data-guide-target="handoff"] form').exists()).toBe(true)
  expect(nav.get('button[data-section="agents"]').classes()).toContain('active')
  await nav.get('button[data-section="handoff"]').trigger('click')
  expect(nav.get('button[data-section="handoff"]').classes()).toContain('active')
  expect(nav.get('button[data-section="handoff"]').attributes('aria-current')).toBe('true')
  for (const key of sections) {
    expect(wrapper.find(`section[data-guide-target="${key}"]`).exists()).toBe(true)
  }
  expect(wrapper.find('select[aria-label="角色 研究员"]').exists()).toBe(true)
})

it('renders a config layout whose context column holds a contextual quick guide and a live draft summary', async () => {
  const wrapper = await open()
  const layout = wrapper.get('.config-layout')
  expect(layout.element.children).toHaveLength(2)
  const context = layout.element.children[1] as HTMLElement
  expect(context.classList.contains('config-context')).toBe(true)
  expect(wrapper.find('.config-context [data-quick-guide="agents"]').exists()).toBe(true)
  const summary = wrapper.get('[data-settings-summary]')
  expect(summary.text()).toContain('人工或外部脚本回复')
  const form = wrapper.get('form')
  await form.get('select').setValue('compatible')
  const inputs = form.findAll('input')
  await inputs[0].setValue('评审助手')
  await inputs[1].setValue('qwen3')
  await inputs[2].setValue('LOCAL')
  expect(summary.text()).toContain('评审助手')
  expect(summary.text()).toContain('qwen3')
  expect(summary.text()).toContain('LOCAL')
  await wrapper.get('[data-settings-nav] button[data-section="roles"]').trigger('click')
  expect(wrapper.find('.config-context [data-quick-guide="roles"]').exists()).toBe(true)
  expect(wrapper.find('.config-context [data-quick-guide="agents"]').exists()).toBe(false)
  await wrapper.get('[data-settings-nav] button[data-section="handoff"]').trigger('click')
  expect(wrapper.find('.config-context [data-quick-guide="handoff"]').exists()).toBe(true)
})

it('opens guides from section tools without sending commands or losing drafts', async () => {
  const wrapper = await open()
  await wrapper.get('form').findAll('input')[0].setValue('保留草稿')
  const before = vi.mocked(command).mock.calls.length
  await wrapper.get('[data-guide-target="roles"] [data-open-guide="roles"]').trigger('click')
  expect(help.value).toEqual({ mode: 'guide', topic: 'roles' })
  expect((wrapper.get('form').findAll('input')[0].element as HTMLInputElement).value).toBe('保留草稿')
  expect(vi.mocked(command).mock.calls.length).toBe(before)
  closeHelp()
  await wrapper.get('.config-context [data-quick-guide="agents"] [data-open-guide="agents"]').trigger('click')
  expect(help.value).toEqual({ mode: 'guide', topic: 'agents' })
  expect(vi.mocked(command).mock.calls.length).toBe(before)
})

it('switches every settings section and dynamic notice between Chinese and English while keeping drafts', async () => {
  const wrapper = await open()
  const form = wrapper.get('form')
  await form.findAll('input')[0].setValue('草稿助手')
  const zh = wrapper.text()
  for (const text of ['模型与角色', '模型中心', '研究角色默认', '已配置模型', '研究模板', '新建交接配置']) {
    expect(zh).toContain(text)
  }
  setLocale('en')
  await settle()
  const en = wrapper.text()
  for (const text of [
    'Models & roles',
    'Model center',
    'Research role defaults',
    'Configured models',
    'Research templates',
    'New handoff configuration',
    'Save configuration',
    'Create model version',
    'Save role defaults',
    'Team templates',
    'Default agent',
    'Detected 2',
  ]) {
    expect(en).toContain(text)
  }
  expect(wrapper.get('[data-settings-nav]').text()).toContain('Handoff')
  expect(wrapper.find('.guide').text()).toContain('saved per project')
  expect((form.findAll('input')[0].element as HTMLInputElement).value).toBe('草稿助手')
  vi.mocked(command).mockResolvedValueOnce({ ok: true, id: 'profile-en-0001' })
  await form.trigger('submit')
  await settle()
  expect(form.text()).toContain('New version saved (profile-en)')
  setLocale('zh-CN')
  await settle()
  expect(form.text()).toContain('已保存新版本（profile-en）')
  expect(wrapper.text()).toContain('模型与角色')
})

it('translates profile check errors dynamically without changing the stored state flow', async () => {
  const wrapper = await open()
  vi.mocked(command).mockRejectedValueOnce(new Error('boom'))
  const list = wrapper.get('.profile-list')
  const check = list.findAll('button').find((item) => item.text().trim() === '静态检查')
  expect(check).toBeDefined()
  await check!.trigger('click')
  await settle()
  expect(list.text()).toContain('静态检查 · boom')
  setLocale('en')
  await settle()
  expect(list.text()).toContain('Static check · boom')
  expect(list.find('button').exists()).toBe(true)
  setLocale('zh-CN')
  await settle()
  expect(list.text()).toContain('静态检查 · boom')
})

it('keeps Chinese labels and accessible names used by installed browser flows', async () => {
  const wrapper = await open()
  expect(wrapper.find('select[aria-label="角色 负责人"]').exists()).toBe(true)
  const creator = wrapper.get('.profile-creator')
  expect(creator.find('select[aria-label="渠道模型通道"]').exists()).toBe(true)
  expect(creator.find('select[aria-label="渠道模型"]').exists()).toBe(true)
  expect(creator.find('select[aria-label="渠道模型强度"]').exists()).toBe(true)
  expect(creator.find('input[aria-label="渠道模型名称"]').exists()).toBe(true)
  expect(wrapper.find('.matrix-row').exists()).toBe(true)
  expect(wrapper.findAll('.matrix-row')).toHaveLength(5)
})

it('switches model creator, role template and agent errors between Chinese and English without losing inputs', async () => {
  const wrapper = await open()
  const creator = wrapper.get('.profile-creator')
  await creator.findAll('button').find((item) => item.text().trim() === '创建模型版本')!.trigger('click')
  await settle()
  expect(creator.text()).toContain('请选择模型')
  setLocale('en')
  await settle()
  expect(creator.text()).toContain('Select a model')
  setLocale('zh-CN')
  await settle()
  expect(creator.text()).toContain('请选择模型')

  const roles = wrapper.get('.role-settings')
  const templateButton = roles.findAll('button').find((item) => item.text().trim() === '存为团队模板')!
  await templateButton.trigger('click')
  await settle()
  expect(roles.get('.team-templates').text()).toContain('请填写团队模板名称')
  const limit = roles.get('input[aria-label="角色上限 研究员"]')
  await limit.setValue('abc')
  expect(roles.text()).toContain('需为 0 到 10000 的整数')
  setLocale('en')
  await settle()
  expect(roles.get('.team-templates').text()).toContain('Enter a team template name')
  expect(roles.text()).toContain('Must be an integer from 0 to 10000')
  const leadWay = roles.get('select[aria-label="Role Lead"]')
  expect(leadWay.findAll('option').map((item) => item.text())).toEqual([
    'Script (default)',
    'Manual handoff',
    'Codex · CLI · CODEX',
    'Cursor · CLI · CURSOR',
    '演示通道 · Compatible service · DEMO',
    '模型甲',
  ])
  expect((limit.element as HTMLInputElement).value).toBe('abc')
  setLocale('zh-CN')
  await settle()
  expect(roles.find('select[aria-label="角色 负责人"]').exists()).toBe(true)

  vi.mocked(command).mockRejectedValueOnce(new Error('AGENT_SETTINGS_STALE'))
  const agents = wrapper.get('.agent-settings')
  const toggle = agents.get('input[aria-label="启用 Codex"]')
  await toggle.setValue(false)
  await settle()
  expect(agents.get('.agent-op-error').text()).toContain('智能体设置已更新')
  setLocale('en')
  await settle()
  expect(agents.get('.agent-op-error').text()).toContain('Agent settings were updated')
  expect(agents.find('input[aria-label="Enable Codex"]').exists()).toBe(true)
})
