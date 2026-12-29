// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { command, get } from '../api'
import JobForm from './JobForm.vue'
import JobDetail from './JobDetail.vue'
import Page from './Page.vue'
import { defaultConfig, validateConfig } from './logic'
import type { JobConfig } from './types'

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
  {
    id: 'p2',
    name: '模型二',
    model: 'local-m',
    mode: 'command',
    provider: 'LOCAL',
    effort: '',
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

async function mountForm(data: Record<string, unknown> = {}) {
  const api: Record<string, unknown> = {
    team: { lead: 'p1', researcher: 'manual', engineer: '', reviewer: '', analyst: '' },
    channels: [],
    teams: [],
    ...data,
  }
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    const key = path.replace('/api/studio/', '')
    const value = api[key]
    if (value instanceof Error) throw value
    if (value === undefined) throw new Error(`未找到 ${key}`)
    return value as never
  })
  vi.mocked(command).mockReset().mockResolvedValue({ ok: true } as never)
  const wrapper = mount(JobForm, {
    props: {
      initial: designInitial() as never,
      profiles: profiles as never,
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
  return wrapper
}

it('lists automatic roles in start confirmation', async () => {
  const wrapper = await mountForm()
  await wrapper.get('form').trigger('submit')
  await settle()
  const confirm = must(wrapper, '.start-confirm')
  expect(confirm.text()).toContain('负责人')
  expect(confirm.text()).toContain('模型一')
  expect(confirm.text()).toContain('gpt-5')
  expect(confirm.text()).toContain('强度 high')
  expect(confirm.text()).not.toContain('研究员 · 人工')
})

it('explains research direction sharing in start confirmation', async () => {
  const wrapper = await mountForm()
  await wrapper.get('form').trigger('submit')
  await settle()
  const confirm = must(wrapper, '.start-confirm')
  expect(confirm.text()).toContain(
    '研究假设、负责人和复盘的方向说明会提供给后续模型，请勿填写敏感信息',
  )
})

it('validates design config branches directly', () => {
  const base: JobConfig = {
    ...defaultConfig(),
    name: '设计校验',
    params: { plugin: 'slope' },
    design: {
      version: 2,
      mode: 'explore',
      hypothesis: '',
      formula: '',
      roles: { lead: 'p1', researcher: '', engineer: 'manual', reviewer: '', analyst: '' },
      max_calls: 8,
      role_limits: {},
    },
  }
  const ctx = { options: options as never, profiles }
  expect(validateConfig(base, ctx)).toEqual([])
  expect(validateConfig({ ...base, profile_id: 'p1' }, ctx)).toContain(
    '五角色研究不使用单一交接配置',
  )
  expect(
    validateConfig(
      { ...base, design: { ...base.design!, version: 1 as never } },
      ctx,
    ),
  ).toContain('五角色研究仅支持 explore 模式')
  expect(
    validateConfig(
      {
        ...base,
        design: { ...base.design!, roles: { ...base.design!.roles, reviewer: 'ghost' } },
      },
      ctx,
    ),
  ).toContain('「审查」所选模型配置不存在，请重新选择')
})

it('fetches current profiles for model switch when the profiles prop is absent', async () => {
  const job = {
    run_id: 'run-f',
    name: '回退配置',
    layer: 'L2',
    state: 'waiting',
    revision: 5,
    completed: 1,
    best_score: 0.1,
    created_at: '2025-01-02T08:00:00Z',
    reason: 'MODEL_FAILED',
    config: { ...defaultConfig(), name: '回退配置', params: { plugin: 'slope' }, design: designInitial().design },
    trials: [],
    handoff: {
      handoff_id: 'h-f',
      context: { role: 'lead', binding: { allowed: { note: { type: 'str' } } } },
    },
    bridge_status: 'manual_required',
    model_profiles: [profiles[0]],
    model_calls: [
      {
        id: 'cf',
        run_id: 'run-f',
        handoff_id: 'h-f',
        role: 'lead',
        profile_id: 'p1',
        provider: 'CODEX',
        model: 'gpt-5',
        effort: 'high',
        mode: 'cli',
        state: 'failed',
        error: 'TIMEOUT',
        started_at: '2025-01-02T08:30:00',
        elapsed_ms: 100,
        cost_usd: null,
      },
    ],
  }
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    if (path === '/api/studio/profiles') return profiles as never
    throw new Error('unexpected ' + path)
  })
  const wrapper = mount(JobDetail, {
    props: {
      job: job as never,
      loading: false,
      error: null,
      actionError: null,
      pendingKey: null,
    } as never,
  })
  await settle()
  await settle()
  const retry = must(wrapper, '.model-retry')
  await buttonIn(retry, '换模型').trigger('click')
  const select = must(wrapper, '.retry-confirm #retry-profile')
  expect(select.findAll('option').map((item) => item.attributes('value'))).toEqual(['p2'])
  expect(must(wrapper, '.retry-confirm').text()).toContain('未知（未记录）')
})

async function mountPage(data: Record<string, unknown>) {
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
  await router.push('/research?new=1')
  await router.isReady()
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  })
  return mount(Page, {
    global: { plugins: [router, [VueQueryPlugin, { queryClient: client }]] },
  })
}

function pageData(): Record<string, unknown> {
  return {
    jobs: [],
    templates: [],
    profiles,
    options,
    team: { lead: 'p1', researcher: 'manual', engineer: '', reviewer: '', analyst: '' },
    channels: [],
    teams: [],
  }
}

it('page starts confirmed auto-call research with confirm_calls only on the top-level payload', async () => {
  const wrapper = await mountPage(pageData())
  await settle()
  await settle()
  await settle()
  await must(wrapper, 'input[aria-label="任务名称"]').setValue('页面研究')
  await wrapper.get('form').trigger('submit')
  await settle()
  await buttonIn(must(wrapper, '.start-confirm'), '确认启动').trigger('click')
  await settle()
  expect(command).toHaveBeenCalledWith(
    'jobs',
    'start',
    expect.objectContaining({
      name: '页面研究',
      confirm_calls: true,
      profile_id: '',
      design: expect.objectContaining({
        version: 2,
        mode: 'explore',
        roles: { lead: 'p1', researcher: 'manual', engineer: '', reviewer: '', analyst: '' },
        max_calls: 12,
        role_limits: {},
      }),
    }),
    expect.any(String),
  )
  const sent = vi.mocked(command).mock.calls[0][2] as Record<string, unknown>
  expect('confirm_calls' in (sent.design as Record<string, unknown>)).toBe(false)
  expect(wrapper.find('input[aria-label="任务名称"]').exists()).toBe(false)
})

it('page saves template with design and without confirm_calls', async () => {
  const wrapper = await mountPage(pageData())
  await settle()
  await settle()
  await settle()
  await must(wrapper, 'input[aria-label="任务名称"]').setValue('模板研究')
  await wrapper.get('button[aria-label="保存模板"]').trigger('click')
  await settle()
  expect(command).toHaveBeenCalledWith(
    'templates',
    'save',
    expect.objectContaining({
      name: '模板研究',
      config: expect.objectContaining({
        profile_id: '',
        design: expect.objectContaining({
          version: 2,
          mode: 'explore',
          roles: { lead: 'p1', researcher: 'manual', engineer: '', reviewer: '', analyst: '' },
        }),
      }),
    }),
    expect.any(String),
  )
  const saved = vi.mocked(command).mock.calls[0][2] as {
    config: Record<string, unknown>
  }
  expect('confirm_calls' in saved.config).toBe(false)
})
