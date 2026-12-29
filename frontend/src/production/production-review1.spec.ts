// @vitest-environment jsdom
// @ts-expect-error node builtins are provided by the test runner
import { readFileSync } from 'node:fs'
// @ts-expect-error node builtins are provided by the test runner
import { fileURLToPath } from 'node:url'
// @ts-expect-error node builtins are provided by the test runner
import { dirname, join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { defineComponent, h } from 'vue'
import ProductionPage from './ProductionPage.vue'
import WorkspaceShell from '../studio/WorkspaceShell.vue'
import { get, command } from '../api'
import { CommandNotice } from '../command-notice'
import { closeHelp } from '../studio/guide'
import { setLocale } from '../studio/i18n'
import type { Preview, ProductionMeta } from './types'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn() }))
vi.mock('element-plus/es/components/pagination/style/css', () => ({}))
enableAutoUnmount(afterEach)

const A = 'a'.repeat(64)
const D = 'd'.repeat(64)
const E = 'e'.repeat(64)
const Y = 'f'.repeat(64)
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
const ALL_CHECKS = ['daily', 'events', 'manifest', 'window', 'script']
const specDir = dirname(fileURLToPath(import.meta.url))

function readOptional(name: string): string {
  try { return readFileSync(join(specDir, name), 'utf8') } catch { return '' }
}
function readSource(name: string): string {
  return name === 'Catalog.vue' ? readFileSync(join(specDir, '..', name), 'utf8') : readOptional(name)
}

function apiError(code: string, message = code) {
  return Object.assign(new Error(message), { code, status: 422 })
}
function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

function contextPreview(over: Partial<Preview> = {}): Preview {
  return {
    draft_id: 'ctx-draft', digest: '1'.repeat(64), name: 'prices', version: '1.0',
    release_sha256: A, parent: '', days: 60, symbols: 4, rows: 240, previous: null,
    sample: [{ sid: 'A', bar_end: '2025-01-06T16:00:00Z', close: 30.2 }],
    script: 'def build():\n    return "base"\n', previous_script: '', module: 'prices',
    files: [{ name: 'artifact.sqlite', sha256: '9'.repeat(64), bytes: 1024 }],
    checks: [...ALL_CHECKS], source: 'current', ...over,
  }
}
function draftPreview(over: Partial<Preview> = {}): Preview {
  return {
    draft_id: 'draft-1', digest: '2'.repeat(64), name: 'prices', version: '1.1',
    release_sha256: D, parent: A, days: 65, symbols: 4, rows: 260,
    previous: { days: 60, symbols: 4, rows: 240 },
    sample: [{ sid: 'A', bar_end: '2025-01-07T16:00:00Z', close: 31.2 }],
    script: 'def build():\n    return "next"\n', previous_script: 'def build():\n    return "base"\n',
    module: 'prices',
    files: [
      { name: 'artifact.sqlite', sha256: '3'.repeat(64), bytes: 4096 },
      { name: 'manifest.json', sha256: '4'.repeat(64), bytes: 128 },
    ],
    checks: [...ALL_CHECKS], source: 'current', ...over,
  }
}
function makeMeta(over: Partial<ProductionMeta> = {}): ProductionMeta {
  return {
    run_id: 'run-1',
    skill: { name: 'factorlab-data', sha256: 'b'.repeat(64) },
    calls_enabled: false, base: A, current: A, revision: 5,
    releases: [{ name: 'prices', kind: 'dataset', version: '1.1', release_sha256: D, tables: ['bars', 'sessions'], parent: A }],
    local: {
      provider: 'LOCAL_RECIPE', name: 'local', mode: 'local', installed: true, auth: 'ready',
      models: [{ id: 'local-fast', efforts: ['low', 'medium'] }, { id: 'local-review', efforts: ['medium', 'high'] }],
      revision: 'local-rev-1', description: 'offline rules',
    },
    ...over,
  }
}
const realChannels = [{
  provider: 'CODEX', name: 'Codex', mode: 'cli', installed: true, auth: 'unknown',
  revision: 'rev-codex', description: 'cli', models: [{ id: 'gpt-b', efforts: ['medium'] }],
  agent: {
    command: 'codex', orca_id: 'codex', adapter: 'native', source: 'path', catalog: 'orca',
    supported: true, enabled: true, preferred: false, is_default: true, model: 'gpt-b',
    effort: 'medium', stale: false, config_revision: 'cfg', calls_enabled: true,
  },
}]

let meta: ProductionMeta
let channels: unknown
let previews: Record<string, Preview | Error>

