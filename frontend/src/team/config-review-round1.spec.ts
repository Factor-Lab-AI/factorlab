// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { enableAutoUnmount, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import Settings from '../Settings.vue'
import SettingsSource from '../Settings.vue?raw'
import RoleSettingsSource from './RoleSettings.vue?raw'
import { command, get } from '../api'
import { setLocale } from '../studio/i18n'
import { closeHelp } from '../studio/guide'
import * as i18nText from './i18n-text'
import type { Channel } from './settings-logic'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => {
  setLocale('zh-CN')
  closeHelp()
  vi.resetAllMocks()
  document.body.innerHTML = ''
})

const autoProfileNameEn = (i18nText as unknown as {
  autoProfileNameEn?: (channel: Channel, model: string, effort: string) => string
}).autoProfileNameEn
const channelDescriptionEn = (i18nText as unknown as {
  channelDescriptionEn?: (value: string) => string
}).channelDescriptionEn

const rev = (letter: string) => letter.repeat(64)

const channels = [
  {
    provider: 'CODEX',
    name: 'Codex',
    mode: 'cli',
    installed: true,
    auth: 'unknown',
    models: [{ id: 'gpt-6', efforts: ['high', 'low'] }],
    revision: rev('a'),
    description: 'Codex CLI 非交互只读调用（禁用 shell/MCP 工具）',
    agent: {
      command: 'codex',
      orca_id: 'codex',
      adapter: 'native',
      source: 'host',
      catalog: 'orca',
      supported: true,
      enabled: true,
      preferred: false,
      is_default: true,
      model: 'gpt-6',
      effort: 'high',
      stale: false,
      config_revision: 'cfg-1',
      calls_enabled: false,
    },
  },
  {
    provider: 'DEMO',
    name: 'DEMO',
    mode: 'compatible',
    installed: true,
    auth: 'unknown',
    models: [{ id: 'demo-large', efforts: ['high', 'low'] }],
    revision: rev('c'),
    description: '兼容服务 · 仅检查本机配置',
  },
  {
    provider: 'CUSTOM',
    name: 'Custom',
    mode: 'command',
    installed: true,
    auth: 'unknown',
    models: [{ id: 'qwen', efforts: [] }],
    revision: rev('d'),
    description: '自定义描述 · 保持原文',
  },
]
const profiles = [
  {
    id: 'abcdefghijklmnop',
    name: 'Friendly',
    model: 'qwen',
    mode: 'compatible',
    provider: 'DEMO',
    effort: 'high',
  },
  {
    id: 'zzzzzzzzzzzzzzzz',
    name: '我的智能体默认模型',
    model: 'gpt-6',
    mode: 'cli',
    provider: 'CODEX',
    effort: 'high',
    revision: rev('a'),
  },
]

async function settle() {
  await flushPromises()
  await flushPromises()
  await flushPromises()
}

function spyScroll() {
  const calls: Array<{ id: string; target: string; block: unknown }> = []
  const original = HTMLElement.prototype.scrollIntoView
  HTMLElement.prototype.scrollIntoView = function (this: HTMLElement, arg?: unknown) {
    calls.push({
      id: this.id,
      target: this.getAttribute('data-guide-target') ?? '',
      block: typeof arg === 'object' && arg ? (arg as { block?: unknown }).block : arg,
    })
  }
  return {
    calls,
    restore() {
      if (original) HTMLElement.prototype.scrollIntoView = original
      else delete (HTMLElement.prototype as unknown as Record<string, unknown>).scrollIntoView
    },
  }
}

async function open(attach = false): Promise<VueWrapper> {
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return channels as never
    if (path === '/api/studio/profiles') return profiles as never
    if (path === '/api/studio/team') return {} as never
    if (path === '/api/studio/teams') return [] as never
    if (path === '/api/studio/templates') return [] as never
    return [] as never
  })
  vi.mocked(command).mockResolvedValue({ ok: true, id: 'profile0000001' })
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  })
  const wrapper = mount(Settings, {
    attachTo: attach ? document.body : undefined,
    global: {
      plugins: [[VueQueryPlugin, { queryClient: client }]],
      stubs: { RouterLink: true },
    },
  })
  await settle()
  return wrapper
}

const sectionIds = ['agents', 'roles', 'models', 'templates', 'handoff', 'history']

function display(wrapper: VueWrapper, key: string): string {
  return (wrapper.get('#settings-' + key).element as HTMLElement).style.display
}

async function clickButton(scope: { findAll: VueWrapper['findAll'] }, text: string) {
  const button = scope.findAll('button').find((item) => item.text().trim() === text)
  expect(button, `button ${text} should exist`).toBeDefined()
  await button!.trigger('click')
  await settle()
}

