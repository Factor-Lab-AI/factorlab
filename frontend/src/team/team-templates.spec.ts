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
import { createRouter, createWebHashHistory } from 'vue-router'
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
    models: [{ id: 'gpt-6-luna', efforts: ['high', 'low'] }],
    revision: rev('a'),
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
const PROFILES = [
  {
    id: 'existingprofile0001',
    name: '已存命令模型',
    mode: 'command',
    provider: 'OTHER',
    model: 'gpt-6-luna',
    effort: 'low',
    revision: rev('b'),
  },
]
const TEMPLATE = {
  id: 'team0000000001',
  name: '稳健研究组',
  roles: {
    lead: 'manual',
    researcher: '',
    engineer: '',
    reviewer: 'existingprofile0001',
    analyst: '',
  },
  role_limits: { reviewer: 80 },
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

function select(scope: VueWrapper | DOMWrapper<Element>, label: string) {
  return scope.get(`select[aria-label="${label}"]`)
}

it('saves team templates with role limits and validates inputs', async () => {
  const teams: unknown[] = [TEMPLATE]
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/team') return {}
    if (path === '/api/studio/profiles') return PROFILES
    if (path === '/api/studio/channels') return CHANNELS
    if (path === '/api/studio/teams') return teams
    if (path === '/api/studio/templates') return []
    return []
  })
  vi.mocked(command).mockResolvedValueOnce({ ok: true, id: 'team0000000002' })
  const wrapper = mountSettings()
  await settle()
  const roles = wrapper.find('.role-settings')
  const templates = roles.find('.team-templates')
  expect(templates.exists(), 'team templates should exist').toBe(true)
  expect(templates.text()).toContain('稳健研究组')
  expect(templates.text()).toContain('负责人:人工')
  expect(templates.text()).toContain('审查:已存命令模型 ≤80')

  const nameInput = () => templates.get('input[aria-label="团队模板名称"]')
  const saveButton = () =>
    templates.findAll('button').find((item) => item.text().trim() === '存为团队模板')
  expect(saveButton(), 'save template button should exist').toBeDefined()
  await saveButton()!.trigger('click')
  await settle()
  expect(templates.find('[role="alert"]').text()).toContain('请填写团队模板名称')
  expect(command).not.toHaveBeenCalled()

  await nameInput().setValue('快速验证')
  await roles.get('input[aria-label="角色上限 负责人"]').setValue('120')
  await roles.get('input[aria-label="角色上限 算法"]').setValue('0')
  await roles.get('input[aria-label="角色上限 复盘"]').setValue('50')
  await roles.get('input[aria-label="角色上限 审查"]').setValue('10001')
  await saveButton()!.trigger('click')
  await settle()
  expect(templates.find('[role="alert"]').text()).toContain('需为 0 到 10000 的整数')
  expect(command).not.toHaveBeenCalled()
  await roles.get('input[aria-label="角色上限 审查"]').setValue('')
  await select(roles, '角色 复盘').setValue('manual')

  teams.push({
    id: 'team0000000002',
    name: '快速验证',
    roles: {
      lead: '',
      researcher: '',
      engineer: '',
      reviewer: '',
      analyst: 'manual',
    },
    role_limits: { lead: 120, engineer: 0, analyst: 50 },
  })
  vi.mocked(command).mockResolvedValueOnce({ ok: true, id: 'team0000000002' })
  await saveButton()!.trigger('click')
  await settle()
  expect(command).toHaveBeenLastCalledWith('teams', 'save', {
    name: '快速验证',
    roles: {
      lead: '',
      researcher: '',
      engineer: '',
      reviewer: '',
      analyst: 'manual',
    },
    role_limits: { lead: 120, engineer: 0, analyst: 50 },
  })
  expect(templates.text()).toContain('已保存团队模板')
  expect(templates.text()).toContain('快速验证')
  expect((nameInput().element as HTMLInputElement).value).toBe('')
  wrapper.unmount()
})

