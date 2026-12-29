import { reasonLabel } from '../../team/team'
import { expect, it } from 'vitest'
import {
  buildRoleLimitsPayload,
  callStateLabel,
  explainReason,
  formatCostUsd,
  formatElapsedMs,
  isAutoProfile,
  lastRetryableCall,
  normalizeRoleLimitInputs,
  normalizeRoleLimits,
  parseChannels,
  parseModelCalls,
  parseRoleCalls,
  parseTeamTemplates,
  profileDisplay,
  reasonExplanation,
  shortId,
  validateRoleLimits,
} from './studio21'
import type { ChannelInfo, ModelCallInfo } from './studio21'

it('parse_channels_filters_and_normalizes', () => {
  expect(parseChannels(null)).toEqual([])
  expect(parseChannels({ provider: 'codex' })).toEqual([])
  expect(parseChannels('oops')).toEqual([])

  const raw = [
    null,
    'codex',
    ['nested'],
    {},
    { provider: '   ' },
    { provider: 42 },
    {
      provider: ' codex ',
      name: '  Codex CLI  ',
      mode: ' cli ',
      installed: true,
      auth: 'ready',
      revision: ' r1 ',
      description: '  local codex  ',
      models: [
        null,
        'bad',
        { id: '   ', efforts: ['high'] },
        { id: ' gpt-5 ', efforts: [' high ', 'low', 'high', '', 7, '  '] },
        { id: 'gpt-5-mini', efforts: 'high' },
        { id: 'gpt-4o', efforts: null },
      ],
    },
    {
      provider: 'claude',
      name: '   ',
      installed: 'yes',
      auth: 'missing',
      models: 'not-an-array',
    },
    {
      provider: 'manual',
      name: 'Human',
      mode: 7,
      installed: false,
      auth: 'weird',
      revision: 12,
      description: null,
      models: [{ id: ' x ', efforts: ['medium'] }],
    },
    {
      provider: 'ready-channel',
      auth: 'unknown',
      installed: true,
    },
  ]
  const before = JSON.stringify(raw)
  expect(parseChannels(raw)).toEqual([
    {
      provider: 'CODEX',
      name: 'Codex CLI',
      mode: 'cli',
      installed: true,
      auth: 'ready',
      models: [
        { id: 'gpt-5', efforts: ['high', 'low'] },
        { id: 'gpt-5-mini', efforts: [] },
        { id: 'gpt-4o', efforts: [] },
      ],
      revision: 'r1',
      description: 'local codex',
    },
    {
      provider: 'CLAUDE',
      name: 'CLAUDE',
      mode: '',
      installed: false,
      auth: 'missing',
      models: [],
      revision: '',
      description: '',
    },
    {
      provider: 'MANUAL',
      name: 'Human',
      mode: '',
      installed: false,
      auth: 'unknown',
      models: [{ id: 'x', efforts: ['medium'] }],
      revision: '',
      description: '',
    },
    {
      provider: 'READY-CHANNEL',
      name: 'READY-CHANNEL',
      mode: '',
      installed: true,
      auth: 'unknown',
      models: [],
      revision: '',
      description: '',
    },
  ])
  expect(JSON.stringify(raw)).toBe(before)
})

it('parse_role_calls_filters', () => {
  expect(parseRoleCalls(null)).toEqual({})
  expect(parseRoleCalls([])).toEqual({})
  expect(parseRoleCalls('bad')).toEqual({})
  expect(parseRoleCalls({ unknown: 3 })).toEqual({})

  expect(
    parseRoleCalls({
      lead: 0,
      researcher: 12,
      engineer: 1.5,
      reviewer: -1,
      analyst: '4',
      extra: 7,
    }),
  ).toEqual({ lead: 0, researcher: 12 })

  expect(
    parseRoleCalls({
      lead: 3.2,
      researcher: -5,
      engineer: '2',
      reviewer: null,
      analyst: undefined,
    }),
  ).toEqual({})

  expect(parseRoleCalls({ analyst: 100, engineer: 0 })).toEqual({ analyst: 100, engineer: 0 })
  expect(parseRoleCalls({ lead: Number.NaN, researcher: Number.POSITIVE_INFINITY })).toEqual({})
})

