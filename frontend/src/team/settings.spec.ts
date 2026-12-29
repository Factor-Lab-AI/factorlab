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
import { createMemoryHistory, createRouter } from 'vue-router'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { command, get } from '../api'
import Settings from '../Settings.vue'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => vi.resetAllMocks())

const profiles = [
  {
    id: 'abcdefghijklmnop',
    name: '模型甲',
    model: 'qwen2.5-7b',
    mode: 'compatible',
    provider: 'EXAMPLE',
  },
  { id: '1234567890abcdef', name: '人工配置', model: 'manual', mode: 'manual' },
]
const teamRoles = {
  lead: '',
  researcher: 'manual',
  engineer: 'abcdefghijklmnop',
  reviewer: '',
  analyst: 'manual',
}
const templates = [
  { id: 'template-1', name: '模板一', config: { layer: 'L2', generations: 3, budget: 12 } },
]

async function settle() {
  await flushPromises()
  await flushPromises()
}

function mockApi(overrides: Record<string, unknown> = {}) {
  const data: Record<string, unknown> = {
    '/api/studio/profiles': profiles,
    '/api/studio/templates': templates,
    '/api/studio/team': teamRoles,
    ...overrides,
  }
  vi.mocked(get).mockImplementation(async (path) => {
    const result = data[path]
    if (result instanceof Error) throw result
    return result
  })
  vi.mocked(command).mockResolvedValue({ ok: true })
}

async function open() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/settings', component: Settings },
      { path: '/research', component: { template: '<div />' } },
    ],
  })
  await router.push('/settings')
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  })
  const wrapper = mount(Settings, {
    global: { plugins: [router, [VueQueryPlugin, { queryClient: client }]] },
  })
  await settle()
  return wrapper
}

function section(wrapper: VueWrapper, selector: string) {
  const found = wrapper.find(selector)
  expect(found.exists(), `${selector} should exist`).toBe(true)
  return found
}

async function clickButton(scope: VueWrapper | DOMWrapper<Element>, text: string) {
  const button = scope.findAll('button').find((item) => item.text().trim() === text)
  expect(button, `button ${text} should exist`).toBeDefined()
  await button!.trigger('click')
  await settle()
  return button!
}

function selectValue(select: DOMWrapper<Element>) {
  return (select.element as HTMLSelectElement).value
}

it('test_loads_team_defaults_roles_and_templates', async () => {
  mockApi()
  const wrapper = await open()
  const roles = section(wrapper, '.role-settings')
  const selects = roles.findAll('select[aria-label^="角色"]')
  expect(selects).toHaveLength(5)
  expect(selects.map((item) => item.attributes('aria-label'))).toEqual([
    '角色 负责人',
    '角色 研究员',
    '角色 算法',
    '角色 审查',
    '角色 复盘',
  ])
  expect(selects.map(selectValue)).toEqual([
    '',
    'manual',
    'abcdefghijklmnop',
    '',
    'manual',
  ])
  expect(selects[0].findAll('option').map((item) => [item.attributes('value'), item.text()])).toEqual([
    ['', '脚本（默认）'],
    ['manual', '人工交接'],
    ['abcdefghijklmnop', '模型甲'],
    ['1234567890abcdef', '人工配置'],
  ])
  const rolesText = roles.text()
  expect(rolesText).toContain('负责人')
  expect(rolesText).toContain('研究员')
  expect(rolesText).toContain('算法')
  expect(rolesText).toContain('审查')
  expect(rolesText).toContain('复盘')
  expect(rolesText).toContain('默认分工按项目保存，重启或切换运行后继续复用')

  const profilesSection = section(wrapper, '.profile-list')
  expect(profilesSection.text()).toContain('模型甲')
  expect(profilesSection.text()).toContain('qwen2.5-7b · EXAMPLE · 版本 abcdefghij')
  expect(profilesSection.text()).toContain('人工配置')
  expect(profilesSection.text()).toContain('人工交接')
  expect(
    profilesSection.findAll('button').filter((item) => item.text().trim() === '测试连接'),
  ).toHaveLength(1)

  const templatesSection = section(wrapper, '.template-list')
  expect(templatesSection.text()).toContain('模板一')
  expect(templatesSection.text()).toContain('L2 · 3 代 · 预算 12')
  const links = templatesSection.findAll('a')
  expect(links.map((item) => item.attributes('href'))).toEqual([
    '/research?new=1',
    '/research?template=template-1',
  ])
  expect(links[1].text().trim()).toBe('套用')
  const guide = wrapper.find('.guide')
  expect(guide.text()).toContain('按项目保存')
  expect(guide.text()).toContain('普通项目默认允许本机模型调用')
  expect(guide.text()).toContain('静态检查不会连接模型')
  expect(guide.text()).toContain('连接测试点击后即发起探测')
  expect(guide.text()).toContain('试调会发送合成请求并可能产生费用，确认后才会发起')
  expect(guide.text()).toContain('宿主可显式禁用')
  expect(guide.text()).toContain('内置演示始终关闭')
  expect(guide.text()).not.toContain('默认关闭')
  expect(guide.text()).not.toContain('FACTORLAB_ENABLE_MODEL_CALLS')
  const form = wrapper.find('form')
  await form.get('select').setValue('compatible')
  expect(form.text()).toContain('按项目保存')
  expect(form.text()).toContain('普通项目默认允许真实外部调用')
  expect(form.text()).toContain('宿主可显式禁用')
  expect(form.text()).toContain('内置演示始终关闭')
  expect(form.text()).not.toContain('默认关闭')
  expect(form.text()).not.toContain('需要设置')
  expect(form.text()).not.toContain('FACTORLAB_ENABLE_MODEL_CALLS')
  expect(wrapper.text()).not.toMatch(/标普|受限公式/)
})