it('shows team template load failures and empty state', async () => {
  let calls = 0
  let fail = true
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/team') return {}
    if (path === '/api/studio/profiles') return PROFILES
    if (path === '/api/studio/channels') return CHANNELS
    if (path === '/api/studio/teams') {
      calls += 1
      if (fail) {
        fail = false
        throw new Error('团队模板读取失败')
      }
      return []
    }
    if (path === '/api/studio/templates') return []
    return []
  })
  const wrapper = mountSettings()
  await settle()
  const templates = () => wrapper.find('.team-templates')
  expect(templates().exists(), 'team templates should exist').toBe(true)
  expect(templates().text()).toContain('读取失败：团队模板读取失败')
  const retry = templates()
    .findAll('button')
    .find((item) => item.text().trim() === '重试')
  expect(retry, 'retry button should exist').toBeDefined()
  await retry!.trigger('click')
  await settle()
  expect(calls).toBe(2)
  expect(templates().text()).toContain('还没有团队模板')
  wrapper.unmount()
})

it('switches team template and duplicates it with a new name', async () => {
  const teams: unknown[] = [TEMPLATE]
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/team') return {}
    if (path === '/api/studio/profiles') return PROFILES
    if (path === '/api/studio/channels') return CHANNELS
    if (path === '/api/studio/teams') return teams
    if (path === '/api/studio/templates') return []
    return []
  })
  const wrapper = mountSettings()
  await settle()
  const roles = wrapper.find('.role-settings')
  const templates = () => roles.find('.team-templates')
  const entry = (name: string) =>
    templates()
      .findAll('.team-template-entry')
      .find((item) => item.find('strong').text() === name)!

  const firstEntry = entry('稳健研究组')
  const switchButton = firstEntry.findAll('button').find((item) => item.text().trim() === '切换')
  expect(switchButton, 'switch button should exist').toBeDefined()
  await switchButton!.trigger('click')
  await settle()
  expect((select(roles, '角色 负责人').element as HTMLSelectElement).value).toBe('manual')
  expect((select(roles, '角色 审查').element as HTMLSelectElement).value).toBe(
    'existingprofile0001',
  )
  expect((select(roles, '角色 研究员').element as HTMLSelectElement).value).toBe('')
  expect(
    (roles.get('input[aria-label="角色上限 审查"]').element as HTMLInputElement).value,
  ).toBe('80')
  expect(
    (roles.get('input[aria-label="角色上限 负责人"]').element as HTMLInputElement).value,
  ).toBe('')
  expect(templates().text()).toContain('已切换到团队模板「稳健研究组」')
  expect(command).not.toHaveBeenCalled()

  await firstEntry.findAll('button').find((item) => item.text().trim() === '复制')!.trigger('click')
  await settle()
  const copyInput = () => entry('稳健研究组').get('input[aria-label="副本名称 稳健研究组"]')
  expect((copyInput().element as HTMLInputElement).value).toBe('稳健研究组 副本')
  await entry('稳健研究组')
    .findAll('button')
    .find((item) => item.text().trim() === '取消')!
    .trigger('click')
  await settle()
  expect(
    entry('稳健研究组').find('input[aria-label="副本名称 稳健研究组"]').exists(),
  ).toBe(false)
  expect(command).not.toHaveBeenCalled()

  await entry('稳健研究组')
    .findAll('button')
    .find((item) => item.text().trim() === '复制')!
    .trigger('click')
  await settle()
  await copyInput().setValue('')
  await entry('稳健研究组')
    .findAll('button')
    .find((item) => item.text().trim() === '保存副本')!
    .trigger('click')
  await settle()
  expect(templates().find('[role="alert"]').text()).toContain('请填写副本名称')
  expect(command).not.toHaveBeenCalled()

  await copyInput().setValue('稳健研究组·二')
  teams.push({
    id: 'team0000000003',
    name: '稳健研究组·二',
    roles: TEMPLATE.roles,
    role_limits: TEMPLATE.role_limits,
  })
  vi.mocked(command).mockResolvedValueOnce({ ok: true, id: 'team0000000003' })
  await entry('稳健研究组')
    .findAll('button')
    .find((item) => item.text().trim() === '保存副本')!
    .trigger('click')
  await settle()
  expect(command).toHaveBeenLastCalledWith('teams', 'save', {
    name: '稳健研究组·二',
    roles: TEMPLATE.roles,
    role_limits: { reviewer: 80 },
  })
  expect(templates().text()).toContain('已复制为「稳健研究组·二」')
  expect(entry('稳健研究组·二').text()).toContain('稳健研究组·二')
  expect(
    entry('稳健研究组').find('input[aria-label="副本名称 稳健研究组"]').exists(),
  ).toBe(false)

  await entry('稳健研究组')
    .findAll('button')
    .find((item) => item.text().trim() === '复制')!
    .trigger('click')
  await settle()
  await copyInput().setValue('失败副本')
  vi.mocked(command).mockRejectedValueOnce(new Error('复制失败'))
  await entry('稳健研究组')
    .findAll('button')
    .find((item) => item.text().trim() === '保存副本')!
    .trigger('click')
  await settle()
  expect(templates().find('[role="alert"]').text()).toContain('复制失败')
  await entry('稳健研究组')
    .findAll('button')
    .find((item) => item.text().trim() === '取消')!
    .trigger('click')
  await settle()
  expect(
    entry('稳健研究组').find('input[aria-label="副本名称 稳健研究组"]').exists(),
  ).toBe(false)
  wrapper.unmount()
})

