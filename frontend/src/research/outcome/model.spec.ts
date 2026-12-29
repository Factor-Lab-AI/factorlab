import { expect, it } from 'vitest'
import {
  ROLE_LABELS,
  ROLE_ORDER,
  describeProposal,
  designOf,
  modeLabel,
  roleLabel,
  roleSourceLabel,
  rolesSummary,
  safePretty,
  stageRows,
} from './model'

it('formats_roles_modes_proposals_and_json', () => {
  expect(ROLE_ORDER).toEqual(['lead', 'researcher', 'engineer', 'reviewer', 'analyst'])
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
  expect(roleLabel('constructor')).toBe('constructor')
  expect(roleLabel('')).toBe('—')
  expect(roleLabel('   ')).toBe('—')
  expect(roleLabel(null)).toBe('—')
  expect(roleLabel(7)).toBe('—')

  expect(roleSourceLabel('')).toBe('脚本')
  expect(roleSourceLabel('   ')).toBe('脚本')
  expect(roleSourceLabel(null)).toBe('脚本')
  expect(roleSourceLabel(7)).toBe('脚本')
  expect(roleSourceLabel('manual')).toBe('人工')
  expect(roleSourceLabel(' manual ')).toBe('人工')
  expect(roleSourceLabel('p1')).toBe('配置 p1')
  expect(roleSourceLabel(' p1 ')).toBe('配置 p1')
  expect(roleSourceLabel('0123456789abcdef')).toBe('配置 0123456789')
  expect(roleSourceLabel('  abcdefabcdef  ')).toBe('配置 abcdefabcd')

  expect(
    rolesSummary({ lead: 'manual', researcher: '', engineer: 'p1', reviewer: 'manual' }),
  ).toBe('负责人 人工 · 研究员 脚本 · 算法 配置 p1 · 审查 人工 · 复盘 脚本')
  expect(rolesSummary({ lead: '  manual  ', analyst: '  ' })).toBe(
    '负责人 人工 · 研究员 脚本 · 算法 脚本 · 审查 脚本 · 复盘 脚本',
  )
  expect(rolesSummary({ lead: 'p1', extra: 'ignored' })).toBe(
    '负责人 配置 p1 · 研究员 脚本 · 算法 脚本 · 审查 脚本 · 复盘 脚本',
  )
  expect(rolesSummary(null)).toBe('负责人 脚本 · 研究员 脚本 · 算法 脚本 · 审查 脚本 · 复盘 脚本')
  expect(rolesSummary('bad')).toBe('负责人 脚本 · 研究员 脚本 · 算法 脚本 · 审查 脚本 · 复盘 脚本')

  expect(modeLabel('explore')).toBe('探索')
  expect(modeLabel(' explore ')).toBe('探索')
  expect(modeLabel('batch')).toBe('batch')
  expect(modeLabel(' custom ')).toBe('custom')
  expect(modeLabel('')).toBe('—')
  expect(modeLabel('   ')).toBe('—')
  expect(modeLabel(null)).toBe('—')
  expect(modeLabel(7)).toBe('—')

  expect(safePretty({ a: 1, b: [2] })).toBe('{\n  "a": 1,\n  "b": [\n    2\n  ]\n}')
  expect(safePretty(undefined)).toBe('—')
  expect(safePretty(null)).toBe('null')
  expect(safePretty('text')).toBe('"text"')
  expect(safePretty(5)).toBe('5')
  expect(safePretty(10n)).toBe('10')
  const cyclic: Record<string, unknown> = {}
  cyclic.self = cyclic
  expect(safePretty(cyclic)).toBe('[object Object]')
  expect(safePretty(() => 1)).toContain('=>')

  expect(describeProposal('lead', null)).toBe('—')
  expect(describeProposal('lead', undefined)).toBe('—')
  expect(describeProposal('analyst', '  abc  ')).toBe('abc')
  expect(describeProposal('analyst', '')).toBe('—')
  expect(describeProposal('analyst', '   ')).toBe('—')
  expect(describeProposal('analyst', 42)).toBe('42')
  expect(describeProposal('analyst', true)).toBe('true')
  expect(describeProposal('analyst', [1, 2])).toBe('[\n  1,\n  2\n]')

  expect(describeProposal('reviewer', { approve: true })).toBe('同意')
  expect(describeProposal(' reviewer ', { approve: true })).toBe('同意')
  expect(describeProposal('reviewer', { approve: false })).toBe('驳回')
  expect(describeProposal('reviewer', { approve: false, note: ' 风险高 ' })).toBe('驳回 · 风险高')
  expect(describeProposal('reviewer', { approve: true, note: ' 通过 ' })).toBe('同意 · 通过')
  expect(describeProposal('reviewer', { note: 'x' })).toBe('未表态 · x')
  expect(describeProposal('reviewer', { approve: 'yes' })).toBe('未表态')
  expect(describeProposal('reviewer', { approve: 'yes', note: ' hmm ' })).toBe('未表态 · hmm')
  expect(describeProposal('reviewer', { approve: true, note: 7 })).toBe('同意')

  expect(describeProposal('researcher', { lookback: 8, note: '继续' })).toBe(
    'lookback 8 · 说明 继续',
  )
  expect(describeProposal('researcher', { note: '继续' })).toBe('继续')
  expect(describeProposal('researcher', { note: ' 继续 ' })).toBe('继续')
  expect(describeProposal('researcher', {})).toBe('—')
  expect(describeProposal('researcher', { note: '' })).toBe('—')
  expect(describeProposal('researcher', { note: '   ' })).toBe('—')
  expect(describeProposal('researcher', { approve: true })).toBe('approve true')
  expect(describeProposal('researcher', { approve: true, lookback: 3 })).toBe('approve true · lookback 3')
  expect(
    describeProposal('engineer', {
      a: ' x ',
      b: true,
      c: false,
      d: 0,
      e: null,
      f: undefined,
      g: '',
      h: [1, 2],
      i: { k: 1 },
      note: ' 说明 ',
    }),
  ).toBe('a x · b true · c false · d 0 · h [1,2] · i {"k":1} · 说明 说明')
  expect(describeProposal('lead', { note: 'n', alpha: 1, beta: { z: [1] } })).toBe(
    'alpha 1 · beta {"z":[1]} · 说明 n',
  )
  expect(describeProposal('lead', { beta: 2, note: 'n', alpha: 1 })).toBe(
    'beta 2 · alpha 1 · 说明 n',
  )
  expect(describeProposal('lead', { a: 1, note: 7 })).toBe('a 1')
  const cyclicValue: Record<string, unknown> = {}
  cyclicValue.self = cyclicValue
  expect(describeProposal('lead', { weird: cyclicValue })).toBe('weird [object Object]')
  expect(describeProposal('lead', { f: () => 1 })).toBe('—')
})