it('normalize_role_limits_filters', () => {
  expect(normalizeRoleLimits(null)).toEqual({})
  expect(normalizeRoleLimits([])).toEqual({})
  expect(normalizeRoleLimits('x')).toEqual({})
  expect(normalizeRoleLimits({ other: 10 })).toEqual({})

  expect(
    normalizeRoleLimits({
      lead: 0,
      researcher: 10000,
      engineer: '5',
      reviewer: -1,
      analyst: 10001,
      extra: 3,
    }),
  ).toEqual({ lead: 0, researcher: 10000 })

  expect(
    normalizeRoleLimits({
      lead: 1.5,
      researcher: Number.NaN,
      engineer: Number.POSITIVE_INFINITY,
      reviewer: true,
      analyst: null,
    }),
  ).toEqual({})

  expect(normalizeRoleLimits({ engineer: 42, analyst: 0 })).toEqual({ engineer: 42, analyst: 0 })
})

it('normalize_role_limit_inputs_keeps_form_values', () => {
  expect(normalizeRoleLimitInputs(null)).toEqual({})
  expect(normalizeRoleLimitInputs([])).toEqual({})
  expect(normalizeRoleLimitInputs('bad')).toEqual({})
  expect(normalizeRoleLimitInputs({ other: '1' })).toEqual({})

  expect(
    normalizeRoleLimitInputs({
      lead: ' 5 ',
      researcher: 0,
      engineer: '   ',
      reviewer: 123.5,
      analyst: -3,
      extra: 9,
    }),
  ).toEqual({
    lead: '5',
    researcher: 0,
    engineer: '',
    reviewer: 123.5,
    analyst: -3,
  })

  expect(
    normalizeRoleLimitInputs({
      lead: '',
      researcher: Number.NaN,
      engineer: Number.POSITIVE_INFINITY,
      reviewer: null,
      analyst: true,
    }),
  ).toEqual({ lead: '' })
})

it('validate_role_limits_reports_chinese_errors', () => {
  expect(validateRoleLimits(null)).toEqual([])
  expect(validateRoleLimits([])).toEqual([])
  expect(validateRoleLimits('bad')).toEqual([])

  expect(validateRoleLimits({})).toEqual([])
  expect(
    validateRoleLimits({
      lead: undefined,
      researcher: null,
      engineer: '',
      reviewer: '   ',
      analyst: 0,
    }),
  ).toEqual([])
  expect(
    validateRoleLimits({
      lead: 10000,
      researcher: ' 5 ',
      engineer: '0007',
      reviewer: '0',
      analyst: '10000',
    }),
  ).toEqual([])
  expect(validateRoleLimits({ lead: 0, engineer: 10000, unknown: -1 })).toEqual([])

  expect(
    validateRoleLimits({
      lead: 'abc',
      researcher: '10001',
      engineer: '-1',
      reviewer: '1.5',
      analyst: 10001,
    }),
  ).toEqual([
    '「负责人」调用上限必须是 0–10000 的整数',
    '「研究员」调用上限必须是 0–10000 的整数',
    '「算法」调用上限必须是 0–10000 的整数',
    '「审查」调用上限必须是 0–10000 的整数',
    '「上次复盘」调用上限必须是 0–10000 的整数',
  ])

  expect(
    validateRoleLimits({
      lead: -1,
      researcher: 2.5,
      engineer: Number.NaN,
      reviewer: Number.POSITIVE_INFINITY,
      analyst: true,
    }),
  ).toEqual([
    '「负责人」调用上限必须是 0–10000 的整数',
    '「研究员」调用上限必须是 0–10000 的整数',
    '「算法」调用上限必须是 0–10000 的整数',
    '「审查」调用上限必须是 0–10000 的整数',
    '「上次复盘」调用上限必须是 0–10000 的整数',
  ])

  expect(validateRoleLimits({ researcher: '  ', engineer: '5.0' })).toEqual([
    '「算法」调用上限必须是 0–10000 的整数',
  ])
})

