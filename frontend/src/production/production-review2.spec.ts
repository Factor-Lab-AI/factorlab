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
import Catalog from '../Catalog.vue'
import WorkspaceShell from '../studio/WorkspaceShell.vue'
import GuideButton from '../studio/GuideButton.vue'
import { get, command } from '../api'
import { closeHelp } from '../studio/guide'
import { setLocale } from '../studio/i18n'
import type { Preview, ProductionMeta } from './types'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn() }))
vi.mock('element-plus/es/components/pagination/style/css', () => ({}))
enableAutoUnmount(afterEach)

const specDir = dirname(fileURLToPath(import.meta.url))
function readOptional(name: string): string {
  try { return readFileSync(join(specDir, name), 'utf8') } catch { return '' }
}
function readSource(path: string): string {
  return readFileSync(join(specDir, path), 'utf8')
}

const A = 'a'.repeat(64)
const D = 'd'.repeat(64)
const F = 'f'.repeat(64)
const M = '1'.repeat(64)
const T = '2'.repeat(64)
const S = '3'.repeat(64)
const R = '9'.repeat(64)
const ALL_CHECKS = ['daily', 'events', 'manifest', 'window', 'script']

function apiError(code: string) {
  return Object.assign(new Error(code), { code, status: 422 })
}
function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}
function contextPreview(): Preview {
  return {
    draft_id: 'ctx', digest: '1'.repeat(64), name: 'prices', version: '1.0', release_sha256: A,
    parent: '', days: 60, symbols: 4, rows: 240, previous: null,
    sample: [{ sid: 'A', close: 30.2 }], script: 'def build():\n    return "base"\n',
    previous_script: '', module: 'prices', files: [{ name: 'artifact.sqlite', sha256: '9'.repeat(64), bytes: 1024 }],
    checks: [...ALL_CHECKS], source: 'current',
  }
}
function draftPreview(over: Partial<Preview> = {}): Preview {
  return {
    draft_id: 'draft-1', digest: '2'.repeat(64), name: 'prices', version: '1.1', release_sha256: D,
    parent: A, days: 65, symbols: 4, rows: 260, previous: { days: 60, symbols: 4, rows: 240 },
    sample: [{ sid: 'A', close: 31.2 }], script: 'def build():\n    return "next"\n',
    previous_script: 'def build():\n    return "base"\n', module: 'prices',
    files: [{ name: 'artifact.sqlite', sha256: '3'.repeat(64), bytes: 4096 }],
    checks: [...ALL_CHECKS], source: 'current', ...over,
  }
}
function makeMeta(): ProductionMeta {
  return {
    run_id: 'run-1', skill: { name: 'factorlab-data', sha256: 'b'.repeat(64) }, calls_enabled: false,
    base: A, current: A, revision: 5,
    releases: [{ name: 'prices', kind: 'dataset', version: '1.1', release_sha256: D, tables: ['bars', 'sessions'], parent: A }],
    local: {
      provider: 'LOCAL_RECIPE', name: 'local', mode: 'local', installed: true, auth: 'ready',
      models: [{ id: 'local-fast', efforts: ['low', 'medium'] }], revision: 'local-rev-1', description: '',
    },
  }
}

let meta: ProductionMeta
let artifacts: Array<Record<string, unknown>>

