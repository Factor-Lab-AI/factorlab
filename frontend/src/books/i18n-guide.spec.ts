// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { enableAutoUnmount, flushPromises, mount, type DOMWrapper } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createMemoryHistory, createRouter } from 'vue-router'
import { setLocale } from '../studio/i18n'
import { closeHelp, help } from '../studio/guide'
import Page from './Page.vue'
import PageSource from './Page.vue?raw'
import CreateForm from './CreateForm.vue'
import CreateFormSource from './CreateForm.vue?raw'
import DetailPanel from './DetailPanel.vue'
import DetailPanelSource from './DetailPanel.vue?raw'
import CommonCompare from './CommonCompare.vue'
import CommonCompareSource from './CommonCompare.vue?raw'
import LineChart from './LineChart.vue'
import LineChartSource from './LineChart.vue?raw'
import type { BookDetail, Plan } from './types'

const api = vi.hoisted(() => ({ get: vi.fn(), command: vi.fn() }))
vi.mock('../api', () => api)
enableAutoUnmount(afterEach)

const plan: Plan = {
  strategy: 'strategy/a/v1', strategy_sha: 'a'.repeat(64), symbols: ['X', 'Y'],
  start: '2025-01-02', end_excl: '2025-01-30', fee_bps: 4, slippage_bps: 2, benchmark: 'MKT',
}
const day = (n: number) => '2025-01-' + String(n).padStart(2, '0')

function account(id: string, changes: Partial<BookDetail> = {}): BookDetail {
  return {
    account_id: id, name: '账户' + id, state: 'running', revision: 7, mode: 'replay',
    strategy: plan.strategy, strategy_sha: plan.strategy_sha, seq: 3, event_count: 21,
    initial_cash: 1000, cash: 499, nav: 990, total_return: -.01, config: { ...plan },
    positions: {
      X: { quantity: 5, last_price: 100, market_value: 500, stale: true, last_price_at: day(4) },
      Y: { quantity: 1, last_price: 1, market_value: 1, last_price_at: day(4) },
    },
    orders: [
      { order_id: 'o1', sid: 'X', side: 'buy', quantity: 5, filled_quantity: 5, status: 'filled', reason: 'HALTED', target_id: 'd1' },
    ],
    fills: [
      { fill_id: 'f1', order_id: 'o1', sid: 'X', side: 'B', quantity: 5, fill_price: 100, fee: 1, slippage: .25, row_trace: { complete: true } },
      { seq: 3 },
    ],
    nav_history: [1000, 1100, 990].map((nav, i) => ({ at: day(i + 2), nav, benchmark: [100, 102, 101][i] })),
    ...changes,
  }
}

let accounts: BookDetail[]
let client: QueryClient
beforeEach(() => {
  setLocale('zh-CN')
  closeHelp()
  vi.resetAllMocks()
  client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  accounts = [
    account('A'),
    account('B', { state: 'paused', mode: 'daily', total_return: .02 }),
    account('C', { state: 'stopped', total_return: 0 }),
  ]
  api.get.mockImplementation(async (path: string) => {
    if (path === '/api/studio/plans') return [plan]
    if (path === '/api/studio/books') return accounts
    const book = accounts.find((row) => path === '/api/studio/books/' + encodeURIComponent(row.account_id))
    if (!book) throw new Error('NO_ACCOUNT')
    return book
  })
  api.command.mockResolvedValue({ ok: true })
})
afterEach(() => {
  setLocale('zh-CN')
  localStorage.clear()
  closeHelp()
  client.clear()
  vi.restoreAllMocks()
})

function plugin() {
  return {
    install(app: Parameters<typeof VueQueryPlugin.install>[0]) {
      app.use(VueQueryPlugin, { queryClient: client })
    },
  }
}

async function page(url = '/books') {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/books', component: Page }] })
  await router.push(url)
  await router.isReady()
  const view = mount(Page, { global: { plugins: [router, plugin()] } })
  await flushPromises()
  return view
}

