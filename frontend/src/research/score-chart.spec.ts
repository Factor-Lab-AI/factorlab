// @vitest-environment jsdom
import { afterEach, expect, it } from 'vitest'
import { nextTick } from 'vue'
import { enableAutoUnmount, mount } from '@vue/test-utils'
import ScoreChart from './ScoreChart.vue'
import { formatScore } from './logic'
import { setLocale } from '../studio/i18n'
import type { Trial } from './types'

enableAutoUnmount(afterEach)
afterEach(() => {
  setLocale('zh-CN')
})

const trial = (score: number | null, candidate = 1, generation = 1, iteration = 2): Trial => ({
  score,
  generation,
  iteration,
  candidate,
})

it('renders the default Chinese chart, best marker, and readable values list', () => {
  const trials = [trial(0.3, 1), trial(null, 2), trial(-0.1, 3), trial(0.6, 4)]
  const view = mount(ScoreChart, { props: { trials } })

  const head = view.get('.score-chart .chart-head')
  expect(head.text()).toContain('分数趋势（按试验顺序）')
  expect(head.text()).toContain('最佳')
  expect(view.get('.chart-head .positive').text()).toBe('0.6000')
  expect(view.get('svg').attributes('aria-label')).toBe('试验分数趋势图')
  expect(view.findAll('circle')).toHaveLength(3)
  expect(view.get('circle.best').text()).toContain('0.6000')
  expect(view.get('polyline').attributes('points')?.split(' ')).toHaveLength(3)

  const details = view.get('details.chart-data')
  expect(details.element.tagName).toBe('DETAILS')
  expect(details.find('summary').text()).toBe('试验分数读数')
  const items = details.findAll('ol li')
  expect(items).toHaveLength(3)
  const expected = [
    `1.2.1 · ${formatScore(0.3)}`,
    `1.2.3 · ${formatScore(-0.1)}`,
    `1.2.4 · ${formatScore(0.6)}`,
  ]
  expect(items.map((item) => item.text())).toEqual(expected)
  for (const item of items) {
    expect(item.element.parentElement?.tagName).toBe('OL')
  }
})

it('reactively switches chart wording to English and keeps business labels and scores', async () => {
  const trials = [trial(0.3, 1), trial(null, 2), trial(-0.1, 3), trial(0.6, 4)]
  const view = mount(ScoreChart, { props: { trials } })
  expect(view.get('svg').attributes('aria-label')).toBe('试验分数趋势图')

  setLocale('en')
  await nextTick()

  const head = view.get('.score-chart .chart-head')
  expect(head.text()).toContain('Score trend (trial order)')
  expect(head.text()).toContain('Best')
  expect(head.text()).not.toContain('最佳')
  expect(view.get('svg').attributes('aria-label')).toBe('Trial score trend chart')
  expect(view.findAll('circle')).toHaveLength(3)
  expect(view.get('circle.best').text()).toContain('0.6000')
  expect(view.get('polyline').attributes('points')?.split(' ')).toHaveLength(3)

  const details = view.get('details.chart-data')
  expect(details.find('summary').text()).toBe('Trial score values')
  expect(details.findAll('ol li').map((item) => item.text())).toEqual([
    `1.2.1 · ${formatScore(0.3)}`,
    `1.2.3 · ${formatScore(-0.1)}`,
    `1.2.4 · ${formatScore(0.6)}`,
  ])

  setLocale('zh-CN')
  await nextTick()
  expect(view.get('svg').attributes('aria-label')).toBe('试验分数趋势图')
})

it('shows an explicit bilingual empty state and no svg when no finite score exists', async () => {
  const view = mount(ScoreChart, { props: { trials: [trial(null), trial(null, 2)] } })

  expect(view.find('svg').exists()).toBe(false)
  expect(view.find('polyline').exists()).toBe(false)
  expect(view.find('circle').exists()).toBe(false)
  expect(view.get('.score-chart .chart-head').text()).toContain('最佳')
  expect(view.get('.chart-empty').text()).toBe('暂无可绘制的分数数据。')
  expect(view.find('details.chart-data').exists()).toBe(false)

  setLocale('en')
  await nextTick()
  expect(view.get('.score-chart .chart-head').text()).toContain('Score trend (trial order)')
  expect(view.get('.score-chart .chart-head').text()).toContain('Best')
  expect(view.get('.chart-empty').text()).toBe('No scores available to plot yet.')
  expect(view.find('svg').exists()).toBe(false)

  await view.setProps({ trials: [] })
  expect(view.get('.chart-empty').text()).toBe('No scores available to plot yet.')
  expect(view.find('svg').exists()).toBe(false)
})

it('lists one reading for a single valid point without drawing a line', () => {
  const view = mount(ScoreChart, { props: { trials: [trial(0.5, 2)] } })
  expect(view.findAll('circle')).toHaveLength(1)
  expect(view.get('circle.best').text()).toContain('0.5000')
  expect(view.find('polyline').exists()).toBe(false)
  expect(view.findAll('details.chart-data ol li').map((item) => item.text())).toEqual([
    `1.2.2 · ${formatScore(0.5)}`,
  ])
})