beforeEach(() => {
  setLocale('zh-CN')
  closeHelp()
  meta = makeMeta()
  artifacts = [
    { name: 'prices', kind: 'dataset', version: '1.0', release_sha256: A, tables: ['bars', 'sessions'] },
    { name: 'reports_only', kind: 'dataset', version: '3.0', release_sha256: R, tables: ['reports'] },
    { name: 'drift', kind: 'factor', version: '1.0', release_sha256: F, tables: ['factors'] },
    { name: 'trend', kind: 'model', version: '1.0', release_sha256: M, tables: ['predictions'] },
    { name: 'leaders', kind: 'strategy', version: '1.0', release_sha256: T, tables: ['decisions'] },
    { name: 'ledger', kind: 'simulation', version: '1.0', release_sha256: S, tables: ['nav'] },
  ]
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    const url = new URL(path, 'https://fixture.invalid')
    if (url.pathname === '/api/studio/options') {
      return { project: 'Demo', run_id: 'run-1', framework: '0.1.0', catalog: { L2: [{ id: 'drift', version: '1.0' }] }, releases: {}, fills: 1 } as never
    }
    if (url.pathname === '/api/studio/production') return meta as never
    if (url.pathname === '/api/studio/preferences') return { schema: 1, project_id: 'test', revision: 'rev', chat: {} } as never
    if (url.pathname === '/api/studio/channels') return [] as never
    if (url.pathname === '/api/studio/production/' + A) return contextPreview() as never
    if (url.pathname === '/api/artifacts') return { items: artifacts, total: artifacts.length } as never
    if (url.pathname === '/api/artifacts/detail') return { artifact: { inputs: [] } } as never
    if (url.pathname === '/api/artifacts/table' || url.pathname === '/api/studio/production/table') {
      return { columns: ['sid'], items: [{ sid: 'A' }], total: 1 } as never
    }
    return [] as never
  })
  vi.mocked(command).mockReset().mockRejectedValue(new Error('unexpected command'))
})
afterEach(() => {
  closeHelp()
  setLocale('zh-CN')
})

async function settle() {
  await flushPromises()
  await new Promise(resolve => setTimeout(resolve, 10))
  await flushPromises()
  await flushPromises()
}
async function mountPage(shell = false) {
  const Stub = defineComponent({ template: '<div data-stub></div>' })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/data/produce', component: ProductionPage },
      { path: '/data', component: Catalog },
      { path: '/records', component: Stub },
      { path: '/research', component: Stub },
      { path: '/settings', component: Stub },
      { path: '/books', component: Stub },
      { path: '/help', component: Stub },
      { path: '/', component: Stub },
    ],
  })
  await router.push(`/data/produce?mode=new&release=${A}`)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const plugins = [router, [VueQueryPlugin, { queryClient: client }] as never]
  const wrapper = shell
    ? mount(WorkspaceShell, { props: { project: 'Demo', live: true }, slots: { default: () => h(RouterView) }, attachTo: document.body, global: { plugins } })
    : mount(ProductionPage, { attachTo: document.body, global: { plugins } })
  await settle()
  return { wrapper, router, client }
}
async function chooseSample(wrapper: Awaited<ReturnType<typeof mountPage>>['wrapper']) {
  await wrapper.get('.source-trigger').trigger('click')
  await flushPromises()
  await wrapper.findAll('.pick-panel .pick').find(item => item.text().includes('合成行情'))!.trigger('click')
  await flushPromises()
}
async function setInput(wrapper: Awaited<ReturnType<typeof mountPage>>['wrapper'], value: string) {
  await wrapper.get('#prompt').setValue(value)
  await flushPromises()
}
function previewPayload(over: Record<string, unknown> = {}) {
  return { ok: true, status: 'ready', answer: 'PRODUCTION_READY', preview: draftPreview(), ...over }
}