async function click(view: Pick<DOMWrapper<Element>, 'findAll'>, text: string) {
  const button = view.findAll('button').find((btn) => btn.text() === text)
  if (!button) throw new Error('Missing button ' + text)
  await button.trigger('click')
  await flushPromises()
}

describe('books Studio bilingual, visual and guide contract', () => {
  it('builds the config layout with quick guide, costs help, live summary and retained bilingual draft', async () => {
    const view = mount(CreateForm, { props: { plans: [plan], draft: null } })
    expect(view.get('h1').text()).toBe('新建模拟盘')
    expect(view.find('.config-layout').exists()).toBe(true)
    const layout = view.get('.config-layout')
    expect(layout.element.children).toHaveLength(2)
    expect((layout.element.children[0] as HTMLElement).matches('form.form-panel')).toBe(true)
    expect(layout.element.children[1].classList.contains('config-context')).toBe(true)
    const context = view.get('.config-context')
    expect(context.find('[data-quick-guide="books"]').exists()).toBe(true)
    expect(context.find('[data-form-summary]').exists()).toBe(true)
    expect(view.find('.title-row [data-open-guide="books"]').exists()).toBe(true)
    expect(context.find('[data-open-guide="costs"]').exists()).toBe(true)
    expect(view.find('[data-guide-target="books"]').exists()).toBe(true)
    expect(view.find('[data-guide-target="costs"]').exists()).toBe(true)
    const costsTarget = view.get('[data-guide-target="costs"]')
    expect(costsTarget.find('input[name="fee_bps"]').exists()).toBe(true)
    expect(costsTarget.find('input[name="slippage_bps"]').exists()).toBe(true)

    const summary = () => view.get('[data-form-summary]')
    expect(summary().text()).toContain('方案摘要')
    expect(summary().find('[data-summary="plan"]').text()).toContain(plan.strategy)
    expect(summary().find('[data-summary="window"]').text()).toContain('2025-01-02')
    expect(summary().find('[data-summary="window"]').text()).toContain('2025-01-30')
    expect(summary().find('[data-summary="symbols"]').text()).toContain('2')
    expect(summary().find('[data-summary="fee"]').text()).toContain('4')
    expect(summary().find('[data-summary="fee"]').text()).toContain('2')
    expect(summary().find('[data-summary="cost"]').text()).toContain('$6.00')
    expect(summary().text()).toContain('10,000')

    await view.get('input[name="name"]').setValue('我的账户 X')
    await view.get('input[name="symbols"]').setValue('X')
    await view.get('input[name="fee_bps"]').setValue('10')
    await view.get('input[name="slippage_bps"]').setValue('0')
    await view.get('input[name="initial_cash"]').setValue('2000')
    await view.get('select[name="mode"]').setValue('daily')
    expect(summary().find('[data-summary="symbols"]').text()).toContain('1')
    expect(summary().find('[data-summary="cost"]').text()).toContain('$10.00')
    expect(summary().find('[data-summary="fee"]').text()).toContain('10')
    expect(summary().find('[data-summary="mode"]').text()).toContain('每日模拟')
    expect(summary().find('[data-summary="cash"]').text()).toContain('$2,000.00')

    const nameInput = view.get('input[name="name"]')
    setLocale('en')
    await nextTick()
    expect(view.get('h1').text()).toBe('New simulation')
    expect(view.text()).toContain('Account name')
    expect(view.text()).toContain('Strategy plan')
    expect(view.text()).toContain('Run mode')
    expect(view.text()).toContain('Initial cash per book (local currency)')
    expect(view.text()).toContain('Window, symbols and costs (editable)')
    expect(view.text()).toContain('Daily granularity only')
    expect(view.text()).toContain('Create and start')
    expect(view.text()).toContain('Back to list')
    expect(view.text()).toContain('Cancel')
    expect(view.get('select[name="plan"]').text()).toContain(plan.strategy)
    expect(view.get('select[name="mode"]').text()).toContain('Daily simulation')
    expect(view.text()).toContain('Archived daily simulation')
    expect((nameInput.element as HTMLInputElement).value).toBe('我的账户 X')
    expect(view.get('input[name="name"]').element).toBe(nameInput.element)
    expect((view.get('input[name="symbols"]').element as HTMLInputElement).value).toBe('X')
    expect((view.get('input[name="fee_bps"]').element as HTMLInputElement).value).toBe('10')
    expect((view.get('input[name="slippage_bps"]').element as HTMLInputElement).value).toBe('0')
    expect((view.get('input[name="initial_cash"]').element as HTMLInputElement).value).toBe('2000')
    expect((view.get('select[name="mode"]').element as HTMLSelectElement).value).toBe('daily')

    expect(summary().text()).toContain('Plan summary')
    expect(summary().find('[data-summary="plan"]').text()).toContain(plan.strategy)
    expect(summary().find('[data-summary="window"]').text()).toContain('2025-01-02')
    expect(summary().find('[data-summary="cost"]').text()).toContain('$10.00')
    expect(summary().text()).toContain('One-way cost estimate')
    expect(summary().text()).toContain('10,000')
    expect(view.get('.title-row [data-open-guide="books"]').text()).toContain('Quick guide')
    expect(view.get('.config-context [data-open-guide="costs"]').attributes('aria-label')).toBe('Open quick guide')
    expect(view.get('[data-quick-guide="books"]').text()).toContain('Quick guide')
    expect(view.get('[data-quick-guide="books"]').text()).toContain('Read more')

    await view.get('.title-row [data-open-guide="books"]').trigger('click')
    expect(help.value).toEqual({ mode: 'guide', topic: 'books' })
    expect(api.command).not.toHaveBeenCalled()
    expect(api.get).not.toHaveBeenCalled()
    expect((view.get('input[name="name"]').element as HTMLInputElement).value).toBe('我的账户 X')
    closeHelp()
    setLocale('zh-CN')
    await nextTick()
    expect(view.get('h1').text()).toBe('新建模拟盘')
    expect(view.text()).toContain('单边成本估算')
    expect((view.get('input[name="name"]').element as HTMLInputElement).value).toBe('我的账户 X')
    expect(view.get('[data-quick-guide="books"]').text()).toContain('操作指南')
  })

  it('re-renders validation and request errors in the active locale without altering codes or input', async () => {
    const view = mount(CreateForm, { props: { plans: [plan], draft: null } })
    await view.get('input[name="name"]').setValue(' paper ')
    await view.get('input[name="symbols"]').setValue('BAD')
    await view.get('form').trigger('submit')
    expect(api.command).not.toHaveBeenCalled()
    expect(view.find('[role="alert"]').exists()).toBe(true)
    expect(view.get('[role="alert"]').text()).toContain('标的不在方案范围内：BAD')
    setLocale('en')
    await nextTick()
    expect(view.get('[role="alert"]').text()).toContain('Symbol not in plan range: BAD')
    expect(view.get('[role="alert"]').text()).not.toContain('标的不在方案范围内')
    expect((view.get('input[name="name"]').element as HTMLInputElement).value).toBe(' paper ')
    setLocale('zh-CN')
    await nextTick()
    expect(view.get('[role="alert"]').text()).toContain('标的不在方案范围内：BAD')

    await view.get('input[name="symbols"]').setValue('X')
    await nextTick()
    expect(view.find('[role="alert"]').exists()).toBe(false)
    setLocale('en')
    await nextTick()
    await view.setProps({ error: 'VERSION_CONFLICT' })
    expect(view.get('[role="alert"]').text()).toContain('VERSION_CONFLICT')
    expect(view.get('[role="alert"]').text()).not.toContain('Symbol not in plan range')
    await view.setProps({ error: '请求失败' })
    expect(view.get('[role="alert"]').text()).toContain('Request failed')
    setLocale('zh-CN')
    await nextTick()
    expect(view.get('[role="alert"]').text()).toContain('请求失败')
  })

  it('translates list, lifecycle, confirmation and duplicate flows in English while keeping business values', async () => {
    setLocale('en')
    const view = await page('/books')
    expect(view.get('h1').text()).toBe('Simulations')
    expect(view.text()).toContain('All 3')
    expect(view.text()).toContain('Running 1')
    expect(view.text()).toContain('Paused 1')
    expect(view.text()).toContain('Stopped 1')
    expect(view.get('.list-panel').attributes('aria-label')).toBe('Simulation list')
    expect(view.get('.list-panel h2').text()).toBe('Accounts')
    expect(view.find('.top [data-open-guide="books"]').exists()).toBe(true)
    const items = view.findAll('.book-item')
    expect(items).toHaveLength(3)
    expect(items[0].text()).toContain('账户A')
    expect(items[0].text()).toContain('A')
    expect(items[0].text()).toContain(plan.strategy)
    expect(items[0].text()).toContain('Running')
    expect(items[0].text()).toContain('Historical replay')
    expect(items[0].text()).toContain('Total return')
    expect(items[0].text()).toContain('Equity · initial')
    expect(items[0].text()).toContain('Progress · r7')
    expect(items[0].find('.pick').attributes('aria-label')).toBe('Compare 账户A')
    for (const label of ['Details', 'Pause', 'Stop', 'Duplicate']) {
      expect(items[0].findAll('button').some((btn) => btn.text() === label)).toBe(true)
    }
    expect(items[1].text()).toContain('Paused')
    expect(items[1].text()).toContain('Daily simulation')
    expect(items[1].findAll('button').some((btn) => btn.text() === 'Resume')).toBe(true)
    expect(items[2].text()).toContain('Stopped')

    await view.get('.top [data-open-guide="books"]').trigger('click')
    expect(help.value).toEqual({ mode: 'guide', topic: 'books' })
    expect(api.command).not.toHaveBeenCalled()
    closeHelp()

    await click(view.findAll('.book-item')[0], 'Stop')
    const first = view.findAll('.book-item')[0]
    const dialog = first.get('[role="alertdialog"]')
    expect(dialog.attributes('aria-label')).toBe('Confirm stop 账户A')
    expect(dialog.text()).toContain('Stopping keeps existing positions')
    expect(dialog.findAll('button').map((btn) => btn.text())).toEqual(['Cancel', 'Confirm stop'])
    await click(first, 'Cancel')
    expect(first.find('[role="alertdialog"]').exists()).toBe(false)
    expect(api.command).not.toHaveBeenCalled()

    await click(view.findAll('.book-item')[0], 'Pause')
    expect(api.command).toHaveBeenCalledWith('books', 'pause', { account_id: 'A', expected_revision: 7 })
    expect(view.get('[role="status"]').text()).toContain('账户A paused')
    setLocale('zh-CN')
    await nextTick()
    expect(view.get('[role="status"]').text()).toContain('账户A 已暂停')
    setLocale('en')
    await nextTick()
    expect(view.get('[role="status"]').text()).toContain('账户A paused')

    api.command.mockRejectedValueOnce(new Error('STALE_REVISION'))
    await click(view.findAll('.book-item')[1], 'Resume')
    expect(view.get('[role="alert"]').text()).toContain('STALE_REVISION')
    expect(view.get('[role="alert"]').text()).toContain('check the latest state and retry')
    setLocale('zh-CN')
    await nextTick()
    expect(view.get('[role="alert"]').text()).toContain('账户已推进，请核对最新状态后重试')
    setLocale('en')
    await nextTick()

    await click(view.findAll('.book-item')[0], 'Duplicate')
    await flushPromises()
    expect(view.get('h1').text()).toBe('Duplicate simulation')
    expect((view.get('input[name="name"]').element as HTMLInputElement).value).toBe('账户A 副本')
    expect(view.find('.config-layout').exists()).toBe(true)
    expect(view.find('.title-row [data-open-guide="books"]').exists()).toBe(true)
  })

  it('translates detail tabs, tables, chart accessibility and confirmation in English', async () => {
    setLocale('en')
    const view = await page('/books?id=A')
    expect(view.get('h1').text()).toBe('账户A')
    expect(view.find('.head [data-open-guide="books"]').exists()).toBe(true)
    expect(view.text()).toContain('Simulation details')
    expect(view.text()).toContain('Back to simulations')
    expect(view.text()).toContain('Strategy digest')
    expect(view.text()).toContain('Account')
    expect(view.text()).toContain('Last event')
    expect(view.text()).toContain('A')
    expect(view.text()).toContain(plan.strategy)
    expect(view.text()).toContain('Running')
    expect(view.text()).toContain('Historical replay')
    for (const label of ['Account equity', 'Total return', 'Max drawdown', 'Cash', 'Position value', 'Event progress']) {
      expect(view.get('.cards').text()).toContain(label)
    }
    const configText = view.get('.config-panel').text()
    expect(configText).toContain('Strategy plan')
    expect(configText).toContain('Trading costs')
    expect(configText).toContain('Fee 4 bp · Slippage 2 bp')
    expect(configText).toContain('2 symbols')
    expect(view.get('.tabs').attributes('aria-label')).toBe('Account details')
    expect(view.get('.detail').attributes('aria-label')).toBe('Simulation details')

    const tabs = view.findAll('[role="tab"]')
    expect(tabs[0].text()).toBe('NAV curve')
    expect(tabs[1].text()).toContain('Positions')
    expect(tabs[1].get('.count').text()).toBe('2')
    expect(tabs[2].text()).toContain('Orders')
    expect(tabs[3].text()).toContain('Fills & trace')
    expect(tabs[3].get('.count').text()).toBe('2')
    const summary = view.get('.summary-line').text()
    expect(summary).toContain('Window return')
    expect(summary).toContain('Benchmark return')
    expect(summary).toContain('Max drawdown')
    expect(summary).toContain('NAV snapshots')
    expect(view.get('.legend-line').text()).toContain('Account NAV (normalized to day one)')
    expect(view.get('.legend-line').text()).toContain('Benchmark MKT (normalized to day one)')
    expect(view.get('.chart').attributes('aria-label')).toBe('账户A cumulative return curve')

    await tabs[1].trigger('click')
    const positionsText = view.get('[role="tabpanel"]').text()
    for (const header of ['Symbol', 'Quantity', 'Last price', 'Market value', 'Price time', 'Valuation']) {
      expect(positionsText).toContain(header)
    }
    expect(positionsText).toContain('Stale price')
    expect(positionsText).toContain('Normal')
    expect(positionsText).toContain('X')

    await tabs[2].trigger('click')
    const ordersText = view.get('[role="tabpanel"]').text()
    for (const header of ['Time', 'Order ID', 'Symbol', 'Side', 'Quantity', 'Filled', 'Cancelled', 'Status', 'Reason', 'Trace']) {
      expect(ordersText).toContain(header)
    }
    expect(ordersText).toContain('Buy')
    expect(ordersText).toContain('HALTED')
    expect(ordersText).toContain('filled')
    expect(ordersText).toContain('View')
    expect(ordersText).toContain('d1')
    expect(api.command).not.toHaveBeenCalled()

    await tabs[3].trigger('click')
    const fillsText = view.get('[role="tabpanel"]').text()
    for (const header of ['Time', 'Fill ID', 'Order ID', 'Symbol', 'Side', 'Quantity', 'Fill price', 'Fee', 'Slippage', 'Trace']) {
      expect(fillsText).toContain(header)
    }
    expect(fillsText).toContain('Buy')
    expect(fillsText).toContain('View trace')
    expect(fillsText).toContain('No extra trace')
    await tabs[0].trigger('click')

    await click(view, 'Stop')
    const dialog = view.get('[role="alertdialog"]')
    expect(dialog.attributes('aria-label')).toBe('Confirm stopping simulation')
    expect(dialog.text()).toContain('Stop "账户A"?')
    expect(dialog.text()).toContain('Stopping keeps existing positions')
    setLocale('zh-CN')
    await nextTick()
    expect(view.find('[role="alertdialog"]').exists()).toBe(true)
    expect(view.get('[role="alertdialog"]').text()).toContain('确认停止「账户A」？')
    expect(view.get('[role="alertdialog"]').attributes('aria-label')).toBe('确认停止模拟盘')
    await click(view, '取消')
    expect(view.find('[role="alertdialog"]').exists()).toBe(false)
    expect(api.command).not.toHaveBeenCalled()
  })

  it('shows detail failure text in the active locale while keeping raw error codes', async () => {
    setLocale('en')
    const view = mount(DetailPanel, { props: { id: 'missing' }, global: { plugins: [plugin()] } })
    await flushPromises()
    expect(view.get('[role="alert"]').text()).toContain('NO_ACCOUNT')
    expect(view.text()).toContain('Retry')
    expect(view.get('.detail').attributes('aria-label')).toBe('Simulation details')
    setLocale('zh-CN')
    await nextTick()
    expect(view.get('[role="alert"]').text()).toContain('NO_ACCOUNT')
    expect(view.text()).toContain('重试')
    expect(view.get('.detail').attributes('aria-label')).toBe('模拟盘明细')
  })

  it('translates shared-window comparison and carried-point notes while keeping names and codes', async () => {
    accounts[1].nav_history = [{ at: day(2), nav: 500 }, { at: day(4), nav: 550 }]
    setLocale('en')
    const view = mount(CommonCompare, { props: { ids: ['A', 'B'] }, global: { plugins: [plugin()] } })
    await flushPromises()
    expect(view.get('.compare').attributes('aria-label')).toBe('Normalized comparison over shared window')
    expect(view.get('h2').text()).toBe('Shared-window normalized comparison')
    expect(view.get('.sub').text()).toContain('Shared window')
    expect(view.get('.sub').text()).toContain('trading days')
    expect(view.findAll('.compare polyline')).toHaveLength(2)
    expect(view.get('.compare .chart').attributes('aria-label')).toBe('Cumulative return curves of selected simulations over the shared window')
    expect(view.get('.compare circle title').text()).toBe('Carried forward from prior NAV')
    expect(view.get('.legend').text()).toContain('账户A')
    expect(view.get('.legend').text()).toContain('账户B')
    expect(view.get('.legend').text()).toContain('1 carried point')
    expect(view.get('.carry-list').text()).toContain('1 point (2025-01-03)')
    expect(view.get('.carry-note').text()).toContain('Carried NAV points')
    expect(view.find('.carry-note').exists()).toBe(true)
    expect(api.command).not.toHaveBeenCalled()
    setLocale('zh-CN')
    await nextTick()
    expect(view.get('.compare circle title').text()).toBe('沿用上一净值')
    expect(view.get('.sub').text()).toContain('共同区间')
    expect(view.get('.carry-list').text()).toContain('1 点（2025-01-03）')

    setLocale('en')
    accounts[2].nav_history = []
    await view.setProps({ ids: ['C', 'missing'] })
    await flushPromises()
    expect(view.text()).toContain('Selected accounts have no usable NAV records yet.')
    expect(view.get('[role="alert"]').text()).toContain('NO_ACCOUNT')
    expect(api.command).not.toHaveBeenCalled()
  })

  it('localizes chart empty state, default aria label and carried markers', async () => {
    setLocale('zh-CN')
    const view = mount(LineChart, { props: { axis: [], series: [], unit: 'money' } })
    expect(view.text()).toContain('暂无可用曲线数据')
    setLocale('en')
    await nextTick()
    expect(view.text()).toContain('No curve data available.')
    await view.setProps({
      axis: [day(5)],
      series: [{ name: 'USD', values: [1000], color: 'var(--accent)', markerIndices: [0] }],
    })
    expect(view.get('svg').attributes('aria-label')).toBe('Return curve')
    expect(view.find('circle.marker-dot').exists()).toBe(true)
    expect(view.get('circle.marker-dot').find('title').text()).toBe('Carried forward from prior NAV')
    expect(view.get('circle.marker-dot').attributes('fill')).toBeUndefined()
    setLocale('zh-CN')
    await nextTick()
    expect(view.get('svg').attributes('aria-label')).toBe('收益曲线')
    expect(view.get('circle.marker-dot').find('title').text()).toBe('沿用上一净值')
  })

  it('applies series colors through inline styles instead of SVG presentation attributes', () => {
    setLocale('zh-CN')
    const view = mount(LineChart, {
      props: {
        axis: [day(5), day(6)],
        series: [
          { name: '账户', values: [1000, 1010], color: 'var(--accent)', markerIndices: [0] },
          { name: '基准', values: [1000, 995], color: 'var(--blue)', markerIndices: [1], dashed: true },
        ],
        unit: 'money',
      },
    })
    const polylines = view.findAll('polyline')
    expect(polylines).toHaveLength(2)
    const firstLine = polylines[0].element as SVGElement
    const secondLine = polylines[1].element as SVGElement
    expect(firstLine.style.stroke).toBe('var(--accent)')
    expect(secondLine.style.stroke).toBe('var(--blue)')
    expect(polylines[0].attributes('stroke')).toBeUndefined()
    expect(polylines[1].attributes('stroke')).toBeUndefined()
    expect(polylines[0].attributes('fill')).toBe('none')
    expect(polylines[1].attributes('fill')).toBe('none')
    expect(polylines[0].attributes('stroke-width')).toBe('2.2')
    expect(polylines[1].attributes('stroke-width')).toBe('1.6')
    expect(polylines[1].attributes('stroke-dasharray')).toBe('5 4')
    expect(polylines[0].attributes('stroke-linejoin')).toBe('round')
    expect(polylines[0].attributes('stroke-linecap')).toBe('round')

    const endCircles = view.findAll('circle:not(.marker-dot)')
    expect(endCircles).toHaveLength(2)
    expect((endCircles[0].element as SVGElement).style.fill).toBe('var(--accent)')
    expect((endCircles[1].element as SVGElement).style.fill).toBe('var(--blue)')
    expect(endCircles[0].attributes('fill')).toBeUndefined()
    expect(endCircles[1].attributes('fill')).toBeUndefined()

    const markers = view.findAll('circle.marker-dot')
    expect(markers).toHaveLength(2)
    expect((markers[0].element as SVGElement).style.stroke).toBe('var(--accent)')
    expect((markers[1].element as SVGElement).style.stroke).toBe('var(--blue)')
    expect(markers[0].attributes('stroke')).toBeUndefined()
    expect(markers[1].attributes('stroke')).toBeUndefined()
    expect(markers[0].attributes('stroke-width')).toBe('1.8')
    expect(markers[0].attributes('fill')).toBeUndefined()
  })

  it('uses shared design tokens instead of fixed light colors in all books components', () => {
    const sources = [
      ['Page.vue', PageSource],
      ['CreateForm.vue', CreateFormSource],
      ['DetailPanel.vue', DetailPanelSource],
      ['CommonCompare.vue', CommonCompareSource],
      ['LineChart.vue', LineChartSource],
    ] as const
    for (const [file, source] of sources) {
      expect(source, `${file} still has a fixed hex color`).not.toMatch(/#[0-9a-fA-F]{3,8}\b/)
      expect(source, `${file} should use shared tokens`).toContain('var(--')
    }
    const all = sources.map(([, source]) => source).join('\n')
    for (const token of [
      '--paper', '--surface', '--surface-alt', '--control', '--ink', '--muted', '--line',
      '--accent', '--red', '--blue', '--amber', '--soft', '--mono',
    ]) {
      expect(all, `missing token var(${token})`).toContain(`var(${token})`)
    }
  })
})
