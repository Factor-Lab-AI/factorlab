// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { command, get } from '../api'
import JobForm from './JobForm.vue'
import Page from './Page.vue'
import { defaultConfig, validateConfig } from './logic'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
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
    revision: 'r'.repeat(64),
  },
  { id: 'p2', name: '模型二', model: 'local-m', mode: 'command', provider: 'LOCAL', effort: '' },
  { id: 'p3', name: '人工', model: 'manual', mode: 'manual' },
]

const registeredChannels = [{provider:"CODEX", revision:profiles[0].revision, mode:"cli", models:[{id:"gpt-5", efforts:["high"]}]}]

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

function emptyRoles(): Record<string, string> {
  return { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' }
}

function designInitial(
  overrides: Record<string, unknown> = {},
  configOverrides: Record<string, unknown> = {},
): Record<string, unknown> {
  return {
    ...defaultConfig(),
    name: '团队研究',
    ...configOverrides,
    design: {
      version: 2,
      mode: 'explore',
      hypothesis: '',
      formula: '',
      roles: emptyRoles(),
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
  source?: 'new' | 'template' | 'clone'
  data?: Record<string, unknown>
}

async function mountForm(opts: MountOptions = {}) {
  const data: Record<string, unknown> = {
    team: { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' },
    channels: registeredChannels,
    teams: [],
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
      profiles: profiles as never,
      options: options as never,
      optionsError: null,
      startBusy: false,
      templateBusy: false,
      error: null,
      notice: null,
      ...(opts.source ? { source: opts.source } : {}),
    } as never,
  })
  await settle()
  return wrapper
}

it('validates design role limits, total calls and missing profiles', async () => {
  const wrapper = await mountForm()
  await must(wrapper, '#role-limit-lead').setValue('10001')
  await wrapper.get('form').trigger('submit')
  await settle()
  expect(wrapper.text()).toContain('「负责人」调用上限必须是 0–10000 的整数')
  expect(wrapper.emitted('submit')).toBeUndefined()
  await must(wrapper, '#role-limit-lead').setValue('')
  await must(wrapper, '#design-max-calls').setValue('10001')
  await wrapper.get('form').trigger('submit')
  await settle()
  expect(wrapper.text()).toContain('模型最大调用次数必须是 0 到 10000 的整数')
  expect(wrapper.emitted('submit')).toBeUndefined()

  const missing = await mountForm({
    data: { team: { lead: 'ghost', researcher: '', engineer: '', reviewer: '', analyst: '' } },
  })
  await missing.get('form').trigger('submit')
  await settle()
  expect(missing.text()).toContain('「负责人」所选模型配置不存在，请重新选择')
  expect(missing.emitted('submit')).toBeUndefined()
})

it('keeps legacy single handoff manual only and strips design from legacy payload', async () => {
  const wrapper = await mountForm({
    initial: { ...defaultConfig(), name: '旧研究', params: { plugin: 'slope' } },
  })
  expect(get).not.toHaveBeenCalledWith('/api/studio/team')
  const select = must(wrapper, 'select[aria-label="交接配置"]')
  expect(select.findAll('option').map((item) => item.attributes('value'))).toEqual([
    '',
    'p3',
  ])
  expect(select.findAll('option').map((item) => item.text())).toEqual([
    '自动搜索',
    '手动 · 人工',
  ])
  await select.setValue('p3')
  await wrapper.get('form').trigger('submit')
  await settle()
  const payload = wrapper.emitted('submit')?.[0]?.[0] as Record<string, unknown>
  expect(payload).toMatchObject({ profile_id: 'p3', params: { plugin: 'slope' } })
  expect('design' in payload).toBe(false)
  expect('confirm_calls' in payload).toBe(false)

  const invalid = await mountForm({
    initial: {
      ...defaultConfig(),
      name: '单一自动',
      profile_id: 'p1',
      params: { plugin: 'slope' },
    },
  })
  await invalid.get('form').trigger('submit')
  await settle()
  expect(invalid.text()).toContain('单一交接仅支持人工配置')
  expect(invalid.emitted('submit')).toBeUndefined()
  expect(
    validateConfig(
      {
        ...defaultConfig(),
        name: 'legacy',
        profile_id: 'p1',
        params: { plugin: 'slope' },
      },
      { options: options as never, profiles },
    ),
  ).toContain('单一交接仅支持人工配置，自动模型请使用五角色研究')
})

it('requires explicit confirmation before sending confirm_calls and never saves authorization', async () => {
  const wrapper = await mountForm({
    data: {
      team: { lead: 'p1', researcher: 'manual', engineer: '', reviewer: '', analyst: '' },
    },
  })
  await wrapper.get('form').trigger('submit')
  await settle()
  expect(wrapper.emitted('submit')).toBeUndefined()
  const confirm = must(wrapper, '.start-confirm')
  expect(confirm.text()).toContain('可能产生费用')
  expect(confirm.text()).toContain('授权不会保存到模板')
  await buttonIn(confirm, '取消').trigger('click')
  await settle()
  expect(wrapper.find('.start-confirm').exists()).toBe(false)
  expect(wrapper.emitted('submit')).toBeUndefined()

  await wrapper.get('form').trigger('submit')
  await settle()
  await wrapper.get('button[aria-label="保存模板"]').trigger('click')
  await settle()
  const saved = wrapper.emitted('save-template')?.[0]?.[0] as {
    name: string
    config: Record<string, unknown>
  }
  expect(saved.name).toBe('团队研究')
  expect(saved.config).toMatchObject({
    profile_id: '',
    design: {
      version: 2,
      mode: 'explore',
      hypothesis: '',
      formula: '',
      roles: { lead: 'p1', researcher: 'manual', engineer: '', reviewer: '', analyst: '' },
      max_calls: 8,
      role_limits: {},
    },
  })
  expect('confirm_calls' in saved.config).toBe(false)
  expect('confirm_calls' in (saved.config.design as Record<string, unknown>)).toBe(false)

  await wrapper.get('form').trigger('submit')
  await settle()
  await buttonIn(must(wrapper, '.start-confirm'), '确认启动').trigger('click')
  await settle()
  const submitted = wrapper.emitted('submit')?.[0]?.[0] as Record<string, unknown>
  expect(submitted.confirm_calls).toBe(true)
  expect(submitted.profile_id).toBe('')
  expect(submitted.design).toEqual({
    version: 2,
    mode: 'explore',
    hypothesis: '',
    formula: '',
    roles: { lead: 'p1', researcher: 'manual', engineer: '', reviewer: '', analyst: '' },
    max_calls: 8,
    role_limits: {},
  })
  expect(command).not.toHaveBeenCalled()
})

it('submits script or manual-only design without confirmation', async () => {
  const manual = await mountForm({
    data: {
      team: { lead: 'manual', researcher: '', engineer: 'manual', reviewer: '', analyst: '' },
    },
  })
  await manual.get('form').trigger('submit')
  await settle()
  expect(manual.find('.start-confirm').exists()).toBe(false)
  const manualPayload = manual.emitted('submit')?.[0]?.[0] as Record<string, unknown>
  expect(manualPayload.confirm_calls).toBeUndefined()
  expect(manualPayload).toMatchObject({
    profile_id: '',
    design: {
      roles: { lead: 'manual', researcher: '', engineer: 'manual', reviewer: '', analyst: '' },
      role_limits: {},
    },
  })

  const script = await mountForm({
    data: { team: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' } },
  })
  await script.get('form').trigger('submit')
  await settle()
  expect(script.find('.start-confirm').exists()).toBe(false)
  const scriptPayload = script.emitted('submit')?.[0]?.[0] as Record<string, unknown>
  expect(scriptPayload.confirm_calls).toBeUndefined()
  expect(scriptPayload).toMatchObject({
    profile_id: '',
    design: { roles: emptyRoles(), role_limits: {} },
  })
})

it('preserves template design values and role limits in submission', async () => {
  const wrapper = await mountForm({
    initial: designInitial(
      {
        roles: { lead: 'p1', researcher: '', engineer: 'manual', reviewer: '', analyst: '' },
        max_calls: 5,
        role_limits: { lead: 2, engineer: 3 },
      },
      { name: '模板研究' },
    ),
    source: 'template',
    data: { team: { lead: 'manual', researcher: '', engineer: '', reviewer: '', analyst: '' } },
  })
  await wrapper.get('form').trigger('submit')
  await settle()
  await buttonIn(must(wrapper, '.start-confirm'), '确认启动').trigger('click')
  await settle()
  expect(wrapper.emitted('submit')?.[0]?.[0]).toMatchObject({
    profile_id: '',
    confirm_calls: true,
    design: {
      version: 2,
      mode: 'explore',
      roles: { lead: 'p1', researcher: '', engineer: 'manual', reviewer: '', analyst: '' },
      max_calls: 5,
      role_limits: { lead: 2, engineer: 3 },
    },
  })
})

async function mountPage(path: string, data: Record<string, unknown>) {
  vi.mocked(get).mockReset().mockImplementation(async (url: string) => {
    const key = url.replace('/api/studio/', '')
    const value = data[key]
    if (value instanceof Error) throw value
    if (value === undefined) throw new Error(`未找到 ${key}`)
    return value as never
  })
  vi.mocked(command).mockReset().mockResolvedValue({ ok: true, run_id: 'new-run' } as never)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/research', component: Page }],
  })
  await router.push(path)
  await router.isReady()
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  })
  const wrapper = mount(Page, {
    global: { plugins: [router, [VueQueryPlugin, { queryClient: client }]] },
  })
  return wrapper
}

