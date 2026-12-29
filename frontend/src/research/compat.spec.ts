// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { CommandNotice } from '../command-notice'
import { command, get } from '../api'
import JobForm from './JobForm.vue'
import Page from './Page.vue'
import { defaultConfig } from './logic'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))
afterEach(() => {
  vi.resetAllMocks()
  localStorage.clear()
})

const profiles = [
  {
    id: 'p1',
    name: '模型一',
    model: 'gpt-5',
    mode: 'cli',
    provider: 'CODEX',
    effort: 'high',
  },
  { id: 'p3', name: '人工', model: 'manual', mode: 'manual' },
]

const options = {
  project: 'orchard',
  project_id: '7'.repeat(32),
  run_id: '1'.repeat(64),
  framework: '0.1.0',
  fills: 25,
  releases: {},
  catalog: {
    L2: [{ id: 'slope', version: 'A', params: { window: 4 }, choices: { window: [4, 8] } }],
    L3: [],
    L4: [],
  },
}

const teamTemplates = [
  {
    id: 't1',
    name: '模板一',
    roles: { lead: 'p1', researcher: '', engineer: 'manual', reviewer: '', analyst: '' },
    role_limits: { lead: 2, engineer: 5 },
  },
]

function designInitial(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    ...defaultConfig(),
    name: '团队研究',
    design: {
      version: 2,
      mode: 'explore',
      hypothesis: '',
      formula: '',
      roles: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' },
      max_calls: 8,
      role_limits: {},
      ...overrides,
    },
  }
}

async function settle() {
  await flushPromises()
  await nextTick()
  await flushPromises()
}

function must(w: VueWrapper | DOMWrapper<Element>, selector: string) {
  const found = w.find(selector)
  expect(found.exists(), `missing selector ${selector}`).toBe(true)
  return found
}

function buttonIn(w: VueWrapper | DOMWrapper<Element>, text: string) {
  const found = w.findAll('button').find((button) => button.text().trim() === text)
  expect(found, `missing button ${text}`).toBeDefined()
  return found as DOMWrapper<Element>
}

interface MountOptions {
  initial?: Record<string, unknown>
  data?: Record<string, unknown>
  profiles?: unknown
}

async function mountForm(opts: MountOptions = {}) {
  const data: Record<string, unknown> = {
    team: { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' },
    channels: [],
    teams: teamTemplates,
    ...(opts.data ?? {}),
  }
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    const key = path.replace('/api/studio/', '')
    const value = data[key]
    if (value instanceof Error) throw value
    if (value === undefined) throw new Error(`未找到 ${key}`)
    return value as never
  })
  vi.mocked(command).mockReset().mockResolvedValue({ ok: true } as never)
  const wrapper = mount(JobForm, {
    props: {
      initial: (opts.initial ?? designInitial()) as never,
      profiles: (opts.profiles ?? profiles) as never,
      options: options as never,
      optionsError: null,
      startBusy: false,
      templateBusy: false,
      error: null,
      notice: null,
      source: 'new',
    } as never,
  })
  await settle()
  return { wrapper, data }
}

it('offers visible links between five-role and legacy research paths', async () => {
  const { wrapper } = await mountForm()
  const legacyLink = must(wrapper, 'a[href="#/research?new=1&legacy=1"]')
  expect(legacyLink.text()).toContain('脚本')
  const legacy = await mountForm({
    initial: { ...defaultConfig(), name: '脚本研究', params: { plugin: 'slope' } },
  })
  const designLink = must(legacy.wrapper, 'a[href="#/research?new=1"]')
  expect(designLink.text()).toContain('五角色')
})