it('build_role_limits_payload_normalizes_inputs', () => {
  expect(buildRoleLimitsPayload(null)).toEqual({})
  expect(buildRoleLimitsPayload([])).toEqual({})
  expect(buildRoleLimitsPayload('bad')).toEqual({})
  expect(buildRoleLimitsPayload({ unknown: 5 })).toEqual({})

  expect(
    buildRoleLimitsPayload({
      lead: 0,
      researcher: ' 5 ',
      engineer: '000',
      reviewer: 10000,
      analyst: '10000',
      extra: 3,
    }),
  ).toEqual({ lead: 0, researcher: 5, engineer: 0, reviewer: 10000, analyst: 10000 })

  expect(
    buildRoleLimitsPayload({
      lead: '',
      researcher: '   ',
      engineer: '1.5',
      reviewer: '-1',
      analyst: '10001',
    }),
  ).toEqual({})

  expect(
    buildRoleLimitsPayload({
      lead: -1,
      researcher: 2.5,
      engineer: Number.NaN,
      reviewer: Number.POSITIVE_INFINITY,
      analyst: true,
    }),
  ).toEqual({})

  expect(buildRoleLimitsPayload({ researcher: 'abc', engineer: ' 42 ', reviewer: null })).toEqual({
    engineer: 42,
  })
})

it('parse_team_templates_normalizes', () => {
  expect(parseTeamTemplates(null)).toEqual([])
  expect(parseTeamTemplates({ id: 't1' })).toEqual([])
  expect(parseTeamTemplates('bad')).toEqual([])

  const raw = [
    null,
    'skip',
    ['skip'],
    {},
    { id: '   ' },
    { id: 12 },
    {
      id: '  t1  ',
      name: '  Core Team  ',
      roles: {
        lead: '  profile-lead  ',
        researcher: 'p-researcher',
        engineer: 99,
        reviewer: null,
        analyst: '  p-analyst ',
        extra: 'ignored',
      },
      role_limits: {
        lead: 5,
        researcher: '10',
        engineer: 0,
        reviewer: 10001,
        analyst: 2.5,
        unknown: 4,
      },
    },
    {
      id: 't2',
      name: '   ',
      roles: 'bad',
    },
    {
      id: 't3',
      roles: {
        lead: 'a',
        researcher: 'b',
        engineer: 'c',
        reviewer: 'd',
        analyst: 'e',
      },
      role_limits: {
        lead: 0,
        researcher: 10000,
        engineer: 7,
        reviewer: 8,
        analyst: 9,
      },
    },
  ]
  const before = JSON.stringify(raw)
  expect(parseTeamTemplates(raw)).toEqual([
    {
      id: 't1',
      name: 'Core Team',
      roles: {
        lead: 'profile-lead',
        researcher: 'p-researcher',
        engineer: '',
        reviewer: '',
        analyst: 'p-analyst',
      },
      role_limits: { lead: 5, engineer: 0 },
    },
    {
      id: 't2',
      name: 't2',
      roles: {
        lead: '',
        researcher: '',
        engineer: '',
        reviewer: '',
        analyst: '',
      },
      role_limits: {},
    },
    {
      id: 't3',
      name: 't3',
      roles: { lead: 'a', researcher: 'b', engineer: 'c', reviewer: 'd', analyst: 'e' },
      role_limits: { lead: 0, researcher: 10000, engineer: 7, reviewer: 8, analyst: 9 },
    },
  ])
  expect(JSON.stringify(raw)).toBe(before)
})

