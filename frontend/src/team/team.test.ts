import { expect, it } from 'vitest'
import * as teamModule from './team'
import {
  ROLE_DEFINITIONS,
  ROLE_KEYS,
  defaultRoles,
  errorMessage,
  normalizeRoles,
  profileModeLabel,
  profileName,
  reasonLabel,
  roleOptions,
  shortId,
} from './team'
import type { TeamProfile } from './team'

const PROFILES: TeamProfile[] = [
  { id: 'abcdefghijklmnop', name: '模型甲', mode: 'compatible', provider: 'EXAMPLE' },
  { id: '1234567890abcdef', name: '人工配置', mode: 'manual' },
]

it('test_role_definitions_and_keys', () => {
  expect(ROLE_DEFINITIONS.map((item) => item.key)).toEqual([
    'lead',
    'researcher',
    'engineer',
    'reviewer',
    'analyst',
  ])
  expect(ROLE_DEFINITIONS.map((item) => item.label)).toEqual([
    '负责人',
    '研究员',
    '算法',
    '审查',
    '复盘',
  ])
  expect(ROLE_KEYS).toEqual([
    'lead',
    'researcher',
    'engineer',
    'reviewer',
    'analyst',
  ])
  for (const item of ROLE_DEFINITIONS) {
    expect(item.duty.length).toBeGreaterThan(0)
  }
})

it('test_default_roles_fresh_copy', () => {
  const first = defaultRoles()
  expect(first).toEqual({
    lead: '',
    researcher: '',
    engineer: '',
    reviewer: '',
    analyst: '',
  })
  first.lead = 'manual'
  const second = defaultRoles()
  expect(second.lead).toBe('')
  expect(second).not.toBe(first)
})

