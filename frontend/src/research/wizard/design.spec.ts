import { expect, it } from 'vitest'
import {
  DEFAULT_MAX_CALLS,
  ROLE_KEYS,
  ROLE_META,
  buildDesignPayload,
  buildManualProposal,
  defaultExploreDesign,
  emptyRoles,
  handoffAllowed,
  normalizeDesignConfig,
  normalizeRoles,
  parseTeamResponse,
  proposalFields,
  rolesHaveAutomaticCall,
  validateDesign,
} from './design'
import type { DesignRoles, ProposalValues } from './design'

const blankRoles = () => ({
  lead: '',
  researcher: '',
  engineer: '',
  reviewer: '',
  analyst: '',
})

it('exposes_role_metadata_and_defaults', () => {
  expect(ROLE_KEYS).toEqual(['lead', 'researcher', 'engineer', 'reviewer', 'analyst'])
  expect(Object.keys(ROLE_META)).toEqual([...ROLE_KEYS])
  expect(ROLE_META.lead.label).toBe('负责人')
  expect(ROLE_META.researcher.label).toBe('研究员')
  expect(ROLE_META.engineer.label).toBe('算法')
  expect(ROLE_META.reviewer.label).toBe('审查')
  expect(ROLE_META.analyst.label).toBe('复盘')
  expect(ROLE_META.researcher.duty).toBe('提出候选参数或改进建议')
  expect(ROLE_META.engineer.duty).toBe('细化算法与可执行参数')
  expect(ROLE_META.reviewer.duty).toBe('决定是否计算当前候选')
  expect(ROLE_META.analyst.duty).toBe('从第 2 次尝试起总结上次结果')
  expect(ROLE_META.lead.duty).not.toBe('')
  expect(DEFAULT_MAX_CALLS).toBe(12)
})

it('normalizes_roles_and_design_configs', () => {
  const first = emptyRoles()
  expect(first).toEqual(blankRoles())
  first.lead = 'changed'
  const second = emptyRoles()
  expect(second).toEqual(blankRoles())
  expect(second).not.toBe(first)

  expect(normalizeRoles(null)).toEqual(blankRoles())
  expect(normalizeRoles([])).toEqual(blankRoles())
  expect(normalizeRoles('bad')).toEqual(blankRoles())
  expect(normalizeRoles(7, { lead: 'fallback' } as unknown as DesignRoles)).toEqual(blankRoles())

  const fallback = {
    lead: ' fb-lead ',
    researcher: ' fb-researcher ',
    engineer: 5,
    reviewer: 'fb-reviewer',
    analyst: ' fb-analyst ',
  } as unknown as DesignRoles
  const normalized = normalizeRoles(
    {
      lead: ' p-lead ',
      researcher: 7,
      engineer: '',
      reviewer: ' manual ',
      analyst: '   ',
      extra: 'ignored',
    },
    fallback,
  )
  expect(normalized).toEqual({
    lead: 'p-lead',
    researcher: 'fb-researcher',
    engineer: '',
    reviewer: 'manual',
    analyst: '',
  })
  expect(Object.keys(normalized)).toEqual([...ROLE_KEYS])
  expect(normalizeRoles({ lead: 5 }, fallback)).toEqual({
    lead: 'fb-lead',
    researcher: 'fb-researcher',
    engineer: '',
    reviewer: 'fb-reviewer',
    analyst: 'fb-analyst',
  })
  expect(normalizeRoles({ lead: ' a ' }, fallback).lead).toBe('a')
  expect(normalizeRoles({}, null)).toEqual(blankRoles())

  expect(parseTeamResponse({})).toEqual(blankRoles())
  expect(parseTeamResponse({ lead: ' p-lead ', engineer: 9, extra: 'x' })).toEqual({
    lead: 'p-lead',
    researcher: '',
    engineer: '',
    reviewer: '',
    analyst: '',
  })
  expect(parseTeamResponse(null)).toBeNull()
  expect(parseTeamResponse([])).toBeNull()
  expect(parseTeamResponse('bad')).toBeNull()
  expect(parseTeamResponse(7)).toBeNull()

  const design = defaultExploreDesign()
  expect(design).toEqual({
    version: 2,
    mode: 'explore',
    hypothesis: '',
    formula: '',
    roles: blankRoles(),
    max_calls: 12,
    role_limits: {},
  })
  design.roles.lead = 'mutated'
  design.role_limits.lead = 9
  const fresh = defaultExploreDesign()
  expect(fresh.roles.lead).toBe('')
  expect(fresh.role_limits).toEqual({})
  expect(fresh).not.toBe(design)
})

