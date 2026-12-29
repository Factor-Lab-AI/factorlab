// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import JobForm from './JobForm.vue'
import { command, get } from '../api'
import { defaultConfig } from './logic'
import { defaultExploreDesign } from './wizard/design'

vi.mock('../api', () => ({ command: vi.fn(), get: vi.fn() }))

afterEach(() => {
  vi.resetAllMocks()
})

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

function initial(overrides: Record<string, unknown> = {}) {
  return {
    ...defaultConfig(),
    name: '研究计划',
    params: { plugin: 'slope' },
    design: defaultExploreDesign(),
    ...overrides,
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

async function mountForm(overrides: Record<string, unknown> = {}, props: Record<string, unknown> = {}) {
  vi.mocked(get).mockReset().mockImplementation(async (url: string) => {
    const key = url.replace('/api/studio/', '')
    if (key === 'team') return { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' } as never
    if (key === 'channels' || key === 'teams') return [] as never
    throw new Error(`未找到 ${key}`)
  })
  vi.mocked(command).mockReset().mockResolvedValue({ ok: true } as never)
  const wrapper = mount(JobForm, {
    props: {
      initial: initial(overrides) as never,
      profiles: [] as never,
      options: options as never,
      optionsError: null,
      startBusy: false,
      templateBusy: false,
      error: null,
      notice: null,
      source: 'new',
      ...props,
    },
  })
  await settle()
  return wrapper
}

it('renders step navigation, live summary and context column while preserving field values', async () => {
  const wrapper = await mountForm()
  const layout = must(wrapper, '.config-layout')
  const columns = Array.from(layout.element.children)
  expect(columns.length).toBeGreaterThanOrEqual(2)
  expect(columns[0].classList.contains('config-main')).toBe(true)
  expect(columns[1].classList.contains('config-context')).toBe(true)
  expect(layout.get('.config-context').find('[data-guide-target]').exists() || layout.get('.config-main').find('[data-guide-target]').exists()).toBe(true)

  const context = must(wrapper, '.config-context')
  expect(context.get('[data-summary="name"]').text()).toContain('研究计划')
  expect(context.get('[data-summary="plan"]').text()).toContain('1')
  expect(context.get('[data-summary="calls"]').text()).toContain('12')

  const steps = wrapper.findAll('.steps .step')
  expect(steps).toHaveLength(3)
  expect(steps[0].text()).toContain('研究设置')
  expect(steps[1].text()).toContain('团队分工')
  expect(steps[2].text()).toContain('搜索计划')
  expect(steps[0].attributes('aria-current')).toBe('step')

  must(wrapper, '[data-guide-target="research"]')
  must(wrapper, '[data-guide-target="roles"]')
  must(wrapper, '[data-guide-target="budget"]')

  const name = must(wrapper, 'input[aria-label="任务名称"]')
  const hypothesis = must(wrapper, 'textarea[aria-label="研究假设"]')
  await name.setValue('改后的名称')
  await hypothesis.setValue('动量延续假设')
  await steps[1].trigger('click')
  await settle()

  expect(steps[1].attributes('aria-current')).toBe('step')
  expect(steps[0].attributes('aria-current')).toBeUndefined()
  expect((must(wrapper, 'input[aria-label="任务名称"]').element as HTMLInputElement).value).toBe('改后的名称')
  expect((must(wrapper, 'textarea[aria-label="研究假设"]').element as HTMLTextAreaElement).value).toBe('动量延续假设')
  expect(must(wrapper, '.config-context').get('[data-summary="name"]').text()).toContain('改后的名称')
  for (const step of steps) {
    expect(step.attributes('type')).toBe('button')
  }
  expect(wrapper.emitted('submit')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()
})

it('lists missing items before submit and clears them once corrected', async () => {
  const wrapper = await mountForm({ name: '' })
  const context = must(wrapper, '.config-context')
  const missing = context.find('[data-missing="name"]')
  expect(missing.exists()).toBe(true)
  expect(missing.text()).toContain('任务名称')
  expect(wrapper.find('.banner.error').exists()).toBe(false)
  expect(wrapper.emitted('submit')).toBeUndefined()

  await must(wrapper, 'input[aria-label="任务名称"]').setValue('已命名')
  await settle()
  expect(must(wrapper, '.config-context').find('[data-missing="name"]').exists()).toBe(false)
  expect(must(wrapper, '.config-context').findAll('[data-missing]')).toHaveLength(0)

  await must(wrapper, 'input[aria-label="最大代数"]').setValue('2')
  await must(wrapper, 'input[aria-label="每代轮数"]').setValue('2')
  await must(wrapper, 'input[aria-label="每轮候选"]').setValue('2')
  await must(wrapper, 'input[aria-label="总试验预算"]').setValue('100')
  await settle()
  const budgetMissing = must(wrapper, '.config-context').find('[data-missing="budget"]')
  expect(budgetMissing.exists()).toBe(true)

  await budgetMissing.trigger('click')
  await settle()
  expect(wrapper.findAll('.steps .step')[2].attributes('aria-current')).toBe('step')

  await must(wrapper, 'input[aria-label="总试验预算"]').setValue('1')
  await settle()
  expect(must(wrapper, '.config-context').findAll('[data-missing]')).toHaveLength(0)
})