it('parse_model_calls_normalizes', () => {
  expect(parseModelCalls(null)).toEqual([])
  expect(parseModelCalls({ id: 'c1' })).toEqual([])
  expect(parseModelCalls('bad')).toEqual([])

  const raw = [
    null,
    'skip',
    ['skip'],
    {},
    { id: '   ' },
    { id: 7 },
    {
      id: '  call-1  ',
      run_id: '  run-1 ',
      handoff_id: ' h-1 ',
      role: ' researcher ',
      profile_id: ' p1 ',
      provider: ' codex ',
      model: ' gpt-5 ',
      effort: ' high ',
      mode: ' cli ',
      state: ' failed ',
      error: ' timeout ',
      started_at: ' 2026-12-25T00:00:00Z ',
      elapsed_ms: 0,
      cost_usd: 0,
    },
    {
      id: 'call-2',
      elapsed_ms: 12.5,
      cost_usd: -1,
    },
    {
      id: 'call-3',
      elapsed_ms: '100',
      cost_usd: Number.NaN,
      state: 9,
    },
    {
      id: 'call-4',
      elapsed_ms: Number.POSITIVE_INFINITY,
      cost_usd: '0.5',
    },
  ]
  const before = JSON.stringify(raw)
  expect(parseModelCalls(raw)).toEqual([
    {
      id: 'call-1',
      run_id: 'run-1',
      handoff_id: 'h-1',
      role: 'researcher',
      profile_id: 'p1',
      provider: 'codex',
      model: 'gpt-5',
      effort: 'high',
      mode: 'cli',
      state: 'failed',
      error: 'timeout',
      started_at: '2026-12-25T00:00:00Z',
      elapsed_ms: 0,
      cost_usd: 0,
    },
    {
      id: 'call-2',
      run_id: '',
      handoff_id: '',
      role: '',
      profile_id: '',
      provider: '',
      model: '',
      effort: '',
      mode: '',
      state: '',
      error: '',
      started_at: '',
      elapsed_ms: 12.5,
      cost_usd: null,
    },
    {
      id: 'call-3',
      run_id: '',
      handoff_id: '',
      role: '',
      profile_id: '',
      provider: '',
      model: '',
      effort: '',
      mode: '',
      state: '',
      error: '',
      started_at: '',
      elapsed_ms: null,
      cost_usd: null,
    },
    {
      id: 'call-4',
      run_id: '',
      handoff_id: '',
      role: '',
      profile_id: '',
      provider: '',
      model: '',
      effort: '',
      mode: '',
      state: '',
      error: '',
      started_at: '',
      elapsed_ms: null,
      cost_usd: null,
    },
  ])
  expect(JSON.stringify(raw)).toBe(before)
})