it('test_saves_role_defaults_and_handles_errors', async () => {
  mockApi()
  const wrapper = await open()
  const roles = section(wrapper, '.role-settings')
  const selects = roles.findAll('select')
  await selects[0].setValue('manual')
  await selects[3].setValue('1234567890abcdef')
  await selects[4].setValue('')
  let release: (value: Record<string, unknown>) => void = () => {}
  vi.mocked(command).mockImplementationOnce(
    () =>
      new Promise<Record<string, unknown>>((resolve) => {
        release = resolve
      }),
  )
  const saveButton = roles
    .findAll('button')
    .find((item) => item.text().trim() === '保存默认分工')
  expect(saveButton, 'save button should exist').toBeDefined()
  await saveButton!.trigger('click')
  await nextTick()
  expect(saveButton!.attributes('disabled')).toBeDefined()
  expect(command).toHaveBeenLastCalledWith('team', 'save', {
    roles: {
      lead: 'manual',
      researcher: 'manual',
      engineer: 'abcdefghijklmnop',
      reviewer: '1234567890abcdef',
      analyst: '',
    },
  })
  release({ ok: true, roles: teamRoles })
  await settle()
  expect(roles.text()).toContain('已保存角色默认')
  expect(saveButton!.attributes('disabled')).toBeUndefined()
  vi.mocked(command).mockRejectedValueOnce(new Error('角色保存失败'))
  await saveButton!.trigger('click')
  await settle()
  expect(roles.find('[role="alert"]').text()).toContain('角色保存失败')
})

it('test_probes_connection_and_distinguishes_results', async () => {
  mockApi()
  const wrapper = await open()
  const profilesSection = section(wrapper, '.profile-list')
  const probeButton = () => {
    const found = profilesSection
      .findAll('button')
      .find((item) => item.text().trim() === '测试连接')
    expect(found, 'probe button should exist').toBeDefined()
    return found!
  }
  vi.mocked(command).mockResolvedValueOnce({
    ok: true,
    ready: true,
    reason: 'MODEL_AVAILABLE',
  })
  await probeButton().trigger('click')
  await settle()
  expect(command).toHaveBeenLastCalledWith('team', 'probe', {
    profile_id: 'abcdefghijklmnop',
  })
  expect(profilesSection.text()).toContain('实际探测通过：连接成功，模型可用')
  vi.mocked(command).mockResolvedValueOnce({
    ok: true,
    ready: false,
    reason: 'MODEL_UNAVAILABLE',
  })
  await probeButton().trigger('click')
  await settle()
  expect(profilesSection.text()).toContain(
    '实际探测未通过：已连接，但模型不在服务清单中',
  )
  vi.mocked(command).mockResolvedValueOnce({
    ok: true,
    ready: false,
    reason: 'NEW_REASON',
  })
  await probeButton().trigger('click')
  await settle()
  expect(profilesSection.text()).toContain('未识别的结果（NEW_REASON）')
  vi.mocked(command).mockRejectedValueOnce(new Error('探测失败'))
  await probeButton().trigger('click')
  await settle()
  expect(profilesSection.find('[role="alert"]').text()).toContain('探测失败')
})

