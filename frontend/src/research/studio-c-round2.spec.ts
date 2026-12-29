// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import JobForm from './JobForm.vue'
import { command, get } from '../api'
import { closeHelp, help } from '../studio/guide'
import { setLocale } from '../studio/i18n'
import { defaultConfig } from './logic'

vi.mock('../api', () => ({ command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => {
  setLocale('zh-CN')
  closeHelp()
  vi.resetAllMocks()
})

const profile = {
  id: 'p1',
  name: '模型一',
  model: 'gpt-5',
  mode: 'cli',
  provider: 'CODEX',
  effort: 'high',
  revision: 'r'.repeat(64),
}
const channels = [
  {
    provider: 'CODEX',
    name: 'Codex CLI',
    mode: 'cli',
    installed: true,
    auth: 'ready',
    models: [{ id: 'gpt-5', efforts: ['low', 'high'] }],
    revision: 'r'.repeat(64),
    description: '本机 Codex',
  },
]
const options = {
  project: 'orchard',
  project_id: '7'.repeat(32),
  run_id: '1'.repeat(64),
  framework: '0.1.0',
  fills: 25,
  releases: {},
  catalog: { L2: [{ id: 'slope', version: 'A', params: { window: 4 }, choices: { window: [4, 8] } }], L3: [], L4: [] },
}

function designInitial(overrides: Record<string, unknown> = {}) {
  return {
    ...defaultConfig(),
    name: '审阅研究',
    params: { plugin: 'slope', window: 4 },
    design: {
      version: 2,
      mode: 'explore',
      hypothesis: '',
      formula: '',
      roles: { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' },
      max_calls: 8,
      role_limits: {},
      ...overrides,
    },
  }
}

function must(w: VueWrapper | DOMWrapper<Element>, selector: string) {
  const found = w.find(selector)
  expect(found.exists(), `missing selector ${selector}`).toBe(true)
  return found
}

function button(w: VueWrapper | DOMWrapper<Element>, text: string) {
  const found = w.findAll('button').find((item) => item.text().trim() === text)
  expect(found, `missing button ${text}`).toBeDefined()
  return found as DOMWrapper<Element>
}

function visible(el: DOMWrapper<Element>): boolean {
  let node: HTMLElement | null = el.element as HTMLElement
  while (node) {
    if (node.style.display === 'none') return false
    node = node.parentElement
  }
  return true
}

async function settle() {
  await flushPromises()
  await nextTick()
  await flushPromises()
}

async function mountForm(initial: Record<string, unknown>, profiles: unknown[] = [profile]) {
  vi.mocked(get).mockImplementation(async (url: string) => {
    const key = url.replace('/api/studio/', '')
    if (key === 'team') return { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' } as never
    if (key === 'channels') return channels as never
    if (key === 'teams') return [] as never
    throw new Error(`未找到 ${key}`)
  })
  vi.mocked(command).mockReset().mockResolvedValue({ ok: true } as never)
  const wrapper = mount(JobForm, {
    props: {
      initial: initial as never,
      profiles: profiles as never,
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
  return wrapper
}

it('defaults to continuous view then enters single-step editing with expand-all, pager and synced guide', async () => {
  const wrapper = await mountForm(designInitial({ roles: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' } }))
  const pane = (topic: string) => must(wrapper, `[data-guide-target="${topic}"]`)

  expect(visible(pane('research'))).toBe(true)
  expect(visible(pane('roles'))).toBe(true)
  expect(visible(pane('budget'))).toBe(true)
  expect(wrapper.find('.step-pager').exists()).toBe(false)
  expect(wrapper.findAll('button').filter((item) => item.text().trim() === '展开全部')).toHaveLength(0)

  await must(wrapper, 'input[aria-label="任务名称"]').setValue('连续草稿 α')
  await must(wrapper, 'textarea[aria-label="研究假设"]').setValue('保留假设')
  await must(wrapper, 'input[aria-label="总试验预算"]').setValue('2')
  await must(wrapper, '#role-limit-lead').setValue('3')
  await settle()

  const steps = wrapper.findAll('.steps .step')
  expect(steps).toHaveLength(3)
  await steps[1].trigger('click')
  await settle()

  expect(visible(pane('research'))).toBe(false)
  expect(visible(pane('roles'))).toBe(true)
  expect(visible(pane('budget'))).toBe(false)
  expect(steps[1].attributes('aria-current')).toBe('step')
  expect(must(wrapper, '.config-context [data-quick-guide="roles"]').exists()).toBe(true)
  expect(must(wrapper, '.step-bar [data-open-guide="roles"]').exists()).toBe(true)

  const pager = must(wrapper, '.step-pager')
  const prev = button(pager, '上一步')
  const next = button(pager, '下一步')
  expect(prev.attributes('disabled')).toBeUndefined()
  expect(next.attributes('disabled')).toBeUndefined()

  await next.trigger('click')
  await settle()
  expect(visible(pane('research'))).toBe(false)
  expect(visible(pane('roles'))).toBe(false)
  expect(visible(pane('budget'))).toBe(true)
  expect(steps[2].attributes('aria-current')).toBe('step')
  expect(must(wrapper, '.config-context [data-quick-guide="budget"]').exists()).toBe(true)
  expect(button(must(wrapper, '.step-pager'), '下一步').attributes('disabled')).toBeDefined()

  await button(must(wrapper, '.step-pager'), '上一步').trigger('click')
  await settle()
  expect(visible(pane('roles'))).toBe(true)
  expect(visible(pane('budget'))).toBe(false)
  await button(must(wrapper, '.step-pager'), '上一步').trigger('click')
  await settle()
  expect(visible(pane('research'))).toBe(true)
  expect(visible(pane('roles'))).toBe(false)
  expect(steps[0].attributes('aria-current')).toBe('step')
  expect(must(wrapper, '.config-context [data-quick-guide="research"]').exists()).toBe(true)
  expect(button(must(wrapper, '.step-pager'), '上一步').attributes('disabled')).toBeDefined()

  await button(wrapper, '展开全部').trigger('click')
  await settle()
  expect(visible(pane('research'))).toBe(true)
  expect(visible(pane('roles'))).toBe(true)
  expect(visible(pane('budget'))).toBe(true)
  expect(wrapper.find('.step-pager').exists()).toBe(false)
  expect((must(wrapper, 'input[aria-label="任务名称"]').element as HTMLInputElement).value).toBe('连续草稿 α')
  expect((must(wrapper, 'textarea[aria-label="研究假设"]').element as HTMLTextAreaElement).value).toBe('保留假设')
  expect((must(wrapper, 'input[aria-label="总试验预算"]').element as HTMLInputElement).value).toBe('2')
  expect((must(wrapper, '#role-limit-lead').element as HTMLInputElement).value).toBe('3')
  expect(wrapper.emitted('submit')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()
})

it('legacy mode omits the empty team step and pages only between research and search plan', async () => {
  const wrapper = await mountForm({ ...defaultConfig(), name: '脚本研究', params: { plugin: 'slope' } }, [])
  const steps = wrapper.findAll('.steps .step')
  expect(steps).toHaveLength(2)
  expect(steps[0].text()).toContain('研究设置')
  expect(steps[1].text()).toContain('搜索计划')
  expect(steps.some((step) => step.text().includes('团队分工'))).toBe(false)
  expect(wrapper.find('[data-guide-target="roles"]').exists()).toBe(false)
  await must(wrapper, 'input[aria-label="任务名称"]').setValue('旧模式草稿')
  await must(wrapper, 'input[aria-label="总试验预算"]').setValue('2')
  await steps[1].trigger('click')
  await settle()
  expect(visible(must(wrapper, '[data-guide-target="research"]'))).toBe(false)
  expect(visible(must(wrapper, '[data-guide-target="budget"]'))).toBe(true)
  expect(must(wrapper, '.config-context [data-quick-guide="budget"]').exists()).toBe(true)
  const pager = must(wrapper, '.step-pager')
  expect(button(pager, '下一步').attributes('disabled')).toBeDefined()
  await button(pager, '上一步').trigger('click')
  await settle()
  expect(visible(must(wrapper, '[data-guide-target="research"]'))).toBe(true)
  expect(visible(must(wrapper, '[data-guide-target="budget"]'))).toBe(false)
  expect(must(wrapper, '.config-context [data-quick-guide="research"]').exists()).toBe(true)
  expect((must(wrapper, 'input[aria-label="任务名称"]').element as HTMLInputElement).value).toBe('旧模式草稿')
  expect((must(wrapper, 'input[aria-label="总试验预算"]').element as HTMLInputElement).value).toBe('2')
  await button(wrapper, '展开全部').trigger('click')
  await settle()
  expect(visible(must(wrapper, '[data-guide-target="research"]'))).toBe(true)
  expect(visible(must(wrapper, '[data-guide-target="budget"]'))).toBe(true)
})

it('keeps confirmation, errors and start reachable across single-step navigation without implicit authorization', async () => {
  const wrapper = await mountForm(designInitial())
  const pane = (topic: string) => must(wrapper, `[data-guide-target="${topic}"]`)
  await must(wrapper, 'input[aria-label="任务名称"]').setValue('审阅草稿 α')
  await must(wrapper, 'textarea[aria-label="研究假设"]').setValue('自定义假设 😀')
  await settle()
  await wrapper.findAll('.steps .step')[0].trigger('click')
  await settle()
  expect(wrapper.find('.step-pager').exists()).toBe(true)

  await wrapper.get('form').trigger('submit')
  await settle()
  expect(wrapper.find('.start-confirm').exists()).toBe(true)
  expect(visible(must(wrapper, '.start-confirm'))).toBe(true)
  expect(must(wrapper, '.start-confirm').get('.confirm-hypothesis-text').text()).toBe('自定义假设 😀')
  expect(wrapper.emitted('submit')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()

  await button(must(wrapper, '.step-pager'), '下一步').trigger('click')
  await settle()
  expect(visible(pane('roles'))).toBe(true)
  expect(visible(pane('research'))).toBe(false)
  expect(wrapper.find('.start-confirm').exists()).toBe(true)
  expect(visible(must(wrapper, '.start-confirm'))).toBe(true)
  expect(wrapper.emitted('submit')).toBeUndefined()

  await button(must(wrapper, '.step-pager'), '下一步').trigger('click')
  await settle()
  expect(visible(pane('budget'))).toBe(true)
  expect(visible(must(wrapper, '.start-confirm'))).toBe(true)
  expect(must(wrapper, '.start-confirm').get('.confirm-hypothesis-text').text()).toBe('自定义假设 😀')
  expect(wrapper.emitted('submit')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()

  await must(wrapper, '.config-context .quick-guide [data-open-guide="budget"]').trigger('click')
  await settle()
  expect(help.value?.topic).toBe('budget')
  expect(wrapper.find('.start-confirm').exists()).toBe(true)
  expect(wrapper.emitted('submit')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()

  await wrapper.findAll('.steps .step')[0].trigger('click')
  await settle()
  expect(visible(pane('research'))).toBe(true)
  expect(visible(must(wrapper, '.start-confirm'))).toBe(true)
  expect(wrapper.emitted('submit')).toBeUndefined()

  await must(wrapper, '.start-confirm button.primary').trigger('click')
  await settle()
  expect(wrapper.emitted('submit')).toHaveLength(1)
  const payload = (wrapper.emitted('submit') as unknown[][])[0][0] as { confirm_calls?: boolean }
  expect(payload.confirm_calls).toBe(true)
  expect(command).not.toHaveBeenCalled()

  const invalid = await mountForm({
    ...designInitial({ roles: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' } }),
    name: '',
  })
  await invalid.findAll('.steps .step')[1].trigger('click')
  await settle()
  expect(visible(must(invalid, '[data-guide-target="roles"]'))).toBe(true)
  await invalid.get('form').trigger('submit')
  await settle()
  expect(invalid.findAll('.steps .step')[0].attributes('aria-current')).toBe('step')
  expect(visible(must(invalid, '[data-guide-target="research"]'))).toBe(true)
  expect(visible(must(invalid, '[data-guide-target="roles"]'))).toBe(false)
  expect(visible(must(invalid, '.banner.error.errors'))).toBe(true)
  expect(must(invalid, '.banner.error.errors').text()).toContain('任务名称不能为空')
  expect(visible(must(invalid, '.config-context [data-missing="name"]'))).toBe(true)
  expect(invalid.emitted('submit')).toBeUndefined()
})

it('reveals a hidden study step requested by the help center without changing the draft', async () => {
  const view = await mountForm(designInitial())
  const name = view.get('input[aria-label="任务名称"]')
  await name.setValue('手动保留')
  await view.findAll('.steps .step')[2].trigger('click')
  const setup = must(view, '[data-guide-target="research"]')
  expect(visible(setup)).toBe(false)
  await setup.trigger('studio-reveal')
  await settle()
  expect(visible(setup)).toBe(true)
  expect((name.element as HTMLInputElement).value).toBe('手动保留')
  expect(view.emitted('submit')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()
})