it('normalizes_design_configs_and_builds_payloads', () => {
  expect(normalizeDesignConfig(null)).toBeNull()
  expect(normalizeDesignConfig([])).toBeNull()
  expect(normalizeDesignConfig('bad')).toBeNull()
  expect(normalizeDesignConfig(7)).toBeNull()

  const raw = {
    version: 1,
    mode: 'other',
    hypothesis: 'ignored text',
    formula: 'ignored expression',
    roles: { lead: ' p-lead ', researcher: 7, extra: 'x' },
    max_calls: ' 0042 ',
    role_limits: {
      lead: '5',
      researcher: '   ',
      engineer: 10001,
      reviewer: 2.5,
      analyst: '9',
      extra: 3,
    },
    template_id: 'tpl-1',
    parent: { run_id: 'run-1', index: 1 },
    service_pins: ['pin'],
    confirm_calls: true,
  }
  const before = JSON.stringify(raw)
  expect(normalizeDesignConfig(raw)).toEqual({
    version: 2,
    mode: 'explore',
    hypothesis: 'ignored text',
    formula: '',
    roles: { lead: 'p-lead', researcher: '', engineer: '', reviewer: '', analyst: '' },
    max_calls: 42,
    role_limits: { lead: 5, analyst: 9 },
  })
  expect(JSON.stringify(raw)).toBe(before)

  expect(normalizeDesignConfig({ max_calls: 0 })!.max_calls).toBe(0)
  expect(normalizeDesignConfig({ max_calls: '0' })!.max_calls).toBe(0)
  expect(normalizeDesignConfig({ max_calls: 10000 })!.max_calls).toBe(10000)
  expect(normalizeDesignConfig({ max_calls: '10000' })!.max_calls).toBe(10000)
  for (const invalid of ['10001', -1, 1.5, '1.5', '', '  ', true, null, undefined, Number.NaN, Number.POSITIVE_INFINITY]) {
    expect(normalizeDesignConfig({ max_calls: invalid })!.max_calls).toBe(DEFAULT_MAX_CALLS)
  }
  expect(normalizeDesignConfig({ role_limits: null })!.role_limits).toEqual({})
  expect(normalizeDesignConfig({ role_limits: [] })!.role_limits).toEqual({})
  expect(
    normalizeDesignConfig({
      role_limits: {
        lead: '   ',
        researcher: ' 10 ',
        engineer: '-1',
        reviewer: 10001,
        analyst: true,
        unknown: 5,
      },
    })!.role_limits,
  ).toEqual({ researcher: 10 })

  const roles = { lead: ' p1 ', reviewer: 'manual', extra: 'x' }
  const limits = { lead: ' 5 ', researcher: '', engineer: 0, reviewer: '10001', extra: 3 }
  const rolesBefore = JSON.stringify(roles)
  const limitsBefore = JSON.stringify(limits)
  const payload = buildDesignPayload({ roles, maxCalls: ' 12 ', roleLimits: limits })
  expect(payload).toEqual({
    version: 2,
    mode: 'explore',
    hypothesis: '',
    formula: '',
    roles: { lead: 'p1', researcher: '', engineer: '', reviewer: 'manual', analyst: '' },
    max_calls: 12,
    role_limits: { lead: 5, engineer: 0 },
  })
  expect(Object.keys(payload).sort()).toEqual([
    'formula',
    'hypothesis',
    'max_calls',
    'mode',
    'role_limits',
    'roles',
    'version',
  ])
  expect(JSON.stringify(roles)).toBe(rolesBefore)
  expect(JSON.stringify(limits)).toBe(limitsBefore)

  expect(buildDesignPayload({ roles: null, maxCalls: 5 }).max_calls).toBe(5)
  expect(buildDesignPayload({ roles: null, maxCalls: 0 }).max_calls).toBe(0)
  expect(buildDesignPayload({ roles: null, maxCalls: '001' }).max_calls).toBe(1)
  for (const invalid of [-1, 1.5, '1.5', '', ' ', true, null, undefined, Number.NaN, 'abc']) {
    expect(buildDesignPayload({ roles: null, maxCalls: invalid }).max_calls).toBe(0)
  }
  expect(buildDesignPayload({ roles: null, maxCalls: 1 }).role_limits).toEqual({})
  expect(buildDesignPayload({ roles: null, maxCalls: 1, roleLimits: null }).role_limits).toEqual({})
  expect(buildDesignPayload({ roles: null, maxCalls: 1, roleLimits: [] }).role_limits).toEqual({})
  expect(
    buildDesignPayload({
      roles: null,
      maxCalls: 1,
      roleLimits: { lead: ' ', researcher: ' 5 ', engineer: 0, reviewer: '10001', analyst: 'abc' },
    }).role_limits,
  ).toEqual({ researcher: 5, engineer: 0 })
})