it('keeps the full expanded view by default and switches tabs to a single section with show-all restore', async () => {
  const scroll = spyScroll()
  try {
    const wrapper = await open(true)
    for (const key of sectionIds) expect(display(wrapper, key)).not.toBe('none')
    const all = wrapper.get('[data-all-sections]')
    expect(all.classes()).toContain('active')
    expect(all.attributes('aria-pressed')).toBe('true')
    expect(
      wrapper.get('[data-settings-nav]').findAll('button[data-section]').map((b) => b.attributes('data-section')),
    ).toEqual(sectionIds)

    await wrapper.get('[data-settings-nav] button[data-section="roles"]').trigger('click')
    await settle()
    expect(display(wrapper, 'roles')).not.toBe('none')
    for (const key of sectionIds.filter((item) => item !== 'roles')) {
      expect(display(wrapper, key)).toBe('none')
    }
    for (const key of sectionIds) expect(wrapper.find('#settings-' + key).exists()).toBe(true)
    expect(wrapper.get('button[data-section="roles"]').attributes('aria-current')).toBe('true')
    expect(wrapper.get('[data-all-sections]').attributes('aria-pressed')).toBe('false')
    expect(wrapper.find('.config-context [data-quick-guide="roles"]').exists()).toBe(true)
    expect(scroll.calls.some((call) => call.id === 'settings-roles')).toBe(true)

    await wrapper.get('[data-all-sections]').trigger('click')
    await settle()
    for (const key of sectionIds) expect(display(wrapper, key)).not.toBe('none')
    expect(wrapper.get('[data-all-sections]').attributes('aria-pressed')).toBe('true')
    expect(wrapper.get('[data-all-sections]').classes()).toContain('active')
    expect(wrapper.find('.config-context [data-quick-guide="roles"]').exists()).toBe(true)
  } finally {
    scroll.restore()
  }
})

it('keeps mounted forms, drafts and pending confirmations across section switches without implicit commands', async () => {
  const wrapper = await open()
  const input = wrapper.get('form').findAll('input')[0]
  await input.setValue('保留草稿')
  const inputElement = input.element as HTMLInputElement
  const callsBefore = vi.mocked(command).mock.calls.length
  const entry = () => wrapper.findAll('.profile-entry')[0]
  const confirmGroup = () => wrapper.find('.profile-entry [role="group"][aria-label="确认试调"]')

  await clickButton(entry(), '试调')
  expect(confirmGroup().exists()).toBe(true)
  await wrapper.get('button[data-section="roles"]').trigger('click')
  await settle()
  await wrapper.get('button[data-section="models"]').trigger('click')
  await settle()
  expect(confirmGroup().exists()).toBe(true)
  expect(vi.mocked(command).mock.calls.length).toBe(callsBefore)
  await clickButton(confirmGroup(), '取消')
  expect(confirmGroup().exists()).toBe(false)
  expect(vi.mocked(command).mock.calls.length).toBe(callsBefore)

  await clickButton(entry(), '试调')
  await wrapper.get('button[data-section="handoff"]').trigger('click')
  await settle()
  expect(display(wrapper, 'handoff')).not.toBe('none')
  expect(wrapper.get('form').findAll('input')[0].element).toBe(inputElement)
  expect(inputElement.value).toBe('保留草稿')
  await wrapper.get('button[data-section="models"]').trigger('click')
  await settle()
  expect(confirmGroup().exists()).toBe(true)
  await clickButton(confirmGroup(), '确认试调')
  expect(vi.mocked(command)).toHaveBeenCalledWith('team', 'test', { profile_id: 'abcdefghijklmnop' })
  expect(vi.mocked(command).mock.calls.length).toBe(callsBefore + 1)
  expect(wrapper.get('form').findAll('input')[0].element).toBe(inputElement)
  expect(inputElement.value).toBe('保留草稿')
})