function installApi() {
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    if (path === '/api/studio/production') {
      if (meta instanceof Error) throw meta
      return meta as never
    }
    if (path === '/api/studio/preferences') return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
    if (path === '/api/studio/channels') return channels as never
    if (path.startsWith('/api/studio/production/')) {
      const sha = decodeURIComponent(path.slice('/api/studio/production/'.length))
      const value = previews[sha]
      if (!value) throw apiError('PRODUCTION_UNKNOWN')
      if (value instanceof Error) throw value
      return value as never
    }
    throw new Error('unexpected GET ' + path)
  })
  vi.mocked(command).mockReset().mockRejectedValue(new Error('unexpected command'))
}
beforeEach(() => {
  setLocale('zh-CN')
  closeHelp()
  meta = makeMeta()
  channels = realChannels
  previews = { [A]: contextPreview(), [D]: draftPreview({ draft_id: 'ctx-d', release_sha256: D, version: '1.1' }) }
  installApi()
})
afterEach(() => {
  closeHelp()
  setLocale('zh-CN')
})

async function settle() {
  await flushPromises()
  await new Promise(resolve => setTimeout(resolve, 15))
  await flushPromises()
  await flushPromises()
}
async function mountPage(path = `/data/produce?mode=new&release=${A}`, shell = false) {
  const Stub = defineComponent({ template: '<div data-stub></div>' })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/data/produce', component: ProductionPage },
      { path: '/data', component: Stub },
      { path: '/records', component: Stub },
      { path: '/', component: Stub },
    ],
  })
  await router.push(path)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const plugins = [router, [VueQueryPlugin, { queryClient: client }] as never]
  const wrapper = shell
    ? mount(WorkspaceShell, { props: { project: 'Demo', live: true }, slots: { default: () => h(RouterView) }, attachTo: document.body, global: { plugins } })
    : mount(ProductionPage, { attachTo: document.body, global: { plugins } })
  await settle()
  return { wrapper, router, client }
}
async function setInput(wrapper: Awaited<ReturnType<typeof mountPage>>['wrapper'], value: string) {
  await wrapper.get('#prompt').setValue(value)
  await flushPromises()
}
async function chooseSource(wrapper: Awaited<ReturnType<typeof mountPage>>['wrapper'], label: string) {
  const trigger = wrapper.get('.source-trigger')
  if (trigger.attributes('aria-expanded') !== 'true') await trigger.trigger('click')
  await flushPromises()
  const option = wrapper.findAll('.pick-panel .pick').find(item => item.text().includes(label))
  expect(option, 'source option ' + label).toBeTruthy()
  await option!.trigger('click')
  await flushPromises()
}
async function attachFiles(wrapper: Awaited<ReturnType<typeof mountPage>>['wrapper'], files: File[]) {
  const input = wrapper.get('input[type="file"]')
  Object.defineProperty(input.element, 'files', { value: files, configurable: true })
  await input.trigger('change')
  await flushPromises()
  await new Promise(resolve => setTimeout(resolve, 40))
  await settle()
}
function previewPayload(over: Record<string, unknown> = {}) {
  return { ok: true, status: 'ready', answer: 'PRODUCTION_READY', preview: draftPreview(), ...over }
}
async function readyDraft(wrapper: Awaited<ReturnType<typeof mountPage>>['wrapper'], draft = draftPreview()) {
  if (!wrapper.get('.source-trigger').text().includes('合成行情')) await chooseSource(wrapper, '合成行情')
  await setInput(wrapper, '生成草稿')
  vi.mocked(command).mockResolvedValueOnce(previewPayload({ preview: draft }))
  await wrapper.get('.send').trigger('click')
  await settle()
  expect(wrapper.find('.summary-card').exists()).toBe(true)
}

