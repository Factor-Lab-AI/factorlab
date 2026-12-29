// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { command, get } from '../api'
import JobForm from './JobForm.vue'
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
  { id: 'p2', name: '模型二', model: 'local-m', mode: 'command', provider: 'LOCAL', effort: '' },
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

function propsFor(initial: Record<string, unknown> = designInitial(), profilesProp: unknown = profiles) {
  return {
    initial: initial as never,
    profiles: profilesProp as never,
    options: options as never,
    optionsError: null,
    startBusy: false,
    templateBusy: false,
    error: null,
    notice: null,
  }
}

it('shows per-role limits in start confirmation', async () => {
  const data: Record<string, unknown> = {
    team: { lead: 'p1', researcher: 'p2', engineer: '', reviewer: '', analyst: '' },
    channels: [],
    teams: [],
  }
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    const key = path.replace('/api/studio/', '')
    return data[key] as never
  })
  vi.mocked(command).mockReset().mockResolvedValue({ ok: true } as never)
  const wrapper = mount(JobForm, {
    props: propsFor(
      designInitial({
        roles: { lead: 'p1', researcher: 'p2', engineer: '', reviewer: '', analyst: '' },
        max_calls: 8,
        role_limits: { lead: 2 },
      }),
    ) as never,
  })
  await settle()
  await wrapper.get('form').trigger('submit')
  await settle()
  const confirm = must(wrapper, '.start-confirm')
  expect(confirm.text()).toContain('负责人 实际调用上限 2 次（角色上限）')
  expect(confirm.text()).toContain('研究员 实际调用上限 8 次（跟随总上限）')
})

it('disables start and template actions while team defaults are loading', async () => {
  let resolveTeam: (value: unknown) => void = () => {}
  const pending = new Promise((resolve) => {
    resolveTeam = resolve
  })
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    if (path === '/api/studio/team') return pending as never
    if (path === '/api/studio/channels') return [] as never
    if (path === '/api/studio/teams') return [] as never
    throw new Error('unexpected')
  })
  vi.mocked(command).mockResolvedValue({ ok: true } as never)
  const wrapper = mount(JobForm, { props: propsFor() as never })
  await flushPromises()
  expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  expect(wrapper.get('button[aria-label="保存模板"]').attributes('disabled')).toBeDefined()
  await wrapper.get('form').trigger('submit')
  await settle()
  expect(wrapper.emitted('submit')).toBeUndefined()
  resolveTeam({ lead: 'manual', researcher: '', engineer: '', reviewer: '', analyst: '' })
  await settle()
  expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeUndefined()
  expect(wrapper.get('button[aria-label="保存模板"]').attributes('disabled')).toBeUndefined()
})

it('handles invalid team response, empty profile checks and missing option profiles', async () => {
  const invalid = mount(JobForm, { props: propsFor() as never })
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    if (path === '/api/studio/team') return [] as never
    return [] as never
  })
  await settle()
  // remount with invalid team response
  invalid.unmount()
  const badTeam = mount(JobForm, { props: propsFor() as never })
  await settle()
  expect(must(badTeam, '.team-error').text()).toContain('团队默认响应格式异常')

  const data: Record<string, unknown> = {
    team: { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' },
    channels: [],
    teams: [],
  }
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    const key = path.replace('/api/studio/', '')
    return data[key] as never
  })
  vi.mocked(command).mockReset()
  vi.mocked(command).mockResolvedValueOnce(null as never)
  const checks = mount(JobForm, { props: propsFor() as never })
  await settle()
  const row = checks.findAll('.role-field')[0]
  await buttonIn(row, '静态检查').trigger('click')
  await settle()
  expect(row.text()).toContain('静态检查未通过')

  const noProfiles = mount(JobForm, {
    props: propsFor(
      { ...defaultConfig(), name: '旧研究', params: { plugin: 'slope' } },
      null,
    ) as never,
  })
  await settle()
  const select = must(noProfiles, 'select[aria-label="交接配置"]')
  expect(select.findAll('option').map((item) => item.attributes('value'))).toEqual([''])
})

it('computes route source for direct form mounts with router queries', async () => {
  const data: Record<string, unknown> = {
    team: { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' },
    channels: [],
    teams: [],
  }
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    const key = path.replace('/api/studio/', '')
    return data[key] as never
  })
  vi.mocked(command).mockResolvedValue({ ok: true } as never)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/research', component: { template: '<div />' } }],
  })
  await router.push('/research?new=1&template=t1&legacy=1')
  await router.isReady()
  const wrapper = mount(JobForm, {
    props: propsFor(designInitial({ roles: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' } })) as never,
    global: { plugins: [router] },
  })
  await settle()
  expect((must(wrapper, '#role-lead').element as HTMLSelectElement).value).toBe('')
  expect(must(wrapper, 'a[href="#/research?new=1&legacy=1"]').exists()).toBe(true)
})

it('shows the stricter shared limit before approval without altering the template', async () => {
  vi.mocked(get).mockReset().mockImplementation(async path => path.endsWith('/team') ? {} : [])
  const wrapper = mount(JobForm, { props: propsFor(designInitial({
    roles: {lead:'p1',researcher:'',engineer:'',reviewer:'',analyst:''},
    max_calls: 1, role_limits: {lead:2},
  })) as never })
  await settle()
  expect(wrapper.get('.effective-limit').text()).toContain('实际模型调用上限：1 次')
  await wrapper.get('#design-max-calls').setValue('')
  expect(wrapper.get('.effective-limit').text()).toContain('待填写')
  await wrapper.get('#design-max-calls').setValue('0')
  await wrapper.get('form').trigger('submit')
  await settle()
  expect(wrapper.get('.effective-limit').text()).toContain('实际模型调用上限：0 次')
  expect(wrapper.get('.start-confirm').text()).toContain('负责人 实际调用上限 0 次（受总上限限制）')
  expect(wrapper.get('.start-confirm').text()).toContain('转人工')
  await wrapper.get('.start-confirm button.primary').trigger('click')
  expect(wrapper.emitted('submit')?.[0][0]).toMatchObject({
    confirm_calls:true,design:{max_calls:0,role_limits:{lead:2}},
  })
})

it('previews the automatic stages under both caps before confirming a paid run', async () => {
  const roles={lead:'p1',researcher:'p2',engineer:'p3',reviewer:'manual',analyst:'p1'}
  vi.mocked(get).mockImplementation(async path=>path.endsWith('/team')?roles:[])
  const initial=designInitial({roles,max_calls:10,role_limits:{lead:1,engineer:10}})
  const view=mount(JobForm,{props:propsFor({...initial,candidates:2,budget:1})})
  await settle()
  const preview=()=>view.get('.start-confirm').text()
  await view.get('form').trigger('submit')
  expect(preview()).toContain('不含重试，按计划最多调用 2 次')
  await view.get('input[aria-label="总试验预算"]').setValue('2')
  await view.get('form').trigger('submit')
  expect(preview()).toContain('不含重试，按计划最多调用 4 次')
  await view.get('#design-max-calls').setValue('3')
  await view.get('form').trigger('submit')
  expect(preview()).toContain('不含重试，按计划最多调用 3 次')
  await view.get('#design-max-calls').setValue('0')
  await view.get('form').trigger('submit')
  expect(preview()).toContain('不含重试，按计划最多调用 0 次')
  expect(preview()).toContain('人工接管')
  expect(view.emitted('submit')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()
  view.unmount()
})
