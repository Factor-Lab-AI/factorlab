// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import JobDetail from './JobDetail.vue'
import { command } from '../api'
import { defaultConfig } from './logic'
import { normalizeAgent } from '../team/agent-logic'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))
afterEach(() => {
  vi.resetAllMocks()
})

const ORCA_NOTICE =
  '普通宿主转交给 Orca 时会在独立工作区创建会话，可能使用智能体自身权限；组合 Agent 计一次框架调用，内部次数与费用可能未知。'
const UNBOUND_TEXT = '未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）'

function channelRow(
  provider: string,
  revision: string,
  adapter: 'native' | 'orca' | 'bridge' | 'unbound',
  models: Array<{ id: string; efforts: string[] }> = [{ id: 'gpt-5', efforts: ['low', 'high'] }],
  catalog = 'orca' as 'orca' | 'default' | 'builtin',
) {
  return {
    provider,
    name: provider,
    mode: 'cli',
    installed: true,
    auth: 'unknown',
    models,
    revision,
    description: '',
    agent: normalizeAgent({
      command: provider.toLowerCase(),
      orca_id: provider.toLowerCase(),
      adapter,
      source: 'host',
      catalog,
      supported: true,
      enabled: true,
      preferred: false,
      is_default: true,
      model: '',
      effort: '',
      stale: false,
      config_revision: 'cfg-1',
      calls_enabled: false,
    }),
  }
}

function profile(overrides: Record<string, unknown> = {}) {
  return {
    id: 'p1',
    name: '模型一',
    model: 'gpt-5',
    mode: 'cli',
    provider: 'CODEX',
    effort: 'high',
    revision: 'r',
    ...overrides,
  }
}

function call(overrides: Record<string, unknown> = {}) {
  return {
    id: 'c-failed',
    run_id: 'run-r',
    handoff_id: 'h-cur',
    role: 'lead',
    profile_id: 'p1',
    provider: 'CODEX',
    model: 'gpt-5',
    effort: 'high',
    mode: 'cli',
    state: 'failed',
    error: 'TIMEOUT',
    started_at: '2025-01-02T08:31:00',
    elapsed_ms: 30000,
    cost_usd: 0.0123,
    ...overrides,
  }
}

function makeJob(overrides: Record<string, unknown> = {}) {
  return {
    run_id: 'run-r',
    name: '重试研究',
    layer: 'L2',
    state: 'waiting',
    revision: 7,
    completed: 1,
    best_score: 0.1,
    created_at: '2025-01-02T08:00:00Z',
    reason: 'MODEL_FAILED',
    config: {
      ...defaultConfig(),
      name: '重试研究',
      params: { plugin: 'slope' },
      design: {
        version: 2,
        mode: 'explore',
        hypothesis: '',
        formula: '',
        roles: {
          lead: 'p1',
          researcher: '',
          engineer: 'manual',
          reviewer: '',
          analyst: '',
        },
        max_calls: 8,
        role_limits: { lead: 2 },
      },
    },
    trials: [],
    handoff: {
      handoff_id: 'h-cur',
      context: { role: 'lead', binding: { allowed: { note: { type: 'str' } } } },
    },
    bridge_status: 'manual_required',
    model_profiles: [profile()],
    model_calls: [call()],
    ...overrides,
  }
}

function must(w: VueWrapper | DOMWrapper<Element>, selector: string) {
  const found = w.find(selector)
  expect(found.exists(), `missing selector ${selector}`).toBe(true)
  return found
}

function buttonByText(w: VueWrapper | DOMWrapper<Element>, text: string) {
  const found = w.findAll('button').find((button) => button.text().trim() === text)
  expect(found, `missing button ${text}`).toBeDefined()
  return found as DOMWrapper<Element>
}

async function settle() {
  await flushPromises()
  await flushPromises()
}

function mountDetail(job: Record<string, unknown>, overrides: Record<string, unknown> = {}) {
  vi.mocked(command).mockResolvedValue({ ok: true } as never)
  return mount(JobDetail, {
    props: {
      job: job as never,
      profiles: [profile()] as never,
      loading: false,
      error: null,
      actionError: null,
      pendingKey: null,
      ...overrides,
    } as never,
  })
}