it('preserves_hypothesis_text_and_limits_unicode_length', () => {
  const text = '  动量延续\n第二行 😀 emoji  '
  const exact500 = '😀'.repeat(500)
  expect(Array.from(exact500).length).toBe(500)
  expect(exact500.length).toBe(1000)

  expect(normalizeDesignConfig({ version: 2, mode: 'explore', hypothesis: text })!.hypothesis).toBe(text)
  expect(normalizeDesignConfig({ hypothesis: text })!.hypothesis).toBe(text)
  expect(normalizeDesignConfig({ hypothesis: exact500 })!.hypothesis).toBe(exact500)
  expect(normalizeDesignConfig({ hypothesis: '😀'.repeat(501) })!.hypothesis).toBe('')
  expect(normalizeDesignConfig({ hypothesis: 5 })!.hypothesis).toBe('')
  expect(normalizeDesignConfig({ hypothesis: null })!.hypothesis).toBe('')

  expect(
    buildDesignPayload({ roles: blankRoles(), maxCalls: 1, hypothesis: text }),
  ).toEqual({
    version: 2,
    mode: 'explore',
    hypothesis: text,
    formula: '',
    roles: blankRoles(),
    max_calls: 1,
    role_limits: {},
  })
  expect(buildDesignPayload({ roles: null, maxCalls: 1, hypothesis: exact500 }).hypothesis).toBe(exact500)
  expect(buildDesignPayload({ roles: null, maxCalls: 1, hypothesis: '😀'.repeat(501) }).hypothesis).toBe('')
  expect(buildDesignPayload({ roles: null, maxCalls: 1, hypothesis: 7 }).hypothesis).toBe('')

  expect(validateDesign({ roles: blankRoles(), maxCalls: 1, profiles: null })).toEqual([])
  expect(
    validateDesign({ roles: blankRoles(), maxCalls: 1, hypothesis: '', profiles: null }),
  ).toEqual([])
  expect(
    validateDesign({ roles: blankRoles(), maxCalls: 1, hypothesis: exact500, profiles: null }),
  ).toEqual([])
  expect(
    validateDesign({ roles: blankRoles(), maxCalls: 1, hypothesis: '😀'.repeat(501), profiles: null }),
  ).toEqual(['研究假设不能超过 500 个字符'])
  expect(
    validateDesign({ roles: blankRoles(), maxCalls: 1, hypothesis: 5, profiles: null }),
  ).toEqual(['研究假设格式无效'])
})