describe('R1 visual fidelity and layout contract', () => {
  it('renders the exact prototype motif SVG in the empty state for new and edit', async () => {
    const { wrapper } = await mountPage()
    const motif = wrapper.find('.motif')
    expect(motif.exists()).toBe(true)
    if (!motif.exists()) return
    expect(motif.attributes('aria-hidden')).toBe('true')
    const tape = motif.find('svg.tape')
    expect(tape.exists()).toBe(true)
    if (!tape.exists()) return
    expect(tape.attributes('viewBox')).toBe('0 0 408 100')
    expect(tape.findAll('defs linearGradient#dim').length).toBe(1)
    expect(tape.findAll('defs mask#fade').length).toBe(1)
    expect(tape.findAll('g[mask] g').length).toBe(36)
    const core = motif.find('svg.core')
    expect(core.exists()).toBe(true)
    if (!core.exists()) return
    expect(core.attributes('viewBox')).toBe('0 0 76 76')
    expect(core.findAll('linearGradient#coreline').length).toBe(1)
    expect(core.findAll('path').length).toBeGreaterThanOrEqual(6)

    const edit = await mountPage(`/data/produce?mode=edit&release=${A}`)
    expect(edit.wrapper.find('.welcome .motif svg.core').exists()).toBe(true)
  })

  it('encodes the approved Plan A layout rules in CSS (width, colors, centering, toolbar, mobile, scrolling)', () => {
    const css = [readOptional('production.css'), readOptional('ProductionPage.vue'), readOptional('ProductionMotif.vue'), readOptional('SuggestionChips.vue')].join('\n')
    const catalog = readSource('Catalog.vue')
    expect(css).toMatch(/\.production-page\s*\{[^}]*height:\s*calc\(100dvh - var\(--bar\) - 66px\)/s)
    expect(css).toMatch(/\.produce-head\s*\{[^}]*min-height:\s*66px/s)
    expect(css).toMatch(/\.produce-head h1\s*\{[^}]*font-size:\s*18px/s)
    expect(css).toMatch(/\.work-body\.empty\s*\{[^}]*justify-content:\s*center/s)
    expect(css).toMatch(/\.welcome h2\s*\{[^}]*color:\s*#f3f7ff/s)
    expect(css).toMatch(/\.welcome h2\s*\{[^}]*font-weight:\s*620/s)
    expect(css).toMatch(/\.composer-dock\s*\{[^}]*max-width:\s*760px/s)
    expect(css).toMatch(/\.stream\s*\{[^}]*max-width:\s*760px/s)
    expect(css).toMatch(/\.skill-chip\s*\{[^}]*margin-left:\s*auto/s)
    expect(css).toMatch(/\.suggestions\s*\{[^}]*justify-content:\s*center/s)
    expect(css).toMatch(/\.send\s*\{[^}]*border-radius:\s*50%/s)
    expect(css).toMatch(/\.tools\s*\{[^}]*flex-wrap:\s*nowrap/s)
    expect(css).not.toMatch(/\.send\s*\{[^}]*margin-left:\s*0\s*[;}]/s)
    expect(css).toMatch(/\.thread\s*\{[^}]*overflow:\s*auto/s)
    expect(css).toMatch(/\.conversation\s*\{[^}]*overflow:\s*hidden/s)
    expect(css).toMatch(/\.composer-dock\s*\{[^}]*flex:\s*none/s)
    expect(css).toMatch(/\.metrics\s*\{[^}]*grid-template-columns:\s*repeat\(3/s)
    expect(css).toMatch(/grid-template-columns:\s*1fr \.65fr 1\.12fr/)
    expect(css).toMatch(/\.summary-actions\s*\{[^}]*justify-content:\s*flex-end/s)
    expect(css).toMatch(/\.pick-panel\s*\{[^}]*position:\s*fixed/s)
    expect(css).toMatch(/\.motif\s*\{[^}]*width:\s*min\(412px,\s*96%\)/s)
    expect(css).toMatch(/\.motif\s*\{[^}]*height:\s*102px/s)
    expect(css).toMatch(/\.motif \.core\s*\{[^}]*width:\s*81px/s)
    expect(css).toMatch(/\.motif \.core\s*\{[^}]*height:\s*81px/s)
    expect(css).toMatch(/\.motif \.tape\s*\{[^}]*opacity:\s*\.58/s)
    expect(catalog).toMatch(/\.preview-top\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)\s+auto\s+auto/s)
    expect(catalog).toMatch(/\.create-action\s*\{[^}]*width:\s*40px/s)
    expect(catalog).toMatch(/\.edit-action\s*\{[^}]*color:\s*#6cebd7/s)
    expect(catalog).toMatch(/@media\s*\(max-width:\s*650px\)\s*\{[\s\S]*?\.field-search\s*\{[^}]*grid-column:\s*1\/-1[^}]*grid-row:\s*2/s)
    expect(catalog).toMatch(/@media\s*\(max-width:\s*650px\)\s*\{[\s\S]*?\.preview-actions\s*\{[^}]*grid-column:\s*2/s)
  })

  it('renders icon suggestions centered and keeps the edit context tied to real version, script and artifact counts', async () => {
    const { wrapper } = await mountPage()
    const chips = wrapper.findAll('.suggestions .hint-btn')
    expect(chips).toHaveLength(3)
    expect(chips.every(button => button.find('svg.lucide').exists())).toBe(true)
    expect(chips.map(button => button.find('svg').attributes('aria-hidden'))).toEqual(['true', 'true', 'true'])

    const edit = await mountPage(`/data/produce?mode=edit&release=${A}`)
    const context = edit.wrapper.findAll('.context-chips button')
    expect(context.map(button => button.attributes('aria-label'))).toEqual(['查看原始数据', '查看原始脚本', '查看原始产物'])
    expect(context.map(button => button.text())).toEqual(['prices · 1.0', 'prices.py', '1 个产物'])
    expect(context.every(button => button.find('svg.lucide').exists())).toBe(true)
  })

  it('marks Data center active in the shell while on the produce route', async () => {
    const Stub = defineComponent({ template: '<div data-stub></div>' })
    const router = createRouter({
      history: createMemoryHistory(),
      routes: ['/data/produce', '/data', '/', '/research', '/settings', '/books', '/records', '/help'].map(path => ({ path, component: Stub })),
    })
    await router.push(`/data/produce?mode=new&release=${A}`)
    const wrapper = mount(WorkspaceShell, {
      props: { project: 'Demo', live: true }, slots: { default: () => h(RouterView) },
      attachTo: document.body, global: { plugins: [router] },
    })
    await flushPromises()
    const dataLink = wrapper.get('.studio-nav a.nav-item[href="/data"]')
    expect(dataLink.classes()).toContain('router-link-active')
    expect(dataLink.attributes('aria-current')).toBe('page')
    expect(wrapper.find('.produce-head').exists()).toBe(false)
  })

  it('positions picker panels inside the viewport rather than clipping them', async () => {
    const { wrapper } = await mountPage()
    const trigger = wrapper.get('.source-trigger')
    vi.spyOn(trigger.element, 'getBoundingClientRect').mockReturnValue(new DOMRect(100, 720, 160, 30))
    await trigger.trigger('click')
    await flushPromises()
    let panel = wrapper.get('.pick-panel')
    const style = (panel.element as HTMLElement).style
    expect(style.position).toBe('fixed')
    const top = parseFloat(style.top)
    const height = parseFloat(style.maxHeight)
    const left = parseFloat(style.left)
    const width = parseFloat(style.width)
    expect(top).toBeGreaterThanOrEqual(10)
    expect(top + height).toBeLessThanOrEqual(720)
    expect(left).toBeGreaterThanOrEqual(10)
    expect(left + width).toBeLessThanOrEqual(1024 - 10)
    await wrapper.get('.composer').trigger('keydown', { key: 'Escape' })
    await flushPromises()

    vi.spyOn(trigger.element, 'getBoundingClientRect').mockReturnValue(new DOMRect(700, 40, 160, 30))
    await trigger.trigger('click')
    await flushPromises()
    panel = wrapper.get('.pick-panel')
    const panelStyle = (panel.element as HTMLElement).style
    const lower = parseFloat(panelStyle.top)
    const left2 = parseFloat(panelStyle.left)
    expect(lower).toBeGreaterThanOrEqual(70)
    expect(lower + parseFloat(panelStyle.maxHeight)).toBeLessThanOrEqual(768 - 10)
    expect(left2 + parseFloat(panelStyle.width)).toBeLessThanOrEqual(1024 - 10)
  })

})

describe('R1 ready/clarify/unknown semantics', () => {
  it('localizes PRODUCTION_READY into a natural change summary without showing the code', async () => {
    const { wrapper } = await mountPage()
    await readyDraft(wrapper)
    const answer = wrapper.get('.answer').text()
    expect(answer).not.toContain('PRODUCTION_READY')
    expect(answer).toContain('1.0 → 1.1')
    expect(answer).toContain('交易日 60 → 65')
    expect(answer).toContain('240 → 260')
    expect(answer).toContain('原版本保持不变')
    expect(wrapper.get('.summary-card').text()).not.toContain('PRODUCTION_READY')

    setLocale('en')
    await flushPromises()
    const english = wrapper.get('.answer').text()
    expect(english).not.toContain('PRODUCTION_READY')
    expect(english).toContain('sessions 60 → 65')
    expect(english).toContain('market rows 240 → 260')
    expect(english).toContain('original version stays unchanged')
  })

  it('renders fresh previews naturally without previous-version comparisons', async () => {
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '新版本')
    vi.mocked(command).mockResolvedValueOnce(previewPayload({ preview: draftPreview({ previous: null, version: '1.1' }) }))
    await wrapper.get('.send').trigger('click')
    await settle()
    const answer = wrapper.get('.answer').text()
    expect(answer).not.toContain('PRODUCTION_READY')
    expect(answer).toContain('65 个交易日')
    expect(answer).toContain('260 行行情')
    expect(answer).not.toContain('0 →')
  })

  it('never shows passed/success wording for clarification replies', async () => {
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '澄清一轮')
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'clarify', answer: '请说明需要补齐的交易日数量。' })
    await wrapper.get('.send').trigger('click')
    await settle()
    const answer = wrapper.get('.answer').text()
    expect(answer).toContain('请说明需要补齐的交易日数量。')
    expect(answer).not.toContain('通过')
    expect(answer).not.toContain('Passed')
    expect(wrapper.find('.summary-card').exists()).toBe(false)
    expect(wrapper.find('.preview-status').exists()).toBe(false)

    await setInput(wrapper, '澄清二轮')
    vi.mocked(command).mockResolvedValueOnce({ ok: true, status: 'clarify', answer: 'PRODUCTION_READY' })
    await wrapper.get('.send').trigger('click')
    await settle()
    const last = wrapper.findAll('.answer').at(-1)!.text()
    expect(last).not.toContain('PRODUCTION_READY')
    expect(last).not.toContain('通过')
    expect(last).not.toContain('Passed')
    expect(last.length).toBeGreaterThan(4)
  })

  it('treats PRODUCTION_UNKNOWN as an unconfirmed outcome with record-check guidance', async () => {
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '未知结果')
    vi.mocked(command).mockRejectedValueOnce(apiError('PRODUCTION_UNKNOWN'))
    await wrapper.get('.send').trigger('click')
    await settle()
    const alert = wrapper.find('.page-alert')
    expect(alert.exists()).toBe(true)
    if (!alert.exists()) return
    expect(alert.text()).toContain('调用结果尚未确认')
    expect(alert.text()).toContain('核对操作记录')
    expect(alert.text()).toContain('不要重复提交')
    expect(alert.find('a[href="/records"]').exists()).toBe(true)
    expect(alert.find('a[href="/data"]').exists()).toBe(true)
    expect(wrapper.findAll('.answer.warning').at(-1)!.text()).toContain('调用结果尚未确认')
    expect((wrapper.get('#prompt').element as HTMLTextAreaElement).value).toBe('未知结果')
    expect(vi.mocked(command).mock.calls.filter(([, action]) => action === 'generate')).toHaveLength(1)
  })

  it('uses separate copy for an unknown selected release and never shows PRODUCTION_UNKNOWN for it', async () => {
    const first = await mountPage(`/data/produce?mode=edit&release=${Y}`)
    const alert = first.wrapper.get('[role="alert"]').text()
    expect(alert).toContain('所选行情版本不在当前运行或已失效')
    expect(alert).not.toContain('PRODUCTION_UNKNOWN')
    expect(vi.mocked(get).mock.calls.some(([path]) => path.includes(Y))).toBe(false)

    previews = { [A]: apiError('PRODUCTION_UNKNOWN') }
    installApi()
    const second = await mountPage()
    const secondAlert = second.wrapper.get('[role="alert"]').text()
    expect(secondAlert).toContain('所选行情版本不在当前运行或已失效')
    expect(secondAlert).not.toContain('PRODUCTION_UNKNOWN')
  })

  it('localizes PRODUCTION_SKILL_UNAVAILABLE and blocks the page', async () => {
    meta = apiError('PRODUCTION_SKILL_UNAVAILABLE') as never
    const { wrapper } = await mountPage()
    const text = wrapper.get('[role="alert"]').text()
    expect(text).toContain('数据生成 Skill 不可用')
    expect(text).toContain('摘要校验失败')
    expect(text).toContain('PRODUCTION_SKILL_UNAVAILABLE')
    expect(wrapper.find('.composer').exists()).toBe(false)
  })
})