it('profile_display_formats_summary_and_channel', () => {
  const empty = {
    id: '',
    name: '',
    provider: '',
    channelName: '',
    model: '',
    effort: '',
    mode: '',
    version: '',
    summary: '',
  }
  expect(profileDisplay(null)).toEqual(empty)
  expect(profileDisplay([])).toEqual(empty)
  expect(profileDisplay('p1')).toEqual(empty)
  expect(profileDisplay(7)).toEqual(empty)

  const channels: ChannelInfo[] = [
    {
      provider: 'CODEX',
      name: 'Codex CLI',
      mode: 'cli',
      installed: true,
      auth: 'ready',
      models: [],
      revision: 'r1',
      description: '',
    },
    {
      provider: 'CLAUDE',
      name: 'Claude CLI',
      mode: 'cli',
      installed: true,
      auth: 'ready',
      models: [],
      revision: 'r2',
      description: '',
    },
    {
      provider: 'plain',
      name: 'PLAIN',
      mode: 'cli',
      installed: true,
      auth: 'ready',
      models: [],
      revision: 'r3',
      description: '',
    },
    {
      provider: 'EMPTYNAME',
      name: '  ',
      mode: 'cli',
      installed: true,
      auth: 'ready',
      models: [],
      revision: 'r4',
      description: '',
    },
  ]

  expect(
    profileDisplay(
      {
        id: ' p1 ',
        name: ' Planner ',
        provider: ' CODEX ',
        model: ' gpt-5 ',
        effort: ' high ',
        mode: ' cli ',
      },
      channels,
    ),
  ).toEqual({
    id: 'p1',
    name: 'Planner',
    provider: 'CODEX',
    channelName: 'Codex CLI',
    model: 'gpt-5',
    effort: 'high',
    mode: 'cli',
    version: 'p1',
    summary: '渠道 CODEX（Codex CLI） · 模型 gpt-5 · 强度 high · 版本 p1',
  })

  expect(
    profileDisplay(
      {
        id: 'p2',
        provider: 'codex',
        model: 'gpt-5-mini',
        effort: 'low',
        mode: 'command',
      },
      channels,
    ),
  ).toEqual({
    id: 'p2',
    name: 'p2',
    provider: 'codex',
    channelName: 'Codex CLI',
    model: 'gpt-5-mini',
    effort: 'low',
    mode: 'command',
    version: 'p2',
    summary: '渠道 codex（Codex CLI） · 模型 gpt-5-mini · 强度 low · 版本 p2',
  })

  expect(
    profileDisplay(
      {
        id: '   ',
        provider: ' PLAIN ',
        model: 5,
        effort: '  ',
        mode: null,
      },
      [null, ...channels] as unknown as ChannelInfo[],
    ),
  ).toEqual({
    id: '',
    name: '',
    provider: 'PLAIN',
    channelName: 'PLAIN',
    model: '',
    effort: '默认',
    mode: '',
    version: '',
    summary: '渠道 PLAIN · 模型 未知 · 强度 默认 · 版本 未知',
  })

  expect(
    profileDisplay(
      {
        id: 'p4',
        provider: 'EMPTYNAME',
        model: 'm',
        effort: 'medium',
      },
      channels,
    ),
  ).toEqual({
    id: 'p4',
    name: 'p4',
    provider: 'EMPTYNAME',
    channelName: '',
    model: 'm',
    effort: 'medium',
    mode: '',
    version: 'p4',
    summary: '渠道 EMPTYNAME · 模型 m · 强度 medium · 版本 p4',
  })

  expect(
    profileDisplay(
      {
        id: 'p5',
        provider: '   ',
        model: 'm',
        effort: 'low',
      },
      channels,
    ),
  ).toEqual({
    id: 'p5',
    name: 'p5',
    provider: '',
    channelName: '',
    model: 'm',
    effort: 'low',
    mode: '',
    version: 'p5',
    summary: '渠道 未知 · 模型 m · 强度 low · 版本 p5',
  })

  expect(profileDisplay({ id: 'p6', provider: 'CODEX' }, null)).toEqual({
    id: 'p6',
    name: 'p6',
    provider: 'CODEX',
    channelName: '',
    model: '',
    effort: '默认',
    mode: '',
    version: 'p6',
    summary: '渠道 CODEX · 模型 未知 · 强度 默认 · 版本 p6',
  })

  expect(profileDisplay({ id: 'p7', provider: 'CODEX' })).toEqual({
    id: 'p7',
    name: 'p7',
    provider: 'CODEX',
    channelName: '',
    model: '',
    effort: '默认',
    mode: '',
    version: 'p7',
    summary: '渠道 CODEX · 模型 未知 · 强度 默认 · 版本 p7',
  })

  expect(profileDisplay({ id: 'p8', provider: 'MISSING' }, channels)).toEqual({
    id: 'p8',
    name: 'p8',
    provider: 'MISSING',
    channelName: '',
    model: '',
    effort: '默认',
    mode: '',
    version: 'p8',
    summary: '渠道 MISSING · 模型 未知 · 强度 默认 · 版本 p8',
  })

  expect(
    profileDisplay(
      {
        id: 'm1',
        name: ' Human ',
        provider: 'CODEX',
        model: 'gpt-5',
        effort: 'high',
        mode: ' manual ',
      },
      channels,
    ),
  ).toEqual({
    id: 'm1',
    name: 'Human',
    provider: 'CODEX',
    channelName: 'Codex CLI',
    model: 'gpt-5',
    effort: 'high',
    mode: 'manual',
    version: 'm1',
    summary: '人工交接 · 版本 m1',
  })

  expect(profileDisplay({ mode: 'manual' }, channels)).toEqual({
    id: '',
    name: '',
    provider: '',
    channelName: '',
    model: '',
    effort: '默认',
    mode: 'manual',
    version: '',
    summary: '人工交接 · 版本 未知',
  })

  expect(
    profileDisplay({ id: 'p9', provider: 'CODEX' }, 'bad' as unknown as ChannelInfo[]),
  ).toEqual({
    id: 'p9',
    name: 'p9',
    provider: 'CODEX',
    channelName: '',
    model: '',
    effort: '默认',
    mode: '',
    version: 'p9',
    summary: '渠道 CODEX · 模型 未知 · 强度 默认 · 版本 p9',
  })
})

