import { expect, it } from 'vitest'
import * as settingsLogic from './settings-logic'
import {
  applyEffort,
  applyModel,
  autoProfileName,
  buildCommandSnippet,
  channelAuthLabel,
  channelModeLabel,
  channelOptionLabel,
  channelProvider,
  channelSelectLabel,
  channelStatusLabel,
  channelValue,
  defaultCommandForm,
  defaultRoleLimits,
  defaultRowSelections,
  isChannelValue,
  matchExistingProfile,
  normalizeChannels,
  normalizeRoleLimits,
  normalizeTeams,
  parseRoleLimit,
  parseRoleLimits,
  planBindings,
  reconcileRow,
  roleLimitsInputs,
  roleWayOptions,
  sanitizeLinkage,
} from './settings-logic'
import type { Channel, CommandFormModel, CommandFormState, RowSelection, RowSelections } from './settings-logic'
import type { Roles, TeamProfile } from './team'

function makeChannel(overrides: Partial<Channel> = {}): Channel {
  return {
    provider: 'LOCAL',
    name: '本机',
    mode: 'command',
    installed: true,
    auth: 'ready',
    models: [
      { id: 'qwen', efforts: ['low', 'high'] },
      { id: 'llama', efforts: [] },
    ],
    revision: 'rev1',
    description: '',
    ...overrides,
  }
}

it('test_normalize_channels_filters_and_normalizes_fields', () => {
  expect(normalizeChannels(undefined)).toEqual([])
  expect(normalizeChannels(null)).toEqual([])
  expect(normalizeChannels({ provider: 'LOCAL' })).toEqual([])
  expect(normalizeChannels('LOCAL')).toEqual([])
  expect(normalizeChannels(42)).toEqual([])

  expect(
    normalizeChannels([
      null,
      'LOCAL',
      [],
      {},
      { provider: '   ', mode: 'cli' },
      { provider: 42, mode: 'cli' },
      { provider: 'BADMODE', mode: 'manual' },
      { provider: 'BADMODE2' },
      {
        provider: ' local ',
        name: ' 本机模型 ',
        mode: 'cli',
        installed: 1,
        auth: 'ready',
        revision: ' rev-1 ',
        description: ' 命令 ',
        models: [
          { id: ' m1 ', efforts: [' low ', 'high', 'low', '  ', 42, 'high '] },
          { id: '   ', efforts: ['x'] },
          'm2',
          { id: 7, efforts: ['y'] },
          { id: ' m3 ' },
          { id: 'm4', efforts: 'low,high' },
        ],
      },
      {
        provider: 'REMOTE',
        name: '   ',
        mode: 'command',
        installed: 0,
        auth: 'missing',
        models: [],
      },
      {
        provider: 'COMPAT',
        name: 7,
        mode: 'compatible',
        auth: 'weird',
        models: [{ id: 'gpt', efforts: ['high'] }],
        revision: 9,
        description: { text: 'x' },
      },
    ]),
  ).toEqual([
    {
      provider: 'local',
      name: '本机模型',
      mode: 'cli',
      installed: true,
      auth: 'ready',
      models: [
        { id: 'm1', efforts: ['low', 'high'] },
        { id: 'm3', efforts: [] },
        { id: 'm4', efforts: [] },
      ],
      revision: ' rev-1 ',
      description: ' 命令 ',
    },
    {
      provider: 'REMOTE',
      name: 'REMOTE',
      mode: 'command',
      installed: false,
      auth: 'missing',
      models: [],
      revision: '',
      description: '',
    },
    {
      provider: 'COMPAT',
      name: 'COMPAT',
      mode: 'compatible',
      installed: false,
      auth: 'unknown',
      models: [{ id: 'gpt', efforts: ['high'] }],
      revision: '',
      description: '',
    },
  ])
})

it('test_channel_labels_and_option_label', () => {
  expect(channelModeLabel('cli')).toBe('CLI')
  expect(channelModeLabel('command')).toBe('本机命令')
  expect(channelModeLabel('compatible')).toBe('兼容服务')
  expect(channelModeLabel('manual')).toBe('兼容服务')
  expect(channelModeLabel(undefined)).toBe('兼容服务')
  expect(channelModeLabel(null)).toBe('兼容服务')
  expect(channelModeLabel('CLI')).toBe('兼容服务')

  expect(channelAuthLabel('unknown')).toBe('权限未知')
  expect(channelAuthLabel('ready')).toBe('已就绪')
  expect(channelAuthLabel('missing')).toBe('缺少凭据')
  expect(channelAuthLabel('other')).toBe('权限未知')
  expect(channelAuthLabel(undefined)).toBe('权限未知')
  expect(channelAuthLabel(1)).toBe('权限未知')

  expect(
    channelOptionLabel({
      provider: 'LOCAL',
      name: '本机',
      mode: 'command',
      installed: true,
      auth: 'ready',
      models: [],
      revision: 'r1',
      description: '',
    }),
  ).toBe('本机 · 本机命令 · LOCAL')
  expect(
    channelOptionLabel({
      provider: 'REMOTE',
      name: '远程',
      mode: 'compatible',
      installed: false,
      auth: 'missing',
      models: [],
      revision: '',
      description: '',
    }),
  ).toBe('远程 · 兼容服务 · REMOTE')
})

it('test_channel_availability_labels_and_way_options', () => {
  const ready = makeChannel({ provider: 'LOCAL', name: '本机', mode: 'command' })
  expect(channelStatusLabel(ready)).toBe('')
  expect(channelSelectLabel(ready)).toBe('本机 · 本机命令 · LOCAL')
  const uninstalled = makeChannel({
    provider: 'LOCAL',
    name: '本机',
    mode: 'command',
    installed: false,
  })
  expect(channelStatusLabel(uninstalled)).toBe('未安装')
  expect(channelSelectLabel(uninstalled)).toBe('本机 · 本机命令 · LOCAL（未安装）')
  const unsafe = makeChannel({
    provider: 'CURSOR',
    name: 'Cursor Agent',
    mode: 'cli',
    installed: true,
    auth: 'unknown',
    description: '仅发现，未验证安全非交互调用，不可用',
  })
  expect(channelStatusLabel(unsafe)).toBe('不可安全调用')
  expect(channelSelectLabel(unsafe)).toBe('Cursor Agent · CLI · CURSOR（不可安全调用）')
  const missing = makeChannel({
    provider: 'REMOTE',
    name: '远程',
    mode: 'compatible',
    installed: false,
    auth: 'missing',
  })
  expect(channelStatusLabel(missing)).toBe('缺少凭据')
  const missingReady = makeChannel({
    provider: 'REMOTE',
    name: '远程',
    mode: 'compatible',
    installed: true,
    auth: 'missing',
  })
  expect(channelStatusLabel(missingReady)).toBe('缺少凭据')
  expect(roleWayOptions([], [unsafe, uninstalled], '')).toEqual([
    { value: '', label: '脚本（默认）' },
    { value: 'manual', label: '人工交接' },
    { value: 'channel:CURSOR', label: 'Cursor Agent · CLI · CURSOR（不可安全调用）' },
    { value: 'channel:LOCAL', label: '本机 · 本机命令 · LOCAL（未安装）' },
  ])
})