describe('R1 confirmation scope and original reconstruction distinction', () => {
  it('labels prior recipe as controlled settings/counts only and current data as fields/counts only', async () => {
    meta = makeMeta({ calls_enabled: true })
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, 'prices · 1.0')
    await setInput(wrapper, '第一轮历史原文秘密')
    const first = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(first.promise)
    await wrapper.get('.send').trigger('click')
    await flushPromises()
    await settle()
    first.resolve(previewPayload())
    await settle()
    expect(wrapper.find('.summary-card').exists()).toBe(true)

    await setInput(wrapper, '第二轮本轮文本')
    await wrapper.get('[data-scope-toggle]').trigger('click')
    await flushPromises()
    const text = wrapper.get('.confirm-scope').text()
    expect(text).toContain('第二轮本轮文本')
    expect(text).not.toContain('第一轮历史原文秘密')
    expect(text).toContain('上次受控配方')
    expect(text).toContain('仅设置与计数')
    expect(text).toContain('不含样例或历史原文')
    expect(text).toContain('prices 1.1')
    expect(text).toContain('当前行情仅提供字段与计数')
    expect(text).not.toContain('30.2')
    expect(text).not.toContain('31.2')
    setLocale('en')
    await flushPromises()
    const english = wrapper.get('.confirm-scope').text()
    expect(english).toContain('Previous controlled recipe')
    expect(english).toContain('settings and counts only')
    expect(english).toContain('current market data')
    await wrapper.get('[data-scope-toggle]').trigger('click')
    expect(command).toHaveBeenCalledTimes(1)
  })

  it('distinguishes the original reconstruction illustration from a generated saved version script', async () => {
    const base = await mountPage(`/data/produce?mode=edit&release=${A}`)
    await base.wrapper.get('button[aria-label="查看原始脚本"]').trigger('click')
    await flushPromises()
    let dialog = base.wrapper.get('[role="dialog"]')
    expect(dialog.text()).toContain('原版重建示意（只读）')
    expect(dialog.text()).toContain('示意')
    expect(dialog.text()).not.toContain('已生成版本脚本（只读）')
    expect(dialog.text()).not.toContain('生成脚本')
    await base.wrapper.get('.modal-close').trigger('click')
    await flushPromises()

    const saved = await mountPage(`/data/produce?mode=edit&release=${D}`)
    await saved.wrapper.get('button[aria-label="查看原始脚本"]').trigger('click')
    await flushPromises()
    dialog = saved.wrapper.get('[role="dialog"]')
    expect(dialog.text()).toContain('已生成版本脚本（只读）')
    expect(dialog.text()).not.toContain('原版重建示意（只读）')
    await saved.wrapper.get('.modal-close').trigger('click')
  })

  it('removes the external scope only when an offline model is explicitly selected', async () => {
    meta = makeMeta({ calls_enabled: true })
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '确认中改模型')
    await wrapper.get('[data-scope-toggle]').trigger('click')
    await flushPromises()
    expect(wrapper.find('.confirm-scope').exists()).toBe(true)
    const model = wrapper.get('.model-trigger')
    ;(model.element as HTMLElement).click()
    await flushPromises()
    await wrapper.get('[data-provider="LOCAL_RECIPE"]').trigger('click')
    expect(wrapper.find('.confirm-scope').exists()).toBe(true)
    const local = wrapper.findAll('.pick-panel .pick').find(b => b.text().includes('local-review'))!
    local.element.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await flushPromises()
    expect(wrapper.find('.confirm-scope').exists()).toBe(false)
    expect(wrapper.get('.model-trigger').text()).toContain('local-review')
    expect(command).not.toHaveBeenCalled()
  })
})