it('normalizes_design_and_builds_stage_rows', () => {
  expect(designOf(null)).toBeNull()
  expect(designOf(undefined)).toBeNull()
  expect(designOf([])).toBeNull()
  expect(designOf('bad')).toBeNull()
  expect(designOf({})).toBeNull()
  expect(designOf({ config: null })).toBeNull()
  expect(designOf({ config: 'bad' })).toBeNull()
  expect(designOf({ config: {} })).toBeNull()
  expect(designOf({ config: { design: null } })).toBeNull()
  expect(designOf({ config: { design: 'bad' } })).toBeNull()
  expect(designOf({ config: { design: [] } })).toBeNull()
  expect(designOf({ config: { design: { version: 1 } } })).toBeNull()
  expect(designOf({ config: { design: { version: '2' } } })).toBeNull()

  const rawDesign = {
    version: 2,
    mode: ' explore ',
    hypothesis: ' 假设 ',
    formula: ' rank(B07)-rank(B05) ',
    roles: { lead: 'manual', researcher: ' p1 ', engineer: 7, extra: 'x' },
    max_calls: 5,
    role_limits: { lead: 3, researcher: '5', engineer: 10001, analyst: 2.5, unknown: 9 },
    parent: { run_id: 'run-1', index: 2 },
    template_id: 'tpl-1',
    confirm_calls: true,
  }
  const job = { config: { design: rawDesign } }
  const before = JSON.stringify(job)
  expect(designOf(job)).toEqual({
    version: 2,
    mode: 'explore',
    hypothesis: '假设',
    formula: 'rank(B07)-rank(B05)',
    roles: { lead: 'manual', researcher: 'p1', engineer: '', reviewer: '', analyst: '' },
    max_calls: 5,
    role_limits: { lead: 3 },
  })
  expect(JSON.stringify(job)).toBe(before)

  const noLimits = designOf({
    config: {
      design: {
        version: 2,
        mode: 7,
        hypothesis: 9,
        formula: null,
        roles: 'bad',
        max_calls: '5',
        role_limits: { researcher: '5', engineer: 10001, reviewer: 2.5, extra: 4 },
      },
    },
  })
  expect(noLimits).toEqual({
    version: 2,
    mode: '',
    hypothesis: '',
    formula: '',
    roles: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' },
    max_calls: 0,
  })
  expect(noLimits).not.toBeNull()
  expect('role_limits' in (noLimits as object)).toBe(false)
  expect(designOf({ config: { design: { version: 2, max_calls: 0 } } })!.max_calls).toBe(0)
  for (const maxCalls of [
    -3,
    4.5,
    Number.NaN,
    Number.POSITIVE_INFINITY,
    '5',
    null,
    true,
    undefined,
  ]) {
    expect(designOf({ config: { design: { version: 2, max_calls: maxCalls } } })!.max_calls).toBe(0)
  }
  expect(designOf({ config: { design: { version: 2, max_calls: 4 } } })!.max_calls).toBe(4)
  const limited = designOf({
    config: { design: { version: 2, role_limits: { lead: 0, analyst: 4 } } },
  })
  expect(limited).not.toBeNull()
  expect(limited!.role_limits).toEqual({ lead: 0, analyst: 4 })
  const stringLimits = designOf({
    config: { design: { version: 2, role_limits: { lead: '5' } } },
  })
  expect(stringLimits).not.toBeNull()
  expect('role_limits' in (stringLimits as object)).toBe(false)

  expect(stageRows(null)).toEqual([])
  expect(stageRows('bad')).toEqual([])
  expect(stageRows({})).toEqual([])
  const rows = stageRows([
    {
      index: 0,
      role: 'researcher',
      profile_id: 'manual',
      proposal: { factor_id: 'B05', horizon: 2, note: '先试低波动' },
    },
    { index: 0, role: ' reviewer ', profile_id: '', proposal: { approve: true } },
    { role: 'lead', profile_id: 'p1', proposal: { note: '继续' } },
    { index: -5, role: 'analyst', proposal: null },
    { index: 1.5, role: 'engineer', profile_id: 7, proposal: ' raw ' },
    { index: '2', role: 5, proposal: {} },
    null,
    'bad',
    ['skip'],
  ])
  expect(rows).toHaveLength(6)
  expect(rows[0]).toEqual({
    index: 0,
    role: 'researcher',
    roleLabel: '研究员',
    profileId: 'manual',
    sourceLabel: '人工',
    proposalText: 'factor_id B05 · horizon 2 · 说明 先试低波动',
    proposalJson: '{\n  "factor_id": "B05",\n  "horizon": 2,\n  "note": "先试低波动"\n}',
  })
  expect(rows[1]).toEqual({
    index: 0,
    role: 'reviewer',
    roleLabel: '审查',
    profileId: '',
    sourceLabel: '脚本',
    proposalText: '同意',
    proposalJson: '{\n  "approve": true\n}',
  })
  expect(rows[2]).toEqual({
    index: 2,
    role: 'lead',
    roleLabel: '负责人',
    profileId: 'p1',
    sourceLabel: '配置 p1',
    proposalText: '继续',
    proposalJson: '{\n  "note": "继续"\n}',
  })
  expect(rows[3]).toEqual({
    index: 3,
    role: 'analyst',
    roleLabel: '复盘',
    profileId: '',
    sourceLabel: '脚本',
    proposalText: '—',
    proposalJson: 'null',
  })
  expect(rows[4]).toEqual({
    index: 4,
    role: 'engineer',
    roleLabel: '算法',
    profileId: '',
    sourceLabel: '脚本',
    proposalText: 'raw',
    proposalJson: '" raw "',
  })
  expect(rows[5]).toEqual({
    index: 5,
    role: '',
    roleLabel: '—',
    profileId: '',
    sourceLabel: '脚本',
    proposalText: '—',
    proposalJson: '{}',
  })
  expect(stageRows([{ index: 3, role: 'lead', profile_id: 'p2', proposal: undefined }])).toEqual([
    {
      index: 3,
      role: 'lead',
      roleLabel: '负责人',
      profileId: 'p2',
      sourceLabel: '配置 p2',
      proposalText: '—',
      proposalJson: '—',
    },
  ])
})

it('reports the responder and distinguishes project parameters from review votes', () => {
  const stages = [
    { index: 1, role: 'researcher', profile_id: 'start', reply_profile_id: 'replacement', proposal: { approve: false, note: '参数' } },
    { index: 1, role: 'engineer', profile_id: 'start', reply_profile_id: 'manual', proposal: { approve: 3 } },
    { index: 1, role: 'reviewer', profile_id: 'same', reply_profile_id: 'same', proposal: { approve: false } },
    { index: 2, role: 'lead', profile_id: 'legacy', proposal: { note: '方向' } },
  ]
  const rows = stageRows(stages)
  expect(rows.map(r => r.sourceLabel)).toEqual(['配置 replacemen', '人工', '配置 same', '配置 legacy'])
  expect(rows.map(r => r.proposalText)).toEqual(['approve false · 说明 参数', 'approve 3', '驳回', '方向'])
  expect(rows[0].profileId).toBe('start')
  expect(stages[0].profile_id).toBe('start')
})