it('is_auto_profile_modes', () => {
  expect(isAutoProfile(null)).toBe(false)
  expect(isAutoProfile([])).toBe(false)
  expect(isAutoProfile('cli')).toBe(false)
  expect(isAutoProfile({})).toBe(false)
  expect(isAutoProfile({ id: '', mode: 'cli' })).toBe(false)
  expect(isAutoProfile({ id: '   ', mode: 'cli' })).toBe(false)
  expect(isAutoProfile({ id: 5, mode: 'cli' })).toBe(false)
  expect(isAutoProfile({ id: 'p1' })).toBe(false)
  expect(isAutoProfile({ id: 'p1', mode: '   ' })).toBe(false)
  expect(isAutoProfile({ id: 'p1', mode: 'manual' })).toBe(false)
  expect(isAutoProfile({ id: 'p1', mode: 'unknown' })).toBe(false)
  expect(isAutoProfile({ id: 'p1', mode: 7 })).toBe(false)
  expect(isAutoProfile({ id: ' p1 ', mode: ' cli ' })).toBe(true)
  expect(isAutoProfile({ id: 'p2', mode: 'command' })).toBe(true)
  expect(isAutoProfile({ id: 'p3', mode: 'compatible' })).toBe(true)
  expect(isAutoProfile({ id: 'p4', mode: 'CLI' })).toBe(false)
})

it('format_elapsed_ms_formats', () => {
  expect(formatElapsedMs(null)).toBe('未知')
  expect(formatElapsedMs(undefined)).toBe('未知')
  expect(formatElapsedMs(Number.NaN)).toBe('未知')
  expect(formatElapsedMs(Number.POSITIVE_INFINITY)).toBe('未知')
  expect(formatElapsedMs(Number.NEGATIVE_INFINITY)).toBe('未知')
  expect(formatElapsedMs(-1)).toBe('未知')
  expect(formatElapsedMs(0)).toBe('0 ms')
  expect(formatElapsedMs(1500)).toBe('1500 ms')
  expect(formatElapsedMs(12.5)).toBe('12.5 ms')
  expect(formatElapsedMs(12.34)).toBe('12.3 ms')
  expect(formatElapsedMs(0.5)).toBe('0.5 ms')
})

it('format_cost_usd_formats', () => {
  expect(formatCostUsd(null)).toBe('未知（未记录）')
  expect(formatCostUsd(undefined)).toBe('未知（未记录）')
  expect(formatCostUsd(Number.NaN)).toBe('未知（未记录）')
  expect(formatCostUsd(Number.POSITIVE_INFINITY)).toBe('未知（未记录）')
  expect(formatCostUsd(Number.NEGATIVE_INFINITY)).toBe('未知（未记录）')
  expect(formatCostUsd(-0.01)).toBe('未知（未记录）')
  expect(formatCostUsd(0)).toBe('$0.00')
  expect(formatCostUsd(1)).toBe('$1.00')
  expect(formatCostUsd(0.5)).toBe('$0.50')
  expect(formatCostUsd(0.0123)).toBe('$0.0123')
  expect(formatCostUsd(0.000001)).toBe('$0.000001')
  expect(formatCostUsd(0.00012)).toBe('$0.00012')
  expect(formatCostUsd(12.3456789)).toBe('$12.345679')
})

it('call_state_label_maps_states', () => {
  expect(callStateLabel('running')).toBe('运行中')
  expect(callStateLabel('success')).toBe('成功')
  expect(callStateLabel('failed')).toBe('失败')
  expect(callStateLabel('interrupted')).toBe('已中断')
  expect(callStateLabel(' failed ')).toBe('失败')
  expect(callStateLabel('pending')).toBe('pending')
  expect(callStateLabel('  queued  ')).toBe('queued')
  expect(callStateLabel('')).toBe('未知')
  expect(callStateLabel('   ')).toBe('未知')
  expect(callStateLabel(null)).toBe('未知')
  expect(callStateLabel(undefined)).toBe('未知')
  expect(callStateLabel(42)).toBe('未知')
  expect(callStateLabel({})).toBe('未知')
  expect(callStateLabel('RUNNING')).toBe('RUNNING')
})