it('test_normalize_roles_defaults_and_shape', () => {
  expect(
    normalizeRoles({
      lead: 'manual',
      researcher: 'p1',
      engineer: '',
      reviewer: 7,
      analyst: null,
      extra: 'x',
    }),
  ).toEqual({
    lead: 'manual',
    researcher: 'p1',
    engineer: '',
    reviewer: '',
    analyst: '',
  })
  const defaults = { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' }
  expect(normalizeRoles(undefined)).toEqual(defaults)
  expect(normalizeRoles(null)).toEqual(defaults)
  expect(normalizeRoles([])).toEqual(defaults)
  expect(normalizeRoles('lead')).toEqual(defaults)
  expect(normalizeRoles(42)).toEqual(defaults)
  expect(normalizeRoles({ lead: 'manual' }).lead).toBe('manual')
})

it('test_profile_identity_and_mode_labels', () => {
  expect(shortId('abcdefghijklmnop')).toBe('abcdefghij')
  expect(shortId('short')).toBe('short')
  expect(shortId('')).toBe('')
  expect(shortId(undefined)).toBe('')
  expect(shortId(12)).toBe('')
  expect(profileName(PROFILES[0])).toBe('模型甲')
  expect(profileName({ id: 'abcdefghijklmnop', name: '  ' })).toBe('配置 abcdefghij')
  expect(profileName({ id: 'abcdefghijklmnop' })).toBe('配置 abcdefghij')
  expect(profileModeLabel(PROFILES[0])).toBe('EXAMPLE')
  expect(profileModeLabel({ id: 'x', mode: 'compatible' })).toBe('兼容服务')
  expect(profileModeLabel({ id: 'x', mode: 'manual', provider: 'EXAMPLE' })).toBe(
    '人工交接',
  )
  expect(profileModeLabel({ id: 'x', mode: 'cli' })).toBe('CLI')
  expect(profileModeLabel({ id: 'x', mode: 'cli', provider: '  CODEX  ' })).toBe(
    'CODEX · CLI',
  )
  expect(profileModeLabel({ id: 'x', mode: 'command' })).toBe('本机命令')
  expect(profileModeLabel({ id: 'x', mode: 'command', provider: ' LOCAL ' })).toBe(
    'LOCAL · 本机命令',
  )
  expect(
    profileModeLabel({ id: 'x', mode: 'cli', provider: 'CODEX', effort: 'high' }),
  ).toBe('CODEX · CLI')
})

it('test_adapted_copy_and_model_calls_disabled_reason', () => {
  const researcher = ROLE_DEFINITIONS.find((item) => item.key === 'researcher')
  expect(researcher?.duty).toBe('提出候选参数或改进建议')
  const serialized = JSON.stringify(ROLE_DEFINITIONS)
  expect(serialized).not.toContain('标普')
  expect(serialized).not.toContain('公式')
  expect(serialized).not.toContain('演示')
  expect(reasonLabel('MODEL_CALLS_DISABLED')).toBe(
    '真实模型调用已关闭（宿主显式禁用或处于演示模式）',
  )
})

it('test_role_options_cover_builtin_profiles_and_unknown_saved_ids', () => {
  expect(roleOptions(PROFILES, '')).toEqual([
    { value: '', label: '脚本（默认）' },
    { value: 'manual', label: '人工交接' },
    { value: 'abcdefghijklmnop', label: '模型甲' },
    { value: '1234567890abcdef', label: '人工配置' },
  ])
  expect(roleOptions(PROFILES, 'manual').map((option) => option.value)).toEqual([
    '',
    'manual',
    'abcdefghijklmnop',
    '1234567890abcdef',
  ])
  expect(
    roleOptions(PROFILES, 'abcdefghijklmnop').map((option) => option.value),
  ).toEqual(['', 'manual', 'abcdefghijklmnop', '1234567890abcdef'])
  expect(roleOptions([], 'deletedprofile12345')).toEqual([
    { value: '', label: '脚本（默认）' },
    { value: 'manual', label: '人工交接' },
    { value: 'deletedprofile12345', label: '配置 deletedpro' },
  ])
  expect(
    roleOptions([{ id: 'noid123456789', mode: 'compatible' }], 'noid123456789'),
  ).toEqual([
    { value: '', label: '脚本（默认）' },
    { value: 'manual', label: '人工交接' },
    { value: 'noid123456789', label: '配置 noid123456' },
  ])
})

it('test_reason_labels_cover_all_codes_and_fallbacks', () => {
  const labels: Record<string, string> = {
    MANUAL: '人工交接，无需服务连接',
    CONFIGURED: '配置完整（仅检查配置，未实际连接）',
    MODEL_AVAILABLE: '连接成功，模型可用',
    MODEL_UNAVAILABLE: '已连接，但模型不在服务清单中',
    PROFILE_INVALID: '配置格式无效',
    ENDPOINT_MISSING: '缺少服务地址环境变量',
    ENDPOINT_INVALID: '服务地址无效（需 HTTPS 或本机 HTTP，且以 /v1 结尾）',
    CREDENTIALS_MISSING: '缺少服务密钥环境变量',
    CREDENTIALS_INVALID: '服务密钥格式无效',
    REDIRECT_BLOCKED: '服务返回重定向，已阻止',
    HTTP_ERROR: '服务返回错误状态',
    TIMEOUT: '连接超时',
    CONNECTION_FAILED: '无法连接服务',
    INVALID_RESPONSE: '服务响应格式无效',
    RESPONSE_TOO_LARGE: '服务响应过大',
  }
  for (const [code, label] of Object.entries(labels)) {
    expect(reasonLabel(code)).toBe(label)
  }
  expect(reasonLabel('NEW_CODE')).toBe('未识别的结果（NEW_CODE）')
  expect(reasonLabel('')).toBe('未知结果')
  expect(reasonLabel(undefined)).toBe('未知结果')
  expect(reasonLabel(7)).toBe('未知结果')
})

it('test_error_message_formatting', () => {
  expect(errorMessage(new Error('保存失败'))).toBe('保存失败')
  expect(errorMessage(new Error(''))).toBe('请求失败')
  expect(errorMessage('纯文本错误')).toBe('纯文本错误')
  expect(errorMessage('')).toBe('请求失败')
  expect(errorMessage(undefined)).toBe('请求失败')
  expect(errorMessage(null)).toBe('请求失败')
  expect(errorMessage(500)).toBe('500')
})

it('test_profile_qualifier_formats_targets_and_edges', () => {
  const qualifier = ((teamModule as unknown as Record<string, unknown>).profileQualifier ??
    (() => '')) as (profile: TeamProfile) => string
  expect(
    qualifier({
      id: 'aaaaaaaaaaaaaaaa',
      name: '配置甲',
      mode: 'compatible',
      provider: 'CODEX',
      model: 'gpt-6-luna',
      effort: 'high',
    }),
  ).toBe('gpt-6-luna · high · CODEX · 版本 aaaaaaaaaa')
  expect(
    qualifier({ id: 'bbbbbbbbbbbbbbbb', mode: 'compatible', model: 'gpt-6-luna' }),
  ).toBe('gpt-6-luna · 兼容服务 · 版本 bbbbbbbbbb')
  expect(
    qualifier({
      id: '  abcdefghijklmnop  ',
      mode: 'command',
      provider: '  LOCAL  ',
      model: '  qwen  ',
      effort: '   ',
    }),
  ).toBe('qwen · LOCAL · 版本 abcdefghij')
  expect(
    qualifier({ id: '1234567890abcdef', mode: 'manual', provider: 'CODEX', model: 'qwen' }),
  ).toBe('人工交接 · 版本 1234567890')
  expect(
    qualifier({
      id: 42 as unknown as string,
      name: 7 as unknown as string,
      mode: 'cli' as string,
      provider: 9 as unknown as string,
      model: null as unknown as string,
      effort: undefined as unknown as string,
    }),
  ).toBe('CLI · 版本 未知')
  expect(qualifier({ id: '', mode: 'manual' })).toBe('人工交接 · 版本 未知')
  expect(qualifier({ id: 'x1', mode: 'cli', provider: 'CODEX' })).toBe(
    'CODEX · 版本 x1',
  )
  expect(qualifier({ id: 'x2', mode: 'command' })).toBe('本机命令 · 版本 x2')
})

it('test_profile_target_label_formats_confirmation_targets', () => {
  const label = ((teamModule as unknown as Record<string, unknown>).profileTargetLabel ??
    (() => '')) as (profile: TeamProfile) => string
  expect(
    label({
      id: 'aaaaaaaaaaaaaaaa',
      mode: 'compatible',
      provider: 'CODEX',
      model: 'gpt-6-luna',
      effort: 'high',
    }),
  ).toBe('模型 gpt-6-luna · 强度 high · 通道 CODEX · 版本 aaaaaaaaaa')
  expect(label({ id: 'bbbbbbbbbbbbbbbb', mode: 'compatible' })).toBe(
    '模型 未知 · 强度 默认（服务决定） · 通道 兼容服务 · 版本 bbbbbbbbbb',
  )
  expect(
    label({
      id: '  abcdefghijklmnop  ',
      mode: 'command',
      provider: ' LOCAL ',
      model: '  qwen ',
      effort: '  ',
    }),
  ).toBe('模型 qwen · 强度 默认（服务决定） · 通道 LOCAL · 版本 abcdefghij')
  expect(
    label({ id: '1234567890abcdef', mode: 'manual', model: 'qwen', effort: 'high' }),
  ).toBe('人工交接 · 版本 1234567890')
  expect(
    label({
      id: null as unknown as string,
      mode: 42 as unknown as string,
      provider: 8 as unknown as string,
      model: 9 as unknown as string,
      effort: 10 as unknown as string,
    }),
  ).toBe('模型 未知 · 强度 默认（服务决定） · 通道 兼容服务 · 版本 未知')
})

it('test_profile_choice_labels_distinguishes_duplicate_names', () => {
  const choices = ((teamModule as unknown as Record<string, unknown>).profileChoiceLabels ??
    (() => new Map<string, string>())) as (
    profiles: readonly TeamProfile[],
  ) => Map<string, string>
  const profiles: TeamProfile[] = [
    {
      id: 'aaaaaaaaaaaaaaaa',
      name: '同名',
      mode: 'compatible',
      provider: 'CODEX',
      model: 'gpt-6-luna',
      effort: 'high',
    },
    {
      id: 'bbbbbbbbbbbbbbbb',
      name: '同名',
      mode: 'compatible',
      provider: 'LOCAL',
      model: 'qwen',
      effort: 'low',
    },
    {
      id: 'dddddddddddddddd',
      name: '同版本',
      mode: 'compatible',
      provider: 'LOCAL',
      model: 'same',
      effort: 'high',
    },
    {
      id: 'eeeeeeeeeeeeeeee',
      name: '同版本',
      mode: 'compatible',
      provider: 'LOCAL',
      model: 'same',
      effort: 'high',
    },
    { id: 'cccccccccccccccc', name: '唯一', mode: 'compatible', provider: 'LOCAL', model: 'qwen' },
    { id: 'manual-1111111111', name: '同名人工', mode: 'manual' },
    { id: 'manual-2222222222', name: '同名人工', mode: 'manual' },
    { id: 42 as unknown as string, name: '非法' },
    { id: '', name: '空标识' },
  ]
  const before = profiles.map((item) => ({ ...item }))
  const labels = choices(profiles)
  expect(labels.get('aaaaaaaaaaaaaaaa')).toBe(
    '同名（gpt-6-luna · high · CODEX · 版本 aaaaaaaaaa）',
  )
  expect(labels.get('bbbbbbbbbbbbbbbb')).toBe(
    '同名（qwen · low · LOCAL · 版本 bbbbbbbbbb）',
  )
  expect(labels.get('dddddddddddddddd')).toBe(
    '同版本（same · high · LOCAL · 版本 dddddddddd）',
  )
  expect(labels.get('eeeeeeeeeeeeeeee')).toBe(
    '同版本（same · high · LOCAL · 版本 eeeeeeeeee）',
  )
  expect(labels.get('cccccccccccccccc')).toBe('唯一')
  expect(labels.get('manual-1111111111')).toBe('同名人工（人工交接 · 版本 manual-111）')
  expect(labels.get('manual-2222222222')).toBe('同名人工（人工交接 · 版本 manual-222）')
  expect(labels.has('')).toBe(false)
  expect(labels.size).toBe(7)
  expect(profiles).toEqual(before)
})

it('test_profile_target_key_stable_and_sensitive_to_fields', () => {
  const targetKey = ((teamModule as unknown as Record<string, unknown>).profileTargetKey ??
    (() => '')) as (profile: TeamProfile) => string
  const base: TeamProfile = {
    id: 'p1',
    name: '模型甲',
    mode: 'command',
    provider: 'LOCAL',
    model: 'qwen',
    effort: 'high',
    revision: 'rev1',
  }
  const key = targetKey(base)
  expect(key.length).toBeGreaterThan(0)
  expect(targetKey({ ...base })).toBe(key)
  expect(
    targetKey({
      id: ' p1 ',
      name: ' 模型甲 ',
      mode: ' command ',
      provider: ' LOCAL ',
      model: ' qwen ',
      effort: ' high ',
      revision: ' rev1 ',
    }),
  ).toBe(key)
  const variants: TeamProfile[] = [
    { ...base, id: 'p2' },
    { ...base, name: '模型乙' },
    { ...base, mode: 'compatible' },
    { ...base, provider: 'REMOTE' },
    { ...base, model: 'llama' },
    { ...base, effort: 'low' },
    { ...base, revision: 'rev2' },
    { ...base, model: undefined as unknown as string },
    { ...base, effort: 7 as unknown as string },
  ]
  for (const variant of variants) {
    expect(targetKey(variant)).not.toBe(key)
  }
  expect(
    targetKey({
      id: 'a',
      name: 'b\u0000c',
      mode: '',
      provider: '',
      model: '',
      effort: '',
      revision: '',
    }),
  ).not.toBe(
    targetKey({
      id: 'a\u0000b',
      name: 'c',
      mode: '',
      provider: '',
      model: '',
      effort: '',
      revision: '',
    }),
  )
  expect(targetKey({} as TeamProfile)).toBe(targetKey({ id: '' } as TeamProfile))
})

it('test_role_options_use_choice_labels_for_duplicate_profiles', () => {
  const profiles: TeamProfile[] = [
    {
      id: 'aaaaaaaaaaaaaaaa',
      name: '同名',
      mode: 'compatible',
      provider: 'CODEX',
      model: 'gpt-6-luna',
      effort: 'high',
    },
    { id: 'bbbbbbbbbbbbbbbb', name: '同名', mode: 'manual' },
    { id: 'cccccccccccccccc', name: '唯一', mode: 'compatible', provider: 'LOCAL', model: 'qwen' },
  ]
  const options = roleOptions(profiles, '')
  expect(options).toEqual([
    { value: '', label: '脚本（默认）' },
    { value: 'manual', label: '人工交接' },
    {
      value: 'aaaaaaaaaaaaaaaa',
      label: '同名（gpt-6-luna · high · CODEX · 版本 aaaaaaaaaa）',
    },
    { value: 'bbbbbbbbbbbbbbbb', label: '同名（人工交接 · 版本 bbbbbbbbbb）' },
    { value: 'cccccccccccccccc', label: '唯一' },
  ])
  expect(roleOptions(profiles, 'deletedprofile12345')).toEqual([
    ...options,
    { value: 'deletedprofile12345', label: '配置 deletedpro' },
  ])
})