it('recovers team default failures and clears removed template selections on refresh', async () => {
  const { wrapper, data } = await mountForm({
    data: { team: new Error('团队离线') },
  })
  expect(must(wrapper, '.team-error').text()).toContain('团队离线')
  data.team = { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' }
  await buttonIn(wrapper, '重新加载团队').trigger('click')
  await settle()
  expect(wrapper.find('.team-error').exists()).toBe(false)
  expect((must(wrapper, '#role-lead').element as HTMLSelectElement).value).toBe('p1')

  await must(wrapper, '#team-template').setValue('t1')
  await buttonIn(wrapper, '复制到本次运行').trigger('click')
  await settle()
  expect(wrapper.text()).toContain('已复制团队模板「模板一」到本次运行')
  data.teams = []
  await buttonIn(wrapper, '刷新团队模板').trigger('click')
  await settle()
  expect(wrapper.text()).not.toContain('已复制团队模板「模板一」到本次运行')
  expect(must(wrapper, '#team-template').findAll('option')).toHaveLength(1)
  expect(wrapper.text()).toContain('暂无团队模板')

  const badChannel = await mountForm({ data: { channels: 'bad' } })
  expect(must(badChannel.wrapper, '.channel-error').text()).toContain('渠道目录响应格式异常')
  const badTeams = await mountForm({ data: { teams: 'bad' } })
  expect(must(badTeams.wrapper, '.team-template-error').text()).toContain('团队模板响应格式异常')
})

it('restores a single role to its template and closes confirmation when the form changes', async () => {
  const { wrapper } = await mountForm()
  await must(wrapper, '#team-template').setValue('t1')
  await buttonIn(wrapper, '复制到本次运行').trigger('click')
  await settle()
  await must(wrapper, '#role-lead').setValue('')
  await must(wrapper, '#role-limit-lead').setValue('9')
  await wrapper.findAll('.role-field')[0].get('.role-reset').trigger('click')
  await settle()
  expect((must(wrapper, '#role-lead').element as HTMLSelectElement).value).toBe('p1')
  expect((must(wrapper, '#role-limit-lead').element as HTMLInputElement).value).toBe('2')
  await wrapper.get('form').trigger('submit')
  await settle()
  expect(wrapper.find('.start-confirm').exists()).toBe(true)
  await must(wrapper, '#design-max-calls').setValue('5')
  await settle()
  expect(wrapper.find('.start-confirm').exists()).toBe(false)
  expect(wrapper.emitted('submit')).toBeUndefined()
})

it('renders profile check rejection and local failure states', async () => {
  const { wrapper } = await mountForm({
    profiles: [
      profiles[0],
      { id: 'p2', name: '模型二', model: 'local-m', mode: 'command', provider: 'LOCAL', effort: '' },
    ],
  })
  vi.mocked(command).mockResolvedValueOnce({ ok: false, reason: 'STATIC_BAD' } as never)
  const row = wrapper.findAll('.role-field')[0]
  await buttonIn(row, '静态检查').trigger('click')
  await settle()
  expect(row.text()).toContain('静态检查失败')
  expect(row.text()).toContain('STATIC_BAD')
  vi.mocked(command).mockRejectedValueOnce(new Error('网络中断'))
  await buttonIn(row, '连接检查').trigger('click')
  await settle()
  expect(row.text()).toContain('连接检查失败')
  expect(row.text()).toContain('网络中断')
  vi.mocked(command).mockRejectedValueOnce('命令炸了')
  await buttonIn(row, '静态检查').trigger('click')
  await settle()
  expect(row.text()).toContain('命令炸了')
})

it('supports the legacy page path without loading team defaults', async () => {
  const data: Record<string, unknown> = {
    jobs: [],
    templates: [],
    profiles,
    options,
    team: { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' },
    channels: [],
    teams: [],
  }
  vi.mocked(get).mockReset().mockImplementation(async (url: string) => {
    const key = url.replace('/api/studio/', '')
    const value = data[key]
    if (value === undefined) throw new Error(`未找到 ${key}`)
    return value as never
  })
  vi.mocked(command).mockReset().mockResolvedValue({ ok: true } as never)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/research', component: Page }],
  })
  await router.push('/research?new=1&legacy=1')
  await router.isReady()
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  })
  const wrapper = mount(Page, {
    global: { plugins: [router, [VueQueryPlugin, { queryClient: client }]] },
  })
  await settle()
  await settle()
  await settle()
  expect(get).not.toHaveBeenCalledWith('/api/studio/team')
  expect(wrapper.find('.team-panel').exists()).toBe(false)
  const select = must(wrapper, 'select[aria-label="交接配置"]')
  expect(select.findAll('option').map((item) => item.attributes('value'))).toEqual(['', 'p3'])
})


