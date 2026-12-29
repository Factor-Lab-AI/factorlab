// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { nextTick, ref } from 'vue'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { command, get } from '../api'
import { help } from '../studio/guide'
import { setLocale } from '../studio/i18n'
import JobForm from './JobForm.vue'
import JobList from './JobList.vue'
import JobDetail from './JobDetail.vue'
import Page from './Page.vue'
import TeamSection from './wizard/TeamSection.vue'
import {
  configSummary,
  defaultConfig,
  parseJsonObject,
  stateLabel,
  validateConfig,
} from './logic'
import * as studio21 from './wizard/studio21'
import { explainReason } from './wizard/studio21'
import { buildManualProposal, defaultExploreDesign, validateDesign } from './wizard/design'
import type { JobSummary } from './types'

vi.mock('../api', () => ({ command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => {
  setLocale('zh-CN')
  help.value = null
  vi.resetAllMocks()
})

const options = {
  project: 'orchard',
  project_id: '7'.repeat(32),
  run_id: '1'.repeat(64),
  framework: '0.1.0',
  fills: 25,
  releases: {},
  catalog: { L2: [{ id: 'slope', version: 'A', params: { window: 4 }, choices: { window: [4, 8] } }], L3: [], L4: [] },
}

const profile = { id: 'p1', name: '模型一', model: 'gpt-5', mode: 'cli', provider: 'CODEX', effort: 'high' }

function designInitial(overrides: Record<string, unknown> = {}) {
  return { ...defaultConfig(), name: '研究计划', params: { plugin: 'slope' }, design: defaultExploreDesign(), ...overrides }
}

function must(w: VueWrapper | DOMWrapper<Element>, selector: string) {
  const found = w.find(selector)
  expect(found.exists(), `missing selector ${selector}`).toBe(true)
  return found
}

async function settle() {
  await flushPromises()
  await nextTick()
  await flushPromises()
}

it('translates dynamic validation, wizard messages and summaries without touching business values', () => {
  expect(stateLabel('waiting')).toBe('等待交接')
  expect(validateConfig({ ...defaultConfig(), name: '' }, { options: null, profiles: null })).toContain('任务名称不能为空')
  expect(studio21.formatCostUsd(null)).toBe('未知（未记录）')
  expect(studio21.reasonExplanation('CHANNEL_REVISION_STALE')).toBe('通道版本已变化，请选用新配置或转人工')
  expect(parseJsonObject('{', '提案 JSON').ok).toBe(false)
  const zhDesign = validateDesign({
    roles: { lead: 'missing' },
    maxCalls: 10,
    roleLimits: { lead: 10001 },
    hypothesis: 'x'.repeat(501),
    profiles: [],
  })
  expect(zhDesign).toContain('「负责人」所选模型配置不存在，请重新选择')
  expect(
    buildManualProposal({ binding: { allowed: { note: {} } }, role: 'lead' }, { note: '' }),
  ).toEqual({ ok: false, errors: ['请填写交接说明'] })

  setLocale('en')
  expect(stateLabel('queued')).toBe('Queued')
  expect(stateLabel('running')).toBe('Running')
  expect(stateLabel('waiting')).toBe('Awaiting handoff')
  expect(stateLabel('paused')).toBe('Paused')
  expect(stateLabel('stopped')).toBe('Stopped')
  expect(stateLabel('completed')).toBe('Completed')
  expect(stateLabel('failed')).toBe('Failed')
  expect(stateLabel('removed' as never)).toBe('removed')

  const enErrors = validateConfig(
    {
      ...defaultConfig(),
      name: '',
      layer: 'L8' as never,
      dataset: 'foreign' as never,
      generations: 0,
      iterations: 1.5,
      candidates: -1,
      patience: -1,
      seed: 1.2,
      min_delta: Number.POSITIVE_INFINITY,
    },
    { options: null, profiles: null },
  )
  expect(enErrors).toContain('Research name is required')
  expect(enErrors).toContain('Layer must be L2, L3, or L4')
  expect(enErrors).toContain('Only the current project release can be used')
  expect(enErrors).toContain('Generations must be an integer of at least 1')
  expect(enErrors).toContain('Random seed must be an integer')
  expect(enErrors.some((message) => message.includes('Minimum improvement'))).toBe(true)
  expect(enErrors).toContain('Choose a plugin registered in this project')
  expect(
    validateConfig(
      { ...defaultConfig(), name: 'plan', params: { plugin: 'slope' }, generations: 2, iterations: 2, candidates: 2, budget: 100 },
      { options: options as never, profiles: null },
    ),
  ).toContain('Planned trials exceed available parameter combinations; lower the budget or unlock a value')

  const enDesign = validateDesign({
    roles: { lead: 'missing' },
    maxCalls: 10,
    roleLimits: { lead: 10001 },
    hypothesis: 'x'.repeat(501),
    profiles: [],
  })
  expect(enDesign).toContain('Selected profile for "Lead" does not exist; choose another')
  expect(enDesign).toContain('Call limit for "Lead" must be an integer from 0 to 10000')
  expect(enDesign).toContain('Hypothesis cannot exceed 500 characters')

  const badJson = parseJsonObject('{', 'Proposal JSON')
  expect(badJson.ok).toBe(false)
  expect(!badJson.ok && badJson.error).toContain('Proposal JSON is not valid JSON')
  expect(studio21.formatCostUsd(null)).toBe('Unknown (not recorded)')
  expect(studio21.callStateLabel('success')).toBe('Success')
  expect(studio21.callStateLabel('interrupted')).toBe('Interrupted')
  expect(studio21.reasonExplanation('CHANNEL_REVISION_STALE')).toBe(
    'Channel version changed; choose a new profile or use a manual handoff',
  )
  expect(explainReason('CHANNEL_ADAPTER_REQUIRED')).toBe(
    'No controlled execution channel bound (CHANNEL_ADAPTER_REQUIRED)',
  )
  expect(studio21.profileDisplay({ id: 'p3', name: '人工', model: 'manual', mode: 'manual' }).summary).toContain('Manual handoff')
  expect(studio21.profileDisplay(profile).summary).toContain('Channel CODEX')
  expect(studio21.versionNames([{ id: 'aaaaaaaaaa1', name: '同名' }, { id: 'bbbbbbbbbb2', name: '同名' }]).get('aaaaaaaaaa1')).toBe('同名 · Version aaaaaaaaaa')
  expect(configSummary({ ...defaultConfig(), name: 'x', params: { plugin: 'slope' }, budget: 100, design: defaultExploreDesign() })).toContain('Budget 100')
  expect(configSummary({ ...defaultConfig(), name: 'x', params: { plugin: 'slope' }, budget: 100, design: defaultExploreDesign() })).toContain('Five-role research')
  expect(
    buildManualProposal({ binding: { allowed: { note: {} } }, role: 'lead' }, { note: '' }),
  ).toEqual({ ok: false, errors: ['Please fill in the handoff note'] })

  setLocale('zh-CN')
  expect(stateLabel('waiting')).toBe('等待交接')
  expect(studio21.formatCostUsd(null)).toBe('未知（未记录）')
})

it('switches the research form, steps and quick guide to English while keeping drafts', async () => {
  vi.mocked(get).mockImplementation(async (url: string) => {
    const key = url.replace('/api/studio/', '')
    if (key === 'team') return { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' } as never
    if (key === 'channels' || key === 'teams') return [] as never
    throw new Error(`未找到 ${key}`)
  })
  vi.mocked(command).mockReset().mockResolvedValue({ ok: true } as never)
  const wrapper = mount(JobForm, {
    props: {
      initial: designInitial() as never,
      profiles: [profile] as never,
      options: options as never,
      optionsError: null,
      startBusy: false,
      templateBusy: false,
      error: null,
      notice: null,
      source: 'new',
    },
  })
  await settle()
  expect(must(wrapper, '.config-context [data-quick-guide="research"]').text()).toContain('新建 RSI 研究')
  await must(wrapper, 'input[aria-label="任务名称"]').setValue('保留草稿')
  await must(wrapper, 'textarea[aria-label="研究假设"]').setValue('保留假设')

  setLocale('en')
  await settle()
  expect(wrapper.text()).toContain('Setup')
  expect(wrapper.text()).toContain('Team')
  expect(wrapper.text()).toContain('Search plan')
  expect(wrapper.text()).toContain('Research name')
  expect(wrapper.text()).toContain('Trial limit')
  expect((must(wrapper, 'input[aria-label="Research name"]').element as HTMLInputElement).value).toBe('保留草稿')
  expect((must(wrapper, 'textarea[aria-label="Research hypothesis"]').element as HTMLTextAreaElement).value).toBe('保留假设')
  expect(must(wrapper, '.config-context [data-quick-guide="research"]').text()).toContain('Create RSI research')

  const steps = wrapper.findAll('.steps .step')
  await steps[1].trigger('click')
  await settle()
  expect(must(wrapper, '.config-context [data-quick-guide="roles"]').text()).toContain('Roles and model call limits')
  await steps[2].trigger('click')
  await settle()
  expect(must(wrapper, '.config-context [data-quick-guide="budget"]').text()).toContain('Search plan and trial budget')
  const openers = wrapper.findAll('[data-open-guide="budget"]')
  expect(openers.length).toBeGreaterThan(0)
  await openers[openers.length - 1].trigger('click')
  expect(help.value?.topic).toBe('budget')
  expect((must(wrapper, 'input[aria-label="Research name"]').element as HTMLInputElement).value).toBe('保留草稿')
  expect(command).not.toHaveBeenCalled()

  setLocale('zh-CN')
  await settle()
  expect(wrapper.text()).toContain('研究设置')
  expect((must(wrapper, 'input[aria-label="任务名称"]').element as HTMLInputElement).value).toBe('保留草稿')
})

it('translates team section labels and dynamic check results', async () => {
  setLocale('en')
  const roles = { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' }
  const wrapper = mount(TeamSection, {
    props: {
      mode: 'explore',
      roles,
      maxCalls: 8,
      profiles: [profile],
      teamLoading: false,
      teamError: null,
      teamLoaded: true,
      roleLimits: {},
      channels: [],
      teamTemplates: [],
      teamTemplatesLoading: false,
      teamTemplatesError: null,
      selectedTeamTemplateId: '',
      appliedTeamTemplateId: '',
      profileChecks: { 'lead:p1': { kind: 'check', busy: false, ready: true, reason: 'CONFIGURED' } },
      busy: false,
    } as never,
  })
  expect(wrapper.text()).toContain('Research team & model calls')
  expect(wrapper.text()).toContain('Use team defaults')
  const leadRow = wrapper.findAll('.role-field')[0]
  expect(leadRow.text()).toContain('Lead')
  expect(leadRow.text()).toContain('Static check passed')
  const leadSelect = leadRow.get('select')
  expect(leadSelect.findAll('option').map((item) => item.text())).toContain('Script (no model call)')
  expect(leadSelect.findAll('option').map((item) => item.text())).toContain('Manual handoff')
  expect(wrapper.text()).toContain('Role call limit')
  expect(wrapper.text()).toContain('Max model calls')
})

function job(id: string, name: string, state: JobSummary['state'], extra: Partial<JobSummary> = {}): JobSummary {
  return {
    run_id: id,
    name,
    layer: 'L2',
    state,
    revision: 1,
    config: { ...defaultConfig(), name, params: { plugin: 'slope' }, budget: 2, generations: 2, design: defaultExploreDesign() },
    completed: 1,
    best_score: 0.5,
    reason: '',
    created_at: '2025-01-02T08:00:00Z',
    ...extra,
  }
}

it('switches the task board to English and exposes English guide entry points', async () => {
  setLocale('en')
  const list = mount(JobList, {
    props: {
      jobs: [job('a', '等待任务', 'waiting', { revision: 4 }), job('b', '运行任务', 'running')],
      jobsLoading: false,
      jobsError: null,
      templates: [{ id: 't1', name: '模板一', config: defaultConfig() }],
      templatesLoading: false,
      templatesError: null,
      pendingKey: null,
    } as never,
  })
  expect(list.text()).toContain('Research tasks')
  expect(list.text()).toContain('Awaiting handoff')
  expect(list.findAll('.tabs .tab').map((item) => item.text())).toEqual([
    'All',
    'L2 Factors',
    'L3 Models',
    'L4 Strategies',
  ])
  const center = must(list, '.board-center')
  expect(center.text()).toContain('Attempted')
  expect(center.text()).toContain('Best')
  expect(center.findAll('button').map((item) => item.text().trim())).toEqual(
    expect.arrayContaining(['Pause', 'Stop', 'Clone']),
  )
  expect(must(center, '.handoff-hint').text()).toContain('Awaiting handoff')
  expect(list.text()).toContain('Research templates')
  expect(must(list, '.template-row button').text()).toBe('Apply template')
})

it('translates detail panels, controls and errors while preserving data values', async () => {
  setLocale('en')
  const config = { ...defaultConfig(), name: '实验一', params: { plugin: 'slope' }, design: defaultExploreDesign() }
  const detailJob = {
    ...job('r1', '实验一', 'waiting', { revision: 3, completed: 0, best_score: null, config }),
    trials: [],
    handoff: { handoff_id: 'h1', context: { allowed: { window: [1, 2] } } },
  }
  const wrapper = mount(JobDetail, {
    props: { job: detailJob as never, loading: false, error: null, actionError: null, pendingKey: null } as never,
  })
  expect(wrapper.text()).toContain('Awaiting handoff')
  expect(wrapper.text()).toContain('Best score')
  expect(wrapper.text()).toContain('Trial records')
  expect(wrapper.text()).toContain('Current state')
  expect(wrapper.text()).toContain('Manual handoff')
  expect(wrapper.text()).toContain('Awaiting next proposal')
  expect(wrapper.text()).toContain('Frozen config')
  expect(wrapper.text()).toContain('No trials recorded yet')
  expect(wrapper.findAll('button').map((item) => item.text().trim())).toEqual(
    expect.arrayContaining(['Pause', 'Stop']),
  )
  const textarea = must(wrapper, '#handoff-proposal')
  await textarea.setValue('{')
  const submit = wrapper.findAll('button').find((item) => item.text().trim() === 'Submit proposal')
  expect(submit).toBeDefined()
  await submit!.trigger('click')
  expect(wrapper.text()).toContain('Proposal JSON is not valid JSON')
})

it('translates the research page shell and preserves navigation between list and detail', async () => {
  setLocale('en')
  const data: Record<string, unknown> = {
    jobs: [job('a', '等待任务', 'waiting')],
    templates: [],
    profiles: [],
    options,
    team: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' },
    channels: [],
    teams: [],
    'jobs/a': { ...job('a', '等待任务', 'waiting'), trials: [], handoff: null },
  }
  vi.mocked(get).mockImplementation(async (url: string) => {
    const key = url.replace('/api/studio/', '')
    const value = data[key]
    if (value === undefined) throw new Error(`未找到 ${key}`)
    return value as never
  })
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/research', component: Page }] })
  await router.push('/research')
  await router.isReady()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const view = mount(Page, { global: { plugins: [router, [VueQueryPlugin, { queryClient: client }]] } })
  await settle()
  expect(view.text()).toContain('FactorLab Studio · Research')
  expect(view.text()).toContain('RSI Research')
  expect(view.text()).toContain('New RSI research')
  expect(view.find('[data-open-guide="research"]').exists()).toBe(true)
  await view.findAll('button').find((item) => item.text().trim() === 'New RSI research')!.trigger('click')
  await settle()
  await settle()
  expect(view.text()).toContain('Back to list')
  expect(view.text()).toContain('Setup')
  expect(view.text()).toContain('Start research')
})