describe('R2 thread scrolling and old draft label', () => {
  it('scrolls only the thread to bottom on send, success, clarify, failure and stop without snapping on typing/locale', async () => {
    const originalScrollHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'scrollHeight')
    Object.defineProperty(HTMLElement.prototype, 'scrollHeight', {
      configurable: true,
      get(this: HTMLElement) { return this.classList.contains('thread') ? 1200 : 0 },
    })
    const windowScroll = vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    try {
      const { wrapper } = await mountPage()
      await chooseSample(wrapper)
      await setInput(wrapper, '第一轮')
      const first = deferred<unknown>()
      vi.mocked(command).mockReturnValueOnce(first.promise)
      await wrapper.get('.send').trigger('click')
      await settle()
      const thread = wrapper.get('.thread')
      expect(thread.element.scrollTop).toBe(1200)
      expect(windowScroll).not.toHaveBeenCalled()

      thread.element.scrollTop = 140
      first.resolve(previewPayload())
      await settle()
      expect(thread.element.scrollTop).toBe(1200)

      thread.element.scrollTop = 77
      await setInput(wrapper, '仅输入不发送')
      await flushPromises()
      expect(thread.element.scrollTop).toBe(77)
      setLocale('en')
      await flushPromises()
      expect(thread.element.scrollTop).toBe(77)
      setLocale('zh-CN')
      await flushPromises()
      expect(thread.element.scrollTop).toBe(77)

      const second = deferred<unknown>()
      vi.mocked(command).mockReturnValueOnce(second.promise)
      await wrapper.get('.send').trigger('click')
      await settle()
      expect(thread.element.scrollTop).toBe(1200)
      thread.element.scrollTop = 44
      second.resolve({ ok: true, status: 'clarify', answer: '请继续补充。' })
      await settle()
      expect(thread.element.scrollTop).toBe(1200)

      await setInput(wrapper, '失败一轮')
      const third = deferred<unknown>()
      vi.mocked(command).mockReturnValueOnce(third.promise)
      await wrapper.get('.send').trigger('click')
      await settle()
      expect(thread.element.scrollTop).toBe(1200)
      thread.element.scrollTop = 33
      third.reject(apiError('PRODUCTION_UNSUPPORTED'))
      await settle()
      expect(thread.element.scrollTop).toBe(1200)

      await setInput(wrapper, '停止一轮')
      const fourth = deferred<unknown>()
      vi.mocked(command).mockImplementation(async (_resource, action) => {
        if (action === 'generate') return fourth.promise
        if (action === 'cancel') return { ok: true, status: 'cancelled' }
        throw new Error('unexpected')
      })
      await wrapper.get('.send').trigger('click')
      await settle()
      expect(thread.element.scrollTop).toBe(1200)
      thread.element.scrollTop = 22
      await wrapper.get('.send.stop').trigger('click')
      await settle()
      expect(thread.element.scrollTop).toBe(1200)
      expect(windowScroll).not.toHaveBeenCalled()
      fourth.resolve(previewPayload())
      await settle()
      expect(wrapper.find('.summary-card').exists()).toBe(false)
      expect(thread.element.scrollTop).toBe(1200)
    } finally {
      vi.restoreAllMocks()
      if (originalScrollHeight) Object.defineProperty(HTMLElement.prototype, 'scrollHeight', originalScrollHeight)
      else delete (HTMLElement.prototype as unknown as Record<string, unknown>).scrollHeight
    }
  })

  it('renders the old draft label without a dangling leading separator', async () => {
    const { wrapper } = await mountPage()
    await chooseSample(wrapper)
    await setInput(wrapper, '首轮')
    vi.mocked(command).mockResolvedValueOnce(previewPayload())
    await wrapper.get('.send').trigger('click')
    await settle()
    await setInput(wrapper, '新需求')
    const oldDraft = wrapper.find('.old-draft')
    expect(oldDraft.exists()).toBe(true)
    if (!oldDraft.exists()) return
    const text = oldDraft.text().trim()
    expect(text.startsWith('草稿')).toBe(true)
    expect(text).not.toContain('· 草稿')
    const css = readOptional('production.css')
    expect(css).not.toMatch(/\.old-draft::before/)
  })
})