it('test_normalize_teams_filters_and_defaults', () => {
  expect(normalizeTeams(undefined)).toEqual([])
  expect(normalizeTeams(null)).toEqual([])
  expect(normalizeTeams({ id: 't1' })).toEqual([])
  expect(normalizeTeams('t1')).toEqual([])
  expect(normalizeTeams(7)).toEqual([])

  expect(
    normalizeTeams([
      null,
      'team',
      [],
      {},
      { id: '   ' },
      { id: 42 },
      {
        id: ' team-abcdefghijklm ',
        name: ' 研究组 ',
        roles: { lead: 'manual', researcher: 'p1', engineer: 7, extra: 'x' },
        role_limits: 'bad',
        extra: 'ignored',
      },
      {
        id: 'abcdefghijklmnop',
        name: '   ',
        roles: {},
      },
      { id: 'shortid' },
      { id: 'team4', name: '组', roles: ['lead'], role_limits: [] },
    ]),
  ).toEqual([
    {
      id: 'team-abcdefghijklm',
      name: '研究组',
      roles: { lead: 'manual', researcher: 'p1', engineer: '', reviewer: '', analyst: '' },
      role_limits: {},
    },
    {
      id: 'abcdefghijklmnop',
      name: '团队 abcdefghij',
      roles: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' },
      role_limits: {},
    },
    {
      id: 'shortid',
      name: '团队 shortid',
      roles: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' },
      role_limits: {},
    },
    {
      id: 'team4',
      name: '组',
      roles: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' },
      role_limits: {},
    },
  ])
})