it('validates_design_roles_limits_and_max_calls', () => {
  const profiles = [
    { id: 'p1', mode: 'cli' },
    { id: 'p2', mode: 'manual' },
  ]
  expect(
    validateDesign({
      roles: { lead: '', researcher: 'manual', engineer: 'p1', reviewer: 'p2', analyst: '' },
      maxCalls: 0,
      roleLimits: { lead: 0, researcher: '5', engineer: 10000 },
      profiles,
    }),
  ).toEqual([])
  expect(
    validateDesign({ roles: blankRoles(), maxCalls: 10000, roleLimits: {}, profiles: null }),
  ).toEqual([])
  expect(
    validateDesign({
      roles: blankRoles(),
      maxCalls: ' 10000 ',
      roleLimits: { lead: undefined, researcher: null, engineer: '   ' },
      profiles,
    }),
  ).toEqual([])
  expect(
    validateDesign({
      roles: blankRoles(),
      maxCalls: ' 040 ',
      roleLimits: { lead: 0, researcher: ' 5 ', engineer: '0007', reviewer: '0', analyst: '10000' },
      profiles,
    }),
  ).toEqual([])
  expect(
    validateDesign({ roles: blankRoles(), maxCalls: 1, roleLimits: null, profiles }),
  ).toEqual([])
  expect(
    validateDesign({ roles: blankRoles(), maxCalls: 1, roleLimits: [], profiles }),
  ).toEqual([])

  expect(
    validateDesign({
      roles: { lead: 'missing', researcher: ' p1 ', engineer: 'manual', reviewer: '', analyst: 7 },
      maxCalls: 1,
      profiles,
    }),
  ).toEqual(['「负责人」所选模型配置不存在，请重新选择'])
  expect(
    validateDesign({
      roles: { lead: 'missing', researcher: 'bad', engineer: 'nope', reviewer: 'gone', analyst: 'x' },
      maxCalls: 1,
      profiles: null,
    }),
  ).toEqual([])
  expect(
    validateDesign({
      roles: { lead: 'missing', researcher: 'bad', engineer: 'nope', reviewer: 'gone', analyst: 'x' },
      maxCalls: 1,
      profiles,
    }),
  ).toEqual([
    '「负责人」所选模型配置不存在，请重新选择',
    '「研究员」所选模型配置不存在，请重新选择',
    '「算法」所选模型配置不存在，请重新选择',
    '「审查」所选模型配置不存在，请重新选择',
    '「复盘」所选模型配置不存在，请重新选择',
  ])

  for (const valid of [0, 10000, '0', ' 5 ', '0007', '10000']) {
    expect(validateDesign({ roles: blankRoles(), maxCalls: valid, profiles: null })).toEqual([])
  }
  for (const invalid of [undefined, null, '', '  ', '1.5', 1.5, -1, '-1', 10001, '10001', true, false, Number.NaN, Number.POSITIVE_INFINITY, '+5', '5.0', 'abc']) {
    expect(validateDesign({ roles: blankRoles(), maxCalls: invalid, profiles: null })).toEqual([
      '模型最大调用次数必须是 0 到 10000 的整数',
    ])
  }

  expect(
    validateDesign({
      roles: blankRoles(),
      maxCalls: 1,
      roleLimits: {
        lead: -1,
        researcher: 2.5,
        engineer: '1.5',
        reviewer: 10001,
        analyst: true,
        other: -1,
      },
      profiles: null,
    }),
  ).toEqual([
    '「负责人」调用上限必须是 0–10000 的整数',
    '「研究员」调用上限必须是 0–10000 的整数',
    '「算法」调用上限必须是 0–10000 的整数',
    '「审查」调用上限必须是 0–10000 的整数',
    '「复盘」调用上限必须是 0–10000 的整数',
  ])
  expect(
    validateDesign({
      roles: blankRoles(),
      maxCalls: 1,
      roleLimits: { other: -1, engineer: -2 },
      profiles: null,
    }),
  ).toEqual(['「算法」调用上限必须是 0–10000 的整数'])

  expect(
    validateDesign({
      roles: { lead: 'missing' },
      maxCalls: 'bad',
      roleLimits: { analyst: 'x' },
      profiles: [{ id: 'p1' }],
    }),
  ).toEqual([
    '「负责人」所选模型配置不存在，请重新选择',
    '模型最大调用次数必须是 0 到 10000 的整数',
    '「复盘」调用上限必须是 0–10000 的整数',
  ])
})