it('starts new page research in explore mode and copies team defaults', async () => {
  const wrapper = await mountPage('/research?new=1', {
    jobs: [],
    templates: [],
    profiles,
    options,
    team: { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' },
    channels: registeredChannels,
    teams: [],
  })
  await settle()
  await settle()
  await settle()
  expect(get).toHaveBeenCalledWith('/api/studio/team')
  expect((must(wrapper, '#role-lead').element as HTMLSelectElement).value).toBe('p1')
  expect(wrapper.text()).toContain('研究团队与模型调用')
})

it('keeps design from clone and template when team arrives later', async () => {
  const sourceConfig = designInitial(
    {
      roles: { lead: 'p1', researcher: '', engineer: 'manual', reviewer: '', analyst: '' },
      max_calls: 6,
      role_limits: { lead: 2 },
    },
    { name: '源研究', params: { plugin: 'slope' } },
  )
  const clone = await mountPage('/research?new=1&clone=run-src', {
    jobs: [],
    templates: [],
    profiles,
    options,
    team: { lead: 'manual', researcher: '', engineer: '', reviewer: '', analyst: '' },
    channels: registeredChannels,
    teams: [],
    'jobs/run-src': {
      run_id: 'run-src',
      name: '源研究',
      layer: 'L2',
      state: 'completed',
      revision: 3,
      completed: 1,
      best_score: 0.1,
      reason: '',
      created_at: '2025-01-02T08:00:00Z',
      config: sourceConfig,
      trials: [],
      handoff: null,
    },
  })
  await settle()
  await settle()
  await settle()
  expect((must(clone, '#role-lead').element as HTMLSelectElement).value).toBe('p1')
  expect((must(clone, '#role-engineer').element as HTMLSelectElement).value).toBe('manual')
  expect((must(clone, '#role-limit-lead').element as HTMLInputElement).value).toBe('2')
  expect((must(clone, '#design-max-calls').element as HTMLInputElement).value).toBe('6')

  const templateConfig = designInitial(
    {
      roles: { lead: 'manual', researcher: '', engineer: '', reviewer: '', analyst: '' },
      max_calls: 4,
      role_limits: {},
    },
    { name: '模板配置', params: { plugin: 'slope' } },
  )
  const templated = await mountPage('/research?new=1&template=tpl1', {
    jobs: [],
    templates: [{ id: 'tpl1', name: '模板一', config: templateConfig }],
    profiles,
    options,
    team: { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' },
    channels: registeredChannels,
    teams: [],
  })
  await settle()
  await settle()
  await settle()
  expect((must(templated, '#role-lead').element as HTMLSelectElement).value).toBe('manual')
  expect((must(templated, '#design-max-calls').element as HTMLInputElement).value).toBe('4')
})

it('preserves hypothesis through confirm submit and save template', async () => {
  const hypothesis = '  动量延续\n第二行 😀 emoji  '
  const autoRoles = {
    lead: 'p1',
    researcher: '',
    engineer: 'manual',
    reviewer: '',
    analyst: '',
  }
  const template = await mountForm({
    initial: designInitial({ hypothesis, roles: autoRoles }, { name: '模板研究' }),
    source: 'template',
  })
  await template.get('form').trigger('submit')
  await settle()
  const confirm = must(template, '.start-confirm')
  expect(confirm.text()).toContain('研究假设')
  expect(confirm.text()).toContain(hypothesis)
  expect(confirm.text()).toContain(
    '研究假设、负责人和复盘的方向说明会提供给后续模型，请勿填写敏感信息',
  )
  await buttonIn(confirm, '确认启动').trigger('click')
  await settle()
  const submitted = template.emitted('submit')?.[0]?.[0] as {
    design: { hypothesis: string }
    confirm_calls?: boolean
  }
  expect(submitted.design.hypothesis).toBe(hypothesis)
  expect(submitted.confirm_calls).toBe(true)
  expect('confirm_calls' in submitted.design).toBe(false)

  const saved = await mountForm({
    initial: designInitial({ hypothesis, roles: autoRoles }, { name: '保存模板' }),
    source: 'template',
  })
  await saved.get('button[aria-label="保存模板"]').trigger('click')
  await settle()
  const savedPayload = saved.emitted('save-template')?.[0]?.[0] as {
    name: string
    config: { design: { hypothesis: string }; confirm_calls?: boolean }
  }
  expect(savedPayload.config.design.hypothesis).toBe(hypothesis)
  expect('confirm_calls' in savedPayload.config).toBe(false)
  expect('confirm_calls' in savedPayload.config.design).toBe(false)

  const script = await mountForm({
    initial: designInitial({ hypothesis, roles: emptyRoles() }, { name: '脚本研究' }),
    source: 'template',
  })
  await script.get('form').trigger('submit')
  await settle()
  expect(script.find('.start-confirm').exists()).toBe(false)
  expect(
    (script.emitted('submit')?.[0]?.[0] as { design: { hypothesis: string } }).design.hypothesis,
  ).toBe(hypothesis)

  const clone = await mountForm({
    initial: designInitial(
      { hypothesis, roles: { ...emptyRoles(), lead: 'manual' } },
      { name: '克隆研究' },
    ),
    source: 'clone',
  })
  await clone.get('form').trigger('submit')
  await settle()
  expect(clone.find('.start-confirm').exists()).toBe(false)
  expect(
    (clone.emitted('submit')?.[0]?.[0] as { design: { hypothesis: string } }).design.hypothesis,
  ).toBe(hypothesis)

  const empty = await mountForm({
    initial: designInitial({ hypothesis: '', roles: autoRoles }, { name: '空假设研究' }),
    source: 'new',
  })
  await empty.get('form').trigger('submit')
  await settle()
  expect(must(empty, '.start-confirm').text()).toContain('未填写研究假设')
  await buttonIn(must(empty, '.start-confirm'), '确认启动').trigger('click')
  await settle()
  expect(
    (empty.emitted('submit')?.[0]?.[0] as { design: { hypothesis: string } }).design.hypothesis,
  ).toBe('')
})

it('validates hypothesis length by unicode characters', () => {
  const ctx = { options: options as never, profiles }
  expect(
    validateConfig(
      designInitial({ hypothesis: '😀'.repeat(500) }, { params: { plugin: 'slope' } }) as never,
      ctx,
    ),
  ).toEqual([])
  expect(
    validateConfig(
      designInitial({ hypothesis: '😀'.repeat(501) }, { params: { plugin: 'slope' } }) as never,
      ctx,
    ),
  ).toContain('研究假设不能超过 500 个字符')
})

it('preserves hypothesis for page templates clones and routes', async () => {
  const hypothesisA = '模板A假设 α\n保留空白 '
  const hypothesisB = '模板B假设 β'
  const hypothesisC = '克隆任务假设 γ 😀'
  const autoRoles = {
    lead: 'p1',
    researcher: '',
    engineer: '',
    reviewer: '',
    analyst: '',
  }
  const data: Record<string, unknown> = {
    jobs: [],
    templates: [
      {
        id: 'tpl-a',
        name: '模板A',
        config: designInitial(
          { hypothesis: hypothesisA, roles: autoRoles },
          { name: '模板研究A', params: { plugin: 'slope' } },
        ),
      },
      {
        id: 'tpl-b',
        name: '模板B',
        config: designInitial(
          { hypothesis: hypothesisB, roles: autoRoles },
          { name: '模板研究B', params: { plugin: 'slope' } },
        ),
      },
    ],
    profiles,
    options,
    team: { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' },
    channels: registeredChannels,
    teams: [],
    'jobs/run-c': {
      run_id: 'run-c',
      name: '克隆源任务',
      layer: 'L2',
      state: 'completed',
      revision: 3,
      completed: 1,
      best_score: 0.1,
      reason: '',
      created_at: '2025-01-02T08:00:00Z',
      config: designInitial(
        { hypothesis: hypothesisC, roles: autoRoles },
        { name: '克隆源任务', params: { plugin: 'slope' } },
      ),
      trials: [],
      handoff: null,
    },
  }
  vi.mocked(get).mockReset().mockImplementation(async (url: string) => {
    const key = url.replace('/api/studio/', '')
    const value = data[key]
    if (value === undefined) throw new Error(`未找到 ${key}`)
    return value as never
  })
  vi.mocked(command).mockReset().mockImplementation(async (resource: string, action: string) => {
    if (resource === 'jobs' && action === 'start') throw new Error('stub start stop')
    return { ok: true } as never
  })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/research', component: Page }],
  })
  await router.push('/research?new=1&template=tpl-a')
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
  const starts = () =>
    vi.mocked(command).mock.calls.filter((call) => call[0] === 'jobs' && call[1] === 'start')

  await wrapper.get('form').trigger('submit')
  await settle()
  let confirm = must(wrapper, '.start-confirm')
  expect(confirm.text()).toContain(hypothesisA)
  await buttonIn(confirm, '确认启动').trigger('click')
  await settle()
  expect((starts().at(-1)?.[2] as { design: { hypothesis: string } }).design.hypothesis).toBe(
    hypothesisA,
  )
  expect((starts().at(-1)?.[2] as { confirm_calls?: boolean }).confirm_calls).toBe(true)

  await router.push('/research?new=1&template=tpl-b')
  await settle()
  await settle()
  expect(wrapper.find('.start-confirm').exists()).toBe(false)
  await wrapper.get('form').trigger('submit')
  await settle()
  confirm = must(wrapper, '.start-confirm')
  expect(confirm.text()).toContain(hypothesisB)
  expect(confirm.text()).not.toContain(hypothesisA)
  await buttonIn(confirm, '确认启动').trigger('click')
  await settle()
  expect((starts().at(-1)?.[2] as { design: { hypothesis: string } }).design.hypothesis).toBe(
    hypothesisB,
  )

  await router.push('/research?new=1&clone=run-c')
  await settle()
  await settle()
  await wrapper.get('form').trigger('submit')
  await settle()
  confirm = must(wrapper, '.start-confirm')
  expect(confirm.text()).toContain(hypothesisC)
  expect(confirm.text()).not.toContain(hypothesisB)
  await buttonIn(confirm, '确认启动').trigger('click')
  await settle()
  expect((starts().at(-1)?.[2] as { design: { hypothesis: string } }).design.hypothesis).toBe(
    hypothesisC,
  )

  await router.push('/research?new=1&legacy=1')
  await settle()
  await settle()
  expect(wrapper.find('.team-panel').exists()).toBe(false)
  await router.push('/research?new=1')
  await settle()
  await settle()
  await settle()
  expect(wrapper.find('.start-confirm').exists()).toBe(false)
  await must(wrapper, 'input[aria-label="任务名称"]').setValue('空假设新研究')
  await wrapper.get('form').trigger('submit')
  await settle()
  confirm = must(wrapper, '.start-confirm')
  expect(confirm.text()).toContain('未填写研究假设')
  expect(confirm.text()).not.toContain(hypothesisC)
  await buttonIn(confirm, '确认启动').trigger('click')
  await settle()
  expect((starts().at(-1)?.[2] as { design: { hypothesis: string } }).design.hypothesis).toBe('')
})

it('does not authorize a catalog profile when the last channel has been removed', async () => {
  const wrapper=await mountForm({data:{channels:[]}})
  await wrapper.get('form').trigger('submit')
  expect(wrapper.find('.start-confirm').exists()).toBe(false)
  expect(wrapper.text()).toContain('通道未登记')
  expect(wrapper.emitted('submit')).toBeUndefined()
  await wrapper.get('#role-lead').setValue('manual')
  await wrapper.get('form').trigger('submit')
  expect(wrapper.emitted('submit')).toHaveLength(1)
  expect(command).not.toHaveBeenCalled()
})

it('rejects partially entered and scientific notation limits instead of treating them as authorization', async () => {
  const view = await mountForm()
  for (const invalid of ['1e2', '-', '1.0', '100001', '-1', '8.5', '1a']) {
    const cap = view.get('#role-limit-lead')
    await cap.setValue(invalid)
    await view.get('form').trigger('submit')
    expect(view.find('.start-confirm').exists()).toBe(false)
    expect(view.text()).toContain('「负责人」调用上限必须是 0–10000 的整数')
    expect((cap.element as HTMLInputElement).value).toBe(invalid)
  }
  await view.get('#role-limit-lead').setValue('00002')
  await view.get('#design-max-calls').setValue('1e4')
  await view.get('form').trigger('submit')
  expect(view.find('.start-confirm').exists()).toBe(false)
  expect(view.text()).toContain('模型最大调用次数必须是 0 到 10000 的整数')
  await view.get('#design-max-calls').setValue('10000')
  await view.get('form').trigger('submit')
  expect(view.get('.start-confirm').text()).toContain('负责人 实际调用上限 2 次')
  expect(view.emitted('submit')).toBeUndefined()
})