it('test_normalize_role_limits_inputs_and_team_forwarding', () => {
  expect(normalizeRoleLimits(undefined)).toEqual({})
  expect(normalizeRoleLimits(null)).toEqual({})
  expect(normalizeRoleLimits([])).toEqual({})
  expect(normalizeRoleLimits('lead')).toEqual({})
  expect(normalizeRoleLimits(42)).toEqual({})
  expect(
    normalizeRoleLimits({
      lead: 0,
      researcher: 10000,
      engineer: 12,
      reviewer: 10001,
      analyst: -1,
      extra: 5,
    }),
  ).toEqual({ lead: 0, researcher: 10000, engineer: 12 })
  expect(
    normalizeRoleLimits({
      lead: 1.5,
      researcher: '12',
      engineer: Number.NaN,
      reviewer: Number.POSITIVE_INFINITY,
      analyst: 3,
    }),
  ).toEqual({ analyst: 3 })

  const defaults = { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' }
  expect(defaultRoleLimits()).toEqual(defaults)
  const first = defaultRoleLimits()
  first.lead = '9'
  expect(defaultRoleLimits()).toEqual(defaults)

  expect(roleLimitsInputs(undefined)).toEqual(defaults)
  expect(roleLimitsInputs(null)).toEqual(defaults)
  expect(roleLimitsInputs([])).toEqual(defaults)
  expect(roleLimitsInputs('lead')).toEqual(defaults)
  expect(
    roleLimitsInputs({
      lead: 0,
      researcher: 10000,
      engineer: 12,
      reviewer: 10001,
      analyst: '5',
      extra: 7,
    }),
  ).toEqual({ lead: '0', researcher: '10000', engineer: '12', reviewer: '', analyst: '' })
  expect(
    roleLimitsInputs({
      lead: 1.5,
      researcher: Number.NaN,
      engineer: -1,
      reviewer: 5,
      analyst: 9999,
    }),
  ).toEqual({ lead: '', researcher: '', engineer: '', reviewer: '5', analyst: '9999' })

  expect(
    normalizeTeams([
      {
        id: 't1',
        role_limits: {
          lead: 10,
          researcher: 0,
          engineer: 10001,
          reviewer: '5',
          analyst: 7,
          extra: 3,
        },
      },
    ]),
  ).toEqual([
    {
      id: 't1',
      name: '团队 t1',
      roles: defaults,
      role_limits: { lead: 10, researcher: 0, analyst: 7 },
    },
  ])
})

it('test_parse_role_limit_accepts_and_rejects', () => {
  expect(parseRoleLimit('')).toEqual({ ok: true, value: null })
  expect(parseRoleLimit('   ')).toEqual({ ok: true, value: null })
  expect(parseRoleLimit('0')).toEqual({ ok: true, value: 0 })
  expect(parseRoleLimit('12')).toEqual({ ok: true, value: 12 })
  expect(parseRoleLimit(' 12 ')).toEqual({ ok: true, value: 12 })
  expect(parseRoleLimit('0012')).toEqual({ ok: true, value: 12 })
  expect(parseRoleLimit('10000')).toEqual({ ok: true, value: 10000 })
  expect(parseRoleLimit(0)).toEqual({ ok: true, value: 0 })
  expect(parseRoleLimit(12)).toEqual({ ok: true, value: 12 })
  expect(parseRoleLimit(10000)).toEqual({ ok: true, value: 10000 })

  const invalid = { ok: false, value: null, error: '需为 0 到 10000 的整数' }
  for (const value of [
    '-1',
    '1.5',
    '1e2',
    'abc',
    '10001',
    '+5',
    '1 2',
    'NaN',
    -1,
    1.5,
    10001,
    Number.NaN,
    Number.POSITIVE_INFINITY,
    null,
    undefined,
    true,
    {},
    [],
  ]) {
    expect(parseRoleLimit(value), `value ${String(value)} should fail`).toEqual(invalid)
  }
})

it('test_parse_role_limits_collects_limits_and_errors', () => {
  expect(
    parseRoleLimits({ lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' }),
  ).toEqual({ ok: true, limits: {}, errors: {} })
  expect(
    parseRoleLimits({
      lead: '',
      researcher: '0',
      engineer: ' 12 ',
      reviewer: '10000',
      analyst: '',
    }),
  ).toEqual({
    ok: true,
    limits: { researcher: 0, engineer: 12, reviewer: 10000 },
    errors: {},
  })
  expect(
    parseRoleLimits({
      lead: '-1',
      researcher: '12',
      engineer: '',
      reviewer: '1.5',
      analyst: '10001',
    }),
  ).toEqual({
    ok: false,
    limits: { researcher: 12 },
    errors: {
      lead: '需为 0 到 10000 的整数',
      reviewer: '需为 0 到 10000 的整数',
      analyst: '需为 0 到 10000 的整数',
    },
  })
})

it('test_default_command_form', () => {
  const form = defaultCommandForm()
  expect(form).toEqual({
    provider: 'MYLOCAL',
    name: '本机',
    executable: '',
    args: '--model {model} --effort {effort}',
    models: [{ id: 'qwen', efforts: 'low,high' }],
    timeout_s: '60',
  })
  form.models[0].id = 'changed'
  expect(defaultCommandForm().models[0].id).toBe('qwen')
})

it('test_build_command_snippet_valid_and_normalizes', () => {
  const payload = {
    commands: [
      {
        provider: 'MYLOCAL',
        name: '本机命令',
        executable: '/usr/local/bin/run-model',
        args: ['--model', '{model}', '--effort', '{effort}'],
        models: [
          { id: 'qwen', efforts: ['low', 'high', 'medium'] },
          { id: 'llama', efforts: [] },
        ],
        timeout_s: 60,
      },
    ],
  }
  expect(
    buildCommandSnippet({
      provider: ' mylocal ',
      name: ' 本机命令 ',
      executable: ' /usr/local/bin/run-model ',
      args: '  --model {model}\t--effort  {effort}  ',
      models: [
        { id: ' qwen ', efforts: ' low, high ,, medium\t ' },
        { id: 'llama', efforts: '' },
      ],
      timeout_s: ' 60 ',
    }),
  ).toEqual({ ok: true, errors: [], file: JSON.stringify(payload, null, 2) })

  const minimal = buildCommandSnippet({
    provider: 'local_2',
    name: 'N',
    executable: '/x',
    args: '   ',
    models: [{ id: ' m ', efforts: ' high ' }],
    timeout_s: 1,
  })
  expect(minimal.ok).toBe(true)
  expect(minimal.errors).toEqual([])
  expect(JSON.parse(minimal.file)).toEqual({
    commands: [
      {
        provider: 'LOCAL_2',
        name: 'N',
        executable: '/x',
        args: [],
        models: [{ id: 'm', efforts: ['high'] }],
        timeout_s: 1,
      },
    ],
  })

  const maxProvider = buildCommandSnippet({
    provider: 'a' + 'b'.repeat(31),
    name: 'Max',
    executable: '/bin/max',
    args: '',
    models: [{ id: 'm', efforts: 'low' }],
    timeout_s: '600',
  })
  expect(maxProvider.ok).toBe(true)
  expect(JSON.parse(maxProvider.file).commands[0].provider).toBe('A' + 'B'.repeat(31))
})

it('test_build_command_snippet_reports_errors_in_order', () => {
  expect(
    buildCommandSnippet({
      provider: 'bad-alias',
      name: '   ',
      executable: 'relative/path',
      args: '--flag',
      models: [
        { id: '   ', efforts: 'low' },
        { id: 'ok', efforts: '' },
      ],
      timeout_s: '0',
    }),
  ).toEqual({
    ok: false,
    errors: [
      '服务别名需为大写字母开头的字母、数字或下划线（最多 32 位）',
      '请填写本机命令显示名称',
      '可执行文件需为绝对路径（以 / 开头，不以 / 结尾，且不含 ..）',
      '至少填写一个模型标识',
      '超时秒数需为 1 到 600 之间的数字',
    ],
    file: '',
  })

  const base: CommandFormState = {
    provider: 'LOCAL',
    name: '本机',
    executable: '/bin/run',
    args: '',
    models: [{ id: 'm', efforts: 'low' }],
    timeout_s: '1',
  }
  expect(buildCommandSnippet({ ...base, provider: '' }).errors).toEqual([
    '服务别名需为大写字母开头的字母、数字或下划线（最多 32 位）',
  ])
  expect(buildCommandSnippet({ ...base, provider: 'A' + 'B'.repeat(32) }).errors).toEqual([
    '服务别名需为大写字母开头的字母、数字或下划线（最多 32 位）',
  ])
  expect(buildCommandSnippet({ ...base, provider: '9ABC' }).errors).toEqual([
    '服务别名需为大写字母开头的字母、数字或下划线（最多 32 位）',
  ])
  expect(buildCommandSnippet({ ...base, name: ' \t ' }).errors).toEqual([
    '请填写本机命令显示名称',
  ])
  expect(buildCommandSnippet({ ...base, executable: '/' }).errors).toEqual([
    '可执行文件需为绝对路径（以 / 开头，不以 / 结尾，且不含 ..）',
  ])
  expect(buildCommandSnippet({ ...base, executable: '' }).errors).toEqual([
    '可执行文件需为绝对路径（以 / 开头，不以 / 结尾，且不含 ..）',
  ])
  expect(buildCommandSnippet({ ...base, models: [] }).errors).toEqual([
    '至少填写一个模型标识',
  ])
  expect(
    buildCommandSnippet({ ...base, models: 'bad' as unknown as CommandFormModel[] }).errors,
  ).toEqual(['至少填写一个模型标识'])
  expect(
    buildCommandSnippet({ ...base, models: [null as unknown as CommandFormModel] }).errors,
  ).toEqual(['至少填写一个模型标识'])
  expect(
    buildCommandSnippet({
      ...base,
      models: [
        { id: 'a', efforts: 'low' },
        { id: 7 as unknown as string, efforts: 'low' },
        { id: '   ', efforts: 'low' },
      ],
    }).errors,
  ).toEqual(['至少填写一个模型标识'])
  for (const timeout_s of ['0', 0, '-1', 'abc', '', '   ', Number.NaN, '600.1', 601]) {
    const result = buildCommandSnippet({ ...base, timeout_s })
    expect(result.ok, `timeout ${String(timeout_s)} should fail`).toBe(false)
    expect(result.errors).toEqual(['超时秒数需为 1 到 600 之间的数字'])
    expect(result.file).toBe('')
  }
  expect(
    buildCommandSnippet({
      ...base,
      provider: 7 as unknown as string,
      name: 8 as unknown as string,
      executable: 9 as unknown as string,
      args: 10 as unknown as string,
      timeout_s: null as unknown as string,
    }).errors,
  ).toEqual([
    '服务别名需为大写字母开头的字母、数字或下划线（最多 32 位）',
    '请填写本机命令显示名称',
    '可执行文件需为绝对路径（以 / 开头，不以 / 结尾，且不含 ..）',
    '超时秒数需为 1 到 600 之间的数字',
  ])
})

it('test_build_command_snippet_matches_channel_registration_rules', () => {
  const base: CommandFormState = {
    provider: 'MYLOCAL',
    name: '本机',
    executable: '/bin/run',
    args: '--model {model} --effort {effort}',
    models: [{ id: 'qwen', efforts: 'low,high' }],
    timeout_s: '60',
  }
  const reservedAliases = [
    'CODEX',
    'CODEBUDDY',
    'CLAUDE',
    'GEMINI',
    'CURSOR',
    'COPILOT',
    'OPENCODE',
    'GOOSE',
    'AIDER',
    'QWEN',
  ]
  for (const alias of [...reservedAliases, 'codex']) {
    const result = buildCommandSnippet({ ...base, provider: alias })
    expect(result.ok).toBe(false)
    expect(result.errors).toEqual([
      `服务别名 ${alias.toUpperCase()} 为内置 CLI 保留，登记时会被跳过`,
    ])
    expect(result.file).toBe('')
  }
  for (const executable of ['/bin/', '/bin/../run', '/' + 'a'.repeat(1025), '/bin/a\u0001b']) {
    expect(buildCommandSnippet({ ...base, executable }).errors).toEqual([
      '可执行文件需为绝对路径（以 / 开头，不以 / 结尾，且不含 ..）',
    ])
  }
  expect(buildCommandSnippet({ ...base, name: 'a'.repeat(101) }).errors).toEqual([
    '请填写本机命令显示名称',
  ])
  expect(buildCommandSnippet({ ...base, name: 'a\u0001b' }).errors).toEqual([
    '请填写本机命令显示名称',
  ])
  for (const id of ['bad id', '-bad', 'a..b', 'a'.repeat(129)]) {
    const result = buildCommandSnippet({ ...base, models: [{ id, efforts: '' }] })
    expect(result.ok).toBe(false)
    expect(result.errors).toContain(`模型标识格式无效：${id}`)
    expect(result.file).toBe('')
  }
  expect(
    buildCommandSnippet({
      ...base,
      models: [
        { id: 'qwen', efforts: 'low' },
        { id: 'qwen', efforts: 'high' },
      ],
    }).errors,
  ).toEqual(['模型标识重复：qwen'])
  expect(
    buildCommandSnippet({ ...base, models: [{ id: 'qwen', efforts: 'low,low' }] }).errors,
  ).toEqual(['模型「qwen」的强度重复：low'])
  expect(
    buildCommandSnippet({ ...base, models: [{ id: 'qwen', efforts: 'low,bad!' }] }).errors,
  ).toEqual(['模型「qwen」的强度格式无效：bad!'])
  const tooManyEfforts = Array.from({ length: 33 }, (_, index) => `e${index}`).join(',')
  expect(
    buildCommandSnippet({ ...base, models: [{ id: 'qwen', efforts: tooManyEfforts }] }).errors,
  ).toEqual(['模型「qwen」的强度超过 32 项'])
  const tooManyModels = Array.from({ length: 65 }, (_, index) => ({
    id: `m${index}`,
    efforts: '',
  }))
  expect(buildCommandSnippet({ ...base, models: tooManyModels }).errors).toContain(
    '模型数量不能超过 64',
  )
  const argsError =
    '调用参数仅支持 {model} 和 {effort} 占位符（最多 64 项、每项 256 字符，不含控制字符）'
  for (const args of [
    '--x={foo}',
    '--x={model',
    '--x=}',
    'a'.repeat(257),
    Array.from({ length: 65 }, () => 'a').join(' '),
    '--x\u0001',
  ]) {
    const result = buildCommandSnippet({ ...base, args })
    expect(result.ok, `args ${args} should fail`).toBe(false)
    expect(result.errors).toEqual([argsError])
  }
  expect(
    buildCommandSnippet({
      ...base,
      args: '--m={model} --e={effort} {model}{effort}',
    }).ok,
  ).toBe(true)
  for (const timeout_s of ['1', 1, '60.5', 60.5, '600', 600]) {
    const result = buildCommandSnippet({ ...base, timeout_s })
    expect(result.ok, `timeout ${String(timeout_s)} should pass`).toBe(true)
    expect(typeof JSON.parse(result.file).commands[0].timeout_s).toBe('number')
  }
  for (const timeout_s of [0.5, '0', '601', '600.01', -1, 'abc', '', Number.NaN, Number.POSITIVE_INFINITY]) {
    expect(
      buildCommandSnippet({ ...base, timeout_s }).errors,
      `timeout ${String(timeout_s)} should fail`,
    ).toEqual(['超时秒数需为 1 到 600 之间的数字'])
  }
  expect(buildCommandSnippet({ ...base, timeout_s: true as unknown as string }).errors).toEqual([
    '超时秒数需为 1 到 600 之间的数字',
  ])
})

it('test_channel_marker_helpers_and_default_row_selections', () => {
  expect(channelValue(' LOCAL ')).toBe('channel:LOCAL')
  expect(channelValue('')).toBe('channel:')
  expect(channelValue(undefined as unknown as string)).toBe('channel:')
  expect(channelValue(null as unknown as string)).toBe('channel:')

  expect(isChannelValue('channel:LOCAL')).toBe(true)
  expect(isChannelValue('channel:')).toBe(false)
  expect(isChannelValue('channel')).toBe(false)
  expect(isChannelValue('xchannel:LOCAL')).toBe(false)
  expect(isChannelValue('Channel:LOCAL')).toBe(false)
  expect(isChannelValue('')).toBe(false)
  expect(isChannelValue(null)).toBe(false)
  expect(isChannelValue(undefined)).toBe(false)
  expect(isChannelValue(42)).toBe(false)
  expect(isChannelValue({ value: 'channel:LOCAL' })).toBe(false)

  expect(channelProvider('channel:LOCAL')).toBe('LOCAL')
  expect(channelProvider('channel:')).toBe('')
  expect(channelProvider('manual')).toBe('')
  expect(channelProvider(null)).toBe('')
  expect(channelProvider(7)).toBe('')

  const first = defaultRowSelections()
  expect(first).toEqual({
    lead: { model: '', effort: '' },
    researcher: { model: '', effort: '' },
    engineer: { model: '', effort: '' },
    reviewer: { model: '', effort: '' },
    analyst: { model: '', effort: '' },
  })
  first.lead.model = 'qwen'
  first.lead.effort = 'high'
  const second = defaultRowSelections()
  expect(second.lead).toEqual({ model: '', effort: '' })
  expect(second.lead).not.toBe(first.lead)
})

it('test_reconcile_row_and_apply_model_and_effort', () => {
  const channel = makeChannel()

  expect(reconcileRow(undefined, { model: 'qwen', effort: 'high' })).toEqual({
    model: '',
    effort: '',
  })
  expect(reconcileRow(channel, { model: 'missing', effort: 'high' })).toEqual({
    model: '',
    effort: '',
  })
  expect(reconcileRow(channel, { model: '', effort: '' })).toEqual({ model: '', effort: '' })
  expect(reconcileRow(channel, { model: 'qwen', effort: '' })).toEqual({
    model: 'qwen',
    effort: '',
  })
  expect(reconcileRow(channel, { model: 'qwen', effort: 'high' })).toEqual({
    model: 'qwen',
    effort: 'high',
  })
  expect(reconcileRow(channel, { model: 'qwen', effort: 'extreme' })).toEqual({
    model: 'qwen',
    effort: '',
  })
  const selection: RowSelection = { model: 'qwen', effort: 'high' }
  const reconciled = reconcileRow(channel, selection)
  expect(reconciled).toEqual({ model: 'qwen', effort: 'high' })
  expect(reconciled).not.toBe(selection)
  expect(selection).toEqual({ model: 'qwen', effort: 'high' })

  expect(applyModel(undefined, { model: 'qwen', effort: 'high' }, 'llama')).toEqual({
    model: '',
    effort: '',
  })
  expect(applyModel(channel, { model: 'qwen', effort: 'high' }, '')).toEqual({
    model: '',
    effort: '',
  })
  expect(applyModel(channel, { model: 'qwen', effort: 'high' }, 'missing')).toEqual({
    model: '',
    effort: '',
  })
  expect(applyModel(channel, { model: 'qwen', effort: 'high' }, 'qwen')).toEqual({
    model: 'qwen',
    effort: 'high',
  })
  expect(applyModel(channel, { model: 'qwen', effort: '' }, 'qwen')).toEqual({
    model: 'qwen',
    effort: '',
  })
  expect(applyModel(channel, { model: 'qwen', effort: 'high' }, 'llama')).toEqual({
    model: 'llama',
    effort: '',
  })
  const beforeModel: RowSelection = { model: 'qwen', effort: 'high' }
  const afterModel = applyModel(channel, beforeModel, 'qwen')
  expect(afterModel).not.toBe(beforeModel)
  expect(beforeModel).toEqual({ model: 'qwen', effort: 'high' })

  expect(applyEffort(undefined, { model: 'qwen', effort: 'low' }, 'high')).toEqual({
    model: '',
    effort: '',
  })
  expect(applyEffort(channel, { model: '', effort: '' }, 'high')).toEqual({
    model: '',
    effort: '',
  })
  expect(applyEffort(channel, { model: 'missing', effort: 'low' }, 'high')).toEqual({
    model: '',
    effort: '',
  })
  expect(applyEffort(channel, { model: 'qwen', effort: 'high' }, '')).toEqual({
    model: 'qwen',
    effort: '',
  })
  expect(applyEffort(channel, { model: 'qwen', effort: '' }, 'low')).toEqual({
    model: 'qwen',
    effort: 'low',
  })
  expect(applyEffort(channel, { model: 'qwen', effort: 'low' }, 'extreme')).toEqual({
    model: 'qwen',
    effort: '',
  })
  expect(applyEffort(channel, { model: 'llama', effort: '' }, 'low')).toEqual({
    model: 'llama',
    effort: '',
  })
  const beforeEffort: RowSelection = { model: 'qwen', effort: 'low' }
  const afterEffort = applyEffort(channel, beforeEffort, 'high')
  expect(afterEffort).toEqual({ model: 'qwen', effort: 'high' })
  expect(afterEffort).not.toBe(beforeEffort)
  expect(beforeEffort).toEqual({ model: 'qwen', effort: 'low' })
})

it('test_sanitize_linkage_normalizes_and_clears', () => {
  const local = makeChannel()
  const remote = makeChannel({
    provider: 'REMOTE',
    name: '远程',
    mode: 'compatible',
    models: [{ id: 'gpt', efforts: ['high'] }],
    revision: 'rev2',
  })
  const roles: Roles = {
    lead: 'channel:LOCAL',
    researcher: 'channel:REMOTE',
    engineer: 'channel:MISSING',
    reviewer: 'manual',
    analyst: 'profile-1234567890',
  }
  const selections: RowSelections = {
    lead: { model: 'qwen', effort: 'high' },
    researcher: { model: 'gpt', effort: 'low' },
    engineer: { model: 'qwen', effort: 'low' },
    reviewer: { model: 'qwen', effort: 'low' },
    analyst: { model: 'gpt', effort: 'high' },
  }
  const result = sanitizeLinkage([local, remote], roles, selections)
  expect(result).toEqual({
    roles: {
      lead: 'channel:LOCAL',
      researcher: 'channel:REMOTE',
      engineer: 'channel:MISSING',
      reviewer: 'manual',
      analyst: 'profile-1234567890',
    },
    selections: {
      lead: { model: 'qwen', effort: 'high' },
      researcher: { model: 'gpt', effort: '' },
      engineer: { model: 'qwen', effort: 'low' },
      reviewer: { model: '', effort: '' },
      analyst: { model: '', effort: '' },
    },
  })
  expect(roles).toEqual({
    lead: 'channel:LOCAL',
    researcher: 'channel:REMOTE',
    engineer: 'channel:MISSING',
    reviewer: 'manual',
    analyst: 'profile-1234567890',
  })
  expect(selections).toEqual({
    lead: { model: 'qwen', effort: 'high' },
    researcher: { model: 'gpt', effort: 'low' },
    engineer: { model: 'qwen', effort: 'low' },
    reviewer: { model: 'qwen', effort: 'low' },
    analyst: { model: 'gpt', effort: 'high' },
  })
  expect(result.roles).not.toBe(roles)
  expect(result.selections).not.toBe(selections)
  expect(result.selections.lead).not.toBe(selections.lead)
  expect(result.selections.engineer).not.toBe(selections.engineer)

  const partialRoles = { lead: 'channel:LOCAL' } as unknown as Roles
  const partialSelections = {
    lead: { model: 'llama', effort: 'low' },
  } as unknown as RowSelections
  expect(sanitizeLinkage([local], partialRoles, partialSelections)).toEqual({
    roles: { lead: 'channel:LOCAL', researcher: '', engineer: '', reviewer: '', analyst: '' },
    selections: {
      lead: { model: 'llama', effort: '' },
      researcher: { model: '', effort: '' },
      engineer: { model: '', effort: '' },
      reviewer: { model: '', effort: '' },
      analyst: { model: '', effort: '' },
    },
  })

  const noChannels = sanitizeLinkage([], roles, selections)
  expect(noChannels.roles).toEqual({
    lead: 'channel:LOCAL',
    researcher: 'channel:REMOTE',
    engineer: 'channel:MISSING',
    reviewer: 'manual',
    analyst: 'profile-1234567890',
  })
  expect(noChannels.selections).toEqual({
    lead: { model: 'qwen', effort: 'high' },
    researcher: { model: 'gpt', effort: 'low' },
    engineer: { model: 'qwen', effort: 'low' },
    reviewer: { model: '', effort: '' },
    analyst: { model: '', effort: '' },
  })

  const blankChannel = sanitizeLinkage(
    [local],
    { ...roles, engineer: 'channel:' },
    selections,
  )
  expect(blankChannel.roles.engineer).toBe('channel:')
  expect(blankChannel.selections.engineer).toEqual({ model: '', effort: '' })

  const unsafeSelections = {
    lead: { model: 7, effort: 'low' },
    researcher: { model: null, effort: undefined },
    engineer: 'not-a-row',
    reviewer: {},
    analyst: null,
  } as unknown as RowSelections
  const unsafeResult = sanitizeLinkage(
    [],
    {
      lead: 'channel:LOCAL',
      researcher: 'channel:REMOTE',
      engineer: 'channel:MISSING',
      reviewer: 'channel:OTHER',
      analyst: 'manual',
    },
    unsafeSelections,
  )
  expect(unsafeResult.roles).toEqual({
    lead: 'channel:LOCAL',
    researcher: 'channel:REMOTE',
    engineer: 'channel:MISSING',
    reviewer: 'channel:OTHER',
    analyst: 'manual',
  })
  expect(unsafeResult.selections).toEqual({
    lead: { model: '', effort: 'low' },
    researcher: { model: '', effort: '' },
    engineer: { model: '', effort: '' },
    reviewer: { model: '', effort: '' },
    analyst: { model: '', effort: '' },
  })
})

it('test_match_existing_profile_and_auto_profile_name', () => {
  const channel = makeChannel({ revision: 'rev1' })
  const profiles: TeamProfile[] = [
    { id: 'old', name: '旧版', mode: 'command', provider: 'LOCAL', model: 'qwen', effort: 'high' },
    {
      id: 'wrong-mode',
      mode: 'cli',
      provider: 'LOCAL',
      model: 'qwen',
      effort: 'high',
      revision: 'rev1',
    },
    {
      id: 'wrong-provider',
      mode: 'command',
      provider: 'OTHER',
      model: 'qwen',
      effort: 'high',
      revision: 'rev1',
    },
    {
      id: 'wrong-model',
      mode: 'command',
      provider: 'LOCAL',
      model: 'llama',
      effort: 'high',
      revision: 'rev1',
    },
    {
      id: 'wrong-effort',
      mode: 'command',
      provider: 'LOCAL',
      model: 'qwen',
      effort: 'low',
      revision: 'rev1',
    },
    {
      id: 'wrong-revision',
      mode: 'command',
      provider: 'LOCAL',
      model: 'qwen',
      effort: 'high',
      revision: 'rev2',
    },
    {
      id: 'match-1',
      name: '甲',
      mode: 'command',
      provider: 'LOCAL',
      model: 'qwen',
      effort: 'high',
      revision: 'rev1',
    },
    {
      id: 'match-2',
      name: '乙',
      mode: 'command',
      provider: 'LOCAL',
      model: 'qwen',
      effort: 'high',
      revision: 'rev1',
    },
  ]
  expect(matchExistingProfile(profiles, channel, 'qwen', 'high')).toBe(profiles[6])
  expect(matchExistingProfile(profiles, channel, 'qwen', 'low')).toBe(profiles[4])
  expect(matchExistingProfile(profiles, channel, 'llama', '')).toBe(undefined)
  expect(matchExistingProfile([], channel, 'qwen', 'high')).toBe(undefined)
  expect(
    matchExistingProfile(
      [{ id: 'no-effort', mode: 'command', provider: 'LOCAL', model: 'qwen', revision: 'rev1' }],
      channel,
      'qwen',
      '',
    ),
  ).toEqual({
    id: 'no-effort',
    mode: 'command',
    provider: 'LOCAL',
    model: 'qwen',
    revision: 'rev1',
  })
  expect(
    matchExistingProfile(
      [{ id: 'no-effort', mode: 'command', provider: 'LOCAL', model: 'qwen', revision: 'rev1' }],
      channel,
      'qwen',
      'high',
    ),
  ).toBe(undefined)
  expect(
    matchExistingProfile(
      [{ id: 'no-revision', mode: 'command', provider: 'LOCAL', model: 'qwen', effort: 'high' }],
      makeChannel({ revision: '' }),
      'qwen',
      'high',
    ),
  ).toBe(undefined)
  expect(
    matchExistingProfile(
      [{ id: 'blank', mode: 'command', provider: 'LOCAL', model: 'qwen', revision: '' }],
      makeChannel({ revision: '' }),
      'qwen',
      '',
    ),
  ).toEqual({ id: 'blank', mode: 'command', provider: 'LOCAL', model: 'qwen', revision: '' })

  expect(
    autoProfileName(makeChannel({ name: '本机', provider: 'LOCAL' }), 'qwen', 'high'),
  ).toBe('本机 · qwen · high')
  expect(autoProfileName(makeChannel({ name: '本机', provider: 'LOCAL' }), 'qwen', '')).toBe(
    '本机 · qwen',
  )
  expect(autoProfileName(makeChannel({ name: '   ', provider: ' LOCAL ' }), 'qwen', 'low')).toBe(
    'LOCAL · qwen · low',
  )
  expect(autoProfileName(makeChannel({ name: '', provider: '  ' }), 'qwen', '')).toBe(
    '模型 · qwen',
  )
  const longName = '长'.repeat(120)
  expect(
    autoProfileName(makeChannel({ name: ` ${longName} `, provider: 'LOCAL' }), 'qwen', 'high'),
  ).toBe(longName.slice(0, 100))
})

it('test_role_way_options_order_and_fallbacks', () => {
  const local = makeChannel({ provider: 'LOCAL', name: '本机', mode: 'command' })
  const remote = makeChannel({ provider: 'REMOTE', name: '远程', mode: 'compatible' })
  const profiles: TeamProfile[] = [
    { id: 'p1', name: '模型甲' },
    { id: 'p2222222222', name: '  ' },
  ]
  const base = [
    { value: '', label: '脚本（默认）' },
    { value: 'manual', label: '人工交接' },
    { value: 'channel:LOCAL', label: '本机 · 本机命令 · LOCAL' },
    { value: 'channel:REMOTE', label: '远程 · 兼容服务 · REMOTE' },
    { value: 'p1', label: '模型甲' },
    { value: 'p2222222222', label: '配置 p222222222' },
  ]
  expect(roleWayOptions(profiles, [local, remote], '')).toEqual(base)
  expect(roleWayOptions(profiles, [local, remote], 'manual')).toEqual(base)
  expect(roleWayOptions(profiles, [local, remote], 'p1')).toEqual(base)
  expect(roleWayOptions(profiles, [local, remote], 'channel:LOCAL')).toEqual(base)
  expect(roleWayOptions(profiles, [local, remote], 'deletedprofile12345')).toEqual([
    ...base,
    { value: 'deletedprofile12345', label: '配置 deletedpro' },
  ])
  expect(roleWayOptions(profiles, [local, remote], 'channel:MISSING')).toEqual([
    ...base,
    { value: 'channel:MISSING', label: '不可用的模型通道' },
  ])
  expect(roleWayOptions([], [], 'channel:MISSING')).toEqual([
    { value: '', label: '脚本（默认）' },
    { value: 'manual', label: '人工交接' },
    { value: 'channel:MISSING', label: '不可用的模型通道' },
  ])
  expect(roleWayOptions([{ id: 'p1', name: '模型甲' }], [], 'channel:LOCAL')).toEqual([
    { value: '', label: '脚本（默认）' },
    { value: 'manual', label: '人工交接' },
    { value: 'p1', label: '模型甲' },
    { value: 'channel:LOCAL', label: '不可用的模型通道' },
  ])
  expect(roleWayOptions([], [], '')).toEqual([
    { value: '', label: '脚本（默认）' },
    { value: 'manual', label: '人工交接' },
  ])
})

it('test_plan_bindings_resolves_existing_and_groups_pending', () => {
  const local = makeChannel({ provider: 'LOCAL', name: '本机', mode: 'command', revision: 'rev1' })
  const remote = makeChannel({
    provider: 'REMOTE',
    name: '远程',
    mode: 'compatible',
    revision: 'rev2',
    models: [{ id: 'gpt', efforts: ['high'] }],
  })
  const profiles: TeamProfile[] = [
    { id: 'p-old', name: '旧', mode: 'command', provider: 'LOCAL', model: 'qwen', effort: 'low' },
    {
      id: 'p-existing',
      name: '已有',
      mode: 'command',
      provider: 'LOCAL',
      model: 'qwen',
      effort: 'high',
      revision: 'rev1',
    },
  ]
  const roles: Roles = {
    lead: 'channel:LOCAL',
    researcher: 'channel:LOCAL',
    engineer: 'channel:REMOTE',
    reviewer: 'manual',
    analyst: 'channel:LOCAL',
  }
  const selections: RowSelections = {
    lead: { model: 'qwen', effort: 'high' },
    researcher: { model: 'qwen', effort: 'low' },
    engineer: { model: 'gpt', effort: 'high' },
    reviewer: { model: 'qwen', effort: 'low' },
    analyst: { model: 'qwen', effort: 'low' },
  }
  expect(planBindings(roles, selections, [local, remote], profiles)).toEqual({
    ok: true,
    errors: [],
    resolved: {
      lead: 'p-existing',
      researcher: 'channel:LOCAL',
      engineer: 'channel:REMOTE',
      reviewer: 'manual',
      analyst: 'channel:LOCAL',
    },
    pending: [
      {
        key: 'command\u0000LOCAL\u0000qwen\u0000low\u0000rev1',
        payload: {
          name: '本机 · qwen · low',
          mode: 'command',
          provider: 'LOCAL',
          model: 'qwen',
          effort: 'low',
          revision: 'rev1',
        },
        roles: ['researcher', 'analyst'],
      },
      {
        key: 'compatible\u0000REMOTE\u0000gpt\u0000high\u0000rev2',
        payload: {
          name: '远程 · gpt · high',
          mode: 'compatible',
          provider: 'REMOTE',
          model: 'gpt',
          effort: 'high',
          revision: 'rev2',
        },
        roles: ['engineer'],
      },
    ],
  })
  expect(roles).toEqual({
    lead: 'channel:LOCAL',
    researcher: 'channel:LOCAL',
    engineer: 'channel:REMOTE',
    reviewer: 'manual',
    analyst: 'channel:LOCAL',
  })
  expect(selections).toEqual({
    lead: { model: 'qwen', effort: 'high' },
    researcher: { model: 'qwen', effort: 'low' },
    engineer: { model: 'gpt', effort: 'high' },
    reviewer: { model: 'qwen', effort: 'low' },
    analyst: { model: 'qwen', effort: 'low' },
  })
})

it('test_plan_bindings_reports_all_errors_and_keeps_values', () => {
  const local = makeChannel({ provider: 'LOCAL', name: '本机', mode: 'command', revision: 'rev1' })
  const remote = makeChannel({
    provider: 'REMOTE',
    name: '远程',
    mode: 'compatible',
    revision: 'rev2',
    models: [{ id: 'gpt', efforts: ['high'] }],
  })
  const roles: Roles = {
    lead: 'channel:UNKNOWN',
    researcher: 'channel:LOCAL',
    engineer: 'channel:REMOTE',
    reviewer: 'channel:LOCAL',
    analyst: 'channel:LOCAL',
  }
  const selections: RowSelections = {
    lead: { model: 'qwen', effort: 'low' },
    researcher: { model: 'not-there', effort: '' },
    engineer: { model: '', effort: '' },
    reviewer: { model: 'qwen', effort: 'extreme' },
    analyst: { model: 'llama', effort: 'low' },
  }
  expect(planBindings(roles, selections, [local, remote], [])).toEqual({
    ok: false,
    errors: [
      '「负责人」的模型通道不可用，请重新选择',
      '请为「研究员」选择模型',
      '请为「算法」选择模型',
    ],
    resolved: {
      lead: 'channel:UNKNOWN',
      researcher: 'channel:LOCAL',
      engineer: 'channel:REMOTE',
      reviewer: 'channel:LOCAL',
      analyst: 'channel:LOCAL',
    },
    pending: [
      {
        key: 'command\u0000LOCAL\u0000qwen\u0000\u0000rev1',
        payload: {
          name: '本机 · qwen',
          mode: 'command',
          provider: 'LOCAL',
          model: 'qwen',
          effort: '',
          revision: 'rev1',
        },
        roles: ['reviewer'],
      },
      {
        key: 'command\u0000LOCAL\u0000llama\u0000\u0000rev1',
        payload: {
          name: '本机 · llama',
          mode: 'command',
          provider: 'LOCAL',
          model: 'llama',
          effort: '',
          revision: 'rev1',
        },
        roles: ['analyst'],
      },
    ],
  })
})

it('test_plan_bindings_defaults_missing_roles_and_selections', () => {
  const local = makeChannel({ provider: 'LOCAL', name: '本机', mode: 'command', revision: 'rev1' })
  const defaults = { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' }

  expect(
    planBindings(
      { lead: 'channel:LOCAL' } as unknown as Roles,
      {} as unknown as RowSelections,
      [local],
      [],
    ),
  ).toEqual({
    ok: false,
    errors: ['请为「负责人」选择模型'],
    resolved: { ...defaults, lead: 'channel:LOCAL' },
    pending: [],
  })
  expect(planBindings({} as unknown as Roles, {} as unknown as RowSelections, [local], [])).toEqual({
    ok: true,
    errors: [],
    resolved: defaults,
    pending: [],
  })

  const existing: TeamProfile = {
    id: 'p',
    name: '已有',
    mode: 'command',
    provider: 'LOCAL',
    model: 'qwen',
    effort: 'high',
    revision: 'rev1',
  }
  expect(
    planBindings(
      {
        lead: 'channel:LOCAL',
        researcher: '',
        engineer: 'manual',
        reviewer: 'channel:LOCAL',
        analyst: '',
      },
      {
        lead: { model: 'qwen', effort: 'high' },
        researcher: { model: '', effort: '' },
        engineer: { model: '', effort: '' },
        reviewer: { model: 'qwen', effort: 'high' },
        analyst: { model: '', effort: '' },
      },
      [local],
      [existing],
    ),
  ).toEqual({
    ok: true,
    errors: [],
    resolved: { lead: 'p', researcher: '', engineer: 'manual', reviewer: 'p', analyst: '' },
    pending: [],
  })
})

it('test_auto_profile_name_ignores_non_string_effort', () => {
  expect(
    autoProfileName(
      makeChannel({ name: '本机', provider: 'LOCAL' }),
      'qwen',
      undefined as unknown as string,
    ),
  ).toBe('本机 · qwen')
  expect(
    autoProfileName(
      makeChannel({ name: '本机', provider: 'LOCAL' }),
      'qwen',
      42 as unknown as string,
    ),
  ).toBe('本机 · qwen')
})

it('test_role_way_options_ignores_non_string_current', () => {
  const local = makeChannel({ provider: 'LOCAL', name: '本机', mode: 'command' })
  const profiles: TeamProfile[] = [{ id: 'p1', name: '模型甲' }]
  const base = [
    { value: '', label: '脚本（默认）' },
    { value: 'manual', label: '人工交接' },
    { value: 'channel:LOCAL', label: '本机 · 本机命令 · LOCAL' },
    { value: 'p1', label: '模型甲' },
  ]
  expect(roleWayOptions(profiles, [local], undefined as unknown as string)).toEqual(base)
  expect(roleWayOptions(profiles, [local], null as unknown as string)).toEqual(base)
})

it('test_missing_channel_roles_lists_missing_in_role_order', () => {
  const missing = ((settingsLogic as unknown as Record<string, unknown>).missingChannelRoles ??
    (() => [])) as (roles: Roles, channels: readonly Channel[]) => string[]
  const local = makeChannel({ provider: 'LOCAL' })
  const remote = makeChannel({ provider: 'REMOTE', mode: 'compatible' })
  expect(
    missing(
      {
        lead: 'channel:LOCAL',
        researcher: 'channel:GONE2',
        engineer: 'manual',
        reviewer: 'channel:GONE1',
        analyst: 'channel:',
      },
      [local, remote],
    ),
  ).toEqual(['researcher', 'reviewer'])
  expect(
    missing(
      {
        lead: 'channel:REMOTE',
        researcher: 'profile-1',
        engineer: 'channel:GONE3',
        reviewer: '',
        analyst: 'channel:GONE4',
      },
      [local, remote],
    ),
  ).toEqual(['engineer', 'analyst'])
  expect(missing({} as unknown as Roles, [local])).toEqual([])
  expect(missing(undefined as unknown as Roles, [local])).toEqual([])
  expect(missing({ lead: 'channel:LOCAL' } as unknown as Roles, [])).toEqual(['lead'])
  expect(
    missing(
      { lead: 'channel:LOCAL', analyst: 'channel:GONE' } as unknown as Roles,
      undefined as unknown as Channel[],
    ),
  ).toEqual(['lead', 'analyst'])
  expect(
    missing({ lead: 7, researcher: 'channel:LOCAL' } as unknown as Roles, [local]),
  ).toEqual([])
})

it('test_profile_save_payload_sanitizes_manual_and_compatible_forms', () => {
  const payload = ((settingsLogic as unknown as Record<string, unknown>).profileSavePayload ??
    (() => ({ name: '', mode: 'manual', provider: '', model: '' }))) as (form: {
    name: string
    mode: string
    provider: string
    model: string
  }) => { name: string; mode: string; provider: string; model: string }
  const manualForm = {
    name: '  人工样本  ',
    mode: 'manual',
    provider: 'https://secret:token@example.invalid/v1',
    model: 'hidden-model-with-key',
  }
  const manualBefore = { ...manualForm }
  const manual = payload(manualForm)
  expect(manual).toEqual({
    name: '人工样本',
    mode: 'manual',
    provider: 'LOCAL',
    model: 'custom',
  })
  expect(manual).not.toBe(manualForm)
  expect(manualForm).toEqual(manualBefore)
  expect(JSON.stringify(manual)).not.toContain('secret')
  expect(JSON.stringify(manual)).not.toContain('hidden-model')

  const compatibleForm = {
    name: '  兼容样本  ',
    mode: 'compatible',
    provider: ' local_2 ',
    model: ' unit ',
  }
  const compatibleBefore = { ...compatibleForm }
  const compatible = payload(compatibleForm)
  expect(compatible).toEqual({
    name: '兼容样本',
    mode: 'compatible',
    provider: 'LOCAL_2',
    model: 'unit',
  })
  expect(compatible).not.toBe(compatibleForm)
  expect(compatibleForm).toEqual(compatibleBefore)

  for (const mode of ['cli', 'command', 'unknown', '', 'Manual']) {
    expect(
      payload({
        name: ' 回退 ',
        mode,
        provider: '  bad provider  ',
        model: '  hidden  ',
      }),
    ).toEqual({
      name: '回退',
      mode: 'manual',
      provider: 'LOCAL',
      model: 'custom',
    })
  }
  expect(
    payload({
      name: 7 as unknown as string,
      mode: 'compatible',
      provider: 8 as unknown as string,
      model: null as unknown as string,
    }),
  ).toEqual({ name: '', mode: 'compatible', provider: '', model: '' })
  expect(
    payload({
      name: null as unknown as string,
      mode: undefined as unknown as string,
      provider: 'LOCAL',
      model: 'qwen',
    }),
  ).toEqual({ name: '', mode: 'manual', provider: 'LOCAL', model: 'custom' })
})

it('test_role_way_options_use_choice_labels_for_duplicate_profiles', () => {
  const local = makeChannel({ provider: 'LOCAL', name: '本机', mode: 'command' })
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
  const base = [
    { value: '', label: '脚本（默认）' },
    { value: 'manual', label: '人工交接' },
    { value: 'channel:LOCAL', label: '本机 · 本机命令 · LOCAL' },
    {
      value: 'aaaaaaaaaaaaaaaa',
      label: '同名（gpt-6-luna · high · CODEX · 版本 aaaaaaaaaa）',
    },
    { value: 'bbbbbbbbbbbbbbbb', label: '同名（人工交接 · 版本 bbbbbbbbbb）' },
    { value: 'cccccccccccccccc', label: '唯一' },
  ]
  expect(roleWayOptions(profiles, [local], '')).toEqual(base)
  expect(roleWayOptions(profiles, [local], 'deletedprofile12345')).toEqual([
    ...base,
    { value: 'deletedprofile12345', label: '配置 deletedpro' },
  ])
  expect(roleWayOptions(profiles, [local], 'channel:MISSING')).toEqual([
    ...base,
    { value: 'channel:MISSING', label: '不可用的模型通道' },
  ])
})