describe('R1 prior reset, draft editing, async attachments and command keys', () => {
  it('keeps prior on same-source follow-up but forbids saving the old draft after editing the new request', async () => {
    const { wrapper } = await mountPage()
    await readyDraft(wrapper, draftPreview({ draft_id: 'd1' }))
    await setInput(wrapper, '新需求追问')
    expect(wrapper.find('.summary-card').exists()).toBe(false)
    expect(wrapper.find('.old-draft').exists()).toBe(true)
    expect(wrapper.find('.draft-link').exists()).toBe(false)
    expect(wrapper.find('.summary-actions').exists()).toBe(false)
    const pending = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(pending.promise)
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(vi.mocked(command).mock.calls.at(-1)![2]).toMatchObject({ prior: 'd1', message: '新需求追问' })
    pending.resolve({ ok: true, status: 'clarify', answer: '请继续补充。' })
    await settle()
  })

  it('clears prior when the source changes or attachments change', async () => {
    const { wrapper } = await mountPage()
    await readyDraft(wrapper, draftPreview({ draft_id: 'd1' }))
    await chooseSource(wrapper, '示例 CSV')
    expect(wrapper.find('.summary-card').exists()).toBe(false)
    await setInput(wrapper, '换源后的新一轮')
    const second = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(second.promise)
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(vi.mocked(command).mock.calls.at(-1)![2]).toMatchObject({ source: 'example', prior: '' })
    second.resolve(previewPayload({ preview: draftPreview({ draft_id: 'd2' }) }))
    await settle()
    expect(wrapper.find('.summary-card').exists()).toBe(true)

    await attachFiles(wrapper, [new File(['sid\nA\n'], 'bars.csv')])
    expect(wrapper.find('.summary-card').exists()).toBe(false)
    expect(wrapper.get('.source-trigger').text()).toContain('本地文件')
    await setInput(wrapper, '附件变化后的另一轮')
    const third = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(third.promise)
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(vi.mocked(command).mock.calls.at(-1)![2]).toMatchObject({ source: 'csv', prior: '' })
    third.resolve(previewPayload({ preview: draftPreview({ draft_id: 'd3' }) }))
    await settle()
    expect(wrapper.find('.summary-card').exists()).toBe(true)

    await attachFiles(wrapper, [new File(['open_at\n2025-01-06\n'], 'sessions.csv')])
    await setInput(wrapper, '追加附件后的新一轮')
    const fourth = deferred<unknown>()
    vi.mocked(command).mockReturnValueOnce(fourth.promise)
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(vi.mocked(command).mock.calls.at(-1)![2]).toMatchObject({ prior: '' })
    fourth.resolve({ ok: true, status: 'clarify', answer: '请继续。' })
    await settle()
  })

  it('ignores late file reads after route reinitialization or source changes and preserves newly typed input', async () => {
    const first = await mountPage()
    const slow = deferred<string>()
    const file = new File(['x'], 'bars.csv')
    Object.defineProperty(file, 'text', { value: () => slow.promise })
    Object.defineProperty(file, 'arrayBuffer', { value: () => slow.promise.then(text => new TextEncoder().encode(text).buffer) })
    const input = first.wrapper.get('input[type="file"]')
    Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
    await input.trigger('change')
    await flushPromises()
    await setInput(first.wrapper, '读取期间的新输入')
    slow.resolve('sid\nA\n')
    await settle()
    expect(first.wrapper.findAll('.file-chip')).toHaveLength(1)
    expect((first.wrapper.get('#prompt').element as HTMLTextAreaElement).value).toBe('读取期间的新输入')

    const second = await mountPage()
    const slowRoute = deferred<string>()
    const routeFile = new File(['x'], 'bars.csv')
    Object.defineProperty(routeFile, 'text', { value: () => slowRoute.promise })
    Object.defineProperty(routeFile, 'arrayBuffer', { value: () => slowRoute.promise.then(text => new TextEncoder().encode(text).buffer) })
    const input2 = second.wrapper.get('input[type="file"]')
    Object.defineProperty(input2.element, 'files', { value: [routeFile], configurable: true })
    await input2.trigger('change')
    await flushPromises()
    await second.router.replace(`/data/produce?mode=edit&release=${A}`)
    await settle()
    slowRoute.resolve('sid\nA\n')
    await settle()
    expect(second.wrapper.get('h1').text()).toBe('AI 修改')
    expect(second.wrapper.findAll('.file-chip')).toHaveLength(0)
    expect(second.wrapper.get('.source-trigger').text()).toContain('prices · 1.0')

    const third = await mountPage()
    const slowSource = deferred<string>()
    const sourceFile = new File(['x'], 'bars.csv')
    Object.defineProperty(sourceFile, 'text', { value: () => slowSource.promise })
    Object.defineProperty(sourceFile, 'arrayBuffer', { value: () => slowSource.promise.then(text => new TextEncoder().encode(text).buffer) })
    const input3 = third.wrapper.get('input[type="file"]')
    Object.defineProperty(input3.element, 'files', { value: [sourceFile], configurable: true })
    await input3.trigger('change')
    await flushPromises()
    await chooseSource(third.wrapper, '合成行情')
    slowSource.resolve('sid\nA\n')
    await settle()
    expect(third.wrapper.findAll('.file-chip')).toHaveLength(0)
    expect(third.wrapper.get('.source-trigger').text()).toContain('合成行情')
  })

  it('rejects invalid UTF-8 files instead of accepting replacement characters as identifiers', async () => {
    const { wrapper } = await mountPage()
    const invalid = new File([new Uint8Array([0x73, 0x69, 0x64, 0x0a, 0xff, 0xfe])], 'bars.csv')
    await attachFiles(wrapper, [invalid])
    expect(wrapper.findAll('.file-chip')).toHaveLength(0)
    const errorBox = wrapper.find('.attachment-errors')
    expect(errorBox.exists()).toBe(true)
    if (!errorBox.exists()) return
    const errors = errorBox.text()
    expect(errors).toContain('bars.csv')
    expect(errors).toContain('UTF-8')
    expect(wrapper.get('.source-trigger').text()).toContain('从零新建')
  })

  it('uses the actual command key reported by api.command as the stop/cancel target', async () => {
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '真实命令键')
    const pending = deferred<unknown>()
    vi.mocked(command).mockImplementation(async (...args: unknown[]) => {
      const onCommandId = args[4]
      if (typeof onCommandId === 'function') (onCommandId as (id: string) => void)('actual-reused-key-42')
      if (args[1] === 'generate') return pending.promise
      return { ok: true, status: 'cancelled' }
    })
    await wrapper.get('.send').trigger('click')
    await settle()
    expect(typeof vi.mocked(command).mock.calls[0][4]).toBe('function')
    await wrapper.get('.send.stop').trigger('click')
    await settle()
    const cancel = vi.mocked(command).mock.calls.find(([, action]) => action === 'cancel')!
    expect(cancel[2]).toEqual({ run_id: 'run-1', target: 'actual-reused-key-42' })
    expect(cancel[2]).not.toEqual({ run_id: 'run-1', target: vi.mocked(command).mock.calls[0][3] })
    pending.resolve(previewPayload())
    await settle()
    expect(wrapper.find('.summary-card').exists()).toBe(false)
  })

  it('keeps help and locale switches from losing typed input and selected source', async () => {
    const { wrapper } = await mountPage(`/data/produce?mode=new&release=${A}`, true)
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '帮助前输入')
    await wrapper.get('.page-help').trigger('click')
    await flushPromises()
    expect(wrapper.find('dialog [data-doc-article="produce"]').exists()).toBe(true)
    closeHelp()
    await flushPromises()
    setLocale('en')
    await flushPromises()
    expect((wrapper.get('#prompt').element as HTMLTextAreaElement).value).toBe('帮助前输入')
    expect(wrapper.get('.source-trigger').text()).toContain('Sample market data')
    expect(wrapper.get('h1').text()).toBe('New market data')
    expect(wrapper.find('.suggestions .hint-btn svg').exists()).toBe(true)
    expect(command).not.toHaveBeenCalled()
  })
})