it('test_retry_notice_follows_current_selection_and_requires_confirm', async () => {
  const channels = [
    channelRow('CODEX', 'r', 'orca'),
    channelRow('CURSOR', 'r', 'unbound', [{ id: 'gpt-5', efforts: [] }]),
  ]
  const other = profile({
    id: 'p2',
    name: '备用',
    provider: 'CURSOR',
    effort: '',
  })
  const commandProfile = {
    id: 'p3',
    name: '本机命令',
    model: 'local-m',
    mode: 'command',
    provider: 'LOCAL',
    effort: '',
  }
  const wrapper = mountDetail(makeJob(), {
    profiles: [profile(), other, commandProfile],
    channels,
  })
  const retry = must(wrapper, '.model-retry')
  await buttonByText(retry, '原配置重试').trigger('click')
  let confirm = must(wrapper, '.retry-confirm')
  expect(confirm.text()).toContain(ORCA_NOTICE)
  expect(confirm.text()).not.toContain(UNBOUND_TEXT)
  expect(confirm.text()).toContain('可能产生费用')
  expect(wrapper.emitted('retry-model')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()
  await buttonByText(confirm, '取消').trigger('click')
  expect(wrapper.find('.retry-confirm').exists()).toBe(false)

  await buttonByText(retry, '换模型').trigger('click')
  confirm = must(wrapper, '.retry-confirm')
  const select = must(confirm, '#retry-profile')
  expect(
    select.findAll('option').map((item) => (item.element as HTMLOptionElement).value),
  ).toEqual(['p2', 'p3'])
  expect(confirm.text()).toContain(UNBOUND_TEXT)
  expect(confirm.text()).not.toContain(ORCA_NOTICE)
  expect(wrapper.emitted('retry-model')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()

  await select.setValue('p3')
  await settle()
  confirm = must(wrapper, '.retry-confirm')
  expect(confirm.text()).not.toContain(UNBOUND_TEXT)
  expect(confirm.text()).not.toContain(ORCA_NOTICE)
  expect(wrapper.emitted('retry-model')).toBeUndefined()

  await select.setValue('p2')
  await settle()
  confirm = must(wrapper, '.retry-confirm')
  expect(confirm.text()).toContain(UNBOUND_TEXT)
  expect(wrapper.emitted('retry-model')).toBeUndefined()
  await buttonByText(confirm, '确认重试').trigger('click')
  expect(wrapper.emitted('retry-model')?.[0]?.[0]).toMatchObject({ profile_id: 'p2' })
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('test_retry_blocks_stale_revision_same_model_and_excludes_stale_alternatives', async () => {
  const staleOriginal = profile({ revision: 'r-old' })
  const staleOther = profile({ id: 'p2', name: '旧备用', revision: 'r-old' })
  const goodOther = profile({ id: 'p3', name: '新备用', revision: 'r-new' })
  const wrapper = mountDetail(makeJob({ model_profiles: [staleOriginal, staleOther, goodOther] }), {
    profiles: [staleOriginal, staleOther, goodOther],
    channels: [channelRow('CODEX', 'r-new', 'orca')],
  })
  const retry = must(wrapper, '.model-retry')
  expect(retry.text()).toContain('通道版本已变化')
  expect(retry.text()).toContain('旧版本')
  expect(buttonByText(retry, '原配置重试').attributes('disabled')).toBeDefined()
  await buttonByText(retry, '原配置重试').trigger('click')
  expect(wrapper.find('.retry-confirm').exists()).toBe(false)

  await buttonByText(retry, '换模型').trigger('click')
  const confirm = must(wrapper, '.retry-confirm')
  expect(
    must(confirm, '#retry-profile')
      .findAll('option')
      .map((item) => (item.element as HTMLOptionElement).value),
  ).toEqual(['p3'])
  expect(confirm.text()).toContain('新备用')
  expect(wrapper.emitted('retry-model')).toBeUndefined()
  await buttonByText(confirm, '确认重试').trigger('click')
  expect(wrapper.emitted('retry-model')?.[0]?.[0]).toMatchObject({
    profile_id: 'p3',
    previous_id: 'c-failed',
  })
  wrapper.unmount()
})

it('test_retry_blocks_removed_model_and_clears_confirmation_on_channel_change', async () => {
  const removed = profile({ revision: 'r-new' })
  const fallback = profile({ id: 'p2', name: '备用', model: 'other', effort: '', revision: 'r-new' })
  const wrapper = mountDetail(makeJob({ model_profiles: [removed, fallback] }), {
    profiles: [removed, fallback],
    channels: [channelRow('CODEX', 'r-new', 'orca', [{ id: 'other', efforts: [] }])],
  })
  const retry = must(wrapper, '.model-retry')
  expect(retry.text()).toContain('模型不在当前目录中')
  expect(buttonByText(retry, '原配置重试').attributes('disabled')).toBeDefined()
  await buttonByText(retry, '换模型').trigger('click')
  expect(
    must(wrapper, '#retry-profile')
      .findAll('option')
      .map((item) => (item.element as HTMLOptionElement).value),
  ).toEqual(['p2'])
  wrapper.unmount()

  const valid = profile({ revision: 'r' })
  const view = mountDetail(makeJob(), {
    profiles: [valid],
    channels: [channelRow('CODEX', 'r', 'orca')],
  })
  await buttonByText(must(view, '.model-retry'), '原配置重试').trigger('click')
  expect(view.find('.retry-confirm').exists()).toBe(true)
  expect(view.get('.retry-confirm').text()).toContain(ORCA_NOTICE)
  await view.setProps({ channels: [channelRow('CODEX', 'r-new', 'orca')] } as never)
  await settle()
  expect(view.find('.retry-confirm').exists()).toBe(false)
  expect(buttonByText(must(view, '.model-retry'), '原配置重试').attributes('disabled')).toBeDefined()
  expect(view.text()).toContain('通道版本已变化')
  expect(view.text()).toContain('旧版本')
  expect(view.emitted('retry-model')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()
  view.unmount()
})

it('test_retry_blocks_expired_provider_without_revision', async () => {
  const legacy = profile({ revision: undefined })
  const wrapper = mountDetail(makeJob({ model_profiles: [legacy] }), {
    profiles: [legacy],
    channels: [channelRow('OTHER', 'r', 'orca')],
  })
  const retry = must(wrapper, '.model-retry')
  expect(retry.text()).toContain('通道未登记')
  expect(buttonByText(retry, '原配置重试').attributes('disabled')).toBeDefined()
  await buttonByText(retry, '原配置重试').trigger('click')
  expect(wrapper.find('.retry-confirm').exists()).toBe(false)
  expect(wrapper.emitted('retry-model')).toBeUndefined()
  wrapper.unmount()
})
