// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick, reactive } from 'vue'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import ChatModelPicker from './ChatModelPicker.vue'
import { setLocale } from './i18n'
import { clampScrollTop, computeModelPanelLayout, revealScrollTop } from './chat-model-layout'
import {
  effortControlMode, effortIndex, effortLevels, effortTickPosition, modelDisplayLabel, railShortName,
} from './chat-model-display'
import { agentIconKind } from './chat-model-agent-icon'
import type { ModelChoice, ModelOption } from '../production/types'

enableAutoUnmount(afterEach)

interface OptionInput {
  provider: string
  model: string
  channelName?: string
  local?: boolean
  mode?: string
  revision?: string
  efforts?: string[]
  available?: boolean
  issue?: string
  effort?: string
  key?: string
  isDefault?: boolean
  preferred?: boolean
}

function makeOption(input: OptionInput): ModelOption {
  const local = input.local ?? false
  return {
    key: input.key ?? `${input.provider}::${input.model}`,
    provider: input.provider,
    mode: input.mode ?? (local ? 'local' : 'compatible'),
    model: input.model,
    effort: input.effort ?? '',
    revision: input.revision ?? `rev-${input.provider.toLowerCase()}`,
    local,
    channelName: input.channelName ?? input.provider,
    efforts: input.efforts ?? ['low', 'high'],
    available: input.available ?? true,
    issue: input.issue ?? '',
    isDefault: input.isDefault ?? false,
    preferred: input.preferred ?? false,
  }
}

const localFast = makeOption({
  provider: 'LOCAL_RECIPE', model: 'local-fast', channelName: 'local', local: true, mode: 'local',
  revision: 'local-rev', efforts: ['low', 'medium'],
})
const localReview = makeOption({
  provider: 'LOCAL_RECIPE', model: 'local-review', channelName: 'local', local: true, mode: 'local',
  revision: 'local-rev', efforts: ['medium', 'high'],
})
const codexA = makeOption({
  provider: 'CODEX', model: 'gpt-a', channelName: 'Codex', mode: 'cli', revision: 'rev-codex',
  efforts: ['low', 'high'], isDefault: true,
})
const codexB = makeOption({
  provider: 'CODEX', model: 'gpt-b', channelName: 'Codex', mode: 'cli', revision: 'rev-codex',
  efforts: ['low', 'high'],
})
const labB = makeOption({
  provider: 'LAB', model: 'gpt-b', channelName: 'Lab HTTP', mode: 'compatible', revision: 'rev-lab',
  efforts: ['high'],
})
const labUnit = makeOption({
  provider: 'LAB', model: 'unit', channelName: 'Lab HTTP', mode: 'compatible', revision: 'rev-lab',
  efforts: [],
})
const offOne = makeOption({
  provider: 'OFF', model: 'off-one', channelName: 'Off Agent', mode: 'cli', revision: 'rev-off',
  available: false, issue: 'calls_disabled',
})
const offTwo = makeOption({
  provider: 'OFF', model: 'off-two', channelName: 'Off Agent', mode: 'cli', revision: 'rev-off',
  available: false, issue: 'calls_disabled',
})

const baseOptions: readonly ModelOption[] = [
  localFast, localReview, codexA, codexB, labB, labUnit, offOne, offTwo,
]
const manyEfforts = Array.from({ length: 32 }, (_, index) => `level-${index}`)

function choiceOf(option: ModelOption, effort = option.effort): ModelChoice {
  return {
    provider: option.provider,
    mode: option.mode,
    model: option.model,
    effort,
    revision: option.revision,
    local: option.local,
  }
}

const defaultChoice: ModelChoice = choiceOf(codexB, 'low')

interface PickerInit {
  choice?: ModelChoice | null
  options?: readonly ModelOption[]
  open?: boolean
  disabled?: boolean
}

function mountPicker(init: PickerInit = {}) {
  const state = reactive({
    selection: (init.choice === undefined ? { ...defaultChoice } : init.choice ? { ...init.choice } : null) as ModelChoice | null,
    open: init.open ?? false,
    disabled: init.disabled ?? false,
  })
  const modelUpdates: ModelChoice[] = []
  const openUpdates: boolean[] = []
  const wrapper = mount(defineComponent({
    name: 'PickerHost',
    setup() {
      return () => h(ChatModelPicker, {
        modelValue: state.selection,
        options: init.options ?? baseOptions,
        open: state.open,
        disabled: state.disabled,
        'onUpdate:modelValue': (value: ModelChoice) => {
          modelUpdates.push(value)
          state.selection = value
        },
        'onUpdate:open': (value: boolean) => {
          openUpdates.push(value)
          state.open = value
        },
      })
    },
  }), { attachTo: document.body })
  return { wrapper, state, modelUpdates, openUpdates }
}

async function settle() {
  for (let round = 0; round < 4; round += 1) {
    await flushPromises()
    await nextTick()
  }
  await flushPromises()
}

async function openModel(wrapper: ReturnType<typeof mountPicker>['wrapper']) {
  await wrapper.get('.model-trigger').trigger('click')
  await settle()
}

function modelKeys(wrapper: ReturnType<typeof mountPicker>['wrapper']) {
  return wrapper.findAll('[data-model-key]').map(row => row.attributes('data-model-key'))
}

function rect(left: number, top: number, width: number, height: number): DOMRect {
  const right = left + width
  const bottom = top + height
  return {
    x: left, y: top, left, top, width, height, right, bottom, toJSON: () => ({}),
  } as DOMRect
}

function findDescriptor(prop: string): { target: object; desc: PropertyDescriptor | undefined } {
  for (const target of [HTMLElement.prototype, Element.prototype]) {
    const desc = Object.getOwnPropertyDescriptor(target, prop)
    if (desc) return { target, desc }
  }
  return { target: HTMLElement.prototype, desc: undefined }
}

function installScrollGeometry(): () => void {
  const saved = new Map<string, { target: object; desc: PropertyDescriptor | undefined }>()
  const scrolls = new WeakMap<Element, number>()
  const define = (
    prop: string,
    getter: (this: HTMLElement) => unknown,
    setter?: (this: HTMLElement, value: unknown) => void,
  ) => {
    const found = findDescriptor(prop)
    saved.set(prop, found)
    Object.defineProperty(found.target, prop, {
      configurable: true,
      enumerable: found.desc?.enumerable ?? true,
      get: getter as never,
      ...(setter ? { set: setter as never } : {}),
    })
  }
  define('offsetTop', function (this: HTMLElement) {
    if (this.matches('.pick.model-row')) return this.parentElement ? Array.from(this.parentElement.children).indexOf(this) * 40 : 0
    if (this.matches('.pick-agent')) return this.parentElement ? Array.from(this.parentElement.children).indexOf(this) * 52 : 0
    return 0
  })
  define('offsetHeight', function (this: HTMLElement) {
    if (this.matches('.pick.model-row')) return 40
    if (this.matches('.pick-agent')) return 52
    return 0
  })
  define('scrollHeight', function (this: HTMLElement) {
    if (this.matches('.pick-model-list')) return this.children.length * 40 + 8
    if (this.matches('.pick-rail')) return this.children.length * 52 + 12
    return 0
  })
  define('clientHeight', function (this: HTMLElement) {
    if (this.matches('.pick-model-list')) return 200
    if (this.matches('.pick-rail')) return 160
    return 0
  })
  define('scrollTop', function (this: HTMLElement) {
    return scrolls.get(this) ?? 0
  }, function (this: HTMLElement, value: unknown) {
    scrolls.set(this, Number(value) || 0)
  })
  return () => {
    for (const [prop, { target, desc }] of saved) {
      if (desc) Object.defineProperty(target, prop, desc)
      else delete (target as Record<string, unknown>)[prop]
    }
  }
}

let fetchSpy: ReturnType<typeof vi.fn>
let originalVisualViewport: PropertyDescriptor | undefined
let restoreGeometry: (() => void) | null = null

beforeEach(() => {
  setLocale('zh-CN')
  localStorage.clear()
  fetchSpy = vi.fn()
  vi.stubGlobal('fetch', fetchSpy)
  originalVisualViewport = Object.getOwnPropertyDescriptor(window, 'visualViewport')
})

afterEach(() => {
  setLocale('zh-CN')
  restoreGeometry?.()
  restoreGeometry = null
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
  if (originalVisualViewport) Object.defineProperty(window, 'visualViewport', originalVisualViewport)
  else delete (window as unknown as { visualViewport?: unknown }).visualViewport
})