describe('R1 closing-price visibility warning', () => {
  const ZH = '收盘信号时点没有可用的当日收盘价。依赖当日收盘价的研究可能无法训练。L1 数据仍可保存。'

  it('shows NO_CLOSE_AT_SIGNAL as a localized non-blocking warning in reply card, preview checks and save confirmation', async () => {
    const { wrapper, router } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '延后可知时间')
    vi.mocked(command).mockResolvedValueOnce(previewPayload({
      preview: draftPreview({ draft_id: 'warned', warnings: ['NO_CLOSE_AT_SIGNAL'] }),
    }))
    await wrapper.get('.send').trigger('click')
    await settle()
    const card = wrapper.get('.summary-card')
    expect(card.find('.preview-warning').exists()).toBe(true)
    expect(card.get('.preview-warning').text()).toContain('收盘信号时点没有可用的当日收盘价')
    expect(card.get('.preview-warning').text()).toContain('L1 数据仍可保存')
    expect(card.text()).not.toContain('NO_CLOSE_AT_SIGNAL')
    expect(card.text()).not.toContain('研究通过')
    expect(card.text()).not.toContain('完整研究')
    expect(card.find('.preview-status').text()).toBe('校验通过')

    await card.get('.summary-actions .btn').trigger('click')
    await flushPromises()
    let dialog = wrapper.get('[role="dialog"]')
    expect(dialog.find('.production-preview > .preview-warning').exists()).toBe(true)
    expect(dialog.get('.production-preview > .preview-warning').text()).toContain('收盘信号时点没有可用的当日收盘价')
    await dialog.get('.review-tab:nth-child(4)').trigger('click')
    await flushPromises()
    const checkWarning = dialog.find('.check-warnings .preview-warning')
    expect(checkWarning.exists()).toBe(true)
    if (checkWarning.exists()) expect(checkWarning.text()).toContain('L1 数据仍可保存')
    await wrapper.get('.popup footer .btn').trigger('click')
    await flushPromises()

    await card.get('.summary-actions .btn.primary').trigger('click')
    await flushPromises()
    dialog = wrapper.get('[role="dialog"]')
    const saveWarning = dialog.find('.save-warning')
    expect(saveWarning.exists()).toBe(true)
    if (saveWarning.exists()) {
      expect(saveWarning.text()).toContain('收盘信号时点没有可用的当日收盘价')
      expect(saveWarning.text()).toContain('L1 数据仍可保存')
    }
    const confirm = dialog.findAll('button').find(button => button.text().includes('确认保存'))!
    expect(confirm.attributes('disabled')).toBeUndefined()
    expect(router.currentRoute.value.path).toBe('/data/produce')
    await dialog.findAll('button').find(button => button.text() === '取消')!.trigger('click')
    await flushPromises()

    setLocale('en')
    await flushPromises()
    expect(wrapper.get('.summary-card .preview-warning').text()).toContain('No same-day closing price is available at the close signal time')
    expect(wrapper.get('.summary-card .preview-warning').text()).toContain('L1 data can still be saved')
    expect(wrapper.get('.summary-card .preview-warning').text()).not.toContain('NO_CLOSE_AT_SIGNAL')
  })

  it('keeps older previews without warnings free of warning banners and does not block saving', async () => {
    const { wrapper } = await mountPage()
    await readyDraft(wrapper)
    expect(wrapper.find('.preview-warning').exists()).toBe(false)
    await wrapper.get('.summary-actions .btn').trigger('click')
    await flushPromises()
    expect(wrapper.find('.production-preview > .preview-warning').exists()).toBe(false)
    await wrapper.get('.review-tab:nth-child(4)').trigger('click')
    await flushPromises()
    expect(wrapper.find('.check-warnings').exists()).toBe(false)
    await wrapper.get('.popup footer .btn').trigger('click')
    await flushPromises()
    await wrapper.get('.summary-actions .btn.primary').trigger('click')
    await flushPromises()
    expect(wrapper.find('.save-warning').exists()).toBe(false)
  })

  it('shows unknown future warnings as safe plain codes without blocking', async () => {
    const { wrapper } = await mountPage()
    await chooseSource(wrapper, '合成行情')
    await setInput(wrapper, '未来告警')
    vi.mocked(command).mockResolvedValueOnce(previewPayload({
      preview: draftPreview({ warnings: ['FUTURE_WARNING', 'NO_CLOSE_AT_SIGNAL', 'NO_CLOSE_AT_SIGNAL'] }),
    }))
    await wrapper.get('.send').trigger('click')
    await settle()
    const warning = wrapper.find('.summary-card .preview-warning')
    expect(warning.exists()).toBe(true)
    if (!warning.exists()) return
    expect(warning.text()).toContain('FUTURE_WARNING')
    expect(warning.text().split('收盘信号时点').length - 1).toBe(1)
    expect(warning.find('script').exists()).toBe(false)
  })
})