it('highlights model center shortcuts on the first screen', async () => {
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/team') return {}
    return []
  })
  const wrapper = mountSettings()
  await settle()
  const guide = wrapper.find('.guide')
  expect(guide.exists(), 'guide should exist').toBe(true)
  expect(guide.text()).toContain('不占用角色')
  expect(guide.text()).toContain('快速创建模型版本')
  const link = guide.find('button')
  expect(link.exists(), 'model center button should exist').toBe(true)
  expect(link.text()).toContain('模型中心')
  expect(wrapper.find('a[href="#model-center"]').exists()).toBe(false)
  expect(wrapper.find('#model-center').exists()).toBe(true)
  wrapper.unmount()
})

it('scrolls to model center from buttons without changing the hash route', async () => {
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/team') return {}
    return []
  })
  window.location.hash = '#/settings'
  const router = createRouter({
    history: createWebHashHistory(),
    routes: [
      { path: '/settings', component: Settings },
      { path: '/other', component: { template: '<div />' } },
    ],
  })
  await router.push('/settings')
  await router.isReady()
  const targets: Element[] = []
  const original = HTMLElement.prototype.scrollIntoView
  HTMLElement.prototype.scrollIntoView = function (this: HTMLElement) {
    targets.push(this)
  }
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  })
  const wrapper = mount(Settings, {
    global: { plugins: [router, [VueQueryPlugin, { queryClient: client }]] },
  })
  await settle()
  const guideButton = wrapper.find('.guide button')
  expect(guideButton.exists(), 'guide model center button should exist').toBe(true)
  expect(guideButton.text()).toContain('模型中心')
  expect(wrapper.find('a[href="#model-center"]').exists()).toBe(false)
  expect(window.location.hash).toBe('#/settings')
  await guideButton.trigger('click')
  expect(targets).toHaveLength(1)
  expect((targets[0] as HTMLElement).id).toBe('model-center')
  expect(window.location.hash).toBe('#/settings')
  expect(router.currentRoute.value.fullPath).toBe('/settings')
  const roleButton = wrapper.find('.role-settings button.textlink')
  expect(roleButton.exists(), 'role settings model center button should exist').toBe(true)
  expect(roleButton.text()).toContain('前往模型中心')
  await roleButton.trigger('click')
  expect(targets).toHaveLength(2)
  expect((targets[1] as HTMLElement).id).toBe('model-center')
  expect(window.location.hash).toBe('#/settings')
  wrapper.unmount()
  if (original) HTMLElement.prototype.scrollIntoView = original
  else delete (HTMLElement.prototype as unknown as Record<string, unknown>).scrollIntoView
})