describe('R2 narrow header, navigation, overlays and compact controls', () => {
  it('renders the guide button with an accessible icon label and hides only its text on narrow screens', async () => {
    const desktop = mount(GuideButton, { props: { topic: 'produce' }, attachTo: document.body })
    expect(desktop.get('button').attributes('aria-label')).toBe('操作指南')
    const desktopSpan = desktop.find('button span')
    expect(desktopSpan.exists()).toBe(true)
    if (!desktopSpan.exists()) return
    expect(desktopSpan.text()).toBe('操作指南')
    setLocale('en')
    await flushPromises()
    expect(desktop.get('button').attributes('aria-label')).toBe('Quick guide')
    expect(desktop.get('button span').text()).toBe('Quick guide')
    setLocale('zh-CN')

    const { wrapper } = await mountPage(true)
    const guide = wrapper.get('.produce-head .guide-button')
    expect(guide.attributes('aria-label')).toBe('操作指南')
    expect(guide.find('span').exists()).toBe(true)
    if (guide.find('span').exists()) expect(guide.find('span').text()).toBe('操作指南')
    expect(wrapper.get('.frame').classes()).toContain('produce-frame')
    expect(wrapper.find('.nav-mobile').exists()).toBe(true)
    expect(wrapper.find('button[aria-label="返回数据中心"]').exists()).toBe(true)

    const current = readOptional('production.css')
    const workspace = readSource('../studio/workspace.css')
    expect(workspace).toMatch(/@media\s*\(max-width:\s*760px\)[\s\S]*?\.frame\.produce-frame:not\(\.menu-open\)\s+\.studio-nav\s*\{[^}]*display:\s*none/s)
    expect(current).toMatch(/@media\s*\(max-width:\s*650px\)\s*\{[\s\S]*?\.produce-head \.guide-button :deep\(span\)\s*\{[^}]*display:\s*none/s)
    expect(current).toMatch(/@media\s*\(max-width:\s*650px\)\s*\{[\s\S]*?\.produce-head \.guide-button :deep\(svg\)\s*\{[^}]*width:\s*19px[^}]*height:\s*19px/s)
    expect(current).toMatch(/@media\s*\(max-width:\s*650px\)\s*\{[\s\S]*?\.produce-head \.guide-button\s*\{[^}]*width:\s*34px/s)
  })

  it('compiles guide-button deep selectors against child span/svg without requiring the parent scope attribute', async () => {
    const { compileStyleAsync } = await import('vue/compiler-sfc')
    const source = readOptional('production.css')
    const result = await compileStyleAsync({ source, filename: 'production.css', id: 'data-v-review3', scoped: true })
    expect(result.errors).toEqual([])
    const code = result.code
    expect(code).toMatch(/@media\s*\(max-width:\s*650px\)\s*\{[\s\S]*?\.produce-head \.guide-button\[data-v-review3\] span\s*\{[^}]*display:\s*none/s)
    expect(code).toMatch(/@media\s*\(max-width:\s*650px\)\s*\{[\s\S]*?\.produce-head \.guide-button\[data-v-review3\] svg\s*\{[^}]*width:\s*19px[^}]*height:\s*19px/s)
    expect(code).toMatch(/\.produce-head \.guide-button\[data-v-review3\]\s*\{[^}]*width:\s*34px/s)
    expect(code).not.toMatch(/\.produce-head \.guide-button\[data-v-review3\] span\[data-v-review3\]/)
    expect(code).not.toMatch(/\.produce-head \.guide-button\[data-v-review3\] svg\[data-v-review3\]/)
  })

  it('hides the compact nav only on produce pages and leaves other routes unchanged', async () => {
    const Stub = defineComponent({ template: '<div data-stub></div>' })
    const router = createRouter({
      history: createMemoryHistory(),
      routes: ['/data/produce', '/research', '/data', '/settings', '/books', '/records', '/help', '/'].map(path => ({ path, component: Stub })),
    })
    await router.push(`/data/produce?mode=new&release=${A}`)
    const produce = mount(WorkspaceShell, { props: { project: 'Demo', live: true }, slots: { default: () => h(RouterView) }, attachTo: document.body, global: { plugins: [router] } })
    await flushPromises()
    expect(produce.get('.frame').classes()).toContain('produce-frame')
    await router.push('/research')
    await flushPromises()
    expect(produce.get('.frame').classes()).not.toContain('produce-frame')
    expect(produce.find('.nav-mobile').exists()).toBe(true)
  })

  it('encodes compact narrow-page geometry, safe centering, scrollable modal/input and non-squeezed picker rows', () => {
    const css = [readOptional('production.css'), readOptional('ProductionMotif.vue'), readOptional('SuggestionChips.vue')].join('\n')
    expect(css).toMatch(/@media\s*\(max-width:\s*760px\)\s*\{[\s\S]*?\.production-page\s*\{[^}]*height:\s*calc\(100dvh - var\(--bar\) - 59px\)/s)
    expect(css).toMatch(/\.work-body\.empty\s*\{[^}]*justify-content:\s*center;[^}]*justify-content:\s*safe center/s)
    expect(css).toMatch(/\.work-body\.empty\s*\{[^}]*align-items:\s*center;[^}]*align-items:\s*safe center/s)
    expect(css).toMatch(/\.popup-body\s*\{[^}]*overflow:\s*auto/s)
    expect(css).toMatch(/\.veil\s*\{[^}]*align-items:\s*safe center/s)
    expect(css).toMatch(/#prompt\s*\{[^}]*overflow-y:\s*auto/s)
    expect(css).toMatch(/\.pick\s*\{[^}]*flex:\s*(?:none|0 0 auto)/s)
    expect(css).toMatch(/\.pick-label\s*\{[^}]*line-height:\s*1\.[34]/s)
    expect(css).toMatch(/@media\s*\(max-width:\s*380px\)\s*\{[\s\S]*?\.composer[^{]*\{[^}]*padding:\s*9px 8px/s)
    expect(css).toMatch(/@media\s*\(max-width:\s*380px\)\s*\{[\s\S]*?\.motif\s*\{[^}]*height:\s*64px/s)
    expect(css).toMatch(/@media\s*\(max-width:\s*380px\)\s*\{[\s\S]*?\.work-body\.empty\s*\{[^}]*gap:\s*12px/s)
  })
})

describe('R2 narrow data center release strip', () => {
  it('uses a horizontally scrollable single-row release strip and horizontal plugin chips at <=520 without dropping cards', async () => {
    const Stub = defineComponent({ template: '<div data-stub></div>' })
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/data', component: Catalog }, { path: '/data/produce', component: Stub }, { path: '/', component: Stub }],
    })
    await router.push('/data')
    const original = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollIntoView')
    const scrollCalls: Array<{ el: Element; arg: ScrollIntoViewOptions | undefined }> = []
    Object.defineProperty(Element.prototype, 'scrollIntoView', {
      configurable: true,
      writable: true,
      value(this: Element, arg?: boolean | ScrollIntoViewOptions) {
        scrollCalls.push({ el: this, arg: typeof arg === 'object' ? arg : undefined })
      },
    })
    try {
      const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
      const wrapper = mount(Catalog, { attachTo: document.body, global: { plugins: [router, [VueQueryPlugin, { queryClient: client }] as never] } })
      await settle()
      expect(wrapper.findAll('.release-card')).toHaveLength(6)
      for (const card of wrapper.findAll('.release-card')) {
        expect(card.element.tagName).toBe('BUTTON')
        expect(card.attributes('data-release')).toBeTruthy()
      }
      const grid = wrapper.get('.release-grid')
      expect(grid.classes()).toContain('release-grid')
      expect(scrollCalls.some(call => call.el.classList.contains('release-card') && call.el.getAttribute('data-release') === A && call.arg?.inline === 'nearest')).toBe(true)

      scrollCalls.length = 0
      await wrapper.get('select[aria-label="版本"]').setValue(F)
      await settle()
      const selected = wrapper.get(`.release-card[data-release="${F}"]`)
      expect(selected.classes()).toContain('on')
      expect(selected.attributes('aria-pressed')).toBe('true')
      expect(scrollCalls.some(call => call.el === selected.element && call.arg?.inline === 'nearest' && call.arg?.block === 'nearest')).toBe(true)
      expect(wrapper.findAll('.release-card')).toHaveLength(6)

      const source = readSource('../Catalog.vue')
      expect(source).toMatch(/@media\s*\(max-width:\s*520px\)\s*\{[\s\S]*?\.release-grid\s*\{[^}]*display:\s*flex[^}]*overflow-x:\s*auto[^}]*scroll-snap-type:\s*x proximity/s)
      expect(source).toMatch(/@media\s*\(max-width:\s*520px\)\s*\{[\s\S]*?\.release-card\s*\{[^}]*scroll-snap-align:\s*start[^}]*flex:\s*1[^}]*min-width:\s*86px/s)
      expect(source).toMatch(/@media\s*\(max-width:\s*520px\)\s*\{[\s\S]*?\.plugin-chips\s*\{[^}]*flex-wrap:\s*nowrap[^}]*overflow-x:\s*auto/s)
      expect(source).toMatch(/@media\s*\(max-width:\s*520px\)\s*\{[\s\S]*?\.plugin-chips>\*\s*\{[^}]*flex:\s*none/s)
      expect(source).toMatch(/@media\s*\(max-width:\s*650px\)\s*\{[\s\S]*?\.field-search\s*\{[^}]*grid-column:\s*1\/-1[^}]*grid-row:\s*2/s)
    } finally {
      if (original) Object.defineProperty(Element.prototype, 'scrollIntoView', original)
      else delete (Element.prototype as unknown as Record<string, unknown>).scrollIntoView
    }
  })
})
