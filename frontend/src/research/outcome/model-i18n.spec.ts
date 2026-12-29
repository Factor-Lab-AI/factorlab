import { afterEach, expect, it } from 'vitest'
import { setLocale } from '../../studio/i18n'
import {
  ROLE_LABELS,
  describeProposal,
  modeLabel,
  roleLabel,
  roleSourceLabel,
  rolesSummary,
  stageRows,
} from './model'

afterEach(() => {
  setLocale('zh-CN')
})

it('keeps default Chinese wording and exact role labels', () => {
  expect(ROLE_LABELS).toEqual({
    lead: '负责人',
    researcher: '研究员',
    engineer: '算法',
    reviewer: '审查',
    analyst: '复盘',
  })
  expect(roleLabel('lead')).toBe('负责人')
  expect(roleLabel('researcher')).toBe('研究员')
  expect(roleLabel('engineer')).toBe('算法')
  expect(roleLabel('reviewer')).toBe('审查')
  expect(roleLabel('analyst')).toBe('复盘')
  expect(roleLabel(' other ')).toBe('other')
  expect(roleLabel('')).toBe('—')
  expect(roleSourceLabel('')).toBe('脚本')
  expect(roleSourceLabel('manual')).toBe('人工')
  expect(roleSourceLabel('p1')).toBe('配置 p1')
  expect(modeLabel('explore')).toBe('探索')
  expect(modeLabel('batch')).toBe('batch')
  expect(rolesSummary({ lead: 'manual', researcher: '', engineer: 'p1' })).toBe(
    '负责人 人工 · 研究员 脚本 · 算法 配置 p1 · 审查 脚本 · 复盘 脚本',
  )
  expect(describeProposal('reviewer', { approve: true, note: ' 通过 ' })).toBe('同意 · 通过')
  expect(describeProposal('reviewer', { approve: false, note: ' 风险高 ' })).toBe('驳回 · 风险高')
  expect(describeProposal('reviewer', { note: 'x' })).toBe('未表态 · x')
  expect(describeProposal('researcher', { lookback: 8, note: '继续' })).toBe(
    'lookback 8 · 说明 继续',
  )
})

it('translates role wording after switching locale without translating business values', () => {
  setLocale('en')

  expect(roleLabel('lead')).toBe('Lead')
  expect(roleLabel('researcher')).toBe('Researcher')
  expect(roleLabel('engineer')).toBe('Engineer')
  expect(roleLabel('reviewer')).toBe('Reviewer')
  expect(roleLabel('analyst')).toBe('Analyst')
  expect(roleLabel(' other ')).toBe('other')
  expect(roleLabel('constructor')).toBe('constructor')
  expect(roleLabel('')).toBe('—')
  expect(roleLabel(null)).toBe('—')

  expect(roleSourceLabel('')).toBe('Script')
  expect(roleSourceLabel('   ')).toBe('Script')
  expect(roleSourceLabel(null)).toBe('Script')
  expect(roleSourceLabel('manual')).toBe('Manual')
  expect(roleSourceLabel(' manual ')).toBe('Manual')
  expect(roleSourceLabel('p1')).toBe('Profile p1')
  expect(roleSourceLabel('0123456789abcdef')).toBe('Profile 0123456789')

  expect(
    rolesSummary({ lead: 'manual', researcher: '', engineer: 'p1', reviewer: 'manual' }),
  ).toBe('Lead Manual · Researcher Script · Engineer Profile p1 · Reviewer Manual · Analyst Script')
  expect(rolesSummary(null)).toBe(
    'Lead Script · Researcher Script · Engineer Script · Reviewer Script · Analyst Script',
  )

  expect(modeLabel('explore')).toBe('Explore')
  expect(modeLabel(' explore ')).toBe('Explore')
  expect(modeLabel('batch')).toBe('batch')
  expect(modeLabel('')).toBe('—')
  expect(modeLabel(null)).toBe('—')

  expect(describeProposal('reviewer', { approve: true })).toBe('Approve')
  expect(describeProposal(' reviewer ', { approve: true })).toBe('Approve')
  expect(describeProposal('reviewer', { approve: false })).toBe('Reject')
  expect(describeProposal('reviewer', { approve: false, note: ' 风险高 ' })).toBe(
    'Reject · 风险高',
  )
  expect(describeProposal('reviewer', { approve: true, note: ' 通过 ' })).toBe(
    'Approve · 通过',
  )
  expect(describeProposal('reviewer', { note: 'x' })).toBe('Undecided · x')
  expect(describeProposal('reviewer', { approve: 'yes' })).toBe('Undecided')

  expect(describeProposal('researcher', { lookback: 8, note: '继续' })).toBe(
    'lookback 8 · Note 继续',
  )
  expect(describeProposal('researcher', { note: '继续' })).toBe('继续')
  expect(describeProposal('researcher', { approve: true })).toBe('approve true')
  expect(describeProposal('engineer', { a: ' x ', h: [1, 2], note: ' 说明 ' })).toBe(
    'a x · h [1,2] · Note 说明',
  )
  expect(describeProposal('lead', null)).toBe('—')
  expect(describeProposal('lead', {})).toBe('—')

  const rows = stageRows([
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
  ])
  expect(rows.map((row) => row.roleLabel)).toEqual(['Researcher', 'Reviewer'])
  expect(rows.map((row) => row.sourceLabel)).toEqual(['Manual', 'Profile p1'])
  expect(rows.map((row) => row.proposalText)).toEqual([
    'factor_id B05 · horizon 2 · Note 先试低波动',
    'Reject · 风险高',
  ])
  expect(rows[0].proposalJson).toContain('"factor_id": "B05"')
})

it('switches wording back to Chinese after locale changes again', () => {
  setLocale('en')
  expect(roleLabel('lead')).toBe('Lead')
  expect(modeLabel('explore')).toBe('Explore')
  setLocale('zh-CN')
  expect(roleLabel('lead')).toBe('负责人')
  expect(modeLabel('explore')).toBe('探索')
  expect(describeProposal('researcher', { lookback: 8, note: '继续' })).toBe(
    'lookback 8 · 说明 继续',
  )
})
