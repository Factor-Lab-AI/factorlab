// @vitest-environment jsdom
import { afterEach, expect, it } from 'vitest'
import { nextTick } from 'vue'
import { enableAutoUnmount, mount } from '@vue/test-utils'
import StagesPanel from './StagesPanel.vue'
import { setLocale } from '../../studio/i18n'

enableAutoUnmount(afterEach)
afterEach(() => {
  setLocale('zh-CN')
})

const stages = [
  {
    index: 0,
    role: 'researcher',
    profile_id: 'manual',
    proposal: { factor_id: 'B05', horizon: 2, note: '先试低波动' },
  },
  {
    index: 1,
    role: 'reviewer',
    profile_id: 'p1',
    proposal: { approve: false, note: '风险高' },
  },
]

it('renders the default Chinese stage table structure and content', () => {
  const view = mount(StagesPanel, { props: { stages } })

  const panel = view.get('section.stages-panel')
  expect(panel.attributes('aria-label')).toBe('阶段复盘')
  expect(view.get('.eyebrow').text()).toBe('审计')
  expect(view.get('h2').text()).toBe('阶段复盘')
  expect(view.get('.section-head .muted').text()).toBe('共 2 条')
  expect(view.find('table.stages-table').exists()).toBe(true)
  expect(view.findAll('table.stages-table thead th').map((th) => th.text())).toEqual([
    '候选',
    '角色',
    '执行方',
    '提案摘要',
    '原始提案',
  ])

  const rows = view.findAll('table.stages-table tbody tr')
  expect(rows).toHaveLength(2)
  expect(rows[0].findAll('td').slice(0, 4).map((td) => td.text())).toEqual([
    '#1',
    '研究员',
    '人工',
    'factor_id B05 · horizon 2 · 说明 先试低波动',
  ])
  expect(rows[0].find('details summary').text()).toBe('查看')
  expect(rows[0].get('code.code-block').text()).toBe(
    '{\n  "factor_id": "B05",\n  "horizon": 2,\n  "note": "先试低波动"\n}',
  )
  expect(rows[1].findAll('td').slice(0, 4).map((td) => td.text())).toEqual([
    '#2',
    '审查',
    '配置 p1',
    '驳回 · 风险高',
  ])
  expect(rows[1].find('details summary').text()).toBe('查看')
  expect(rows[1].get('code.code-block').text()).toBe(
    '{\n  "approve": false,\n  "note": "风险高"\n}',
  )
})

it('shows the Chinese empty state when there are no stage rows', () => {
  const view = mount(StagesPanel, { props: { stages: [] } })
  expect(view.find('.stages-empty').text()).toBe('尚无逐角色阶段记录。')
  expect(view.find('table.stages-table').exists()).toBe(false)
  expect(view.get('.section-head .muted').text()).toBe('共 0 条')

  const missing = mount(StagesPanel, { props: {} })
  expect(missing.find('.stages-empty').text()).toBe('尚无逐角色阶段记录。')
})

it('reactively switches fixed wording to English after mounting without changing data', async () => {
  const view = mount(StagesPanel, { props: { stages } })
  expect(view.get('section.stages-panel').attributes('aria-label')).toBe('阶段复盘')

  setLocale('en')
  await nextTick()

  expect(view.get('section.stages-panel').attributes('aria-label')).toBe('Stage review')
  expect(view.get('.eyebrow').text()).toBe('Audit')
  expect(view.get('h2').text()).toBe('Stage review')
  expect(view.get('.section-head .muted').text()).toBe('2 items')
  expect(view.findAll('table.stages-table thead th').map((th) => th.text())).toEqual([
    'Trial',
    'Role',
    'Handler',
    'Proposal summary',
    'Raw proposal',
  ])

  const rows = view.findAll('table.stages-table tbody tr')
  expect(rows).toHaveLength(2)
  expect(rows[0].findAll('td').slice(0, 4).map((td) => td.text())).toEqual([
    '#1',
    'Researcher',
    'Manual',
    'factor_id B05 · horizon 2 · Note 先试低波动',
  ])
  expect(rows[0].get('code.code-block').text()).toBe(
    '{\n  "factor_id": "B05",\n  "horizon": 2,\n  "note": "先试低波动"\n}',
  )
  expect(rows[1].findAll('td').slice(0, 4).map((td) => td.text())).toEqual([
    '#2',
    'Reviewer',
    'Profile p1',
    'Reject · 风险高',
  ])
  expect(rows[1].find('details summary').text()).toBe('View')

  setLocale('zh-CN')
  await nextTick()
  expect(view.get('h2').text()).toBe('阶段复盘')
})

it('switches the empty state wording to English', async () => {
  const view = mount(StagesPanel, { props: { stages: [] } })
  setLocale('en')
  await nextTick()
  expect(view.find('.stages-empty').text()).toBe('No per-role stage records yet.')
  expect(view.get('.section-head .muted').text()).toBe('0 items')
  expect(view.get('.eyebrow').text()).toBe('Audit')
})