it('detects_automatic_role_calls', () => {
  const profiles = [
    null,
    'bad',
    { id: 'p1', mode: 'manual' },
    { id: 'p2', mode: 'cli' },
    { id: 'p3', mode: 'command' },
    { id: 'p4', mode: 'compatible' },
    { id: 'p5' },
  ] as unknown as readonly { id?: unknown; mode?: unknown }[]

  expect(rolesHaveAutomaticCall(null, profiles)).toBe(false)
  expect(rolesHaveAutomaticCall([], profiles)).toBe(false)
  expect(rolesHaveAutomaticCall('bad', profiles)).toBe(false)
  expect(rolesHaveAutomaticCall({}, profiles)).toBe(false)
  expect(rolesHaveAutomaticCall(blankRoles(), profiles)).toBe(false)
  expect(rolesHaveAutomaticCall({ lead: 5, researcher: '   ' }, profiles)).toBe(false)

  const allManual = {
    lead: 'manual',
    researcher: 'p1',
    engineer: '',
    reviewer: 'manual',
    analyst: 'p1',
  }
  expect(rolesHaveAutomaticCall(allManual, profiles)).toBe(false)
  expect(rolesHaveAutomaticCall(allManual, null)).toBe(true)
  expect(rolesHaveAutomaticCall({ lead: ' p1 ' }, profiles)).toBe(false)
  expect(rolesHaveAutomaticCall({ lead: 'manual' }, null)).toBe(false)

  expect(rolesHaveAutomaticCall({ lead: 'p2' }, profiles)).toBe(true)
  expect(rolesHaveAutomaticCall({ lead: 'p3' }, profiles)).toBe(true)
  expect(rolesHaveAutomaticCall({ lead: 'p4' }, profiles)).toBe(true)
  expect(rolesHaveAutomaticCall({ lead: ' p5 ' }, profiles)).toBe(true)
  expect(rolesHaveAutomaticCall({ lead: 'missing' }, profiles)).toBe(true)
  expect(rolesHaveAutomaticCall({ lead: ' p2 ' }, profiles)).toBe(true)
  expect(rolesHaveAutomaticCall({ analyst: 'p2' }, profiles)).toBe(true)
  expect(rolesHaveAutomaticCall({ lead: 'p1', researcher: 'p2' }, profiles)).toBe(true)
  expect(rolesHaveAutomaticCall({ lead: 'p1' }, null)).toBe(true)
  expect(rolesHaveAutomaticCall({ lead: 'p2' }, null)).toBe(true)
})

it('exposes_handoff_allowed_and_proposal_fields', () => {
  expect(handoffAllowed(null)).toBeNull()
  expect(handoffAllowed([])).toBeNull()
  expect(handoffAllowed('bad')).toBeNull()
  expect(handoffAllowed({})).toBeNull()
  expect(handoffAllowed({ binding: null })).toBeNull()
  expect(handoffAllowed({ binding: [] })).toBeNull()
  expect(handoffAllowed({ binding: {} })).toBeNull()
  expect(handoffAllowed({ binding: { allowed: null } })).toBeNull()
  expect(handoffAllowed({ binding: { allowed: [] } })).toBeNull()
  expect(handoffAllowed({ binding: { allowed: 'bad' } })).toBeNull()

  const allowed = {
    note: { type: 'str' },
    approve: { type: 'bool' },
    lookback: { type: 'int', enum: [5, 3, 8] },
    flag: { enum: [true, false] },
    label: { enum: ['a', 'b'] },
    skipped: { type: 'str' },
    badEnum: { enum: 'not-array' },
  }
  const context = { role: 'researcher', binding: { allowed } }
  expect(handoffAllowed(context)).toBe(allowed)
  expect(proposalFields(null)).toBeNull()
  expect(proposalFields({})).toBeNull()
  expect(proposalFields({ binding: { allowed: {} } })).toBeNull()
  expect(proposalFields({ binding: { allowed: { skipped: { type: 'str' } } } })).toEqual([])
  expect(proposalFields(context)).toEqual([
    { key: 'note', kind: 'note', label: '交接说明' },
    { key: 'approve', kind: 'approve', label: '审查结论' },
    {
      key: 'lookback',
      kind: 'enum',
      label: 'lookback',
      options: [
        { label: '5', value: 0 },
        { label: '3', value: 1 },
        { label: '8', value: 2 },
      ],
    },
    {
      key: 'flag',
      kind: 'enum',
      label: 'flag',
      options: [
        { label: 'true', value: 0 },
        { label: 'false', value: 1 },
      ],
    },
    {
      key: 'label',
      kind: 'enum',
      label: 'label',
      options: [
        { label: 'a', value: 0 },
        { label: 'b', value: 1 },
      ],
    },
  ])
  expect(proposalFields({ binding: { allowed: { note: 'str', extra: null } } })).toEqual([
    { key: 'note', kind: 'note', label: '交接说明' },
  ])
})