it('reveals a hidden section on studio-reveal without overriding native scrollIntoView', async () => {
  const scroll = spyScroll()
  try {
    const wrapper = await open(true)
    await wrapper.get('button[data-section="roles"]').trigger('click')
    await settle()
    const agents = wrapper.get('#settings-agents').element as HTMLElement
    expect(Object.prototype.hasOwnProperty.call(agents, 'scrollIntoView')).toBe(false)
    scroll.calls.length = 0
    agents.dispatchEvent(new Event('studio-reveal'))
    await nextTick()
    await settle()
    expect(display(wrapper, 'agents')).not.toBe('none')
    expect(display(wrapper, 'roles')).toBe('none')
    expect(wrapper.get('button[data-section="agents"]').attributes('aria-current')).toBe('true')
    expect(wrapper.find('.config-context [data-quick-guide="agents"]').exists()).toBe(true)
    // The shared help system scrolls and focuses after nextTick on the now-visible target.
    agents.scrollIntoView({ block: 'center' })
    const firstControl = agents.querySelector<HTMLElement>(
      'input:not(:disabled),select:not(:disabled),textarea,button',
    )
    expect(firstControl).not.toBeNull()
    firstControl!.focus({ preventScroll: true })
    expect(agents.contains(document.activeElement)).toBe(true)
    expect(scroll.calls.some((call) => call.id === 'settings-agents')).toBe(true)

    // In the expanded view the same event only switches the active topic (quick guide).
    await wrapper.get('[data-all-sections]').trigger('click')
    await settle()
    const roles = wrapper.get('#settings-roles').element as HTMLElement
    roles.dispatchEvent(new Event('studio-reveal'))
    await nextTick()
    await settle()
    for (const key of sectionIds) expect(display(wrapper, key)).not.toBe('none')
    expect(wrapper.find('.config-context [data-quick-guide="roles"]').exists()).toBe(true)
    expect(wrapper.get('button[data-section="roles"]').attributes('aria-current')).toBeUndefined()
  } finally {
    scroll.restore()
  }
})

it('translates eyebrows, built-in channel descriptions and code placeholders in English without touching custom values', async () => {
  const wrapper = await open()
  const text = wrapper.text()
  expect(text).toContain('智能体与通道')
  expect(text).toContain('模型版本')
  expect(text).not.toContain('AGENTS & CHANNELS')
  expect(text).not.toContain('RESEARCH TEAM')
  expect(text).toContain('兼容服务 · 仅检查本机配置')
  expect(text).toContain('FACTORLAB_<别名>_BASE_URL')
  expect(text).toContain('FACTORLAB_<别名>_API_KEY')

  const creator = wrapper.get('.profile-creator')
  await creator.get('select[aria-label="渠道模型通道"]').setValue('CODEX')
  await creator.get('select[aria-label="渠道模型"]').setValue('gpt-6')
  await settle()
  expect(creator.text()).toContain('我的智能体默认模型')

  setLocale('en')
  await settle()
  const en = wrapper.text()
  for (const marker of [
    'RESEARCH TEAM',
    '01 · AGENTS & CHANNELS',
    '02 · ROLES & TEAM',
    '03 · MODEL VERSIONS',
    '04 · TEMPLATES',
    '05 · HANDOFF',
    '06 · HISTORY',
    'MODEL CENTER',
    'TEAM ORCHESTRATION',
    'AGENTS',
  ]) {
    expect(en).toContain(marker)
  }
  expect(en).toContain('Compatible service · checks local configuration only')
  expect(en).not.toContain('兼容服务 · 仅检查本机配置')
  expect(en).toContain('自定义描述 · 保持原文')
  expect(en).toContain('FACTORLAB_<ALIAS>_BASE_URL')
  expect(en).toContain('FACTORLAB_<ALIAS>_API_KEY')
  expect(en).not.toContain('<别名>')
  expect(creator.text()).toContain('我的智能体默认模型')
  expect(creator.text()).not.toContain('我的Agent default模型')

  await wrapper.get('button[aria-label="Expand Codex"]').trigger('click')
  await settle()
  const detail = wrapper.get('#agent-detail-CODEX')
  expect(detail.text()).toContain('Codex CLI non-interactive read-only calls (shell/MCP tools disabled)')
  expect(detail.text()).not.toContain('Codex CLI 非交互只读调用')
  setLocale('zh-CN')
  await settle()
  expect(wrapper.text()).toContain('Codex CLI 非交互只读调用（禁用 shell/MCP 工具）')
  expect(wrapper.text()).toContain('我的智能体默认模型')
})