describe('ChatModelPicker triggers and localization', () => {
  it('renders compact model and effort triggers with localized labels and accessible names', async () => {
    const { wrapper } = mountPicker()
    const trigger = wrapper.get('.model-trigger')
    expect(trigger.element.tagName).toBe('BUTTON')
    expect(trigger.attributes('type')).toBe('button')
    expect(trigger.attributes('aria-label')).toBe('选择模型')
    expect(trigger.attributes('aria-haspopup')).toBe('dialog')
    expect(trigger.attributes('aria-expanded')).toBe('false')
    expect(trigger.text()).toContain('Codex')
    expect(trigger.text()).toContain('gpt-b')
    const effort = wrapper.get('.effort-trigger')
    expect(effort.attributes('type')).toBe('button')
    expect(effort.attributes('aria-label')).toBe('推理强度')
    expect(effort.attributes('aria-expanded')).toBe('false')
    expect(effort.text()).toContain('低')
    expect(wrapper.find('.pick-panel').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('gpt-a')
    expect(wrapper.find('.pick-model').exists()).toBe(false)

    setLocale('en')
    await settle()
    expect(wrapper.get('.model-trigger').attributes('aria-label')).toBe('Choose model')
    expect(wrapper.get('.effort-trigger').attributes('aria-label')).toBe('Reasoning effort')
    expect(wrapper.get('.effort-trigger').text()).toContain('Low')
    expect(wrapper.get('.model-trigger').text()).toContain('Codex')
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('shows the placeholder for an empty or missing choice, localizes local rules, and falls back to the provider name', async () => {
    const none = mountPicker({ choice: null })
    expect(none.wrapper.get('.model-trigger').text()).toBe('选择模型')
    expect(none.wrapper.find('.effort-trigger').exists()).toBe(false)

    const local = mountPicker({ choice: choiceOf(localFast, '') })
    expect(local.wrapper.get('.model-trigger').text()).toContain('内置离线规则')
    expect(local.wrapper.get('.model-trigger').text()).toContain('local-fast')
    expect(local.wrapper.get('.effort-trigger').text()).toContain('默认')
    setLocale('en')
    await settle()
    expect(local.wrapper.get('.model-trigger').text()).toContain('Built-in offline rules')
    expect(local.wrapper.get('.model-trigger').text()).not.toContain('本地规则')
    expect(local.wrapper.get('.effort-trigger').text()).toContain('Default')

    const stale = mountPicker({
      choice: { provider: 'STALE', mode: 'compatible', model: 'ghost', effort: '', revision: 'r', local: false },
    })
    expect(stale.wrapper.get('.model-trigger').text()).toContain('STALE')
    expect(stale.wrapper.get('.model-trigger').text()).toContain('ghost')
    expect(stale.wrapper.find('.effort-trigger').exists()).toBe(false)

    const localEnglish = mountPicker({ choice: { ...choiceOf(localFast, ''), provider: 'LOCAL_RECIPE' } })
    setLocale('en')
    await settle()
    expect(localEnglish.wrapper.get('.model-trigger').text()).toContain('Built-in offline rules')
  })

  it('uses applyModelChoice fields when committing a same-name model from another provider', async () => {
    const { wrapper, modelUpdates, openUpdates } = mountPicker()
    await openModel(wrapper)
    expect(openUpdates).toEqual([true])
    await wrapper.get('[data-provider="LAB"]').trigger('click')
    await wrapper.get('[data-model-key="LAB::gpt-b"]').trigger('click')
    await settle()
    expect(modelUpdates).toHaveLength(1)
    expect(modelUpdates[0]).toEqual({
      provider: 'LAB', mode: 'compatible', model: 'gpt-b', effort: '', revision: 'rev-lab', local: false,
    })
    expect(openUpdates).toEqual([true, false])
    expect(wrapper.find('.pick-model').exists()).toBe(false)
    expect(wrapper.get('.model-trigger').text()).toContain('Lab HTTP')
    expect(wrapper.get('.model-trigger').text()).toContain('gpt-b')
    expect(wrapper.get('.effort-trigger').text()).toContain('默认')
    expect(document.activeElement).toBe(wrapper.get('.model-trigger').element)
    expect(fetchSpy).not.toHaveBeenCalled()
  })
})

describe('ChatModelPicker browsing and search', () => {
  it('browses one provider group at a time, commits only the exact option, and resets to the committed group on reopen', async () => {
    const { wrapper, modelUpdates, openUpdates } = mountPicker()
    const trigger = wrapper.get('.model-trigger')
    await openModel(wrapper)
    const panel = wrapper.get('.pick-panel.model-panel.pick-model')
    expect(panel.element.parentElement).toBe(wrapper.element)
    expect(panel.attributes('style')).toContain('position: fixed')
    expect(wrapper.findAll('button[data-provider]').map(b => b.attributes('data-provider'))).toEqual([
      'LOCAL_RECIPE', 'CODEX', 'LAB', 'OFF',
    ])
    expect(wrapper.get('[data-provider="CODEX"]').attributes('aria-pressed')).toBe('true')
    expect(modelKeys(wrapper)).toEqual(['CODEX::gpt-a', 'CODEX::gpt-b'])
    expect(wrapper.get('[data-model-key="CODEX::gpt-b"]').text()).toBe('gpt-b')
    expect(wrapper.get('[data-model-key="CODEX::gpt-b"]').attributes('aria-pressed')).toBe('true')
    expect(wrapper.get('[data-model-key="CODEX::gpt-b"]').classes()).toContain('selected')
    expect(wrapper.get('[data-model-key="CODEX::gpt-b"]').find('svg.lucide-check').exists()).toBe(true)
    expect(wrapper.get('[data-model-key="CODEX::gpt-a"]').attributes('aria-pressed')).toBe('false')
    expect(wrapper.get('[data-model-key="CODEX::gpt-a"]').classes()).not.toContain('selected')
    expect(wrapper.get('[data-model-key="CODEX::gpt-a"]').find('svg').exists()).toBe(false)
    expect(wrapper.get('.pick-model').text()).not.toContain('Codex ·')

    await wrapper.get('[data-provider="LAB"]').trigger('click')
    await settle()
    expect(modelKeys(wrapper)).toEqual(['LAB::gpt-b', 'LAB::unit'])
    expect(wrapper.find('[data-model-key][aria-pressed="true"]').exists()).toBe(false)
    expect(wrapper.get('[data-provider="LAB"]').attributes('aria-pressed')).toBe('true')
    expect(wrapper.get('[data-provider="CODEX"]').attributes('aria-pressed')).toBe('false')
    expect(wrapper.get('.effort-trigger').text()).toContain('低')
    expect(trigger.text()).toContain('Codex')
    expect(trigger.text()).toContain('gpt-b')
    expect(wrapper.find('.pick-effort').exists()).toBe(false)
    expect(modelUpdates).toHaveLength(0)
    expect(openUpdates).toEqual([true])

    await wrapper.get('.pick-model input[type="search"]').setValue('  GPT-a  ')
    await settle()
    expect(modelKeys(wrapper)).toEqual(['CODEX::gpt-a'])
    expect(wrapper.get('[data-provider="CODEX"]').attributes('aria-pressed')).toBe('true')
    expect(wrapper.get('[data-model-key="CODEX::gpt-a"]').attributes('aria-pressed')).toBe('false')
    expect(trigger.text()).toContain('gpt-b')
    expect(modelUpdates).toHaveLength(0)
  })

  it('searches all agents and models case-insensitively with group matches keeping full rows and model matches filtering rows', async () => {
    const { wrapper } = mountPicker()
    await openModel(wrapper)
    const search = wrapper.get('.pick-model input[type="search"]')
    expect(search.attributes('placeholder')).toBe('搜索所有模型和智能体…')
    expect(search.attributes('aria-label')).toBe('搜索所有模型和智能体')

    await search.setValue('lab http')
    await settle()
    expect(wrapper.findAll('button[data-provider]').map(b => b.attributes('data-provider'))).toEqual(['LAB'])
    expect(modelKeys(wrapper)).toEqual(['LAB::gpt-b', 'LAB::unit'])

    await search.setValue('local_recipe')
    await settle()
    expect(wrapper.findAll('button[data-provider]').map(b => b.attributes('data-provider'))).toEqual(['LOCAL_RECIPE'])
    expect(modelKeys(wrapper)).toEqual(['LOCAL_RECIPE::local-fast', 'LOCAL_RECIPE::local-review'])
    expect(wrapper.get('.pick-model').text()).toContain('内置离线规则')
    expect(wrapper.get('.pick-model').text()).toContain('不调用外部模型')

    await search.setValue('gpt-b')
    await settle()
    expect(wrapper.findAll('button[data-provider]').map(b => b.attributes('data-provider'))).toEqual(['CODEX', 'LAB'])
    expect(modelKeys(wrapper)).toEqual(['CODEX::gpt-b'])
    await wrapper.get('[data-provider="LAB"]').trigger('click')
    expect(modelKeys(wrapper)).toEqual(['LAB::gpt-b'])
    expect(wrapper.get('[data-model-key="LAB::gpt-b"]').attributes('aria-pressed')).toBe('false')

    await search.setValue('  GEMINI-nope  ')
    await settle()
    expect(modelKeys(wrapper)).toEqual([])
    expect(wrapper.findAll('button[data-provider]')).toHaveLength(0)
    const empty = wrapper.get('.pick-empty')
    expect(empty.text()).toContain('没有匹配')
    expect(empty.text()).toContain('GEMINI-nope')
    expect(wrapper.find('.pick-effort').exists()).toBe(false)
    const clear = empty.get('button')
    expect(clear.text()).toBe('清除搜索')
    await clear.trigger('click')
    await settle()
    expect((wrapper.get('.pick-model input[type="search"]').element as HTMLInputElement).value).toBe('')
    expect(wrapper.findAll('button[data-provider]').map(b => b.attributes('data-provider'))).toEqual([
      'LOCAL_RECIPE', 'CODEX', 'LAB', 'OFF',
    ])
    expect(modelKeys(wrapper)).toEqual(['LAB::gpt-b', 'LAB::unit'])
    expect(wrapper.get('[data-provider="LAB"]').attributes('aria-pressed')).toBe('true')
  })

  it('matches the localized offline label in both locales and shows the full active group name in the panel', async () => {
    const { wrapper } = mountPicker({ choice: choiceOf(localFast, '') })
    await openModel(wrapper)
    const search = wrapper.get('.pick-model input[type="search"]')
    await search.setValue('离线')
    await settle()
    expect(wrapper.findAll('button[data-provider]').map(b => b.attributes('data-provider'))).toEqual(['LOCAL_RECIPE'])
    expect(modelKeys(wrapper)).toEqual(['LOCAL_RECIPE::local-fast', 'LOCAL_RECIPE::local-review'])
    expect(wrapper.get('.pick-group-head').text()).toContain('内置离线规则')
    expect(wrapper.get('.pick-model').text()).toContain('不调用外部模型')

    setLocale('en')
    await search.setValue('')
    await settle()
    expect(wrapper.get('.pick-model').text()).toContain('Built-in offline rules')
    expect(wrapper.get('.pick-model').text()).not.toContain('本地规则')
    expect(wrapper.get('.pick-model').text()).toContain('No external model calls')
    await search.setValue('offline')
    await settle()
    expect(wrapper.findAll('button[data-provider]').map(b => b.attributes('data-provider'))).toEqual(['LOCAL_RECIPE'])
    expect(modelKeys(wrapper)).toEqual(['LOCAL_RECIPE::local-fast', 'LOCAL_RECIPE::local-review'])
  })

  it('gives common agents distinguishable visible icons and short names without hovering', async () => {
    const codebuddy = makeOption({
      provider: 'CODEBUDDY', model: 'cb-1', channelName: 'CodeBuddy', mode: 'cli', efforts: [],
    })
    const copilot = makeOption({
      provider: 'COPILOT', model: 'cp-1', channelName: 'Copilot', mode: 'cli', efforts: [],
    })
    const codex = makeOption({
      provider: 'CODEX', model: 'gpt-a', channelName: 'Codex', mode: 'cli', efforts: ['low'],
    })
    const { wrapper } = mountPicker({
      choice: choiceOf(codex, ''),
      options: [codex, codebuddy, copilot],
    })
    await openModel(wrapper)
    const buttons = wrapper.findAll('button[data-provider]')
    expect(buttons.map(b => b.attributes('data-provider'))).toEqual(['CODEX', 'CODEBUDDY', 'COPILOT'])
    expect(buttons.map(b => b.text())).toEqual(['Codex', 'CodeBuddy', 'Copilot'])
    const iconClasses = buttons.map(b => b.find('svg').classes().join(' '))
    expect(new Set(iconClasses).size).toBe(3)
    expect(buttons.map(b => b.attributes('aria-label'))).toEqual([
      'Codex · CODEX', 'CodeBuddy · CODEBUDDY', 'Copilot · COPILOT',
    ])
    expect(buttons.map(b => b.attributes('title'))).toEqual([
      'Codex · CODEX', 'CodeBuddy · CODEBUDDY', 'Copilot · COPILOT',
    ])
    expect(buttons.every(b => b.find('svg').attributes('aria-hidden') === 'true')).toBe(true)
    expect(wrapper.get('.pick-group-head').text()).toBe('Codex')
    await wrapper.get('[data-provider="CODEBUDDY"]').trigger('click')
    expect(wrapper.get('.pick-group-head').text()).toBe('CodeBuddy')
    expect(modelKeys(wrapper)).toEqual(['CODEBUDDY::cb-1'])
    await wrapper.get('[data-provider="COPILOT"]').trigger('click')
    expect(wrapper.get('.pick-group-head').text()).toBe('Copilot')
    expect(modelKeys(wrapper)).toEqual(['COPILOT::cp-1'])
  })

  it('keeps the full group name visible in the panel and title/accessibility for long labels', async () => {
    const longName = 'Very Long Agent Channel Name For Touch'
    const long = makeOption({ provider: 'LONG_PROVIDER', model: 'only-model', channelName: longName, mode: 'cli', efforts: [] })
    const sameName = makeOption({ provider: 'LOCAL', model: 'm', channelName: 'LOCAL', mode: 'cli', efforts: [] })
    const { wrapper } = mountPicker({ choice: choiceOf(long, ''), options: [long, sameName] })
    await openModel(wrapper)
    expect(wrapper.get('.pick-group-head').text()).toBe(longName)
    const rail = wrapper.get('[data-provider="LONG_PROVIDER"]')
    expect(rail.text()).toBe(longName)
    expect(rail.attributes('title')).toBe(`${longName} · LONG_PROVIDER`)
    expect(rail.attributes('aria-label')).toBe(`${longName} · LONG_PROVIDER`)
    const same = wrapper.get('[data-provider="LOCAL"]')
    expect(same.attributes('title')).toBe('LOCAL')
    expect(same.attributes('aria-label')).toBe('LOCAL')
  })

  it('shows clear empty and disabled states with centralized reasons and never chooses a disabled row', async () => {
    const { wrapper, modelUpdates, openUpdates } = mountPicker()
    await openModel(wrapper)
    await wrapper.get('[data-provider="OFF"]').trigger('click')
    await settle()
    expect(modelKeys(wrapper)).toEqual(['OFF::off-one', 'OFF::off-two'])
    const rows = wrapper.findAll('[data-model-key]')
    expect(rows.every(row => row.attributes('disabled') !== undefined)).toBe(true)
    expect(wrapper.findAll('.group-note.negative')).toHaveLength(1)
    expect(wrapper.get('.pick-model').text()).toContain('宿主未开启模型调用')
    expect(wrapper.get('.pick-model').text()).toContain('当前没有可用的模型')
    await rows[0].trigger('click')
    expect(modelUpdates).toHaveLength(0)
    expect(openUpdates).toEqual([true])
    expect(wrapper.find('.pick-model').exists()).toBe(true)

    const empty = mountPicker({ options: [], choice: null })
    await openModel(empty.wrapper)
    expect(empty.wrapper.find('button[data-provider]').exists()).toBe(false)
    expect(modelKeys(empty.wrapper)).toEqual([])
    expect(empty.wrapper.get('.pick-empty').text()).toContain('暂无可选模型')
    expect(empty.wrapper.find('.effort-trigger').exists()).toBe(false)
    expect(empty.wrapper.find('.pick-effort').exists()).toBe(false)
    await empty.wrapper.get('.model-trigger').trigger('click')
    await settle()
    expect(empty.wrapper.find('.pick-model').exists()).toBe(false)
  })

  it('uses a safe fallback label for an empty model id option', async () => {
    const blank = makeOption({
      provider: 'NOMODEL', model: '', channelName: 'No Models', mode: 'cli', efforts: [],
      available: false, issue: 'no_models',
    })
    const { wrapper } = mountPicker({ options: [blank], choice: null })
    await openModel(wrapper)
    expect(modelKeys(wrapper)).toEqual(['NOMODEL::'])
    expect(wrapper.get('[data-model-key="NOMODEL::"]').text()).toBe('暂无可用模型')
    expect(wrapper.get('[data-model-key="NOMODEL::"]').attributes('disabled')).toBeDefined()
  })
})

describe('ChatModelPicker effort controls', () => {
  it('offers only Default and supported efforts for the committed selection and closes after applying one', async () => {
    const { wrapper, modelUpdates, openUpdates } = mountPicker()
    await openModel(wrapper)
    const footer = wrapper.get('.pick-effort')
    const buttons = footer.findAll('[data-effort]')
    expect(buttons.map(b => b.attributes('data-effort'))).toEqual(['', 'low', 'high'])
    expect(buttons.map(b => b.text())).toEqual(['默认', '低', '高'])
    expect(wrapper.get('.pick-effort .selected').text()).toBe('低')
    expect(wrapper.get('.pick-effort .selected').attributes('aria-pressed')).toBe('true')
    expect(footer.text()).not.toContain('Fast')
    expect(wrapper.text()).not.toContain('Fast')

    await wrapper.get('[data-effort="high"]').trigger('click')
    await settle()
    expect(modelUpdates).toHaveLength(1)
    expect(modelUpdates[0]).toEqual({
      provider: 'CODEX', mode: 'cli', model: 'gpt-b', effort: 'high', revision: 'rev-codex', local: false,
    })
    expect(openUpdates).toEqual([true, false])
    expect(wrapper.find('.pick-model').exists()).toBe(false)
    expect(wrapper.get('.effort-trigger').text()).toContain('高')
    expect(document.activeElement).toBe(wrapper.get('.effort-trigger').element)

    await openModel(wrapper)
    await wrapper.get('[data-effort=""]').trigger('click')
    await settle()
    expect(modelUpdates.at(-1)?.effort).toBe('')
    expect(wrapper.get('.effort-trigger').text()).toContain('默认')
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('preserves supported effort and resets incompatible effort when switching models', async () => {
    const { wrapper, modelUpdates } = mountPicker()
    await openModel(wrapper)
    await wrapper.get('[data-model-key="CODEX::gpt-a"]').trigger('click')
    await settle()
    expect(modelUpdates.at(-1)).toEqual({
      provider: 'CODEX', mode: 'cli', model: 'gpt-a', effort: 'low', revision: 'rev-codex', local: false,
    })

    const second = mountPicker()
    await openModel(second.wrapper)
    await second.wrapper.get('[data-provider="LAB"]').trigger('click')
    await second.wrapper.get('[data-model-key="LAB::gpt-b"]').trigger('click')
    await settle()
    expect(second.modelUpdates.at(-1)).toEqual({
      provider: 'LAB', mode: 'compatible', model: 'gpt-b', effort: '', revision: 'rev-lab', local: false,
    })
  })

  it('opens the same panel from the effort shortcut, focuses the effort control, and hides effort for unsupported or other groups', async () => {
    const { wrapper, openUpdates } = mountPicker()
    const trigger = wrapper.get('.effort-trigger')
    await trigger.trigger('click')
    await settle()
    expect(openUpdates).toEqual([true])
    const panel = wrapper.get('.pick-panel.model-panel.pick-model')
    expect(panel.find('.pick-effort').exists()).toBe(true)
    expect(document.activeElement).toBe(panel.get('.pick-effort .selected').element)
    expect(wrapper.get('.effort-trigger').attributes('aria-expanded')).toBe('true')
    expect(wrapper.get('.model-trigger').attributes('aria-expanded')).toBe('true')
    expect(modelKeys(wrapper)).toEqual(['CODEX::gpt-a', 'CODEX::gpt-b'])
    expect(wrapper.findAll('.pick-panel')).toHaveLength(1)

    await wrapper.get('[data-provider="LAB"]').trigger('click')
    await settle()
    expect(wrapper.find('.pick-effort').exists()).toBe(false)
    expect(wrapper.find('[data-effort]').exists()).toBe(false)
    await wrapper.get('[data-provider="CODEX"]').trigger('click')
    await settle()
    expect(wrapper.find('.pick-effort').exists()).toBe(true)

    await wrapper.get('.model-trigger').trigger('click')
    await settle()
    expect(document.activeElement).toBe(wrapper.get('.pick-model input[type="search"]').element)
    expect(wrapper.findAll('.pick-panel')).toHaveLength(1)
    await wrapper.get('.effort-trigger').trigger('click')
    await settle()
    expect(document.activeElement).toBe(wrapper.get('.pick-effort .selected').element)
    expect(openUpdates).toEqual([true])
    await wrapper.get('.effort-trigger').trigger('click')
    await settle()
    expect(openUpdates).toEqual([true, false])
    expect(wrapper.find('.pick-model').exists()).toBe(false)

    const noEffort = mountPicker({ choice: choiceOf(labUnit, '') })
    expect(noEffort.wrapper.find('.effort-trigger').exists()).toBe(false)
    await openModel(noEffort.wrapper)
    expect(noEffort.wrapper.find('.pick-effort').exists()).toBe(false)
    expect(noEffort.wrapper.find('[data-effort]').exists()).toBe(false)
  })
})

describe('ChatModelPicker closing, focus and touch behavior', () => {
  it('links both triggers to one popover with a short keyboard path from search to results', async () => {
    const { wrapper, modelUpdates } = mountPicker()
    await openModel(wrapper)
    const dialog = wrapper.get('.pick-model[role="dialog"]')
    expect(dialog.attributes('id')).toBeTruthy()
    for (const selector of ['.model-trigger', '.effort-trigger']) {
      expect(wrapper.get(selector).attributes('aria-controls')).toBe(dialog.attributes('id'))
      expect(wrapper.get(selector).attributes('aria-haspopup')).toBe('dialog')
    }
    expect(dialog.findAll('[data-provider][tabindex="0"]')).toHaveLength(1)
    expect(dialog.findAll('[data-model-key][tabindex="0"]')).toHaveLength(1)
    const search = dialog.get('input[type="search"]')
    await search.trigger('keydown', { key: 'ArrowDown', isComposing: true })
    expect(document.activeElement).toBe(search.element)
    await search.trigger('keydown', { key: 'ArrowDown' })
    const selected = dialog.get('[data-model-key="CODEX::gpt-b"]')
    expect(document.activeElement).toBe(selected.element)
    await selected.trigger('keydown', { key: 'ArrowUp' })
    const first = dialog.get('[data-model-key="CODEX::gpt-a"]')
    expect(document.activeElement).toBe(first.element)
    await first.trigger('keydown', { key: 'ArrowLeft' })
    const agent = dialog.get('[data-provider="CODEX"]')
    expect(document.activeElement).toBe(agent.element)
    await agent.trigger('keydown', { key: 'ArrowDown' })
    const lab = dialog.get('[data-provider="LAB"]')
    expect(document.activeElement).toBe(lab.element)
    expect(modelKeys(wrapper)).toEqual(['LAB::gpt-b', 'LAB::unit'])
    expect(modelUpdates).toHaveLength(0)
    await lab.trigger('keydown', { key: 'ArrowRight' })
    const labModel = dialog.get('[data-model-key="LAB::gpt-b"]')
    expect(document.activeElement).toBe(labModel.element)
    await labModel.trigger('keydown', { key: 'Enter' })
    expect(modelUpdates).toEqual([choiceOf(labB, '')])
  })

  it('can reach disabled groups without putting disabled models into the keyboard path', async () => {
    const { wrapper, modelUpdates } = mountPicker({ options: [offOne, codexA, codexB] })
    await openModel(wrapper)
    expect(wrapper.findAll('[data-provider]').map(b => b.attributes('data-provider'))).toEqual(['CODEX', 'OFF'])
    const search = wrapper.get('input[type="search"]')
    await search.setValue('off-one')
    await search.trigger('keydown', { key: 'ArrowDown' })
    expect(document.activeElement).toBe(wrapper.get('[data-provider="OFF"]').element)
    expect(wrapper.get('[data-model-key="OFF::off-one"]').attributes('tabindex')).toBe('-1')
    expect(modelUpdates).toHaveLength(0)
  })

  it('commits a pointer adjustment even immediately after a keyboard step', async () => {
    const option = { ...codexB, efforts: ['low', 'medium', 'high'] }
    const { wrapper, modelUpdates } = mountPicker({ options: [option] })
    await openModel(wrapper)
    const range = wrapper.get('input[type=range]')
    await range.trigger('keydown', { key: 'ArrowRight' })
    expect(modelUpdates.at(-1)?.effort).toBe('medium')
    ;(range.element as HTMLInputElement).value = '3'
    await range.trigger('change')
    expect(modelUpdates.at(-1)?.effort).toBe('high')
    expect(wrapper.find('.pick-model').exists()).toBe(false)
  })

  it('closes on outside click, Escape, and trigger toggles while keeping inside clicks and restoring focus on Escape', async () => {
    const { wrapper, openUpdates } = mountPicker()
    const trigger = wrapper.get('.model-trigger')
    await openModel(wrapper)
    expect(document.activeElement).toBe(wrapper.get('.pick-model input[type="search"]').element)
    await wrapper.get('.pick-model input[type="search"]').trigger('click')
    await wrapper.get('.pick-group-head').trigger('click')
    expect(wrapper.find('.pick-model').exists()).toBe(true)

    document.body.click()
    await settle()
    expect(wrapper.find('.pick-model').exists()).toBe(false)
    expect(openUpdates).toEqual([true, false])

    await openModel(wrapper)
    await wrapper.get('[data-provider="LOCAL_RECIPE"]').trigger('click')
    await wrapper.get('.pick-model input[type="search"]').setValue('local')
    await settle()
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await settle()
    expect(wrapper.find('.pick-model').exists()).toBe(false)
    expect(document.activeElement).toBe(trigger.element)
    expect(openUpdates).toEqual([true, false, true, false])

    await openModel(wrapper)
    expect((wrapper.get('.pick-model input[type="search"]').element as HTMLInputElement).value).toBe('')
    expect(wrapper.get('[data-provider="CODEX"]').attributes('aria-pressed')).toBe('true')
    expect(wrapper.get('.pick-model input[type="search"]').element).toBe(document.activeElement)

    await wrapper.get('.model-trigger').trigger('click')
    await settle()
    expect(wrapper.find('.pick-model').exists()).toBe(false)
    expect(openUpdates).toEqual([true, false, true, false, true, false])
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('closes when Escape is pressed inside the panel and ignores IME composition events and Enter', async () => {
    const { wrapper, modelUpdates, openUpdates } = mountPicker()
    await openModel(wrapper)
    const search = wrapper.get('.pick-model input[type="search"]')
    await search.setValue('gpt-a')
    await settle()
    await search.trigger('keydown', { key: 'Enter' })
    await settle()
    expect(wrapper.find('.pick-model').exists()).toBe(true)
    expect(modelUpdates).toHaveLength(0)
    expect(openUpdates).toEqual([true])

    await search.trigger('keydown', { key: 'Enter', isComposing: true })
    await search.trigger('keydown', { key: 'Escape', isComposing: true })
    await search.trigger('keydown', { key: 'Enter', keyCode: 229 })
    await settle()
    expect(wrapper.find('.pick-model').exists()).toBe(true)
    expect(modelUpdates).toHaveLength(0)

    await search.trigger('compositionstart')
    await search.trigger('keydown', { key: 'Enter' })
    await search.trigger('keydown', { key: 'Escape' })
    await settle()
    expect(wrapper.find('.pick-model').exists()).toBe(true)
    await search.trigger('compositionend')
    await search.trigger('keydown', { key: 'Escape' })
    await settle()
    expect(wrapper.find('.pick-model').exists()).toBe(false)
    expect(document.activeElement).toBe(wrapper.get('.model-trigger').element)
  })

  it('supports keyboard activation for triggers, groups, rows and efforts', async () => {
    const { wrapper, modelUpdates, openUpdates } = mountPicker()
    const modelTrigger = wrapper.get('.model-trigger')
    await modelTrigger.trigger('keydown', { key: 'Enter' })
    await settle()
    expect(wrapper.find('.pick-model').exists()).toBe(true)
    expect(openUpdates).toEqual([true])
    await wrapper.get('[data-provider="LAB"]').trigger('keydown', { key: 'Enter' })
    await settle()
    expect(modelKeys(wrapper)).toEqual(['LAB::gpt-b', 'LAB::unit'])
    await wrapper.get('[data-model-key="LAB::gpt-b"]').trigger('keydown', { key: ' ' })
    await settle()
    expect(modelUpdates.at(-1)?.model).toBe('gpt-b')
    expect(wrapper.find('.pick-model').exists()).toBe(false)

    await wrapper.get('.model-trigger').trigger('keydown', { key: ' ' })
    await settle()
    expect(wrapper.find('.pick-model').exists()).toBe(true)
    await wrapper.get('[data-effort="high"]').trigger('keydown', { key: 'Enter' })
    await settle()
    expect(modelUpdates.at(-1)?.effort).toBe('high')
    expect(wrapper.find('.pick-model').exists()).toBe(false)
  })

  it('avoids focusing the search field on touch/coarse pointer openings while still allowing manual search', async () => {
    const touch = mountPicker()
    await touch.wrapper.get('.model-trigger').trigger('touchstart')
    await touch.wrapper.get('.model-trigger').trigger('click')
    await settle()
    expect(touch.wrapper.find('.pick-model').exists()).toBe(true)
    expect(document.activeElement).not.toBe(touch.wrapper.get('.pick-model input[type="search"]').element)
    const search = touch.wrapper.get('.pick-model input[type="search"]')
    expect(search.attributes('readonly')).toBeUndefined()
    await search.setValue('unit')
    await settle()
    expect(modelKeys(touch.wrapper)).toEqual(['LAB::unit'])

    vi.stubGlobal('matchMedia', vi.fn().mockReturnValue({ matches: true, media: '(pointer: coarse)' }))
    const coarse = mountPicker()
    await openModel(coarse.wrapper)
    expect(coarse.wrapper.find('.pick-model').exists()).toBe(true)
    expect(document.activeElement).not.toBe(coarse.wrapper.get('.pick-model input[type="search"]').element)

    vi.stubGlobal('matchMedia', vi.fn().mockReturnValue({ matches: false, media: '(pointer: fine)' }))
    const mouse = mountPicker()
    await openModel(mouse.wrapper)
    expect(document.activeElement).toBe(mouse.wrapper.get('.pick-model input[type="search"]').element)
  })

  it('distinguishes touch and pen pointerdown openings, keeps mouse focus, and tolerates unavailable matchMedia', async () => {
    for (const pointerType of ['touch', 'pen']) {
      const opened = mountPicker()
      const trigger = opened.wrapper.get('.model-trigger').element
      const down = new Event('pointerdown', { bubbles: true }) as Event & { pointerType: string }
      down.pointerType = pointerType
      trigger.dispatchEvent(down)
      await opened.wrapper.get('.model-trigger').trigger('click')
      await settle()
      expect(opened.wrapper.find('.pick-model').exists()).toBe(true)
      expect(document.activeElement).not.toBe(opened.wrapper.get('.pick-model input[type="search"]').element)
      opened.wrapper.unmount()
    }
    const mouse = mountPicker()
    const trigger = mouse.wrapper.get('.model-trigger').element
    const down = new Event('pointerdown', { bubbles: true }) as Event & { pointerType: string }
    down.pointerType = 'mouse'
    trigger.dispatchEvent(down)
    await mouse.wrapper.get('.model-trigger').trigger('click')
    await settle()
    expect(document.activeElement).toBe(mouse.wrapper.get('.pick-model input[type="search"]').element)

    vi.stubGlobal('matchMedia', vi.fn(() => { throw new Error('blocked') }))
    const fallback = mountPicker()
    await openModel(fallback.wrapper)
    expect(fallback.wrapper.find('.pick-model').exists()).toBe(true)
    expect(document.activeElement).toBe(fallback.wrapper.get('.pick-model input[type="search"]').element)
  })

  it('locks triggers and closes on disabled, cleans listeners on close/unmount, and ignores stale outside events', async () => {
    const { wrapper, state, openUpdates } = mountPicker()
    await openModel(wrapper)
    state.disabled = true
    await settle()
    expect(openUpdates).toEqual([true, false])
    expect(wrapper.find('.pick-model').exists()).toBe(false)
    expect(wrapper.get('.model-trigger').attributes('disabled')).toBeDefined()
    expect(wrapper.get('.effort-trigger').attributes('disabled')).toBeDefined()
    await wrapper.get('.model-trigger').trigger('click')
    await settle()
    expect(openUpdates).toEqual([true, false])
    expect(wrapper.find('.pick-model').exists()).toBe(false)

    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    document.body.click()
    await settle()
    expect(openUpdates).toEqual([true, false])

    state.disabled = false
    await settle()
    const locked = mountPicker({ disabled: true })
    await locked.wrapper.get('.model-trigger').trigger('click')
    await settle()
    expect(locked.wrapper.find('.pick-model').exists()).toBe(false)
    expect(locked.openUpdates).toEqual([])

    const mounted = mountPicker({ open: true })
    await settle()
    expect(mounted.wrapper.find('.pick-model').exists()).toBe(true)
    expect(mounted.wrapper.find('.pick-panel').element.parentElement).toBe(mounted.wrapper.element)
    mounted.wrapper.unmount()
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    document.body.click()
    expect(mounted.openUpdates).toEqual([])
  })

  it('handles unavailable rows without an issue and focus fallback for an unsupported committed effort', async () => {
    const silent = makeOption({
      provider: 'SILENT', model: 'm1', channelName: 'Silent Agent', mode: 'cli', efforts: ['low'], available: false, issue: '',
    })
    const first = mountPicker({ options: [silent], choice: null })
    await openModel(first.wrapper)
    expect(first.wrapper.get('[data-model-key="SILENT::m1"]').attributes('title')).toBe('m1')
    expect(first.wrapper.get('.pick-model').text()).toContain('当前没有可用的模型')
    expect(first.wrapper.find('.group-note.negative').exists()).toBe(false)

    const effortRow = makeOption({
      provider: 'CODEX', model: 'gpt-b', channelName: 'Codex', mode: 'cli', efforts: ['low'], revision: 'rev-codex',
    })
    const odd = mountPicker({ options: [effortRow], choice: choiceOf(effortRow, 'custom') })
    await odd.wrapper.get('.effort-trigger').trigger('click')
    await settle()
    const panel = odd.wrapper.get('.pick-panel.model-panel')
    expect(panel.find('.pick-effort .selected').exists()).toBe(false)
    expect(document.activeElement).toBe(panel.get('[data-effort=""]').element)
  })

  it('selects from a null model choice using the option fields and closes', async () => {
    const { wrapper, modelUpdates } = mountPicker({ choice: null })
    await openModel(wrapper)
    expect(modelKeys(wrapper)).toEqual(['LOCAL_RECIPE::local-fast', 'LOCAL_RECIPE::local-review'])
    expect(wrapper.find('[data-model-key][aria-pressed="true"]').exists()).toBe(false)
    expect(wrapper.find('.pick-effort').exists()).toBe(false)
    await wrapper.get('[data-model-key="LOCAL_RECIPE::local-fast"]').trigger('click')
    await settle()
    expect(modelUpdates).toEqual([{
      provider: 'LOCAL_RECIPE', mode: 'local', model: 'local-fast', effort: '', revision: 'local-rev', local: true,
    }])
    expect(wrapper.get('.model-trigger').text()).toContain('内置离线规则')
  })
})

describe('ChatModelPicker positioning', () => {
  it('anchors fixed above when there is room, follows resize/scroll, and keeps the panel inside the viewport', async () => {
    Object.defineProperty(window, 'innerWidth', { value: 1024, configurable: true })
    Object.defineProperty(window, 'innerHeight', { value: 768, configurable: true })
    const { wrapper } = mountPicker()
    const trigger = wrapper.get('.model-trigger').element as HTMLElement
    const spy = vi.spyOn(trigger, 'getBoundingClientRect').mockReturnValue(rect(900, 700, 150, 35))
    await openModel(wrapper)
    const panel = wrapper.get('.pick-panel.model-panel').element as HTMLElement
    Object.defineProperty(panel, 'scrollHeight', { value: 300, configurable: true })
    window.dispatchEvent(new Event('resize'))
    await settle()
    expect(panel.style.position).toBe('fixed')
    expect(panel.style.zIndex === '' || Number(panel.style.zIndex) >= 50).toBe(true)
    const topUp = parseFloat(panel.style.top)
    const left = parseFloat(panel.style.left)
    const width = parseFloat(panel.style.width)
    const maxHeight = parseFloat(panel.style.maxHeight)
    expect(topUp).toBeLessThan(700)
    expect(topUp).toBeGreaterThanOrEqual(8)
    expect(topUp + Math.min(maxHeight, 300)).toBeLessThanOrEqual(768 - 8 + 1)
    expect(left).toBeGreaterThanOrEqual(8)
    expect(left + width).toBeLessThanOrEqual(1024 - 8 + 0.5)
    expect(panel.style.maxHeight).toMatch(/px$/)
    expect(panel.style.width).toMatch(/px$/)
    expect(panel.style.left).toMatch(/px$/)
    expect(panel.style.top).toMatch(/px$/)

    spy.mockReturnValue(rect(30, 70, 150, 35))
    window.dispatchEvent(new Event('scroll'))
    await settle()
    const topDown = parseFloat(panel.style.top)
    const maxHeightDown = parseFloat(panel.style.maxHeight)
    expect(topDown).toBeGreaterThanOrEqual(105)
    expect(topDown + Math.min(maxHeightDown, 300)).toBeLessThanOrEqual(768 - 8 + 1)

    setLocale('en')
    await settle()
    expect(panel.style.position).toBe('fixed')
    const panelHeight = Math.min(parseFloat(panel.style.maxHeight), 300)
    expect(parseFloat(panel.style.top) + panelHeight).toBeLessThanOrEqual(768 - 8 + 1)
  })

  it('uses visualViewport bounds, responds to visualViewport resize, and detaches listeners on close', async () => {
    const listeners = new Map<string, Set<EventListener>>()
    const visualViewport = {
      width: 360,
      height: 480,
      offsetLeft: 12,
      offsetTop: 24,
      addEventListener: (type: string, cb: EventListener) => {
        if (!listeners.has(type)) listeners.set(type, new Set())
        listeners.get(type)!.add(cb)
      },
      removeEventListener: (type: string, cb: EventListener) => {
        listeners.get(type)?.delete(cb)
      },
      dispatchEvent: () => true,
    }
    Object.defineProperty(window, 'visualViewport', { value: visualViewport, configurable: true })
    const { wrapper, openUpdates } = mountPicker()
    const trigger = wrapper.get('.model-trigger').element as HTMLElement
    vi.spyOn(trigger, 'getBoundingClientRect').mockReturnValue(rect(100, 200, 120, 30))
    await openModel(wrapper)
    const panel = wrapper.get('.pick-panel.model-panel').element as HTMLElement
    Object.defineProperty(panel, 'scrollHeight', { value: 300, configurable: true })
    for (const cb of listeners.get('resize') ?? []) cb(new Event('resize'))
    await settle()
    const left = parseFloat(panel.style.left)
    const width = parseFloat(panel.style.width)
    const top = parseFloat(panel.style.top)
    const maxHeight = parseFloat(panel.style.maxHeight)
    expect(width).toBe(344)
    expect(left).toBeGreaterThanOrEqual(12 + 8)
    expect(left + width).toBeLessThanOrEqual(12 + 360 - 8 + 0.5)
    expect(top).toBeGreaterThanOrEqual(24 + 8)
    expect(top + Math.min(maxHeight, 300)).toBeLessThanOrEqual(24 + 480 - 8 + 1)
    expect(maxHeight).toBeLessThanOrEqual(480)

    await wrapper.get('.model-trigger').trigger('click')
    await settle()
    expect(openUpdates).toEqual([true, false])
    expect([...listeners.values()].every(set => set.size === 0)).toBe(true)
  })

  it('keeps the layout helper pure and deterministic for direct callers', () => {
    const layout = computeModelPanelLayout({
      trigger: { left: 40, top: 300, right: 160, bottom: 330, width: 120, height: 30 },
      viewport: { left: 0, top: 0, width: 800, height: 500 },
      naturalHeight: 280,
    })
    expect(layout).toEqual({
      placement: 'above', top: 14, left: 40, width: 390, maxHeight: 286, height: 280,
    })
  })
})

describe('ChatModelPicker R1 long catalogs, stable panel height and scroll containment', () => {
  function makeCatalog(): ModelOption[] {
    const fillers = Array.from({ length: 6 }, (_, index) => makeOption({
      provider: `FILLER_${index}`, model: `filler-${index}`, channelName: `Filler ${index}`, mode: 'cli', efforts: [],
    }))
    const cursor = Array.from({ length: 120 }, (_, index) => makeOption({
      provider: 'CURSOR', model: `catalog-${index}`, channelName: 'Cursor', mode: 'cli', efforts: ['low'],
    }))
    return [...fillers, ...cursor]
  }

  it('reveals the committed model row and rail group after open, clear search and switching groups without scrolling the page', async () => {
    restoreGeometry = installScrollGeometry()
    const options = makeCatalog()
    const target = options.find(option => option.key === 'CURSOR::catalog-119')!
    const { wrapper } = mountPicker({ options, choice: choiceOf(target, '') })
    const scrollToSpy = vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const scrollIntoView = vi.fn()
    const originalScrollIntoView = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollIntoView')
    Object.defineProperty(Element.prototype, 'scrollIntoView', { configurable: true, writable: true, value: scrollIntoView })
    try {
      await openModel(wrapper)
      expect(wrapper.get('[data-provider="CURSOR"]').attributes('aria-pressed')).toBe('true')
      expect(modelKeys(wrapper)).toHaveLength(120)
      const list = wrapper.get('.pick-model-list').element as HTMLElement
      const rail = wrapper.get('.pick-rail').element as HTMLElement
      const selectedTop = 119 * 40
      expect(list.scrollTop).toBeGreaterThan(0)
      expect(list.scrollTop).toBeLessThanOrEqual(selectedTop)
      expect(selectedTop + 40).toBeLessThanOrEqual(list.scrollTop + 200)
      expect(rail.scrollTop).toBeGreaterThan(0)
      const railTop = 6 * 52
      expect(rail.scrollTop).toBeLessThanOrEqual(railTop)
      expect(railTop + 52).toBeLessThanOrEqual(rail.scrollTop + 160)
      expect(scrollIntoView).not.toHaveBeenCalled()
      expect(scrollToSpy).not.toHaveBeenCalled()

      await wrapper.get('[data-provider="FILLER_0"]').trigger('click')
      await settle()
      expect(modelKeys(wrapper)).toEqual(['FILLER_0::filler-0'])
      expect(list.scrollTop).toBe(0)
      await wrapper.get('[data-provider="CURSOR"]').trigger('click')
      await settle()
      expect(modelKeys(wrapper)).toHaveLength(120)
      expect(list.scrollTop).toBeGreaterThan(0)
      expect(list.scrollTop).toBeLessThanOrEqual(selectedTop)
      expect(selectedTop + 40).toBeLessThanOrEqual(list.scrollTop + 200)

      const search = wrapper.get('.pick-model input[type="search"]')
      await search.setValue('no-such-model')
      await settle()
      expect(wrapper.find('.pick-model-list').exists()).toBe(false)
      await wrapper.get('.pick-empty button').trigger('click')
      await settle()
      expect(wrapper.find('[data-model-key="CURSOR::catalog-119"]').exists()).toBe(true)
      const listAfter = wrapper.get('.pick-model-list').element as HTMLElement
      expect(listAfter.scrollTop).toBeGreaterThan(0)
      expect(selectedTop + 40).toBeLessThanOrEqual(listAfter.scrollTop + 200)
      expect(scrollIntoView).not.toHaveBeenCalled()
      expect(scrollToSpy).not.toHaveBeenCalled()
    } finally {
      if (originalScrollIntoView) Object.defineProperty(Element.prototype, 'scrollIntoView', originalScrollIntoView)
      else delete (Element.prototype as unknown as Record<string, unknown>).scrollIntoView
    }
  })

  it('keeps panel height and search position stable for one-result and empty searches, and ignores internal scroll events', async () => {
    Object.defineProperty(window, 'innerWidth', { value: 1024, configurable: true })
    Object.defineProperty(window, 'innerHeight', { value: 768, configurable: true })
    const { wrapper } = mountPicker()
    const trigger = wrapper.get('.model-trigger').element as HTMLElement
    const rectSpy = vi.spyOn(trigger, 'getBoundingClientRect').mockReturnValue(rect(300, 500, 150, 35))
    await openModel(wrapper)
    const panel = wrapper.get('.pick-panel.model-panel').element as HTMLElement
    expect(panel.style.height).toMatch(/px$/)
    expect(panel.style.maxHeight).toMatch(/px$/)
    const initialHeight = panel.style.height
    const initialTop = panel.style.top
    const initialLeft = panel.style.left
    expect(parseFloat(initialHeight)).toBeGreaterThan(200)
    const search = wrapper.get('.pick-model input[type="search"]')
    await search.setValue('gpt-a')
    await settle()
    expect(panel.style.height).toBe(initialHeight)
    expect(panel.style.top).toBe(initialTop)
    expect(panel.style.left).toBe(initialLeft)

    const callsAfterOpen = rectSpy.mock.calls.length
    wrapper.get('.pick-model-list').element.dispatchEvent(new Event('scroll'))
    wrapper.get('.pick-rail').element.dispatchEvent(new Event('scroll'))
    await nextTick()
    expect(rectSpy.mock.calls.length).toBe(callsAfterOpen)
    window.dispatchEvent(new Event('scroll'))
    expect(rectSpy.mock.calls.length).toBeGreaterThan(callsAfterOpen)

    await search.setValue('no-such')
    await settle()
    expect(panel.style.height).toBe(initialHeight)
    expect(panel.style.top).toBe(initialTop)
    expect(wrapper.find('.pick-empty').exists()).toBe(true)
    await search.setValue('')
    await settle()
    expect(panel.style.height).toBe(initialHeight)
    expect(panel.style.top).toBe(initialTop)
  })

  it('bounds the fixed panel height by available visualViewport space', async () => {
    Object.defineProperty(window, 'visualViewport', {
      value: { width: 360, height: 300, offsetLeft: 0, offsetTop: 40 },
      configurable: true,
    })
    const { wrapper } = mountPicker()
    const trigger = wrapper.get('.model-trigger').element as HTMLElement
    vi.spyOn(trigger, 'getBoundingClientRect').mockReturnValue(rect(20, 150, 120, 35))
    await openModel(wrapper)
    const panel = wrapper.get('.pick-panel.model-panel').element as HTMLElement
    const top = parseFloat(panel.style.top)
    const height = parseFloat(panel.style.height)
    const maxHeight = parseFloat(panel.style.maxHeight)
    expect(height).toBeGreaterThan(0)
    expect(height).toBeLessThanOrEqual(maxHeight)
    expect(top).toBeGreaterThanOrEqual(40 + 8)
    expect(top + height).toBeLessThanOrEqual(40 + 300 - 8 + 1)
  })
})

describe('ChatModelPicker R1 compact triggers, labels and default model display', () => {
  it('renders one compact trigger group with one chevron, current agent icon, channel-aware titles and flat effort text', async () => {
    const codexRow = makeOption({
      provider: 'CODEX', model: 'gpt-b', channelName: 'Codex', mode: 'cli', efforts: ['low', 'high'], revision: 'rev-codex',
    })
    const defaultOption = makeOption({
      provider: 'MIMO', model: '@agent-default', channelName: 'MiMo Code', mode: 'cli', efforts: ['low'], revision: 'rev-mimo',
    })
    const { wrapper } = mountPicker({ options: [codexRow, defaultOption], choice: choiceOf(codexRow, 'low') })
    const trigger = wrapper.get('.model-trigger')
    expect(wrapper.findAll('.trigger-chevron')).toHaveLength(1)
    expect(trigger.find('.model-trigger-icon').classes()).toContain('lucide-square-terminal')
    expect(wrapper.get('.effort-trigger').find('svg').exists()).toBe(false)
    expect(trigger.attributes('title')).toContain('Codex')
    expect(trigger.attributes('title')).toContain('gpt-b')
    expect(wrapper.get('.effort-trigger').attributes('title')).toContain('低')
    expect(wrapper.get('.effort-trigger').text()).toBe('低')

    const lab = mountPicker({ options: [codexRow, labB], choice: choiceOf(labB, '') })
    expect(lab.wrapper.get('.model-trigger').attributes('title')).toContain('Lab HTTP')
    expect(lab.wrapper.get('.model-trigger').attributes('title')).toContain('gpt-b')
    lab.wrapper.unmount()

    const raw = mountPicker({ options: [defaultOption], choice: choiceOf(defaultOption, '') })
    expect(raw.wrapper.get('.model-trigger').text()).toContain('跟随智能体默认')
    expect(raw.wrapper.get('.model-trigger').text()).not.toContain('@agent-default')
    expect(raw.wrapper.get('.model-trigger').attributes('title')).toContain('跟随智能体默认')
    expect(raw.wrapper.get('.model-trigger').attributes('title')).not.toContain('@agent-default')
    await openModel(raw.wrapper)
    const row = raw.wrapper.get('[data-model-key="MIMO::@agent-default"]')
    expect(row.text()).toBe('跟随智能体默认')
    expect(row.attributes('aria-pressed')).toBe('true')
    await row.trigger('click')
    await settle()
    expect(raw.modelUpdates.at(-1)?.model).toBe('@agent-default')
    expect(raw.wrapper.get('.model-trigger').text()).toContain('跟随智能体默认')

    const english = mountPicker({ options: [defaultOption], choice: choiceOf(defaultOption, '') })
    setLocale('en')
    await settle()
    expect(english.wrapper.get('.model-trigger').text()).toContain('Follow agent default')
    expect(english.wrapper.get('.model-trigger').text()).not.toContain('@agent-default')
  })

  it('uses concise distinguishable rail names for CodeBuddy, Claude Code and Claude Agent Teams while keeping full accessible names', async () => {
    const codebuddy = makeOption({ provider: 'CODEBUDDY', model: 'cb', channelName: 'CodeBuddy', mode: 'cli', efforts: [] })
    const claudeCode = makeOption({ provider: 'CLAUDE_CODE', model: 'cc', channelName: 'Claude Code', mode: 'cli', efforts: [] })
    const claudeTeams = makeOption({ provider: 'CLAUDE_TEAMS', model: 'ct', channelName: 'Claude Agent Teams', mode: 'cli', efforts: [] })
    const { wrapper } = mountPicker({ options: [codebuddy, claudeCode, claudeTeams], choice: choiceOf(codebuddy, '') })
    await openModel(wrapper)
    const buttons = wrapper.findAll('button[data-provider]')
    expect(buttons.map(button => button.text())).toEqual(['CodeBuddy', 'Claude Code', 'Claude Teams'])
    expect(buttons.map(button => button.attributes('title'))).toEqual([
      'CodeBuddy · CODEBUDDY', 'Claude Code · CLAUDE_CODE', 'Claude Agent Teams · CLAUDE_TEAMS',
    ])
    expect(buttons.map(button => button.attributes('aria-label'))).toEqual([
      'CodeBuddy · CODEBUDDY', 'Claude Code · CLAUDE_CODE', 'Claude Agent Teams · CLAUDE_TEAMS',
    ])
    await wrapper.get('[data-provider="CLAUDE_TEAMS"]').trigger('click')
    expect(wrapper.get('.pick-group-head').text()).toBe('Claude Agent Teams')
  })

  it('exposes pure display helpers for default models, rail names and effort levels', () => {
    const zh = (chinese: string) => chinese
    const en = (_chinese: string, english: string) => english
    expect(modelDisplayLabel('@agent-default', zh)).toBe('跟随智能体默认')
    expect(modelDisplayLabel(' @agent-default ', en)).toBe('Follow agent default')
    expect(modelDisplayLabel('gpt-4o', zh)).toBe('gpt-4o')
    expect(railShortName('CodeBuddy', 'CODEBUDDY', false, zh)).toBe('CodeBuddy')
    expect(railShortName('Claude Code', 'CLAUDE_CODE', false, zh)).toBe('Claude Code')
    expect(railShortName('Claude Agent Teams', 'CLAUDE_TEAMS', false, zh)).toBe('Claude Teams')
    expect(railShortName('   ', 'PROV', false, zh)).toBe('PROV')
    expect(railShortName('内置离线规则', 'LOCAL_RULE', true, zh)).toBe('离线')
    expect(railShortName('Built-in offline rules', 'LOCAL_RULE', true, en)).toBe('Offline')
    expect(effortLevels(['low', 'medium', 'high'])).toEqual(['', 'low', 'medium', 'high'])
    expect(effortLevels([])).toEqual([''])
    expect(effortLevels(['low', 'low', '', 'high'])).toEqual(['', 'low', 'high'])
    expect(effortControlMode([])).toBe('none')
    expect(effortControlMode(['low'])).toBe('buttons')
    expect(effortControlMode(['low', 'high'])).toBe('buttons')
    expect(effortControlMode(['low', 'medium', 'high'])).toBe('range')
    expect(effortControlMode(Array.from({ length: 32 }, (_, index) => `level-${index}`))).toBe('range')
    expect(effortIndex(['', 'low', 'high'], 'high')).toBe(2)
    expect(effortIndex(['', 'low', 'high'], 'missing')).toBe(0)
    expect(effortTickPosition(0, 4)).toBe('0%')
    expect(effortTickPosition(2, 5)).toBe('50%')
    expect(effortTickPosition(3, 4)).toBe('100%')
    expect(effortTickPosition(0, 1)).toBe('0%')
  })
})

describe('ChatModelPicker R1 effort range and footer behavior', () => {
  it('uses a single-line native range with ticks and value text for three or more non-default levels, applying on release', async () => {
    const manyOption = makeOption({
      provider: 'CODEX', model: 'many-model', channelName: 'Codex', mode: 'cli', efforts: manyEfforts, revision: 'rev-codex',
    })
    const { wrapper, modelUpdates, openUpdates } = mountPicker({
      options: [manyOption], choice: choiceOf(manyOption, 'level-3'),
    })
    await openModel(wrapper)
    const footer = wrapper.get('.pick-effort')
    expect(footer.classes()).toContain('mode-range')
    expect(footer.findAll('button[data-effort]')).toHaveLength(0)
    const range = footer.get('input[type="range"]')
    expect(range.attributes('min')).toBe('0')
    expect(range.attributes('max')).toBe('32')
    expect(range.attributes('step')).toBe('1')
    expect((range.element as HTMLInputElement).value).toBe('4')
    expect(range.attributes('aria-valuetext')).toBe('level-3')
    expect(footer.findAll('.effort-tick')).toHaveLength(33)
    expect(footer.get('.pick-effort-value').text()).toBe('level-3')

    ;(range.element as HTMLInputElement).value = '12'
    await range.trigger('input')
    await settle()
    expect(range.attributes('aria-valuetext')).toBe('level-11')
    expect(footer.get('.pick-effort-value').text()).toBe('level-11')
    expect(modelUpdates).toHaveLength(0)
    expect(openUpdates).toEqual([true])
    expect(wrapper.find('.pick-model').exists()).toBe(true)
    ;(range.element as HTMLInputElement).value = '12'
    await range.trigger('change')
    await settle()
    expect(modelUpdates.at(-1)?.effort).toBe('level-11')
    expect(openUpdates).toEqual([true, false])
    expect(wrapper.find('.pick-model').exists()).toBe(false)
    expect(wrapper.get('.effort-trigger').text()).toContain('level-11')
    expect(document.activeElement).toBe(wrapper.get('.effort-trigger').element)
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('switches to range at three non-default levels while keeping one or two levels as buttons', async () => {
    const threeOption = makeOption({
      provider: 'CODEX', model: 'three', channelName: 'Codex', mode: 'cli', efforts: ['low', 'medium', 'high'], revision: 'rev-codex',
    })
    const three = mountPicker({ options: [threeOption], choice: choiceOf(threeOption, 'medium') })
    await openModel(three.wrapper)
    const footer = three.wrapper.get('.pick-effort')
    expect(footer.classes()).toContain('mode-range')
    expect(footer.findAll('[data-effort]')).toHaveLength(0)
    const range = footer.get('input[type="range"]')
    expect(range.attributes('max')).toBe('3')
    expect((range.element as HTMLInputElement).value).toBe('2')
    expect(range.attributes('aria-valuetext')).toBe('中等')
    expect(footer.findAll('.effort-tick')).toHaveLength(4)
    expect(footer.get('.pick-effort-value').text()).toBe('中等')

    const longEfforts = ['a-very-long-effort-label-one', 'a-very-long-effort-label-two']
    const twoOption = makeOption({
      provider: 'CODEX', model: 'two', channelName: 'Codex', mode: 'cli', efforts: longEfforts, revision: 'rev-codex',
    })
    const two = mountPicker({ options: [twoOption], choice: choiceOf(twoOption, '') })
    await openModel(two.wrapper)
    const buttonsFooter = two.wrapper.get('.pick-effort')
    expect(buttonsFooter.classes()).toContain('mode-buttons')
    expect(buttonsFooter.find('input[type="range"]').exists()).toBe(false)
    const buttons = buttonsFooter.findAll('[data-effort]')
    expect(buttons.map(button => button.attributes('data-effort'))).toEqual(['', ...longEfforts])
    expect(buttons.map(button => button.text())).toEqual(['默认', ...longEfforts])
    expect(buttons[1].get('.effort-button-label').attributes('title')).toBe(longEfforts[0])
  })

  it('steps the range level continuously with keyboard arrows and closes to the opener on Escape', async () => {
    const manyOption = makeOption({
      provider: 'CODEX', model: 'many-model', channelName: 'Codex', mode: 'cli', efforts: manyEfforts, revision: 'rev-codex',
    })
    const { wrapper, modelUpdates, openUpdates } = mountPicker({
      options: [manyOption], choice: choiceOf(manyOption, 'level-0'),
    })
    await wrapper.get('.effort-trigger').trigger('click')
    await settle()
    const range = wrapper.get('.pick-effort input[type="range"]')
    expect(document.activeElement).toBe(range.element)
    expect(range.attributes('aria-valuetext')).toBe('level-0')
    await range.trigger('keydown', { key: 'ArrowRight' })
    await settle()
    expect(range.attributes('aria-valuetext')).toBe('level-1')
    expect(modelUpdates.at(-1)?.effort).toBe('level-1')
    expect(wrapper.get('.pick-effort-value').text()).toBe('level-1')
    expect(wrapper.find('.pick-model').exists()).toBe(true)
    await range.trigger('keydown', { key: 'End' })
    await settle()
    expect(range.attributes('aria-valuetext')).toBe('level-31')
    expect(modelUpdates.at(-1)?.effort).toBe('level-31')
    expect(wrapper.find('.pick-model').exists()).toBe(true)
    await range.trigger('keydown', { key: 'Home' })
    await settle()
    expect(range.attributes('aria-valuetext')).toBe('默认')
    expect(modelUpdates.at(-1)?.effort).toBe('')
    await range.trigger('keydown', { key: 'ArrowLeft' })
    await settle()
    expect(modelUpdates.at(-1)?.effort).toBe('')
    expect(wrapper.find('.pick-model').exists()).toBe(true)
    await range.trigger('keydown', { key: 'Escape' })
    await settle()
    expect(openUpdates).toEqual([true, false])
    expect(wrapper.find('.pick-model').exists()).toBe(false)
    expect(document.activeElement).toBe(wrapper.get('.effort-trigger').element)
  })

  it('returns to the committed effort from an already-open effort-originated panel after browsing another group', async () => {
    const { wrapper, openUpdates } = mountPicker()
    await wrapper.get('.effort-trigger').trigger('click')
    await settle()
    expect(openUpdates).toEqual([true])
    expect(wrapper.find('.pick-effort').exists()).toBe(true)
    await wrapper.get('[data-provider="LAB"]').trigger('click')
    await settle()
    expect(wrapper.find('.pick-effort').exists()).toBe(false)
    await wrapper.get('.effort-trigger').trigger('click')
    await settle()
    expect(openUpdates).toEqual([true])
    expect(wrapper.get('[data-provider="CODEX"]').attributes('aria-pressed')).toBe('true')
    expect(wrapper.find('.pick-effort').exists()).toBe(true)
    expect(document.activeElement).toBe(wrapper.get('.pick-effort .selected').element)
  })

  it('returns to the committed group and effort from the effort shortcut and hides effort when the committed row is filtered out', async () => {
    const { wrapper } = mountPicker()
    await openModel(wrapper)
    await wrapper.get('[data-provider="LAB"]').trigger('click')
    await settle()
    expect(wrapper.find('.pick-effort').exists()).toBe(false)
    await wrapper.get('.effort-trigger').trigger('click')
    await settle()
    expect(wrapper.get('[data-provider="CODEX"]').attributes('aria-pressed')).toBe('true')
    expect(modelKeys(wrapper)).toEqual(['CODEX::gpt-a', 'CODEX::gpt-b'])
    expect(wrapper.find('.pick-effort').exists()).toBe(true)
    expect(document.activeElement).toBe(wrapper.get('.pick-effort .selected').element)

    const local = mountPicker({ choice: choiceOf(localFast, '') })
    await openModel(local.wrapper)
    await local.wrapper.get('.pick-model input[type="search"]').setValue('local-review')
    await settle()
    expect(modelKeys(local.wrapper)).toEqual(['LOCAL_RECIPE::local-review'])
    expect(local.wrapper.find('.pick-effort').exists()).toBe(false)
    await local.wrapper.get('.effort-trigger').trigger('click')
    await settle()
    expect((local.wrapper.get('.pick-model input[type="search"]').element as HTMLInputElement).value).toBe('')
    expect(modelKeys(local.wrapper)).toEqual(['LOCAL_RECIPE::local-fast', 'LOCAL_RECIPE::local-review'])
    expect(local.wrapper.get('[data-model-key="LOCAL_RECIPE::local-fast"]').attributes('aria-pressed')).toBe('true')
    expect(local.wrapper.find('.pick-effort').exists()).toBe(true)
    expect(document.activeElement).toBe(local.wrapper.get('.pick-effort .selected').element)

    const multi = makeOption({
      provider: 'CODEX', model: 'many', channelName: 'Codex', mode: 'cli', efforts: manyEfforts, revision: 'rev-codex',
    })
    const other = makeOption({ provider: 'OTHER', model: 'plain', channelName: 'Other', mode: 'cli', efforts: [] })
    const range = mountPicker({ options: [multi, other], choice: choiceOf(multi, '') })
    await openModel(range.wrapper)
    await range.wrapper.get('[data-provider="OTHER"]').trigger('click')
    await settle()
    expect(range.wrapper.find('.pick-effort').exists()).toBe(false)
    await range.wrapper.get('.effort-trigger').trigger('click')
    await settle()
    expect(range.wrapper.get('[data-provider="CODEX"]').attributes('aria-pressed')).toBe('true')
    expect(range.wrapper.find('.pick-effort.mode-range').exists()).toBe(true)
    expect(range.wrapper.get('.pick-effort input[type="range"]').attributes('aria-valuetext')).toBe('默认')
    expect(document.activeElement).toBe(range.wrapper.get('.pick-effort input[type="range"]').element)
  })
})

describe('agentIconKind', () => {
  it('distinguishes common agents and falls back by local flag and channel mode', () => {
    expect(agentIconKind({ provider: 'CODEX', channelName: 'Codex', mode: 'cli' })).toBe('codex')
    expect(agentIconKind({ provider: 'OPENAI', channelName: 'OpenAI', mode: 'cli' })).toBe('codex')
    expect(agentIconKind({ provider: 'CODEBUDDY', channelName: 'CodeBuddy', mode: 'cli' })).toBe('codebuddy')
    expect(agentIconKind({ provider: 'CB', channelName: 'code buddy', mode: 'cli' })).toBe('codebuddy')
    expect(agentIconKind({ provider: 'COPILOT', channelName: 'Copilot', mode: 'cli' })).toBe('copilot')
    expect(agentIconKind({ provider: 'GH', channelName: 'GitHub Copilot', mode: 'cli' })).toBe('copilot')
    expect(agentIconKind({ provider: 'ANTHROPIC', channelName: 'Claude', mode: 'cli' })).toBe('claude')
    expect(agentIconKind({ provider: 'GOOGLE', channelName: 'Gemini', mode: 'cli' })).toBe('gemini')
    expect(agentIconKind({ provider: 'LOCAL_RECIPE', channelName: 'local', local: true })).toBe('local')
    expect(agentIconKind({ provider: 'LOCAL_RULE', channelName: '本地规则', mode: 'local' })).toBe('local')
    expect(agentIconKind({ provider: 'SHELL', channelName: 'Shell Agent', mode: 'cli' })).toBe('terminal')
    expect(agentIconKind({ provider: 'CMD', channelName: 'Command Agent', mode: 'command' })).toBe('terminal')
    expect(agentIconKind({ provider: 'LAB', channelName: 'Lab HTTP', mode: 'compatible' })).toBe('compatible')
    expect(agentIconKind({ provider: 'UNKNOWN', channelName: '', mode: '' })).toBe('compatible')
    expect(agentIconKind({ provider: 'CODEX', channelName: 'Codex', local: true, mode: 'cli' })).toBe('local')
    const kinds = ['codex', 'codebuddy', 'copilot', 'claude', 'gemini', 'local', 'terminal', 'compatible'] as const
    expect(new Set(kinds).size).toBe(8)
  })
})