it('builds_manual_proposals_from_structured_handoff', () => {
  expect(buildManualProposal(null, {})).toEqual({
    ok: false,
    errors: ['当前交接不支持结构化回复'],
  })
  expect(buildManualProposal({}, {})).toEqual({
    ok: false,
    errors: ['当前交接不支持结构化回复'],
  })
  expect(buildManualProposal({ binding: { allowed: {} } }, {})).toEqual({
    ok: false,
    errors: ['当前交接不支持结构化回复'],
  })

  const exampleContext = {
    role: 'researcher',
    binding: {
      allowed: {
        lookback: { type: 'int', enum: [5, 3, 8] },
        note: { type: 'str' },
      },
    },
  }
  const exampleValues = { lookback: '2', note: ' 试试 8 ' }
  const contextBefore = JSON.stringify(exampleContext)
  const valuesBefore = JSON.stringify(exampleValues)
  expect(buildManualProposal(exampleContext, exampleValues)).toEqual({
    ok: true,
    proposal: { lookback: 8, note: '试试 8' },
  })
  expect(JSON.stringify(exampleContext)).toBe(contextBefore)
  expect(JSON.stringify(exampleValues)).toBe(valuesBefore)
  expect(buildManualProposal({ ...exampleContext, role: ' researcher ' }, { lookback: '0' })).toEqual({
    ok: true,
    proposal: { lookback: 5 },
  })

  const reviewContext = {
    role: 'reviewer',
    binding: { allowed: { approve: { type: 'bool' }, note: { type: 'str' } } },
  }
  expect(buildManualProposal(reviewContext, { approve: 'true' })).toEqual({
    ok: true,
    proposal: { approve: true },
  })
  expect(buildManualProposal(reviewContext, { approve: 'false', note: ' 风险高 ' })).toEqual({
    ok: true,
    proposal: { approve: false, note: '风险高' },
  })
  expect(buildManualProposal(reviewContext, {})).toEqual({
    ok: false,
    errors: ['请选择通过或退回'],
  })
  for (const invalid of ['', 'yes', 'true ', true, null]) {
    expect(
      buildManualProposal(reviewContext, { approve: invalid as unknown as string }),
    ).toEqual({ ok: false, errors: ['请选择通过或退回'] })
  }
  expect(
    buildManualProposal(
      { role: 'reviewer', binding: { allowed: { note: { type: 'str' } } } },
      { note: '只写说明' },
    ),
  ).toEqual({ ok: false, errors: ['请选择通过或退回'] })
  expect(
    buildManualProposal(
      { role: 'reviewer', binding: { allowed: { approve: { type: 'bool' } } } },
      { approve: 'true' },
    ),
  ).toEqual({ ok: true, proposal: { approve: true } })

  const noteOnly = { binding: { allowed: { note: { type: 'str' } } } }
  for (const role of ['lead', 'analyst']) {
    const context = { ...noteOnly, role }
    expect(buildManualProposal(context, { note: ' 继续观察 ' })).toEqual({
      ok: true,
      proposal: { note: '继续观察' },
    })
    expect(buildManualProposal(context, {})).toEqual({
      ok: false,
      errors: ['请填写交接说明'],
    })
    expect(buildManualProposal(context, { note: '   ' })).toEqual({
      ok: false,
      errors: ['请填写交接说明'],
    })
  }
  const leadWithEnum = {
    role: 'lead',
    binding: { allowed: { lookback: { enum: [1, 2] }, note: { type: 'str' } } },
  }
  expect(buildManualProposal(leadWithEnum, { lookback: '1' })).toEqual({
    ok: true,
    proposal: { lookback: 2 },
  })
  expect(buildManualProposal(leadWithEnum, {})).toEqual({ ok: true, proposal: {} })

  const paramsContext = {
    role: 'engineer',
    binding: {
      allowed: {
        lookback: { type: 'int', enum: [5, 3, 8] },
        horizon: { type: 'int', enum: [1, 2] },
        note: { type: 'str' },
      },
    },
  }
  expect(
    buildManualProposal(paramsContext, { lookback: '1', horizon: '0', note: ' 调整 ' }),
  ).toEqual({
    ok: true,
    proposal: { lookback: 3, horizon: 1, note: '调整' },
  })
  for (const role of ['researcher', 'engineer']) {
    expect(buildManualProposal({ ...paramsContext, role }, {})).toEqual({
      ok: false,
      errors: ['请至少选择一个参数'],
    })
    expect(buildManualProposal({ ...paramsContext, role }, { note: '只写说明' })).toEqual({
      ok: false,
      errors: ['请至少选择一个参数'],
    })
    expect(buildManualProposal({ ...paramsContext, role }, { lookback: '  ' })).toEqual({
      ok: false,
      errors: ['请至少选择一个参数'],
    })
    expect(
      buildManualProposal({ ...paramsContext, role }, { lookback: '9' }),
    ).toEqual({
      ok: false,
      errors: ['参数「lookback」取值无效', '请至少选择一个参数'],
    })
    expect(
      buildManualProposal({ ...noteOnly, role }, { note: ' 参数说明 ' }),
    ).toEqual({ ok: true, proposal: { note: '参数说明' } })
    expect(buildManualProposal({ ...noteOnly, role }, {})).toEqual({
      ok: false,
      errors: ['请填写交接说明'],
    })
  }
  for (const invalid of ['1.5', '-1', 'abc', ' 1.0', 1, true, null]) {
    expect(
      buildManualProposal(paramsContext, {
        lookback: invalid as unknown as string,
        horizon: '0',
      }),
    ).toEqual({ ok: false, errors: ['参数「lookback」取值无效'] })
  }
  expect(
    buildManualProposal(
      {
        role: 'researcher',
        binding: {
          allowed: {
            flag: { enum: [true, false] },
            mode: { enum: ['fast', 'slow'] },
            num: { enum: [10, 20] },
            empty: { enum: [] },
          },
        },
      },
      { flag: '0', mode: '1', num: '1' },
    ),
  ).toEqual({
    ok: true,
    proposal: { flag: true, mode: 'slow', num: 20 },
  })
  const types = buildManualProposal(
    {
      role: 'researcher',
      binding: {
        allowed: {
          flag: { enum: [true, false] },
          mode: { enum: ['fast', 'slow'] },
          num: { enum: [10, 20] },
        },
      },
    },
    { flag: '1', mode: '0', num: '0' },
  )
  expect(types.ok).toBe(true)
  if (types.ok) {
    expect(types.proposal.flag).toBe(false)
    expect(types.proposal.mode).toBe('fast')
    expect(types.proposal.num).toBe(10)
  }
  expect(
    buildManualProposal(
      { role: 'researcher', binding: { allowed: { empty: { enum: [] }, other: { enum: [1] } } } },
      { empty: '0', other: '0' },
    ),
  ).toEqual({ ok: false, errors: ['参数「empty」取值无效'] })

  expect(buildManualProposal(noteOnly, {})).toEqual({ ok: true, proposal: {} })
  expect(buildManualProposal(noteOnly, { note: '  ' })).toEqual({ ok: true, proposal: {} })
  expect(buildManualProposal(noteOnly, { note: ' 备注 ' })).toEqual({
    ok: true,
    proposal: { note: '备注' },
  })
  expect(buildManualProposal(noteOnly, { note: 12 as unknown as string })).toEqual({
    ok: false,
    errors: ['交接说明格式无效'],
  })
  expect(buildManualProposal(noteOnly, { note: 'x'.repeat(500) })).toEqual({
    ok: true,
    proposal: { note: 'x'.repeat(500) },
  })
  expect(buildManualProposal(noteOnly, { note: ` ${'x'.repeat(500)} ` })).toEqual({
    ok: true,
    proposal: { note: 'x'.repeat(500) },
  })
  expect(buildManualProposal(noteOnly, { note: 'x'.repeat(501) })).toEqual({
    ok: false,
    errors: ['交接说明不能超过 500 字'],
  })
  expect(buildManualProposal({ ...noteOnly, role: 5 }, {})).toEqual({ ok: true, proposal: {} })
  expect(buildManualProposal({ ...noteOnly, role: 'observer' }, {})).toEqual({
    ok: true,
    proposal: {},
  })
  expect(
    buildManualProposal(
      { binding: { allowed: { approve: { type: 'bool' }, note: { type: 'str' } } } },
      { note: '备注' },
    ),
  ).toEqual({ ok: false, errors: ['请选择通过或退回'] })
  expect(
    buildManualProposal(noteOnly, null as unknown as ProposalValues),
  ).toEqual({ ok: true, proposal: {} })
})

