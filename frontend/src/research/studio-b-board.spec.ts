// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import JobList from './JobList.vue'
import Page from './Page.vue'
import { get } from '../api'
import { defaultConfig } from './logic'
import { defaultExploreDesign } from './wizard/design'
import type { JobSummary } from './types'

vi.mock('../api', () => ({ command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => vi.resetAllMocks())

function job(id: string, name: string, state: JobSummary['state'], extra: Partial<JobSummary> = {}, configExtra: Record<string, unknown> = {}): JobSummary {
  const config = { ...defaultConfig(), name, params: { plugin: 'slope' }, budget: 2, generations: 2, design: defaultExploreDesign(), ...configExtra }
  return {
    run_id: id,
    name,
    layer: 'L2',
    state,
    revision: 1,
    config,
    completed: 0,
    best_score: null,
    reason: '',
    created_at: '2025-01-02T08:00:00Z',
    ...extra,
  }
}

function must(w: VueWrapper | DOMWrapper<Element>, selector: string) {
  const found = w.find(selector)
  expect(found.exists(), `missing selector ${selector}`).toBe(true)
  return found
}

function laneFor(wrapper: VueWrapper, label: string): DOMWrapper<Element> {
  const lane = wrapper.findAll('.lane-list .lane').find((item) => item.text().includes(label))
  expect(lane, `missing lane ${label}`).toBeDefined()
  return lane as DOMWrapper<Element>
}

function mountList(jobs: JobSummary[], extra: Record<string, unknown> = {}) {
  return mount(JobList, {
    props: {
      jobs,
      jobsLoading: false,
      jobsError: null,
      templates: [],
      templatesLoading: false,
      templatesError: null,
      pendingKey: null,
      ...extra,
    } as never,
  })
}

const allJobs = [
  job('a', '等待任务', 'waiting', { completed: 1 }),
  job('b', '运行任务', 'running', { completed: 1, best_score: 0.1234 }),
  job('c', '排队任务', 'queued'),
  job('d', '失败任务', 'failed', { reason: '参数超出范围' }),
  job('e', '暂停任务', 'paused'),
  job('f', '完成任务', 'completed', { completed: 2, best_score: 0.5 }),
  job('g', '停止任务', 'stopped'),
]

it('groups tasks into state lanes, merges queued into running and supports the state route filter', async () => {
  const list = mountList(allJobs)
  expect(list.find('.board-grid').exists()).toBe(true)
  expect(list.findAll('.lane-list .lane')).toHaveLength(6)
  expect(laneFor(list, '等待交接').text()).toContain('等待任务')
  const running = laneFor(list, '运行中')
  expect(running.text()).toContain('运行任务')
  expect(running.text()).toContain('排队任务')
  expect(running.text()).not.toContain('等待任务')
  expect(laneFor(list, '失败').text()).toContain('失败任务')
  expect(laneFor(list, '已暂停').text()).toContain('暂停任务')
  expect(laneFor(list, '已完成').text()).toContain('完成任务')
  expect(laneFor(list, '已停止').text()).toContain('停止任务')

  await list.setProps({ stateFilter: 'running' } as never)
  expect(list.findAll('.lane-list .lane')).toHaveLength(1)
  expect(laneFor(list, '运行中').text()).toContain('排队任务')
  expect(list.text()).not.toContain('等待任务')

  await list.setProps({ stateFilter: '' } as never)
  const layerTab = list.findAll('.tabs .tab').find((item) => item.text() === 'L3 模型')
  expect(layerTab).toBeDefined()
  await layerTab!.trigger('click')
  expect(list.text()).toContain('该层级暂无研究任务')
})

it('derives the state filter from the route query and keeps the deep links intact', async () => {
  const data: Record<string, unknown> = {
    jobs: allJobs,
    templates: [],
    profiles: [],
    options,
    team: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' },
    channels: [],
    teams: [],
  }
  vi.mocked(get).mockImplementation(async (url: string) => {
    const key = url.replace('/api/studio/', '')
    const value = data[key]
    if (value === undefined) throw new Error(`未找到 ${key}`)
    return value as never
  })
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/research', component: Page }] })
  await router.push('/research?state=waiting')
  await router.isReady()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const view = mount(Page, { global: { plugins: [router, [VueQueryPlugin, { queryClient: client }]] } })
  await flushPromises()
  await flushPromises()
  expect(view.text()).toContain('等待任务')
  expect(view.text()).not.toContain('运行任务')
  expect(view.text()).not.toContain('排队任务')
  await router.push('/research?state=running')
  await flushPromises()
  await flushPromises()
  expect(view.text()).toContain('运行任务')
  expect(view.text()).toContain('排队任务')
  expect(view.text()).not.toContain('等待任务')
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

it('selects tasks, shows selected progress, handoff hint, actions and templates', async () => {
  const waiting = job('a', '等待任务', 'waiting', { revision: 4, completed: 1 })
  const running = job('b', '运行任务', 'running', { revision: 7, completed: 2, best_score: 0.1234 })
  const templates = [{ id: 't1', name: '模板一', config: waiting.config }]
  const list = mountList([waiting, running], { templates })
  const center = must(list, '.board-center')
  expect(center.text()).toContain('等待任务')
  expect(center.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('50')
  expect(center.text()).toContain('1 / 2')
  expect(center.text()).toContain('最佳 —')
  expect(must(center, '.handoff-hint').text()).toContain('等待交接')
  expect(center.get('.pill.st').text()).toContain('等待交接')

  const button = (root: DOMWrapper<Element>, text: string) => {
    const found = root.findAll('button').find((item) => item.text().trim() === text)
    expect(found, `missing button ${text}`).toBeDefined()
    return found as DOMWrapper<Element>
  }
  await button(center, '克隆').trigger('click')
  expect(list.emitted('clone')).toEqual([['a']])
  await button(center, '暂停').trigger('click')
  expect(list.emitted('action')).toEqual([[{ run_id: 'a', action: 'pause', expected_revision: 4 }]])
  await button(center, '停止').trigger('click')
  expect(center.text()).toContain('确认停止')
  await button(center, '取消').trigger('click')
  expect(center.text()).not.toContain('确认停止')
  await button(center, '停止').trigger('click')
  await button(center, '确认停止').trigger('click')
  expect(list.emitted('action')?.[1]).toEqual([{ run_id: 'a', action: 'stop', expected_revision: 4 }])

  const laneJobs = list.findAll('.lane-list .lane-job')
  expect(laneJobs).toHaveLength(2)
  const runningJob = laneJobs.find((item) => item.text().includes('运行任务'))!
  await runningJob.trigger('click')
  const selected = must(list, '.board-center')
  expect(selected.text()).toContain('运行任务')
  expect(selected.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('100')
  expect(selected.text()).toContain('最佳 0.1234')
  expect(selected.find('.handoff-hint').exists()).toBe(false)
  expect(selected.get('.pill.st').text()).toContain('运行中')
  expect(list.findAll('.lane-list .lane-job').find((item) => item.text().includes('运行任务'))!.attributes('aria-pressed')).toBe('true')
  expect(list.findAll('.lane-list .lane-job').find((item) => item.text().includes('等待任务'))!.attributes('aria-pressed')).toBe('false')

  await button(selected, '运行任务').trigger('click')
  expect(list.emitted('open')).toEqual([['b']])

  const templateRows = list.findAll('.template-row')
  expect(templateRows).toHaveLength(1)
  await templateRows[0].get('button').trigger('click')
  expect(list.emitted('apply-template')).toEqual([['t1']])
})

it('covers empty, filtered empty, failed and unavailable job selection', async () => {
  const empty = mountList([])
  expect(empty.text()).toContain('还没有研究任务')
  const create = empty.findAll('button').find((item) => item.text().trim() === '新建 RSI 研究')
  expect(create).toBeDefined()
  await create!.trigger('click')
  expect(empty.emitted('create')).toHaveLength(1)

  const failed = job('d', '失败任务', 'failed', { reason: '参数超出范围', revision: 2 })
  const list = mountList([failed])
  expect(laneFor(list, '失败').text()).toContain('失败任务')
  const center = must(list, '.board-center')
  expect(center.text()).toContain('失败任务')
  expect(center.text()).toContain('参数超出范围')
  expect(center.get('.pill.st').text()).toContain('失败')
  expect(center.text()).not.toContain('等待交接')
  await list.setProps({ stateFilter: 'waiting' } as never)
  expect(list.text()).toContain('没有符合当前筛选')
  expect(list.find('.board-center').exists()).toBe(false)
})