it('creates pending channel profiles before saving a team template', async () => {
  const teams: unknown[] = []
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/team') return {}
    if (path === '/api/studio/profiles') return []
    if (path === '/api/studio/channels') return CHANNELS
    if (path === '/api/studio/teams') return teams
    if (path === '/api/studio/templates') return []
    return []
  })
  let created = 0
  const calls: Array<{ resource: string; action: string; payload: Record<string, unknown> }> = []
  vi.mocked(command).mockImplementation(
    async (resource: string, action: string, payload: object) => {
      const record = payload as Record<string, unknown>
      calls.push({ resource, action, payload: record })
      if (resource === 'profiles' && action === 'save') {
        created += 1
        return { ok: true, id: `profile0000000${created}` }
      }
      if (resource === 'teams' && action === 'save') {
        teams.push({
          id: 'team0000000005',
          name: record.name,
          roles: record.roles,
          role_limits: record.role_limits,
        })
        return { ok: true, id: 'team0000000005' }
      }
      return { ok: true }
    },
  )
  const wrapper = mountSettings()
  await settle()
  const roles = wrapper.find('.role-settings')
  const templates = () => roles.find('.team-templates')
  await select(roles, '角色 负责人').setValue('channel:CODEX')
  await select(roles, '负责人 模型').setValue('gpt-6-luna')
  await select(roles, '负责人 强度').setValue('high')
  await select(roles, '角色 研究员').setValue('channel:LOCAL')
  await select(roles, '研究员 模型').setValue('qwen')
  await roles.get('input[aria-label="角色上限 负责人"]').setValue('90')
  await templates().get('input[aria-label="团队模板名称"]').setValue('渠道模板')
  const saveButton = () =>
    templates().findAll('button').find((item) => item.text().trim() === '存为团队模板')!

  vi.mocked(command).mockRejectedValueOnce(new Error('模板配置创建失败'))
  await saveButton().trigger('click')
  await settle()
  expect(templates().find('[role="alert"]').text()).toContain('模板配置创建失败')
  expect((select(roles, '角色 负责人').element as HTMLSelectElement).value).toBe(
    'channel:CODEX',
  )
  expect(
    (templates().get('input[aria-label="团队模板名称"]').element as HTMLInputElement).value,
  ).toBe('渠道模板')
  expect(teams).toHaveLength(0)
  calls.length = 0

  await saveButton().trigger('click')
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
      resource: 'teams',
      action: 'save',
      payload: {
        name: '渠道模板',
        roles: {
          lead: 'profile00000001',
          researcher: 'profile00000002',
          engineer: '',
          reviewer: '',
          analyst: '',
        },
        role_limits: { lead: 90 },
      },
    },
  ])
  expect(templates().text()).toContain('已保存团队模板')
  expect(templates().text()).toContain('渠道模板')
  expect((select(roles, '角色 负责人').element as HTMLSelectElement).value).toBe(
    'profile00000001',
  )
  expect((select(roles, '角色 研究员').element as HTMLSelectElement).value).toBe(
    'profile00000002',
  )
  expect(roles.find('select[aria-label="负责人 模型"]').exists()).toBe(false)
  wrapper.unmount()
})

it('explains project scope for team templates', async () => {
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/team') return {}
    if (path === '/api/studio/profiles') return []
    if (path === '/api/studio/channels') return []
    if (path === '/api/studio/teams') return []
    if (path === '/api/studio/templates') return []
    return []
  })
  const wrapper = mountSettings()
  await settle()
  expect(wrapper.find('.team-templates').text()).toContain('按项目保存')
  wrapper.unmount()
})

it('does not announce template or profile success without a version id', async () => {
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path.endsWith('/team')) return {}
    if (path.endsWith('/teams')) return [TEMPLATE]
    if (path.endsWith('/channels')) return CHANNELS
    return []
  })
  vi.mocked(command).mockResolvedValue({ok:true})
  const wrapper = mountSettings()
  await settle()
  const click = async (label: string) => {
    await wrapper.findAll('button').find(button => button.text() === label)!.trigger('click')
    await settle()
  }
  const name = wrapper.get('[aria-label="团队模板名称"]')
  const templates = wrapper.get('.team-templates')
  await name.setValue('验证中')
  await click('存为团队模板')
  expect(templates.text()).not.toContain('已保存团队模板')
  expect(templates.text()).toContain('未返回版本标识')
  expect((name.element as HTMLInputElement).value).toBe('验证中')
  await click('复制')
  await click('保存副本')
  expect(templates.text()).not.toContain('已复制为')
  expect(templates.text()).toContain('未返回版本标识')
  await wrapper.get('[aria-label="渠道模型通道"]').setValue('CODEX')
  await wrapper.get('[aria-label="渠道模型"]').setValue('gpt-6-luna')
  await click('创建模型版本')
  expect(wrapper.get('.profile-creator').text()).toContain('未返回版本标识')
  expect(wrapper.get('.profile-creator').text()).not.toContain('已创建模型版本')
  const form = wrapper.get('form')
  await form.get('input').setValue('手动回复')
  await form.trigger('submit')
  await settle()
  expect(form.text()).toContain('未返回版本标识')
  expect(form.text()).not.toContain('已保存新版本')
})