it('test_shows_pending_probe_state', async () => {
  mockApi()
  const wrapper = await open()
  const profilesSection = section(wrapper, '.profile-list')
  let release: (value: Record<string, unknown>) => void = () => {}
  vi.mocked(command).mockImplementationOnce(
    () =>
      new Promise<Record<string, unknown>>((resolve) => {
        release = resolve
      }),
  )
  const button = profilesSection
    .findAll('button')
    .find((item) => item.text().trim() === '测试连接')
  expect(button, 'probe button should exist').toBeDefined()
  await button!.trigger('click')
  await nextTick()
  expect(profilesSection.text()).toContain('测试中…')
  expect(button!.attributes('disabled')).toBeDefined()
  release({ ok: true, ready: true, reason: 'MODEL_AVAILABLE' })
  await settle()
  expect(profilesSection.text()).toContain('实际探测通过：连接成功，模型可用')
  expect(button!.text().trim()).toBe('测试连接')
  expect(button!.attributes('disabled')).toBeUndefined()
})

it('test_errors_and_retries_for_team_profiles_templates', async () => {
  let teamCalls = 0
  let profileCalls = 0
  let templateCalls = 0
  vi.mocked(get).mockImplementation(async (path) => {
    if (path === '/api/studio/team') {
      teamCalls += 1
      if (teamCalls === 1) throw new Error('团队读取失败')
      return teamRoles
    }
    if (path === '/api/studio/profiles') {
      profileCalls += 1
      if (profileCalls === 1) throw new Error('配置读取失败')
      return profiles
    }
    if (path === '/api/studio/templates') {
      templateCalls += 1
      if (templateCalls === 1) throw new Error('模板读取失败')
      return templates
    }
    return undefined
  })
  const wrapper = await open()
  const roles = section(wrapper, '.role-settings')
  const profilesSection = section(wrapper, '.profile-list')
  const templatesSection = section(wrapper, '.template-list')
  expect(roles.text()).toContain('读取失败：团队读取失败')
  expect(profilesSection.text()).toContain('读取失败：配置读取失败')
  expect(profilesSection.text()).not.toContain('默认使用内置脚本')
  expect(templatesSection.text()).toContain('读取失败：模板读取失败')
  await clickButton(roles, '重试')
  await clickButton(profilesSection, '重试')
  await clickButton(templatesSection, '重试')
  expect(teamCalls).toBe(2)
  expect(profileCalls).toBe(2)
  expect(templateCalls).toBe(2)
  expect(roles.text()).not.toContain('读取失败')
  expect(selectValue(roles.findAll('select')[1])).toBe('manual')
  expect(profilesSection.text()).toContain('模型甲')
  expect(templatesSection.text()).toContain('模板一')
})

it('test_empty_states_and_unknown_saved_role', async () => {
  mockApi({
    '/api/studio/profiles': [],
    '/api/studio/templates': [],
    '/api/studio/team': {
      lead: 'missingprofile123',
      researcher: '',
      engineer: '',
      reviewer: '',
      analyst: '',
    },
  })
  const wrapper = await open()
  const roles = section(wrapper, '.role-settings')
  const selects = roles.findAll('select')
  expect(selectValue(selects[0])).toBe('missingprofile123')
  const options = selects[0].findAll('option')
  expect(options.map((item) => item.attributes('value'))).toEqual([
    '',
    'manual',
    'missingprofile123',
  ])
  expect(options[2].text()).toBe('配置 missingpro')
  const profilesSection = section(wrapper, '.profile-list')
  expect(profilesSection.text()).toContain('默认使用内置脚本')
  const templatesSection = section(wrapper, '.template-list')
  expect(templatesSection.text()).toContain('在新建研究时保存参数，后续可直接套用。')
})

