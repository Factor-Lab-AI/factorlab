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

function initial() {
  return {
    ...defaultConfig(),
    name: '审阅草稿',
    params: { plugin: 'slope', window: 4 },
    design: {
      version: 2,
      mode: 'explore',
      hypothesis: '初始假设',
      formula: '',
      roles: { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' },
      max_calls: 8,
      role_limits: {},
    },
  }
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

it('keeps draft values, confirm summary and custom content across locale and help toggles without implicit authorization', async () => {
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
      initial: initial() as never,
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

  const customName = '自定义名称 α'
  const customHypothesis = '动量延续\n第二行 😀'
  await must(wrapper, 'input[aria-label="任务名称"]').setValue(customName)
  await must(wrapper, 'textarea[aria-label="研究假设"]').setValue(customHypothesis)
  await must(wrapper, '#role-limit-lead').setValue('2')
  await must(wrapper, '#design-max-calls').setValue('6')
  await settle()

  expect((must(wrapper, '#role-lead').element as HTMLSelectElement).value).toBe('p1')
  expect(must(wrapper, '.config-context').get('[data-summary="name"]').text()).toContain(customName)
  expect(must(wrapper, '.config-context').get('[data-summary="calls"]').text()).toContain('6')
  expect(must(wrapper, '.config-context').get('[data-summary="plugin"]').text()).toContain('slope')

  await wrapper.get('form').trigger('submit')
  await settle()
  const confirm = must(wrapper, '.start-confirm')
  expect(confirm.text()).toContain('负责人 实际调用上限 2 次（角色上限）')
  expect(confirm.text()).toContain('不含重试，按计划最多调用 1 次')
  expect(confirm.get('.confirm-hypothesis-text').text()).toBe(customHypothesis)
  expect(wrapper.emitted('submit')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()

  const nameInput = must(wrapper, 'input[aria-label="任务名称"]').element as HTMLInputElement
  const hypothesisInput = must(wrapper, 'textarea[aria-label="研究假设"]').element as HTMLTextAreaElement

  // Switch step and open the inline guide from the current step.
  const steps = wrapper.findAll('.steps .step')
  await steps[1].trigger('click')
  await settle()
  expect(must(wrapper, '.config-context [data-quick-guide="roles"]').text()).toContain('团队角色与调用上限')
  await must(wrapper, '.config-context .quick-guide [data-open-guide="roles"]').trigger('click')
  await settle()
  expect(help.value?.topic).toBe('roles')
  expect(wrapper.find('.start-confirm').exists()).toBe(true)
  expect(wrapper.find('.start-confirm').get('.confirm-hypothesis-text').text()).toBe(customHypothesis)
  expect(wrapper.emitted('submit')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()

  // Switch to English while the guide and confirmation remain open.
  setLocale('en')
  await settle()
  expect(must(wrapper, 'input[aria-label="Research name"]').element).toBe(nameInput)
  expect(must(wrapper, 'textarea[aria-label="Research hypothesis"]').element).toBe(hypothesisInput)
  expect(nameInput.value).toBe(customName)
  expect(hypothesisInput.value).toBe(customHypothesis)
  expect((must(wrapper, '#role-lead').element as HTMLSelectElement).value).toBe('p1')
  expect((must(wrapper, '#role-limit-lead').element as HTMLInputElement).value).toBe('2')
  expect((must(wrapper, '#design-max-calls').element as HTMLInputElement).value).toBe('6')
  expect(must(wrapper, '.config-context').get('[data-summary="name"]').text()).toContain(customName)
  expect(must(wrapper, '.config-context').get('[data-summary="calls"]').text()).toContain('6')
  expect(must(wrapper, '.config-context').get('[data-summary="plugin"]').text()).toContain('slope')
  expect(must(wrapper, '.config-context [data-quick-guide="roles"]').text()).toContain('Roles and model call limits')

  const confirmEn = must(wrapper, '.start-confirm')
  expect(confirmEn.text()).toContain('Excluding retries, at most 1 calls are planned.')
  expect(confirmEn.text()).toContain('Lead effective call limit 2 (role limit)')
  expect(confirmEn.get('.confirm-hypothesis-text').text()).toBe(customHypothesis)
  expect(wrapper.find('.start-confirm').exists()).toBe(true)
  expect(wrapper.emitted('submit')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()

  closeHelp()
  await settle()
  expect(help.value).toBeNull()
  expect(must(wrapper, '.start-confirm').exists()).toBe(true)
  expect((must(wrapper, 'input[aria-label="Research name"]').element as HTMLInputElement).value).toBe(customName)
  expect((must(wrapper, 'textarea[aria-label="Research hypothesis"]').element as HTMLTextAreaElement).value).toBe(customHypothesis)
  expect(wrapper.emitted('submit')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()

  setLocale('zh-CN')
  await settle()
  expect(must(wrapper, 'input[aria-label="任务名称"]').element).toBe(nameInput)
  expect(must(wrapper, 'textarea[aria-label="研究假设"]').element).toBe(hypothesisInput)
  expect(nameInput.value).toBe(customName)
  expect(hypothesisInput.value).toBe(customHypothesis)
  expect(must(wrapper, '.start-confirm').text()).toContain('负责人 实际调用上限 2 次（角色上限）')
  expect(must(wrapper, '.start-confirm').get('.confirm-hypothesis-text').text()).toBe(customHypothesis)
  expect(wrapper.emitted('submit')).toBeUndefined()
  expect(command).not.toHaveBeenCalled()

  await must(wrapper, '.start-confirm button.primary').trigger('click')
  await settle()
  const submitted = wrapper.emitted('submit') as unknown[][]
  expect(submitted).toHaveLength(1)
  const payload = submitted[0][0] as {
    name: string
    confirm_calls?: boolean
    design: { hypothesis: string; max_calls: number; roles: Record<string, string>; role_limits: Record<string, number> }
  }
  expect(payload.name).toBe(customName)
  expect(payload.confirm_calls).toBe(true)
  expect(payload.design.hypothesis).toBe(customHypothesis)
  expect(payload.design.max_calls).toBe(6)
  expect(payload.design.roles.lead).toBe('p1')
  expect(payload.design.role_limits.lead).toBe(2)
  expect(command).not.toHaveBeenCalled()
})
