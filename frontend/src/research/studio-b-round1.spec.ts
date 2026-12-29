// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import JobList from './JobList.vue'
import JobDetail from './JobDetail.vue'
import type { JobDetail as Job, JobSummary } from './types'
import { defaultConfig } from './logic'
import { defaultExploreDesign } from './wizard/design'

enableAutoUnmount(afterEach)
afterEach(() => vi.resetAllMocks())

function job(id: string, name: string, state: JobSummary['state'] | string, extra: Partial<JobSummary> = {}): JobSummary {
  return {
    run_id: id,
    name,
    layer: 'L2',
    state: state as JobSummary['state'],
    revision: 1,
    config: { ...defaultConfig(), name, params: { plugin: 'slope' }, budget: 2, generations: 2, design: defaultExploreDesign() },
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

it('groups unknown states under Other with raw text and no control actions, excluded from failed filtering', async () => {
  const unknown = job('u', '未知任务', 'mystery_state')
  const failed = job('f', '失败任务', 'failed', { reason: '参数错误' })
  const list = mountList([unknown, failed])

  const failedLane = laneFor(list, '失败')
  expect(failedLane.text()).toContain('失败任务')
  expect(failedLane.text()).not.toContain('未知任务')
  const otherLane = laneFor(list, '其他')
  expect(otherLane.text()).toContain('未知任务')
  expect(otherLane.text()).toContain('mystery_state')

  await list.findAll('.lane-job').find((item) => item.text().includes('未知任务'))!.trigger('click')
  const center = must(list, '.board-center')
  expect(center.text()).toContain('未知任务')
  expect(center.text()).toContain('mystery_state')
  expect(center.get('.pill.st').text()).toBe('mystery_state')
  expect(center.find('.job-actions').exists()).toBe(false)
  expect(center.findAll('button').map((item) => item.text().trim())).not.toEqual(
    expect.arrayContaining(['暂停', '继续', '停止', '克隆']),
  )
  expect(center.findAll('button').map((item) => item.text().trim())).toEqual(['未知任务'])

  await list.setProps({ stateFilter: 'failed' } as never)
  expect(list.text()).toContain('失败任务')
  expect(list.text()).not.toContain('未知任务')
  expect(laneFor(list, '失败').text()).toContain('失败任务')
  expect(list.findAll('.lane-list .lane')).toHaveLength(1)

  await list.setProps({ stateFilter: 'paused' } as never)
  expect(list.find('.board-center').exists()).toBe(false)
  expect(list.text()).toContain('没有符合当前筛选')
})

it('counts visible tasks as the intersection of state and layer filters', async () => {
  const jobs = [
    job('a', 'L2 等待', 'waiting'),
    job('b', 'L2 运行', 'running'),
    job('c', 'L2 排队', 'queued'),
    job('d', 'L3 等待', 'waiting', { layer: 'L3' }),
    job('e', 'L3 失败', 'failed', { layer: 'L3' }),
  ]
  const list = mountList(jobs)
  let stats = must(list, '.stats-line').text()
  expect(stats).toContain('运行中 2')
  expect(stats).toContain('等待交接 2')
  expect(stats).toContain('已暂停 0')
  expect(stats).toContain('共 5')

  const l2 = list.findAll('.tabs .tab').find((item) => item.text() === 'L2 因子')!
  await l2.trigger('click')
  stats = must(list, '.stats-line').text()
  expect(stats).toContain('运行中 2')
  expect(stats).toContain('等待交接 1')
  expect(stats).toContain('已暂停 0')
  expect(stats).toContain('共 3')
  expect(laneFor(list, '运行中').text()).toContain('L2 运行')
  expect(laneFor(list, '运行中').text()).toContain('L2 排队')
  expect(list.text()).not.toContain('L3 等待')

  await list.setProps({ stateFilter: 'waiting' } as never)
  stats = must(list, '.stats-line').text()
  expect(stats).toContain('运行中 0')
  expect(stats).toContain('等待交接 1')
  expect(stats).toContain('共 1')
  expect(list.findAll('.lane-list .lane')).toHaveLength(1)
  expect(laneFor(list, '等待交接').text()).toContain('L2 等待')

  const l3 = list.findAll('.tabs .tab').find((item) => item.text() === 'L3 模型')!
  await l3.trigger('click')
  stats = must(list, '.stats-line').text()
  expect(stats).toContain('运行中 0')
  expect(stats).toContain('等待交接 1')
  expect(stats).toContain('共 1')
  expect(laneFor(list, '等待交接').text()).toContain('L3 等待')
  expect(list.text()).not.toContain('L2 等待')

  const l4 = list.findAll('.tabs .tab').find((item) => item.text() === 'L4 策略')!
  await l4.trigger('click')
  stats = must(list, '.stats-line').text()
  expect(stats).toContain('运行中 0')
  expect(stats).toContain('等待交接 0')
  expect(stats).toContain('共 0')
  expect(list.text()).toContain('没有符合当前筛选')
})

it('selects the first waiting task, keeps explicit selection across SSE updates and falls back in visual lane order', async () => {
  const initial = [
    job('r', '运行任务', 'running', { revision: 1 }),
    job('s', '停止任务', 'stopped'),
    job('w2', '等待二', 'waiting', { revision: 1 }),
    job('w1', '等待一', 'waiting', { revision: 1 }),
    job('f', '失败任务', 'failed'),
  ]
  const list = mountList(initial)
  expect(must(list, '.board-center .board-title').text()).toContain('等待二')
  expect(list.findAll('.lane-list .lane-job').find((item) => item.text().includes('等待二'))!.attributes('aria-pressed')).toBe('true')

  await list.findAll('.lane-list .lane-job').find((item) => item.text().includes('运行任务'))!.trigger('click')
  expect(must(list, '.board-center .board-title').text()).toContain('运行任务')

  await list.setProps({
    jobs: [
      job('r', '运行任务', 'running', { revision: 2, completed: 2 }),
      job('s', '停止任务', 'stopped'),
      job('w2', '等待二', 'waiting', { revision: 1 }),
      job('w1', '等待一', 'waiting', { revision: 1 }),
      job('f', '失败任务', 'failed'),
      job('w3', '新等待', 'waiting'),
    ],
  } as never)
  expect(must(list, '.board-center .board-title').text()).toContain('运行任务')
  expect(must(list, '.board-center').text()).toContain('2 / 2')

  await list.findAll('.lane-list .lane-job').find((item) => item.text().includes('等待一'))!.trigger('click')
  expect(must(list, '.board-center .board-title').text()).toContain('等待一')
  await list.setProps({
    jobs: [
      job('r', '运行任务', 'running', { revision: 2 }),
      job('s', '停止任务', 'stopped'),
      job('w2', '等待二', 'waiting'),
      job('w3', '新等待', 'waiting'),
      job('f', '失败任务', 'failed'),
    ],
  } as never)
  expect(must(list, '.board-center .board-title').text()).toContain('等待二')

  await list.setProps({
    jobs: [job('s', '停止任务', 'stopped'), job('f', '失败任务', 'failed'), job('r', '运行任务', 'running')],
  } as never)
  expect(must(list, '.board-center .board-title').text()).toContain('运行任务')

  await list.setProps({ jobs: [job('s', '停止任务', 'stopped')] } as never)
  expect(must(list, '.board-center .board-title').text()).toContain('停止任务')
})

it('binds the list stop confirmation to run_id and revision across updates, selection changes and filtering', async () => {
  const a = job('a', '等待任务', 'waiting', { revision: 1 })
  const b = job('b', '运行任务', 'running', { revision: 1 })
  const list = mountList([a, b])
  const center = () => must(list, '.board-center')
  const button = (root: DOMWrapper<Element>, text: string) => {
    const found = root.findAll('button').find((item) => item.text().trim() === text)
    expect(found, `missing button ${text}`).toBeDefined()
    return found as DOMWrapper<Element>
  }

  await button(center(), '停止').trigger('click')
  expect(center().find('.confirm-row').exists()).toBe(true)
  await list.setProps({ jobs: [job('a', '等待任务', 'waiting', { revision: 2 }), b] } as never)
  expect(center().find('.confirm-row').exists()).toBe(false)
  expect(list.emitted('action')).toBeUndefined()

  await button(center(), '停止').trigger('click')
  expect(center().find('.confirm-row').exists()).toBe(true)
  await button(center(), '确认停止').trigger('click')
  expect(list.emitted('action')).toEqual([[{ run_id: 'a', action: 'stop', expected_revision: 2 }]])

  await button(center(), '停止').trigger('click')
  expect(center().find('.confirm-row').exists()).toBe(true)
  await list.findAll('.lane-list .lane-job').find((item) => item.text().includes('运行任务'))!.trigger('click')
  expect(must(list, '.board-center .board-title').text()).toContain('运行任务')
  expect(must(list, '.board-center').find('.confirm-row').exists()).toBe(false)

  await button(center(), '停止').trigger('click')
  expect(center().find('.confirm-row').exists()).toBe(true)
  await list.setProps({ jobs: [a, job('b', '运行任务', 'running', { revision: 5 })] } as never)
  expect(center().find('.confirm-row').exists()).toBe(false)
  expect(list.emitted('action')).toHaveLength(1)

  await button(center(), '停止').trigger('click')
  expect(center().find('.confirm-row').exists()).toBe(true)
  await list.setProps({ stateFilter: 'waiting' } as never)
  expect(must(list, '.board-center .board-title').text()).toContain('等待任务')
  expect(must(list, '.board-center').find('.confirm-row').exists()).toBe(false)
  expect(list.emitted('action')).toHaveLength(1)
})

it('binds the detail stop confirmation to run_id and revision so async refresh never retargets it', async () => {
  const base: Job = {
    ...job('r1', '详情任务', 'running', { revision: 3 }),
    trials: [],
    handoff: null,
  }
  const view = mount(JobDetail, {
    props: { job: base as never, loading: false, error: null, actionError: null, pendingKey: null } as never,
  })
  const click = (text: string) => view.findAll('button').find((item) => item.text().trim() === text)!.trigger('click')

  await click('停止')
  expect(view.find('[role="alertdialog"]').exists()).toBe(true)
  await view.setProps({ job: { ...base, revision: 4 } as never })
  expect(view.find('[role="alertdialog"]').exists()).toBe(false)
  expect(view.emitted('action')).toBeUndefined()

  await click('停止')
  expect(view.find('[role="alertdialog"]').exists()).toBe(true)
  await click('确认停止')
  expect(view.emitted('action')).toEqual([
    [{ run_id: 'r1', action: 'stop', expected_revision: 4 }],
  ])

  await click('停止')
  expect(view.find('[role="alertdialog"]').exists()).toBe(true)
  await view.setProps({ job: { ...job('r2', '新任务', 'running', { revision: 1 }), trials: [], handoff: null } as never })
  expect(view.find('[role="alertdialog"]').exists()).toBe(false)
  expect(view.emitted('action')).toHaveLength(1)
})