it('last_retryable_call_picks_latest_retryable', () => {
  expect(lastRetryableCall(null, 'h1')).toBeNull()
  expect(lastRetryableCall([], 'h1')).toBeNull()
  expect(lastRetryableCall([{ id: 'x', handoff_id: 'h1', state: 'failed' }], null)).toBeNull()
  expect(lastRetryableCall([{ id: 'x', handoff_id: 'h1', state: 'failed' }], 7)).toBeNull()
  expect(lastRetryableCall([{ id: 'x', handoff_id: 'h1', state: 'failed' }], '   ')).toBeNull()

  const calls = [
    { id: 'c1', run_id: 'r1', handoff_id: 'h1', state: 'failed', error: 'first' },
    { id: 'c2', handoff_id: 'h1', state: 'interrupted', error: 'second' },
    { id: 'c3', handoff_id: 'h1', state: 'success' },
    { id: 'c4', handoff_id: 'h2', state: 'failed', error: 'other' },
    { id: 'c5', handoff_id: 'h2', state: 'interrupted' },
    { id: 'c6', handoff_id: 'h1', state: 'failed', error: 'last' },
    { id: 'c7', handoff_id: 'h1', state: 'running' },
    null,
    'skip',
    { id: '   ', handoff_id: 'h1', state: 'failed' },
  ]
  const before = JSON.stringify(calls)
  expect(lastRetryableCall(calls, 'h1')).toEqual({
    id: 'c6',
    run_id: '',
    handoff_id: 'h1',
    role: '',
    profile_id: '',
    provider: '',
    model: '',
    effort: '',
    mode: '',
    state: 'failed',
    error: 'last',
    started_at: '',
    elapsed_ms: null,
    cost_usd: null,
  })
  expect(JSON.stringify(calls)).toBe(before)

  expect(lastRetryableCall(calls, 'h2')).toEqual({
    id: 'c5',
    run_id: '',
    handoff_id: 'h2',
    role: '',
    profile_id: '',
    provider: '',
    model: '',
    effort: '',
    mode: '',
    state: 'interrupted',
    error: '',
    started_at: '',
    elapsed_ms: null,
    cost_usd: null,
  })
  expect(lastRetryableCall(calls, 'missing')).toBeNull()

  expect(
    lastRetryableCall(
      [
        { id: 'ok', handoff_id: 'h3', state: 'success' },
        { id: 'run', handoff_id: 'h3', state: 'running' },
        { id: 'odd', handoff_id: 'h3', state: 'paused' },
      ],
      'h3',
    ),
  ).toBeNull()

  expect(
    lastRetryableCall(
      [
        { id: 'f1', handoff_id: 'h4', state: 'failed', error: 'retry me' },
        { id: 's1', handoff_id: 'h4', state: 'success' },
      ],
      'h4',
    ),
  ).toEqual({
    id: 'f1',
    run_id: '',
    handoff_id: 'h4',
    role: '',
    profile_id: '',
    provider: '',
    model: '',
    effort: '',
    mode: '',
    state: 'failed',
    error: 'retry me',
    started_at: '',
    elapsed_ms: null,
    cost_usd: null,
  })

  expect(
    lastRetryableCall(
      [{ id: 't1', handoff_id: '  h5  ', state: ' failed ', error: '  trim  ' }],
      ' h5 ',
    ),
  ).toEqual({
    id: 't1',
    run_id: '',
    handoff_id: 'h5',
    role: '',
    profile_id: '',
    provider: '',
    model: '',
    effort: '',
    mode: '',
    state: 'failed',
    error: 'trim',
    started_at: '',
    elapsed_ms: null,
    cost_usd: null,
  })
})

it('ux_short_id_and_reasons', () => {
  const longId = '0123456789abcdef'
  expect(shortId(longId)).toBe('0123456789')
  expect(shortId('p1')).toBe('p1')
  expect(shortId('0123456789')).toBe('0123456789')
  expect(shortId('  abcdefabcdef  ')).toBe('abcdefabcd')
  expect(shortId('')).toBe('')
  expect(shortId(null)).toBe('')
  expect(shortId(42)).toBe('')

  const display = profileDisplay({
    id: longId,
    name: '长配置',
    provider: 'CODEX',
    model: 'gpt-5',
    effort: 'high',
    mode: 'cli',
  })
  expect(display.id).toBe(longId)
  expect(display.version).toBe('0123456789')
  expect(display.summary).toContain('版本 0123456789')
  expect(display.summary).not.toContain(longId)

  expect(reasonExplanation('CHANNEL_EXIT_FAILED')).toContain('退出失败')
  expect(reasonExplanation('PROBE_UNVERIFIED')).toContain('验证')
  expect(reasonExplanation('TIMEOUT')).toContain('超时')
  expect(reasonExplanation('NOT_A_CODE')).toBe('')
  expect(reasonExplanation(null)).toBe('')

  expect(explainReason('CHANNEL_EXIT_FAILED')).toBe('本机命令退出失败（CHANNEL_EXIT_FAILED）')
  expect(explainReason('PROBE_UNVERIFIED')).toBe('尚未实际调用验证，暂不能确认可用（PROBE_UNVERIFIED）')
  expect(explainReason('TIMEOUT')).toBe('连接超时（TIMEOUT）')
  expect(explainReason('CANCELLED')).toBe('CANCELLED')
  expect(explainReason('')).toBe('')
  expect(explainReason('CHANNEL_EXIT_FAILED: exit 2')).toBe(
    '本机命令退出失败（CHANNEL_EXIT_FAILED）：exit 2',
  )
})