it('switches to the model section for agent carry-over and role links without implicit commands', async () => {
  const scroll = spyScroll()
  try {
    const wrapper = await open()
    const callsBefore = vi.mocked(command).mock.calls.length
    await wrapper.get('button[data-section="agents"]').trigger('click')
    await settle()
    scroll.calls.length = 0
    await wrapper.get('button[aria-label="展开 Codex"]').trigger('click')
    await settle()
    await wrapper.get('button[aria-label="带入快速创建 Codex"]').trigger('click')
    await settle()
    expect(display(wrapper, 'models')).not.toBe('none')
    expect(display(wrapper, 'agents')).toBe('none')
    expect(wrapper.get('button[data-section="models"]').attributes('aria-current')).toBe('true')
    expect(wrapper.find('.config-context [data-quick-guide="models"]').exists()).toBe(true)
    const creator = wrapper.get('.profile-creator')
    expect((creator.get('select[aria-label="渠道模型通道"]').element as HTMLSelectElement).value).toBe('CODEX')
    expect((creator.get('select[aria-label="渠道模型"]').element as HTMLSelectElement).value).toBe('gpt-6')
    expect((creator.get('select[aria-label="渠道模型强度"]').element as HTMLSelectElement).value).toBe('high')
    expect(scroll.calls.some((call) => call.id === 'model-center')).toBe(true)
    expect(vi.mocked(command).mock.calls.length).toBe(callsBefore)

    await wrapper.get('button[data-section="roles"]').trigger('click')
    await settle()
    expect(display(wrapper, 'roles')).not.toBe('none')
    scroll.calls.length = 0
    const link = wrapper.get('.role-settings button.textlink')
    await link.trigger('click')
    await settle()
    expect(display(wrapper, 'models')).not.toBe('none')
    expect(display(wrapper, 'roles')).toBe('none')
    expect(scroll.calls.some((call) => call.id === 'model-center')).toBe(true)
    expect(vi.mocked(command).mock.calls.length).toBe(callsBefore)
    expect(wrapper.find('.config-context [data-quick-guide="models"]').exists()).toBe(true)
  } finally {
    scroll.restore()
  }
})

it('declares sticky section navigation, bar-aware scroll margins and a container-query role matrix', () => {
  expect(SettingsSource).toMatch(/\.settings-nav\{[^}]*position:\s*sticky/)
  expect(SettingsSource).toMatch(/\.settings-nav\{[^}]*top:\s*calc\(var\(--bar/)
  expect(SettingsSource).toMatch(/scroll-margin-top:\s*calc\(var\(--bar/)
  expect(SettingsSource).toContain('--settings-nav-h')
  expect(SettingsSource).toContain('@studio-reveal="revealSection(\'agents\')"')
  expect(SettingsSource).toContain('@studio-reveal="revealSection(\'roles\')"')
  expect(SettingsSource).toContain('@studio-reveal="revealSection(\'models\')"')
  expect(SettingsSource).toContain('@studio-reveal="revealSection(\'templates\')"')
  expect(SettingsSource).toContain('@studio-reveal="revealSection(\'handoff\')"')
  expect(SettingsSource).not.toContain('node.scrollIntoView=')
  expect(SettingsSource).not.toContain('scrollIntoView =')
  expect(RoleSettingsSource).toContain('container-type:inline-size')
  expect(RoleSettingsSource).toMatch(/@container\s*\(max-width:\s*780px\)/)
})

it('maps only known built-in descriptions and builds English auto profile names', () => {
  expect(channelDescriptionEn?.('兼容服务 · 仅检查本机配置')).toBe('Compatible service · checks local configuration only')
  expect(channelDescriptionEn?.('本机受信命令，经 stdin/stdout JSON 协议调用')).toContain('stdin/stdout')
  expect(channelDescriptionEn?.('使用宿主登记的受控执行入口。')).toContain('controlled execution adapter')
  expect(channelDescriptionEn?.('Codex CLI 非交互只读调用（禁用 shell/MCP 工具）')).toContain('Codex CLI non-interactive')
  expect(channelDescriptionEn?.('CodeBuddy CLI 非交互调用（禁用全部内置工具）')).toContain('CodeBuddy CLI non-interactive')
  expect(channelDescriptionEn?.('Cursor CLI 非交互问答模式（Ask）')).toContain('Cursor CLI')
  expect(channelDescriptionEn?.('可配置模型和分工，实际调用需宿主绑定受控适配。')).toContain('controlled adapter')
  expect(channelDescriptionEn?.('请先启用 Claude Code，再启用团队。')).toContain('Enable Claude Code')
  expect(channelDescriptionEn?.('兼容服务 · 仅检查本机配置（自定义）')).toBe('兼容服务 · 仅检查本机配置（自定义）')
  expect(channelDescriptionEn?.('本地 API')).toBe('本地 API')
  const codex = channels[0] as unknown as Channel
  expect(autoProfileNameEn?.(codex, '@agent-default', '')).toBe('Codex · Agent default')
  expect(autoProfileNameEn?.(codex, 'gpt-6', 'high')).toBe('Codex · gpt-6 · high')
  expect(autoProfileNameEn?.(codex, 'gpt-6', '')).toBe('Codex · gpt-6')
})