it('switches design and legacy forms in place without stale confirms or trials', async () => {
  const data: Record<string, unknown> = {
    jobs: [],
    templates: [],
    profiles,
    options,
    team: { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' },
    channels: [],
    teams: [],
  }
  vi.mocked(get).mockReset().mockImplementation(async (url: string) => {
    const key = url.replace('/api/studio/', '')
    const value = data[key]
    if (value === undefined) throw new Error(`未找到 ${key}`)
    return value as never
  })
  vi.mocked(command).mockReset().mockImplementation(async (resource: string, action: string) => {
    if (resource === 'team' && action === 'test') {
      return { ok: true, ready: true, reason: 'TEST_PASSED' } as never
    }
    if (resource === 'jobs' && action === 'start') {
      throw new Error('stub start stop')
    }
    return { ok: true } as never
  })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/research', component: Page }],
  })
  await router.push('/research?new=1')
  await router.isReady()
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  })
  const wrapper = mount(Page, {
    global: { plugins: [router, [VueQueryPlugin, { queryClient: client }]] },
  })
  await settle()
  await settle()
  await settle()
  expect(wrapper.find('.team-panel').exists()).toBe(true)
  const leadRow = wrapper.findAll('.role-field')[0]
  await buttonIn(leadRow, '真实试调').trigger('click')
  await buttonIn(leadRow, '确认试调').trigger('click')
  await settle()
  expect(leadRow.text()).toContain('真实试调通过')
  await must(wrapper, 'input[aria-label="任务名称"]').setValue('模式切换研究')
  await wrapper.get('form').trigger('submit')
  await settle()
  expect(wrapper.find('.start-confirm').exists()).toBe(true)

  await must(wrapper, 'a[href="#/research?new=1&legacy=1"]').trigger('click')
  await settle()
  await settle()
  expect(wrapper.find('.team-panel').exists()).toBe(false)
  expect(wrapper.find('.start-confirm').exists()).toBe(false)
  expect(wrapper.find('.profile-status').exists()).toBe(false)
  const legacySelect = must(wrapper, 'select[aria-label="交接配置"]')
  await must(wrapper, 'input[aria-label="任务名称"]').setValue('单人交接研究')
  await legacySelect.setValue('p3')
  await wrapper.get('form').trigger('submit')
  await settle()
  const legacyStart = vi.mocked(command).mock.calls.find(
    (call) => call[0] === 'jobs' && call[1] === 'start',
  )
  expect(legacyStart).toBeDefined()
  const legacyPayload = legacyStart?.[2] as Record<string, unknown>
  expect(legacyPayload).toMatchObject({ profile_id: 'p3' })
  expect('design' in legacyPayload).toBe(false)
  expect('confirm_calls' in legacyPayload).toBe(false)

  await must(wrapper, 'a[href="#/research?new=1"]').trigger('click')
  await settle()
  await settle()
  expect(wrapper.find('.team-panel').exists()).toBe(true)
  expect(wrapper.find('select[aria-label="交接配置"]').exists()).toBe(false)
  expect(wrapper.find('.start-confirm').exists()).toBe(false)
  expect(wrapper.find('.profile-status').exists()).toBe(false)
  expect((must(wrapper, '#role-lead').element as HTMLSelectElement).value).toBe('p1')
  await must(wrapper, 'input[aria-label="任务名称"]').setValue('脚本研究')
  await wrapper.get('form').trigger('submit')
  await settle()
  expect(wrapper.find('.start-confirm').exists()).toBe(true)
  await buttonIn(must(wrapper, '.start-confirm'), '取消').trigger('click')
  await must(wrapper, '#role-lead').setValue('')
  await settle()
  await wrapper.get('form').trigger('submit')
  await settle()
  const starts = vi.mocked(command).mock.calls.filter(
    (call) => call[0] === 'jobs' && call[1] === 'start',
  )
  expect(starts).toHaveLength(2)
  const scriptPayload = starts[1][2] as Record<string, unknown>
  expect(scriptPayload).toMatchObject({
    profile_id: '',
    design: {
      version: 2,
      mode: 'explore',
      roles: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' },
    },
  })
  expect('confirm_calls' in scriptPayload).toBe(false)
})

it('distinguishes restoring a copied template from restoring team defaults', async () => {
  const {wrapper,data} = await mountForm()
  const choice=wrapper.get('#team-template')
  await choice.setValue('t1')
  await buttonIn(wrapper,'复制到本次运行').trigger('click')
  const lead = wrapper.findAll('.role-field')[0]
  expect(lead.get('.role-reset').text()).toBe('恢复模板')
  expect(lead.get('.role-reset').attributes('aria-label')).toBe('按模板恢复负责人')
  await buttonIn(wrapper,'恢复团队默认').trigger('click')
  await settle()
  expect((choice.element as HTMLSelectElement).value).toBe('')
  expect(wrapper.find('.team-template-preview').exists()).toBe(false)
  expect(lead.get('.role-reset').text()).toBe('恢复默认')
  expect(buttonIn(wrapper,'复制到本次运行').attributes('disabled')).toBeDefined()
  let release!:(roles:unknown)=>void
  data.team=new Promise(resolve=>{release=resolve})
  await buttonIn(wrapper,'恢复团队默认').trigger('click')
  await choice.setValue('t1')
  release({lead:'manual',researcher:'',engineer:'',reviewer:'',analyst:''})
  await settle()
  expect((choice.element as HTMLSelectElement).value).toBe('t1')
  expect(wrapper.find('.team-template-applied').exists()).toBe(false)
  expect(command).not.toHaveBeenCalled()
})

it('distinguishes no receipt and a cancelled operation from a model failure in research', async () => {
  const { wrapper } = await mountForm()
  const row = wrapper.findAll('.role-field')[0]
  const trial = async () => {
    await buttonIn(row, '真实试调').trigger('click')
    await buttonIn(row, '确认试调').trigger('click')
    await settle()
  }
  for (const kind of ['unknown','cancelled'] as const) {
    vi.mocked(command).mockRejectedValueOnce(new CommandNotice(kind))
    await trial()
    const status = row.get('.profile-status')
    expect(status.text()).toContain(kind === 'unknown' ? '结果尚未确认' : '本次未提交')
    expect(status.text()).not.toMatch(/试调失败|试调未通过/)
    expect(status.classes()).toContain('muted')
  }
  vi.mocked(command).mockResolvedValueOnce({ready:false,reason:'TEST_FAILED'})
  await trial()
  expect(row.get('.profile-status').text()).toContain('真实试调未通过')
  expect(row.get('.profile-status').classes()).toContain('negative')
  expect(command).toHaveBeenCalledTimes(3)
})