it('distinguishes same-name profiles and templates while preserving unknown references', async () => {
  const profiles = [
    {
      id: 'aaaaaaaaaaaaaaaa',
      name: '同名模型',
      mode: 'cli',
      provider: 'CODEX',
      model: 'gpt-6-luna',
      effort: 'high',
      revision: rev('a'),
    },
    {
      id: 'bbbbbbbbbbbbbbbb',
      name: '同名模型',
      mode: 'command',
      provider: 'LOCAL',
      model: 'qwen',
      effort: 'low',
      revision: rev('b'),
    },
    {
      id: 'cccccccccccccccc',
      name: '同名模型',
      mode: 'manual',
    },
  ]
  const teams = [
    {
      id: 'team-aaaaaaaa0001',
      name: '同名团队',
      roles: {
        lead: 'aaaaaaaaaaaaaaaa',
        researcher: 'bbbbbbbbbbbbbbbb',
        engineer: 'missingprofile12345',
        reviewer: 'cccccccccccccccc',
        analyst: 'manual',
      },
      role_limits: { lead: 3, reviewer: 5 },
    },
    {
      id: 'team-bbbbbbbb0002',
      name: '同名团队',
      roles: {
        lead: '',
        researcher: '',
        engineer: '',
        reviewer: '',
        analyst: '',
      },
      role_limits: {},
    },
  ]
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/team') return {}
    if (path === '/api/studio/profiles') return profiles
    if (path === '/api/studio/channels') return CHANNELS
    if (path === '/api/studio/teams') return teams
    if (path === '/api/studio/templates') return []
    return []
  })
  const wrapper = mountSettings()
  await settle()
  const roles = wrapper.find('.role-settings')
  const ways = select(roles, '角色 负责人')
  expect(
    ways
      .findAll('option')
      .filter((item) =>
        ['aaaaaaaaaaaaaaaa', 'bbbbbbbbbbbbbbbb', 'cccccccccccccccc'].includes(
          item.attributes('value') ?? '',
        ),
      )
      .map((item) => item.text()),
  ).toEqual([
    '同名模型（gpt-6-luna · high · CODEX · 版本 aaaaaaaaaa）',
    '同名模型（qwen · low · LOCAL · 版本 bbbbbbbbbb）',
    '同名模型（人工交接 · 版本 cccccccccc）',
  ])

  const templates = roles.find('.team-templates')
  const entries = templates.findAll('.team-template-entry')
  expect(entries).toHaveLength(2)
  expect(entries[0].text()).toContain('版本 team-aaaaa')
  expect(entries[1].text()).toContain('版本 team-bbbbb')
  const summary = entries[0].find('.template-info').text()
  expect(summary).toContain(
    '负责人:同名模型（gpt-6-luna · high · CODEX · 版本 aaaaaaaaaa） ≤3',
  )
  expect(summary).toContain('研究员:同名模型（qwen · low · LOCAL · 版本 bbbbbbbbbb）')
  expect(summary).toContain('算法:配置 missingpro')
  expect(summary).toContain('审查:同名模型（人工交接 · 版本 cccccccccc） ≤5')
  expect(summary).toContain('复盘:人工')

  await entries[0]
    .findAll('button')
    .find((item) => item.text().trim() === '切换')!
    .trigger('click')
  await settle()
  expect((select(roles, '角色 负责人').element as HTMLSelectElement).value).toBe(
    'aaaaaaaaaaaaaaaa',
  )
  expect((select(roles, '角色 算法').element as HTMLSelectElement).value).toBe(
    'missingprofile12345',
  )
  expect(
    select(roles, '角色 算法')
      .findAll('option')
      .find((item) => item.attributes('value') === 'missingprofile12345')
      ?.text(),
  ).toBe('配置 missingpro')
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()
})
