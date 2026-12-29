// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import JobForm from './JobForm.vue'
import ProfileList from '../team/ProfileList.vue'
import { command, get } from '../api'
import { defaultConfig } from './logic'
import { defaultExploreDesign } from './wizard/design'
import {
  normalizeAgent,
  profileAgentIssue,
  type AgentChannelLike,
} from '../team/agent-logic'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))
afterEach(() => {
  vi.resetAllMocks()
})

function channelRow(revision: string, models = [{ id: 'gpt-5', efforts: ['low', 'high'] }]) {
  return {
    provider: 'CODEX',
    name: 'Codex',
    mode: 'cli',
    installed: true,
    auth: 'ready',
    models,
    revision,
    description: '',
    agent: normalizeAgent({
      command: 'codex',
      orca_id: 'codex',
      adapter: 'orca',
      source: 'host',
      catalog: 'orca',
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
    revision: 'r-old',
    ...overrides,
  }
}

const options = {
  project: 'studio',
  project_id: 'demo',
  run_id: 'r',
  framework: '1',
  fills: 28,
  releases: {},
  catalog: {
    L2: [{ id: 'p', version: '1', params: { lookback: 1 }, choices: { lookback: [1, 2, 3] } }],
    L3: [],
    L4: [],
  },
}

async function settle() {
  await flushPromises()
  await flushPromises()
  await flushPromises()
}

async function mountForm(channels: unknown[], profiles: unknown[]) {
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path.endsWith('/channels')) return channels as never
    if (path.endsWith('/team')) return {} as never
    if (path.endsWith('/teams')) return [] as never
    return [] as never
  })
  vi.mocked(command).mockResolvedValue({ ok: true, id: 'created00001' } as never)
  const initial = {
    ...defaultConfig(),
    name: '一次研究',
    params: { plugin: 'p' },
    design: {
      ...defaultExploreDesign(),
      roles: { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' },
    },
  }
  const wrapper = mount(JobForm, {
    props: {
      initial: initial as never,
      profiles: profiles as never,
      options: options as never,
      source: 'new',
      optionsError: null,
      startBusy: false,
      templateBusy: false,
      notice: null,
      error: null,
    },
  })
  await settle()
  return wrapper
}

it('test_binding_profile_issue_reports_stale_revision_only_when_both_non_empty', () => {
  const channel: AgentChannelLike & { provider: string; revision: string } = {
    provider: 'CODEX',
    name: 'Codex',
    mode: 'cli',
    installed: true,
    models: [{ id: 'gpt-5', efforts: ['low', 'high'] }],
    revision: 'r-new',
    agent: normalizeAgent({
      command: 'codex',
      orca_id: 'codex',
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
    }),
  }
  const issue = profileAgentIssue(
    { mode: 'cli', provider: 'CODEX', model: 'gpt-5', effort: 'high', revision: 'r-old' },
    [channel],
  )
  expect(issue).toContain('通道版本已变化')
  expect(issue).toContain('旧版本')
  expect(
    profileAgentIssue(
      { mode: 'cli', provider: 'CODEX', model: 'gpt-5', effort: 'high', revision: 'r-new' },
      [channel],
    ),
  ).toBe('')
  expect(
    profileAgentIssue(
      { mode: 'cli', provider: 'CODEX', model: 'gpt-5', effort: 'high' },
      [channel],
    ),
  ).toBe('')
  expect(
    profileAgentIssue(
      { mode: 'cli', provider: 'CODEX', model: 'gpt-5', effort: 'high', revision: 'r-old' },
      [{ ...channel, revision: '' }],
    ),
  ).toBe('')
  expect(
    profileAgentIssue(
      { mode: 'cli', provider: 'CODEX', model: 'removed', effort: '', revision: 'r-new' },
      [channel],
    ),
  ).not.toBe('')
})

it('test_binding_job_form_blocks_same_model_changed_channel_revision', async () => {
  const wrapper = await mountForm([channelRow('r-new')], [profile()])
  await wrapper.get('form').trigger('submit')
  await settle()
  expect(wrapper.find('.start-confirm').exists()).toBe(false)
  expect(wrapper.emitted('submit')).toBeUndefined()
  const text = wrapper.text()
  expect(text).toContain('通道版本已变化')
  expect(text).toContain('旧版本')
  const trial = wrapper
    .findAll('.role-field')[0]
    .findAll('button')
    .find((item) => item.text().trim() === '真实试调')
  expect(trial?.attributes('disabled')).toBeDefined()
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('test_binding_profile_list_blocks_same_model_changed_channel_revision', async () => {
  vi.mocked(command).mockResolvedValue({ ok: true, id: 'x' } as never)
  const wrapper = mount(ProfileList, {
    props: {
      profiles: [profile()],
      channels: [channelRow('r-new')] as never,
    },
  })
  const text = wrapper.text()
  expect(text).toContain('通道版本已变化')
  expect(text).toContain('旧版本')
  const trial = wrapper
    .findAll('button')
    .find((item) => item.text().trim() === '试调')
  expect(trial?.attributes('disabled')).toBeDefined()
  await trial!.trigger('click')
  await settle()
  expect(wrapper.find('.trial-confirm').exists()).toBe(false)
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()

  const legacy = mount(ProfileList, {
    props: {
      profiles: [profile({ revision: undefined })],
      channels: [channelRow('r-new')] as never,
    },
  })
  expect(legacy.text()).not.toContain('通道版本已变化')
  const legacyTrial = legacy
    .findAll('button')
    .find((item) => item.text().trim() === '试调')
  expect(legacyTrial?.attributes('disabled')).toBeUndefined()
  legacy.unmount()
})
