// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import JobForm from './JobForm.vue'
import jobFormSource from './JobForm.vue?raw'
import { command, get } from '../api'
import { closeHelp } from '../studio/guide'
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
    name: '第三轮研究',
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

it('fixes the Chinese eyebrow and the singular/plural trial limit label across locale switches', async () => {
  const wrapper = await mountForm(designInitial({ roles: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' } }))
  expect(must(wrapper, '.study-form > header .eyebrow').text()).toBe('项目')
  expect(wrapper.get('form').html()).not.toContain('>PROJECT<')
  expect(must(wrapper, '[data-guide-target="budget"] .headline small').text()).toBe('最多 1 次试验')

  setLocale('en')
  await settle()
  expect(must(wrapper, '.study-form > header .eyebrow').text()).toBe('PROJECT')
  expect(must(wrapper, '[data-guide-target="budget"] .headline small').text()).toBe('Up to 1 trial')
  expect(must(wrapper, '[data-guide-target="budget"] .headline small').text()).not.toContain('1 trials')

  await must(wrapper, 'input[aria-label="Generations"]').setValue('2')
  await must(wrapper, 'input[aria-label="Trial budget"]').setValue('2')
  await settle()
  expect(must(wrapper, '[data-guide-target="budget"] .headline small').text()).toBe('Up to 2 trials')

  setLocale('zh-CN')
  await settle()
  expect(must(wrapper, '.study-form > header .eyebrow').text()).toBe('项目')
  expect(must(wrapper, '[data-guide-target="budget"] .headline small').text()).toBe('最多 2 次试验')
})

it('places submit actions inside the main column right after errors and confirmation without bypassing a pending confirmation', async () => {
  const wrapper = await mountForm(designInitial())
  const main = must(wrapper, '.config-main')
  const footer = must(wrapper, '.config-main .form-footer')
  expect(footer.classes()).toContain('is-continuous')
  expect(must(wrapper, '.form-footer').text()).toContain('启动研究')
  const context = must(wrapper, '.config-context')
  expect(
    (footer.element as Node).compareDocumentPosition(context.element as Node) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy()

  expect(button(footer, '启动研究').attributes('type')).toBe('submit')
  await wrapper.get('form').trigger('submit')
  await settle()
  const confirm = must(wrapper, '.config-main .start-confirm')
  expect(visible(confirm)).toBe(true)
  const footerInMain = must(main, '.form-footer')
  expect(
    (confirm.element as Node).compareDocumentPosition(footerInMain.element as Node) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy()
  expect(wrapper.emitted('submit')).toBeUndefined()

  // Submitting again through the still-visible footer must not bypass or duplicate the pending confirmation.
  await wrapper.get('form').trigger('submit')
  await settle()
  expect(wrapper.emitted('submit')).toBeUndefined()
  expect(wrapper.find('.start-confirm').exists()).toBe(true)
  expect(visible(must(wrapper, '.start-confirm'))).toBe(true)
  expect(command).not.toHaveBeenCalled()

  await wrapper.findAll('.steps .step')[2].trigger('click')
  await settle()
  expect(visible(must(wrapper, '[data-guide-target="budget"]'))).toBe(true)
  const singleFooter = must(wrapper, '.config-main .form-footer')
  expect(singleFooter.classes()).toContain('is-single')
  expect(visible(must(wrapper, '.start-confirm'))).toBe(true)
  expect(
    (must(wrapper, '.start-confirm').element as Node).compareDocumentPosition(singleFooter.element as Node) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy()
  await wrapper.get('form').trigger('submit')
  await settle()
  expect(wrapper.emitted('submit')).toBeUndefined()
  expect(visible(must(wrapper, '.start-confirm'))).toBe(true)

  await must(wrapper, '.start-confirm button.primary').trigger('click')
  await settle()
  expect(wrapper.emitted('submit')).toHaveLength(1)
  expect((wrapper.emitted('submit') as unknown[][])[0][0]).toMatchObject({ confirm_calls: true })

  const invalid = await mountForm({
    ...designInitial({ roles: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' } }),
    name: '',
  })
  await invalid.findAll('.steps .step')[1].trigger('click')
  await settle()
  await invalid.get('form').trigger('submit')
  await settle()
  const errors = must(invalid, '.config-main .banner.error.errors')
  const invalidFooter = must(invalid, '.config-main .form-footer')
  expect(visible(errors)).toBe(true)
  expect(visible(invalidFooter)).toBe(true)
  expect(invalidFooter.classes()).toContain('is-single')
  expect(
    (errors.element as Node).compareDocumentPosition(invalidFooter.element as Node) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy()
  expect(visible(button(invalidFooter, '启动研究'))).toBe(true)
  expect(invalid.emitted('submit')).toBeUndefined()
})

it('keeps narrow step bars on their own full-width row with tools below and sticky submit in continuous mode', () => {
  const source = jobFormSource.replace(/\s+/g, '')
  expect(source).toMatch(/@media\(max-width:760px\)\{[\s\S]*?\.step-bar\{flex-direction:column/)
  expect(source).toMatch(/@media\(max-width:760px\)\{[\s\S]*?\.steps\{[^}]*width:100%/)
  expect(source).toMatch(/@media\(max-width:760px\)\{[\s\S]*?\.step-tools\{[^}]*width:100%/)
  expect(source).toMatch(/\.stepspan\{[^}]*word-break:keep-all/)
  expect(source).not.toContain('.stepspan{overflow-wrap:anywhere}')
  expect(source).toMatch(/\.form-footer\.is-continuous\{[^}]*position:sticky;[^}]*bottom:12px/)
  expect(source).toMatch(/\.form-footer\.is-single\{[^}]*position:static/)
  expect(source).toContain("@studio-reveal=\"revealTopic('research')\"")
  expect(source).toContain("@studio-reveal=\"revealTopic('roles')\"")
  expect(source).toContain("@studio-reveal=\"revealTopic('budget')\"")
})