it('ignores_inherited_role_keys', () => {
  const inherited = Object.create({ lead: 'proto', researcher: 'proto-r' })
  inherited.engineer = ' own '
  const fallback = { ...blankRoles(), lead: ' fb ' }
  expect(normalizeRoles(inherited)).toEqual({
    ...blankRoles(),
    engineer: 'own',
  })
  expect(normalizeRoles(inherited, fallback)).toEqual({
    ...blankRoles(),
    lead: 'fb',
    engineer: 'own',
  })
  expect(normalizeRoles({ lead: ' own ' }, fallback).lead).toBe('own')
  expect(parseTeamResponse(inherited)).toEqual({
    ...blankRoles(),
    engineer: 'own',
  })

  const onlyInherited = Object.create({ lead: 'p1' })
  expect(rolesHaveAutomaticCall(inherited, null)).toBe(true)
  expect(rolesHaveAutomaticCall(onlyInherited, null)).toBe(false)
  const profiles = [{ id: 'p1', mode: 'cli' }]
  expect(
    validateDesign({ roles: Object.create({ lead: 'p1' }), maxCalls: 1, profiles }),
  ).toEqual([])
  expect(
    validateDesign({ roles: Object.create({ lead: 'missing' }), maxCalls: 1, profiles }),
  ).toEqual([])
  expect(
    validateDesign({ roles: inherited, maxCalls: 1, profiles }),
  ).toEqual(['「算法」所选模型配置不存在，请重新选择'])
})

it('uses registered enum values even when the key is approve', () => {
  const allowed = { approve: { type: 'int', enum: [2, 1, 3] }, note: { type: 'str' } }
  const context = { role: 'researcher', binding: { allowed } }
  expect(buildManualProposal(context, { approve: '1' })).toEqual({
    ok: true, proposal: { approve: 1 },
  })
  expect(buildManualProposal(context, { approve: 'true' }).ok).toBe(false)
  expect(buildManualProposal(context, { approve: '3' }).ok).toBe(false)
  const reviewer = { role: 'reviewer', binding: { allowed: { approve: { type: 'bool' } } } }
  expect(buildManualProposal(reviewer, { approve: 'false' })).toEqual({
    ok: true, proposal: { approve: false },
  })
})

it('uses a non-calling fallback when there is no design object', () => {
  expect(buildDesignPayload(null as never)).toMatchObject({
    max_calls: 0,
    roles: emptyRoles(),
    role_limits: {},
  })
  expect(validateDesign(null as never)).toContain('模型最大调用次数必须是 0 到 10000 的整数')
})