it('test_creates_profile_version_and_keeps_template_apply', async () => {
  mockApi()
  const wrapper = await open()
  const profilesSection = section(wrapper, '.profile-list')
  const templatesSection = section(wrapper, '.template-list')
  expect(templatesSection.find('a[href="/research?new=1"]').exists()).toBe(true)
  expect(templatesSection.find('a[href="/research?template=template-1"]').text().trim()).toBe(
    '套用',
  )
  const form = wrapper.find('form')
  expect(form.exists()).toBe(true)
  await form.findAll('input')[0].setValue('服务A')
  await form.find('select').setValue('compatible')
  expect(form.text()).toContain('FACTORLAB_LOCAL_BASE_URL')
  const inputs = form.findAll('input')
  await inputs[1].setValue('qwen2.5-7b')
  await inputs[2].setValue('local')
  vi.mocked(command)
    .mockRejectedValueOnce(new Error('VERSION_CONFLICT'))
    .mockResolvedValueOnce({ ok: true, id: 'second-profile' })
  await form.trigger('submit')
  await settle()
  expect(form.find('[role="alert"]').text()).toContain('VERSION_CONFLICT')
  await form.trigger('submit')
  await settle()
  expect(form.text()).toContain('已保存新版本')
  expect(command).toHaveBeenLastCalledWith(
    'profiles',
    'save',
    expect.objectContaining({
      name: '服务A',
      mode: 'compatible',
      provider: 'LOCAL',
      model: 'qwen2.5-7b',
    }),
  )
  expect(profilesSection.text()).toContain('版本 abcdefghij')
})

it('distinguishes same-name research templates by version and states project run scope', async () => {
  mockApi({
    '/api/studio/templates': [
      {
        id: 'template-aaaa0001',
        name: '同名模板',
        config: { layer: 'L2', generations: 3, budget: 12 },
      },
      {
        id: 'template-bbbb0002',
        name: '同名模板',
        config: { layer: 'L2', generations: 3, budget: 12 },
      },
    ],
  })
  const wrapper = await open()
  const templatesSection = section(wrapper, '.template-list')
  const entries = templatesSection.findAll('.entry')
  expect(entries).toHaveLength(2)
  expect(entries[0].text()).toContain('版本 template-a')
  expect(entries[1].text()).toContain('版本 template-b')
  expect(entries[0].find('a').attributes('href')).toBe(
    '/research?template=template-aaaa0001',
  )
  expect(entries[1].find('a').attributes('href')).toBe(
    '/research?template=template-bbbb0002',
  )
  expect(entries[0].find('a').text().trim()).toBe('套用')
  expect(entries[1].find('a').text().trim()).toBe('套用')

  const guide = wrapper.find('.guide')
  expect(guide.text()).toContain('按项目保存')
  const form = wrapper.find('form')
  expect(form.text()).toContain('按项目保存')
  await form.get('select').setValue('compatible')
  expect(form.text()).toContain('按项目保存')

  vi.mocked(command).mockResolvedValueOnce({ ok: true, id: 'savedprofile0001' })
  await form.get('input').setValue('同名交接')
  await form.trigger('submit')
  await settle()
  expect(form.text()).toContain('已保存新版本（savedprofi）')
  expect(form.text()).toContain('按项目保存')
  wrapper.unmount()
})

it('expresses project-scoped persistence consistently', async () => {
  mockApi()
  const wrapper = await open()
  for (const selector of [
    '.guide',
    '.role-settings',
    '.team-templates',
    '#model-center',
    '.profile-list',
  ]) {
    const region = wrapper.find(selector)
    expect(region.exists(), `${selector} should exist`).toBe(true)
    expect(region.text(), `${selector} scope`).toContain('按项目保存')
  }
  const form = wrapper.find('form')
  expect(form.text()).toContain('按项目保存')
  await form.get('select').setValue('compatible')
  expect(form.text()).toContain('按项目保存')
  wrapper.unmount()
})