it('reason_explanations_include_studio21_adapter_codes', () => {
  const added: Array<[string, string]> = [
    ['MODEL_CALLS_DISABLED', '模型调用未开启'],
    ['MODEL_CONFIRMATION_REQUIRED', '需要确认本次模型调用'],
    ['MODEL_UNAVAILABLE', '模型不可用'],
    ['CALL_LIMIT', '已达到调用上限'],
    ['MODEL_FAILED', '模型调用失败'],
    ['ENDPOINT_CHANGED', '服务地址已更改'],
    ['STALE_REVISION', '任务修订已变化，请刷新后重试'],
    ['STALE_ATTEMPT', '上次调用状态已变化，请刷新后重试'],
    ['INVALID_REVIEW', '请明确选择通过或退回'],
    ['INVALID_NOTE', '请填写交接说明'],
    ['INVALID_PARAMS', '提案参数无效'],
    ['HANDOFF_MISMATCH', '交接内容已变化'],
    ['TEST_PASSED', '试调成功'],
    ['TEST_FAILED', '试调失败'],
    ['TEST_INTERRUPTED', '试调被中断'],
  ]
  for (const [code, text] of added) {
    expect(reasonExplanation(code)).toBe(text)
    expect(reasonExplanation(` ${code.toLowerCase()} `)).toBe(text)
    expect(explainReason(code)).toBe(`${text}（${code}）`)
    expect(explainReason(`${code}: detail`)).toBe(`${text}（${code}）：detail`)
  }
  expect(reasonExplanation('MANUAL')).toBe('人工交接，无需服务连接')
  expect(reasonExplanation('PROBE_UNVERIFIED')).toBe('尚未实际调用验证，暂不能确认可用')
  expect(reasonExplanation('CHANNEL_BAD_OUTPUT')).toBe('通道返回内容不是有效提案 JSON')
  expect(reasonExplanation('COMMAND_TIMEOUT')).toBe('本机命令调用超时')
  expect(reasonExplanation('TRIAL_OK')).toBe('试调成功')
  expect(explainReason('TIMEOUT')).toBe('连接超时（TIMEOUT）')
})

it('explains_a_changed_cli_before_retrying', () => {
  expect(explainReason('CHANNEL_REVISION_STALE')).toContain('通道版本已变化')
  expect(explainReason('CHANNEL_REVISION_STALE')).toContain('CHANNEL_REVISION_STALE')
})

it('uses the same channel reasons as settings and preserves stable error codes', () => {
  for (const code of [
    'CHANNEL_UNKNOWN', 'CHANNEL_UNSAFE', 'CHANNEL_MODEL_UNAVAILABLE',
    'CHANNEL_EFFORT_UNAVAILABLE', 'CHANNEL_OUTPUT_INVALID', 'CHANNEL_EMPTY_RESPONSE',
    'CHANNEL_PROMPT_INVALID', 'CHANNEL_RUN_FAILED', 'PROBE_TIMEOUT', 'READY',
  ]) {
    expect(reasonExplanation(code)).toBe(reasonLabel(code))
    expect(explainReason(code)).toBe(reasonLabel(code) + '（' + code + '）')
    expect(explainReason('请核对任务参数和版本 · ' + code)).toBe(explainReason(code))
  }
  expect(reasonExplanation('constructor')).toBe('')
  expect(reasonLabel('constructor')).toBe('未识别的结果（constructor）')
  expect(explainReason('可能需要重试 · FUTURE_ERROR')).toBe('可能需要重试 · FUTURE_ERROR')
  expect(explainReason('CHANNEL_EMPTY_RESPONSE: /private/secret')).toBe(explainReason('CHANNEL_EMPTY_RESPONSE'))
})