it('does not send hidden compatible values when saving a manual handoff profile', async () => {
  mockApi()
  const wrapper = await open()
  const form = wrapper.find('form')
  await form.get('select').setValue('compatible')
  let inputs = form.findAll('input')
  await inputs[0].setValue('人工助手')
  await inputs[1].setValue('sk-secret-token')
  await inputs[2].setValue('bad alias!')
  vi.mocked(command).mockResolvedValueOnce({ ok: true, id: 'manualprofile01' })
  await form.get('select').setValue('manual')
  expect(form.text()).not.toContain('sk-secret-token')
  expect(form.find('[role="alert"]').exists()).toBe(false)
  await form.trigger('submit')
  await settle()
  expect(command).toHaveBeenLastCalledWith('profiles', 'save', {
    name: '人工助手',
    mode: 'manual',
    provider: 'LOCAL',
    model: 'custom',
  })
  const manualCall = JSON.stringify(vi.mocked(command).mock.calls.at(-1))
  expect(manualCall).not.toContain('secret')
  expect(manualCall).not.toContain('bad alias')

  await form.get('select').setValue('compatible')
  inputs = form.findAll('input')
  await inputs[0].setValue('兼容助手')
  await inputs[1].setValue('qwen2.5')
  await inputs[2].setValue('local')
  vi.mocked(command).mockResolvedValueOnce({ ok: true, id: 'compatible0001' })
  await form.trigger('submit')
  await settle()
  expect(command).toHaveBeenLastCalledWith('profiles', 'save', {
    name: '兼容助手',
    mode: 'compatible',
    provider: 'LOCAL',
    model: 'qwen2.5',
  })
  wrapper.unmount()
})

it('clears stale settings results and ignores results for changed form values', async () => {
  mockApi()
  const wrapper = await open()
  const form = wrapper.find('form')
  await form.get('select').setValue('compatible')
  const inputs = form.findAll('input')
  await inputs[0].setValue('服务甲')
  await inputs[1].setValue('qwen')
  await inputs[2].setValue('local')
  let finish!: (value: object) => void
  vi.mocked(command).mockImplementationOnce(
    () => new Promise((resolve) => { finish = resolve }),
  )
  await form.trigger('submit')
  await settle()
  await inputs[1].setValue('llama')
  finish({ ok: true, id: 'version000000001' })
  await settle()
  expect(form.text()).not.toContain('已保存新版本')
  expect((inputs[1].element as HTMLInputElement).value).toBe('llama')

  vi.mocked(command).mockResolvedValueOnce({ ok: true, id: 'version000000002' })
  await form.trigger('submit')
  await settle()
  expect(form.text()).toContain('已保存新版本（version000）')
  await form.findAll('input')[1].setValue('qwen')
  expect(form.text()).not.toContain('已保存新版本')

  vi.mocked(command).mockRejectedValueOnce(new Error('VERSION_CONFLICT'))
  await form.trigger('submit')
  await settle()
  expect(form.find('[role="alert"]').text()).toContain('VERSION_CONFLICT')
  await form.findAll('input')[2].setValue('other')
  expect(form.find('[role="alert"]').exists()).toBe(false)
  wrapper.unmount()
})

it('labels the original saved handoff and leaves the next name unsaved', async () => {
  mockApi()
  const wrapper = await open()
  const form = wrapper.get('form')
  const name = form.get('input')
  await name.setValue('临时交接')
  let complete!: (result: object) => void
  vi.mocked(command).mockImplementationOnce(() => new Promise(resolve => { complete = resolve }))
  await form.trigger('submit')
  await name.setValue('下一次交接')
  complete({ok:true,id:'manual-one'})
  await settle()
  expect(form.text()).toContain('manual-one')
  expect(form.text()).toContain('「临时交接」')
  expect(form.text()).toContain('当前名称尚未保存')
  expect((name.element as HTMLInputElement).value).toBe('下一次交接')
  await name.setValue('第三次交接')
  expect(form.text()).not.toContain('manual-one')
  expect(command).toHaveBeenCalledTimes(1)
  wrapper.unmount()
})

it('opens project history as a full settings section without invoking models', async () => {
  mockApi({'/api/studio/preferences': {
    schema:1,project_id:'p',revision:'r',agents:{id:'agent',value:{default:{},models:{},disabled:[]}},
    roles:{id:'role',value:teamRoles},chat:{},history:{chat:{},agents:[],roles:[]},
  }})
  const wrapper=await open()
  expect(wrapper.find('[data-section=history]').exists()).toBe(true)
  await wrapper.get('[data-section=history]').trigger('click')
  await settle()
  expect(wrapper.get('[data-preference-history]').isVisible()).toBe(true)
  expect(wrapper.find('button[data-open-guide=history]').exists()).toBe(true)
  expect(wrapper.get('[data-history-kind=roles]').text()).toContain('模型甲')
  expect(command).not.toHaveBeenCalled()
})
