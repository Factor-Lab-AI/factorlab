import { describe, expect, it, vi } from 'vitest'
import type { ModelChoice, ModelOption } from '../production/types'
import {
  PREFERENCE_LAYERS,
  STALE_CHAT_NOTICE,
  chatHistory,
  createChatPreferenceSaver,
  parseChatPreferences,
  parseModelChoice,
  resolveChatSelection,
  sameModelChoice,
  storedChat,
  type ChatHistoryEntry,
  type ChatPreferenceSaverOptions,
  type PreferenceLayer,
  type PreferencesSnapshot,
  type StoredChatPreference,
} from './preference-model'

function choice(overrides: Partial<ModelChoice> = {}): ModelChoice {
  return {
    provider: 'CODEX',
    mode: 'cli',
    model: 'gpt-a',
    effort: 'high',
    revision: 'rev-1',
    local: false,
    ...overrides,
  }
}

function option(overrides: Partial<ModelOption> = {}): ModelOption {
  const base = choice()
  return {
    ...base,
    key: `${base.provider}::${base.model}`,
    channelName: 'Codex',
    efforts: ['low', 'medium', 'high'],
    available: true,
    issue: '',
    isDefault: false,
    preferred: false,
    ...overrides,
  }
}

function storedPreference(overrides: Partial<StoredChatPreference> = {}): StoredChatPreference {
  return { id: 'v1', value: choice(), ...overrides }
}

function samplePreferences(): PreferencesSnapshot {
  const emptyChat = (): Record<PreferenceLayer, StoredChatPreference | null> => ({
    L1: null, L2: null, L3: null, L4: null, L5: null,
  })
  const emptyHistory = (): Record<PreferenceLayer, ChatHistoryEntry[]> => ({
    L1: [], L2: [], L3: [], L4: [], L5: [],
  })
  return {
    schema: 1,
    project_id: 'a'.repeat(32),
    revision: 'b'.repeat(64),
    chat: {
      ...emptyChat(),
      L2: { id: 'v1', value: choice(), updated_at: '2026-12-28T00:00:00Z' },
    },
    history: {
      chat: {
        ...emptyHistory(),
        L2: [
          { id: 'v1', at: '2026-12-28T00:00:00Z', action: 'select', actor: 'owner', value: choice({ effort: 'medium' }) },
        ],
      },
    },
  }
}

function deepFreeze<T>(value: T): T {
  if (value !== null && typeof value === 'object') {
    for (const nested of Object.values(value as Record<string, unknown>)) deepFreeze(nested)
    Object.freeze(value)
  }
  return value
}

interface Deferred<T> {
  promise: Promise<T>
  resolve: (value: T) => void
  reject: (reason?: unknown) => void
}

function deferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

async function settle(rounds = 10): Promise<void> {
  for (let i = 0; i < rounds; i++) await Promise.resolve()
}

interface PutRecord {
  action: string
  payload: { layer: PreferenceLayer; selection: ModelChoice; expected_revision: string }
  commandId?: string
  deferred: Deferred<unknown>
}

interface ReloadRecord {
  deferred: Deferred<StoredChatPreference | null>
}

function saverHarness(overrides: Partial<ChatPreferenceSaverOptions> = {}) {
  const puts: PutRecord[] = []
  const reloads: ReloadRecord[] = []
  const saved: Array<{ id: string; selection: ModelChoice }> = []
  const errors: unknown[] = []
  let commands = 0
  const put = vi.fn((action: string, payload: object, commandId?: string) => {
    const record: PutRecord = {
      action,
      payload: payload as PutRecord['payload'],
      commandId,
      deferred: deferred<unknown>(),
    }
    puts.push(record)
    return record.deferred.promise
  })
  const reload = vi.fn(() => {
    const record: ReloadRecord = { deferred: deferred<StoredChatPreference | null>() }
    reloads.push(record)
    return record.deferred.promise
  })
  const saver = createChatPreferenceSaver({
    layer: 'L2',
    initialId: '',
    put,
    reload,
    onSaved: result => { saved.push(result) },
    onError: error => { errors.push(error) },
    uuid: () => `cmd-${++commands}`,
    ...overrides,
  })
  return { saver, put, reload, puts, reloads, saved, errors }
}

describe('parseModelChoice', () => {
  it('accepts a complete valid choice and returns a fresh six-field object', () => {
    const raw = {
      provider: 'LOCAL_RECIPE',
      mode: 'local-rules',
      model: '@agent-default',
      effort: '',
      revision: 'a'.repeat(64),
      local: true,
    }
    const parsed = parseModelChoice(raw)
    expect(parsed).toEqual(raw)
    expect(parsed).not.toBe(raw)
    expect(Object.keys(parsed!)).toEqual(['provider', 'mode', 'model', 'effort', 'revision', 'local'])
    expect(parseModelChoice(choice())).toEqual(choice())
  })

  it('enforces the exact key set and field types', () => {
    const valid = choice()
    expect(parseModelChoice(null)).toBeNull()
    expect(parseModelChoice('{"provider":')).toBeNull()
    expect(parseModelChoice('{"schema":1}')).toBeNull()
    expect(parseModelChoice(42)).toBeNull()
    expect(parseModelChoice([])).toBeNull()
    for (const key of Object.keys(valid)) {
      const missing: Record<string, unknown> = { ...valid }
      delete missing[key]
      expect(parseModelChoice(missing), `missing ${key}`).toBeNull()
    }
    expect(parseModelChoice({ ...valid, extra: 'x' })).toBeNull()
    expect(parseModelChoice({ ...valid, local: 'false' })).toBeNull()
    expect(parseModelChoice({ ...valid, local: 0 })).toBeNull()
    expect(parseModelChoice({ ...valid, local: null })).toBeNull()
    for (const key of ['provider', 'mode', 'model', 'effort', 'revision'] as const) {
      expect(parseModelChoice({ ...valid, [key]: 1 }), key).toBeNull()
      expect(parseModelChoice({ ...valid, [key]: null }), key).toBeNull()
      expect(parseModelChoice({ ...valid, [key]: [] }), key).toBeNull()
    }
  })

  it('requires non-empty provider/mode/model/revision but allows an empty effort', () => {
    expect(parseModelChoice(choice({ effort: '' }))).toEqual(choice({ effort: '' }))
    for (const key of ['provider', 'mode', 'model', 'revision'] as const) {
      expect(parseModelChoice(choice({ [key]: '' })), key).toBeNull()
    }
  })

  it('enforces length limits at the boundary', () => {
    expect(parseModelChoice(choice({ provider: 'A'.repeat(32) }))).not.toBeNull()
    expect(parseModelChoice(choice({ provider: 'A'.repeat(33) }))).toBeNull()
    expect(parseModelChoice(choice({ mode: 'm'.repeat(32) }))).not.toBeNull()
    expect(parseModelChoice(choice({ mode: 'm'.repeat(33) }))).toBeNull()
    expect(parseModelChoice(choice({ model: 'm'.repeat(128) }))).not.toBeNull()
    expect(parseModelChoice(choice({ model: 'm'.repeat(129) }))).toBeNull()
    expect(parseModelChoice(choice({ effort: 'e'.repeat(32) }))).not.toBeNull()
    expect(parseModelChoice(choice({ effort: 'e'.repeat(33) }))).toBeNull()
    expect(parseModelChoice(choice({ revision: 'r'.repeat(128) }))).not.toBeNull()
    expect(parseModelChoice(choice({ revision: 'r'.repeat(129) }))).toBeNull()
  })

  it('rejects control characters, whitespace and path-like values', () => {
    for (const bad of ['gpt\n', ' gpt', 'gpt ', 'gpt a', 'gpt\u0000a', 'gpt\u007fa', 'gpt\ta']) {
      expect(parseModelChoice(choice({ model: bad })), JSON.stringify(bad)).toBeNull()
    }
    expect(parseModelChoice(choice({ effort: ' ' }))).toBeNull()
    expect(parseModelChoice(choice({ model: 'org/model' }))).toBeNull()
    expect(parseModelChoice(choice({ model: 'a\\b' }))).toBeNull()
    expect(parseModelChoice(choice({ revision: '../rev' }))).toBeNull()
    expect(parseModelChoice(choice({ provider: 'CO..DEX' }))).toBeNull()
  })

  it('does not mutate a frozen input object', () => {
    const raw = deepFreeze(choice())
    expect(parseModelChoice(raw)).toEqual(choice())
  })
})

describe('parseChatPreferences', () => {
  it('parses a complete snapshot across all layers and history', () => {
    const localChoice = choice({
      provider: 'LOCAL_RECIPE',
      mode: 'local',
      model: 'local-fast',
      effort: '',
      revision: 'rev-local',
      local: true,
    })
    const raw = {
      schema: 1,
      project_id: 'a'.repeat(32),
      revision: 'b'.repeat(64),
      agents: { id: 'agents-id', value: { default: {}, disabled: [], models: {} } },
      roles: { id: 'roles-id', value: {} },
      profiles: [],
      chat: {
        L1: { id: 'c1', value: choice(), updated_at: '2026-12-28T01:02:03Z' },
        L2: null,
        L3: undefined,
        L4: { id: 'c4', value: localChoice },
        L5: { id: 'c5', value: choice({ effort: 'low' }) },
      },
      history: {
        agents: [],
        roles: [],
        chat: {
          L1: [
            { id: 'c1', at: '2026-12-28T01:02:03Z', action: 'select', actor: 'owner', value: choice() },
            { id: 'c0', at: '2026-12-28T00:00:00Z', action: 'restore', value: choice({ effort: 'low' }) },
          ],
          L4: [],
        },
      },
    }
    const parsed = parseChatPreferences(raw)
    expect(parsed).not.toBeNull()
    expect(parsed).toEqual({
      schema: 1,
      project_id: 'a'.repeat(32),
      revision: 'b'.repeat(64),
      chat: {
        L1: { id: 'c1', value: choice(), updated_at: '2026-12-28T01:02:03Z' },
        L2: null,
        L3: null,
        L4: { id: 'c4', value: localChoice },
        L5: { id: 'c5', value: choice({ effort: 'low' }) },
      },
      history: {
        chat: {
          L1: [
            { id: 'c1', at: '2026-12-28T01:02:03Z', action: 'select', actor: 'owner', value: choice() },
            { id: 'c0', at: '2026-12-28T00:00:00Z', action: 'restore', value: choice({ effort: 'low' }) },
          ],
          L2: [],
          L3: [],
          L4: [],
          L5: [],
        },
      },
    })
    expect(parsed!.chat.L1?.value).not.toBe(raw.chat.L1.value)
    parsed!.chat.L1!.value.effort = 'max'
    parsed!.history.chat.L1[0].value.effort = 'max'
    expect(raw.chat.L1.value.effort).toBe('high')
    expect(raw.history.chat.L1[0].value.effort).toBe('high')
  })

  it('treats missing layers and missing history arrays as null/empty', () => {
    const parsed = parseChatPreferences({ schema: 1, project_id: 'p', revision: 'r', chat: {} })
    expect(parsed).not.toBeNull()
    expect(parsed!.chat).toEqual({ L1: null, L2: null, L3: null, L4: null, L5: null })
    expect(parsed!.history.chat).toEqual({ L1: [], L2: [], L3: [], L4: [], L5: [] })

    const withoutHistory = parseChatPreferences({
      schema: 1, project_id: 'p', revision: 'r', chat: { L2: { id: 'v1', value: choice() } }, history: {},
    })
    expect(withoutHistory).not.toBeNull()
    expect(withoutHistory!.chat.L2).toEqual({ id: 'v1', value: choice() })
    expect(withoutHistory!.history.chat.L2).toEqual([])
  })

  it('rejects invalid top-level shapes, bad JSON strings and empty identity fields', () => {
    const valid = { schema: 1, project_id: 'p', revision: 'r', chat: {} }
    expect(parseChatPreferences(null)).toBeNull()
    expect(parseChatPreferences('{"schema":1')).toBeNull()
    expect(parseChatPreferences('{}')).toBeNull()
    expect(parseChatPreferences([])).toBeNull()
    expect(parseChatPreferences({ ...valid, schema: 2 })).toBeNull()
    expect(parseChatPreferences({ ...valid, schema: '1' })).toBeNull()
    expect(parseChatPreferences({ ...valid, schema: undefined })).toBeNull()
    expect(parseChatPreferences({ ...valid, project_id: '' })).toBeNull()
    expect(parseChatPreferences({ ...valid, project_id: '   ' })).toBeNull()
    expect(parseChatPreferences({ ...valid, project_id: 12 })).toBeNull()
    expect(parseChatPreferences({ ...valid, revision: '' })).toBeNull()
    expect(parseChatPreferences({ ...valid, revision: '   ' })).toBeNull()
    expect(parseChatPreferences({ ...valid, revision: null })).toBeNull()
    expect(parseChatPreferences({ ...valid, chat: null })).toBeNull()
    expect(parseChatPreferences({ ...valid, chat: [] })).toBeNull()
    expect(parseChatPreferences({ ...valid, history: 'bad' })).toBeNull()
    expect(parseChatPreferences({ ...valid, history: { chat: 'bad' } })).toBeNull()
  })

  it('rejects unknown layers, bad stored preferences and bad history entries', () => {
    const base = { schema: 1, project_id: 'p', revision: 'r', chat: {} }
    const validStored = { id: 'v1', value: choice() }
    expect(parseChatPreferences({ ...base, chat: { L6: validStored } })).toBeNull()
    expect(parseChatPreferences({ ...base, chat: { l1: validStored } })).toBeNull()
    expect(parseChatPreferences({ ...base, history: { chat: { L6: [] } } })).toBeNull()

    const invalidStored: unknown[] = [
      'v1',
      1,
      [],
      {},
      { id: '', value: choice() },
      { id: '   ', value: choice() },
      { id: 7, value: choice() },
      { id: 'v1' },
      { id: 'v1', value: null },
      { id: 'v1', value: { ...choice(), local: 'false' } },
      { id: 'v1', value: { ...choice(), provider: '' } },
      { id: 'v1', value: choice(), updated_at: 5 },
      { id: 'v1', value: choice(), unexpected: true },
    ]
    for (const [index, entry] of invalidStored.entries()) {
      expect(parseChatPreferences({ ...base, chat: { L2: entry } }), `stored ${index}`).toBeNull()
    }

    const validEntry = { id: 'h1', at: '2026-12-28T00:00:00Z', action: 'select', value: choice() }
    const invalidHistory: unknown[] = [
      'bad',
      null,
      7,
      [],
      {},
      { ...validEntry, id: '' },
      { ...validEntry, id: '   ' },
      { ...validEntry, at: '' },
      { ...validEntry, action: '' },
      { ...validEntry, id: 7 },
      { ...validEntry, at: 7 },
      { ...validEntry, action: 7 },
      { ...validEntry, actor: 7 },
      { ...validEntry, value: { ...choice(), model: '' } },
      { ...validEntry, value: null },
      { ...validEntry, extra: true },
      { at: '2026-12-28T00:00:00Z', action: 'select', value: choice() },
    ]
    for (const [index, entry] of invalidHistory.entries()) {
      expect(parseChatPreferences({ ...base, history: { chat: { L2: [entry] } } }), `history ${index}`).toBeNull()
    }
    expect(parseChatPreferences({ ...base, history: { chat: { L2: { length: 1 } } } })).toBeNull()

    const withNull = parseChatPreferences({ ...base, chat: { L2: null, L5: validStored } })
    expect(withNull).not.toBeNull()
    expect(withNull!.chat.L2).toBeNull()
    expect(withNull!.chat.L5).toEqual(validStored)
  })

  it('parses the canonical five layers and does not mutate frozen input', () => {
    const raw = deepFreeze({
      schema: 1,
      project_id: 'p',
      revision: 'r',
      chat: Object.fromEntries(PREFERENCE_LAYERS.map(layer => [layer, null])),
      history: { chat: Object.fromEntries(PREFERENCE_LAYERS.map(layer => [layer, []])) },
    })
    const parsed = parseChatPreferences(raw)
    expect(parsed).not.toBeNull()
    expect(Object.keys(parsed!.chat)).toEqual([...PREFERENCE_LAYERS])
    expect(Object.keys(parsed!.history.chat)).toEqual([...PREFERENCE_LAYERS])
  })
})

describe('storedChat and chatHistory', () => {
  it('returns null/empty for missing prefs or layers', () => {
    expect(storedChat(null, 'L2')).toBeNull()
    expect(chatHistory(null, 'L2')).toEqual([])
    const prefs = samplePreferences()
    expect(storedChat(prefs, 'L1')).toBeNull()
    expect(chatHistory(prefs, 'L1')).toEqual([])
  })

  it('returns deep copies so callers cannot mutate the snapshot', () => {
    const prefs = samplePreferences()
    const stored = storedChat(prefs, 'L2')!
    expect(stored).toEqual(prefs.chat.L2)
    expect(stored).not.toBe(prefs.chat.L2)
    expect(stored.value).not.toBe(prefs.chat.L2!.value)
    expect(stored.updated_at).toBe('2026-12-28T00:00:00Z')
    stored.id = 'mutated'
    stored.value.effort = 'max'
    expect(prefs.chat.L2!.id).toBe('v1')
    expect(prefs.chat.L2!.value.effort).toBe('high')

    const history = chatHistory(prefs, 'L2')
    expect(history).toEqual(prefs.history.chat.L2)
    expect(history).not.toBe(prefs.history.chat.L2)
    expect(history[0]).not.toBe(prefs.history.chat.L2[0])
    expect(history[0].value).not.toBe(prefs.history.chat.L2[0].value)
    history[0].actor = 'not-owner'
    history[0].value.effort = 'max'
    history.push(storedPreference({ id: 'v2' }) as unknown as ChatHistoryEntry)
    expect(prefs.history.chat.L2).toHaveLength(1)
    expect(prefs.history.chat.L2[0].actor).toBe('owner')
    expect(prefs.history.chat.L2[0].value.effort).toBe('medium')
  })

  it('works with frozen snapshot input', () => {
    const prefs = deepFreeze(samplePreferences())
    expect(storedChat(prefs, 'L2')).toEqual(prefs.chat.L2)
    expect(chatHistory(prefs, 'L2')).toEqual(prefs.history.chat.L2)
  })
})

describe('sameModelChoice', () => {
  it('compares every identity field and treats nullish values as empty', () => {
    const a = choice()
    expect(sameModelChoice(a, { ...a })).toBe(true)
    expect(sameModelChoice(a, { ...a, extra: 'ignored' } as ModelChoice)).toBe(true)
    expect(sameModelChoice(null, null)).toBe(true)
    expect(sameModelChoice(undefined, undefined)).toBe(true)
    expect(sameModelChoice(null, undefined)).toBe(true)
    expect(sameModelChoice(a, null)).toBe(false)
    expect(sameModelChoice(null, a)).toBe(false)
    expect(sameModelChoice(a, { ...a, provider: 'OTHER' })).toBe(false)
    expect(sameModelChoice(a, { ...a, mode: 'compatible' })).toBe(false)
    expect(sameModelChoice(a, { ...a, model: 'gpt-b' })).toBe(false)
    expect(sameModelChoice(a, { ...a, effort: 'low' })).toBe(false)
    expect(sameModelChoice(a, { ...a, revision: 'rev-2' })).toBe(false)
    expect(sameModelChoice(a, { ...a, local: true })).toBe(false)
  })
})

describe('resolveChatSelection', () => {
  it('uses the default choice only when no selection is stored', () => {
    const options = [option()]
    const fallback = choice({ model: 'default-model', effort: '' })
    const defaultChoice = vi.fn(() => fallback)
    const result = resolveChatSelection(options, null, defaultChoice)
    expect(result).toEqual({ choice: fallback, status: 'none', stored: null, notice: null })
    expect(defaultChoice).toHaveBeenCalledWith(options)
    expect(resolveChatSelection(options, null)).toEqual({ choice: null, status: 'none', stored: null, notice: null })
    expect(resolveChatSelection(options, null, () => null)).toEqual({
      choice: null, status: 'none', stored: null, notice: null,
    })
  })

  it('adopts a matching available option exactly without overriding the stored effort', () => {
    const storedValue = storedPreference({ id: 'v9', value: choice({ effort: '' }) })
    const result = resolveChatSelection([option({ effort: 'medium' })], storedValue)
    expect(result).toEqual({
      choice: choice({ effort: '' }),
      status: 'valid',
      stored: choice({ effort: '' }),
      notice: null,
    })
    expect(result.choice!.effort).toBe('')
    expect(result.choice).not.toBe(storedValue.value)
    expect(result.stored).not.toBe(storedValue.value)
    expect(result.choice).not.toBe(result.stored)
    result.choice!.effort = 'max'
    expect(storedValue.value.effort).toBe('')

    const supported = resolveChatSelection([option()], storedPreference({ value: choice({ effort: 'high' }) }))
    expect(supported.status).toBe('valid')
    expect(supported.choice!.effort).toBe('high')
    expect(supported.stored).toEqual(choice({ effort: 'high' }))
  })

  it('validates local selections with the same mode and revision rules', () => {
    const localChoice = choice({
      provider: 'LOCAL_RECIPE',
      mode: 'local',
      model: 'local-fast',
      effort: '',
      revision: 'rev-local',
      local: true,
    })
    const localOption = option({ ...localChoice, key: 'LOCAL_RECIPE::local-fast', channelName: 'Local', efforts: ['low'] })
    const valid = resolveChatSelection([localOption], storedPreference({ id: 'vl', value: localChoice }))
    expect(valid.status).toBe('valid')
    expect(valid.choice).toEqual(localChoice)
    for (const changed of [
      option({ ...localOption, revision: 'rev-local-2' }),
      option({ ...localOption, mode: 'compatible' }),
      option({ ...localOption, local: false }),
      option({ ...localOption, available: false }),
    ]) {
      const stale = resolveChatSelection([changed], storedPreference({ id: 'vl', value: localChoice }))
      expect(stale.status).toBe('stale')
      expect(stale.choice).toBeNull()
      expect(stale.notice).toBe(STALE_CHAT_NOTICE)
    }
  })

  it('returns stale with a null choice and no fallback for every invalidated case', () => {
    const store = storedPreference({ id: 'v1', value: choice() })
    const cases: Array<[string, ModelOption[], StoredChatPreference]> = [
      ['channel unavailable', [option({ available: false })], store],
      ['model disappeared', [option({ model: 'gpt-b', key: 'CODEX::gpt-b' })], store],
      ['revision changed', [option({ revision: 'rev-2' })], store],
      ['mode mismatch', [option({ mode: 'compatible' })], store],
      ['local flag mismatch', [option({ local: true })], store],
      ['effort no longer supported', [option({ efforts: ['low', 'medium'] })], store],
      ['no options at all', [], store],
    ]
    for (const [label, options, entry] of cases) {
      const defaultChoice = vi.fn(() => choice({ model: 'fallback-model' }))
      const result = resolveChatSelection(options, entry, defaultChoice)
      expect(result, label).toEqual({
        choice: null,
        status: 'stale',
        stored: entry.value,
        notice: STALE_CHAT_NOTICE,
      })
      expect(result.choice, label).toBeNull()
      expect(result.stored, label).toEqual(entry.value)
      expect(result.stored, label).not.toBe(entry.value)
      expect(result.notice, label).toBe(STALE_CHAT_NOTICE)
      expect(defaultChoice, label).not.toHaveBeenCalled()
    }
  })

  it('does not mutate frozen options or stored preference', () => {
    const options = deepFreeze([option()])
    const entry = deepFreeze(storedPreference())
    const result = resolveChatSelection(options, entry)
    expect(result.status).toBe('valid')
    expect(result.choice).toEqual(choice())
    expect(result.stored).toEqual(choice())
  })
})

describe('createChatPreferenceSaver', () => {
  it('does not write on creation and writes only after a real selection with the chat payload', () => {
    const h = saverHarness()
    expect(h.put).not.toHaveBeenCalled()
    expect(h.saver.id()).toBe('')
    expect(h.saver.pending()).toBe(false)

    const selected = choice()
    h.saver.select(selected)
    expect(h.put).toHaveBeenCalledTimes(1)
    expect(h.put).toHaveBeenCalledWith('chat', {
      layer: 'L2',
      selection: selected,
      expected_revision: '',
    }, 'cmd-1')
    expect(h.put.mock.calls[0][0]).toBe('chat')
    expect(h.put.mock.calls[0][2]).toBe('cmd-1')
    expect(h.saver.pending()).toBe(true)
    expect(h.saver.id()).toBe('')
    expect(h.saved).toEqual([])
    expect(h.errors).toEqual([])

    h.saver.select(choice())
    expect(h.put).toHaveBeenCalledTimes(1)
    h.saver.select(choice({ effort: 'low' }))
    expect(h.put).toHaveBeenCalledTimes(1)
    expect(h.saver.pending()).toBe(true)
    h.saver.dispose()
  })

  it('deduplicates the unconfirmed queued value and uses confirmed ids for the next write', async () => {
    const h = saverHarness({ layer: 'L4', initialId: 'init' })
    const first = choice({ effort: 'low' })
    const second = choice({ effort: 'high' })
    h.saver.select(first)
    expect(h.put).toHaveBeenCalledTimes(1)
    expect(h.put.mock.calls[0][1]).toEqual({ layer: 'L4', selection: first, expected_revision: 'init' })
    h.saver.select(second)
    h.saver.select(choice({ effort: 'high' }))
    expect(h.put).toHaveBeenCalledTimes(1)
    expect(h.put).toHaveBeenCalledTimes(1)

    h.puts[0].deferred.resolve({ ok: true, id: 'v1' })
    await settle()
    expect(h.saved).toEqual([])
    expect(h.saver.id()).toBe('v1')
    expect(h.put).toHaveBeenCalledTimes(2)
    expect(h.put.mock.calls[1][1]).toEqual({ layer: 'L4', selection: second, expected_revision: 'v1' })
    expect(h.put.mock.calls[1][2]).toBe('cmd-2')
    expect(h.saver.pending()).toBe(true)

    h.puts[1].deferred.resolve({ ok: true, id: 'v2' })
    await h.saver.flush()
    expect(h.saved).toEqual([{ id: 'v2', selection: second }])
    expect(h.saver.id()).toBe('v2')
    expect(h.saver.pending()).toBe(false)
    expect(h.errors).toEqual([])
  })

  it('serializes writes and lets the newest rapid selection win over late responses', async () => {
    const h = saverHarness({ initialId: 'v0' })
    const low = choice({ effort: 'low' })
    const high = choice({ effort: 'high' })
    const medium = choice({ effort: 'medium' })
    h.saver.select(low)
    h.saver.select(high)
    h.saver.select(medium)
    expect(h.put).toHaveBeenCalledTimes(1)
    expect(h.put.mock.calls[0][1]).toEqual({ layer: 'L2', selection: low, expected_revision: 'v0' })
    const firstCommand = h.put.mock.calls[0][2]

    h.puts[0].deferred.resolve({ id: 'v1' })
    await settle()
    expect(h.saved).toEqual([])
    expect(h.saver.id()).toBe('v1')
    expect(h.put).toHaveBeenCalledTimes(2)
    expect(h.put.mock.calls[1][1]).toEqual({ layer: 'L2', selection: medium, expected_revision: 'v1' })
    expect(h.put.mock.calls[1][2]).not.toBe(firstCommand)
    expect(h.put.mock.calls[1][2]).toBe('cmd-2')

    h.puts[1].deferred.resolve({ id: 'v2' })
    await h.saver.flush()
    expect(h.saved).toEqual([{ id: 'v2', selection: medium }])
    expect(h.saved[0].selection).not.toBe(medium)
    expect(h.saver.id()).toBe('v2')
    expect(h.saver.pending()).toBe(false)
    expect(h.errors).toEqual([])
  })

  it('ignores a superseded failure and continues with the newest intent', async () => {
    const h = saverHarness()
    const first = choice({ effort: 'low' })
    const second = choice({ effort: 'high' })
    h.saver.select(first)
    h.saver.select(second)
    expect(h.put).toHaveBeenCalledTimes(1)
    h.puts[0].deferred.reject(Object.assign(new Error('network'), { status: 500 }))
    await settle()
    expect(h.errors).toEqual([])
    expect(h.put).toHaveBeenCalledTimes(2)
    expect(h.put.mock.calls[1][1]).toEqual({ layer: 'L2', selection: second, expected_revision: '' })
    expect(h.saver.pending()).toBe(true)

    h.puts[1].deferred.resolve({ id: 'v2' })
    await h.saver.flush()
    expect(h.saved).toEqual([{ id: 'v2', selection: second }])
    expect(h.errors).toEqual([])
    expect(h.saver.id()).toBe('v2')
  })

  it('stops with onError when the current intent fails and allows retrying the same value', async () => {
    const h = saverHarness({ initialId: 'v0' })
    const value = choice({ effort: 'high' })
    h.saver.select(value)
    expect(h.put).toHaveBeenCalledTimes(1)
    const error = new Error('network')
    h.puts[0].deferred.reject(error)
    await h.saver.flush()
    expect(h.errors).toEqual([error])
    expect(h.saved).toEqual([])
    expect(h.saver.pending()).toBe(false)
    expect(h.saver.id()).toBe('v0')
    expect(h.put).toHaveBeenCalledTimes(1)

    h.saver.select(value)
    expect(h.put).toHaveBeenCalledTimes(2)
    expect(h.put.mock.calls[1][1]).toEqual({ layer: 'L2', selection: value, expected_revision: 'v0' })
    expect(h.put.mock.calls[1][2]).not.toBe(h.put.mock.calls[0][2])
    h.puts[1].deferred.resolve({ id: 'v1' })
    await h.saver.flush()
    expect(h.errors).toEqual([error])
    expect(h.saved).toEqual([{ id: 'v1', selection: value }])
    expect(h.saver.id()).toBe('v1')
    expect(h.saver.pending()).toBe(false)
  })

  it('safely ignores errors when onError is absent', async () => {
    const h = saverHarness({ onError: undefined })
    h.saver.select(choice())
    expect(h.put).toHaveBeenCalledTimes(1)
    h.puts[0].deferred.reject(new Error('boom'))
    await expect(h.saver.flush()).resolves.toBeUndefined()
    expect(h.saver.pending()).toBe(false)
    expect(h.saved).toEqual([])
  })

  it('does not overwrite a different choice saved in another tab until a new explicit selection', async () => {
    const h = saverHarness({ initialId: 'old-id' })
    const value = choice()
    h.saver.select(value)
    expect(h.put).toHaveBeenCalledTimes(1)
    const stale = Object.assign(new Error('stale'), { code: 'STALE_PREFERENCE', status: 409 })
    h.puts[0].deferred.reject(stale)
    await settle()
    expect(h.errors).toEqual([])
    expect(h.reload).toHaveBeenCalledTimes(1)
    expect(h.reloads).toHaveLength(1)
    h.reloads[0].deferred.resolve({ id: 'server-id', value: choice({ effort: 'low' }) })
    await settle()
    expect(h.saver.id()).toBe('server-id')
    expect(h.put).toHaveBeenCalledTimes(1)
    expect(h.errors).toEqual([stale])
    expect(h.saver.pending()).toBe(false)
    h.saver.select(value)
    expect(h.put).toHaveBeenCalledTimes(2)
    expect(h.put.mock.calls[1][1]).toEqual({ layer: 'L2', selection: value, expected_revision: 'server-id' })
    expect(h.put.mock.calls[1][2]).toBe('cmd-2')
    expect(h.saver.pending()).toBe(true)

    h.puts[1].deferred.resolve({ id: 'v2' })
    await h.saver.flush()
    expect(h.errors).toEqual([stale])
    expect(h.saved).toEqual([{ id: 'v2', selection: value }])
    expect(h.saver.id()).toBe('v2')
    expect(h.saver.pending()).toBe(false)
  })

  it('accepts a stale error carrying only the code and clears the revision when reload returns null', async () => {
    const h = saverHarness({ initialId: 'old-id' })
    const value = choice()
    h.saver.select(value)
    expect(h.put).toHaveBeenCalledTimes(1)
    h.puts[0].deferred.reject({ code: 'STALE_PREFERENCE' })
    await settle()
    expect(h.reload).toHaveBeenCalledTimes(1)
    h.reloads[0].deferred.resolve(null)
    await settle()
    expect(h.saver.id()).toBe('')
    expect(h.put).toHaveBeenCalledTimes(2)
    expect(h.put.mock.calls[1][1]).toEqual({ layer: 'L2', selection: value, expected_revision: '' })
    h.puts[1].deferred.resolve({ id: 'v-new' })
    await h.saver.flush()
    expect(h.saved).toEqual([{ id: 'v-new', selection: value }])
  })

  it('reports the stale error and stops after the single retry is stale again', async () => {
    const h = saverHarness({ initialId: 'old-id' })
    const value = choice()
    h.saver.select(value)
    expect(h.put).toHaveBeenCalledTimes(1)
    const stale1 = Object.assign(new Error('stale one'), { code: 'STALE_PREFERENCE', status: 409 })
    const stale2 = Object.assign(new Error('stale two'), { code: 'STALE_PREFERENCE', status: 409 })
    h.puts[0].deferred.reject(stale1)
    await settle()
    expect(h.reload).toHaveBeenCalledTimes(1)
    h.reloads[0].deferred.resolve({ id: 'server-id', value })
    await settle()
    expect(h.put).toHaveBeenCalledTimes(2)
    expect(h.put.mock.calls[1][1]).toEqual({ layer: 'L2', selection: value, expected_revision: 'server-id' })
    h.puts[1].deferred.reject(stale2)
    await h.saver.flush()
    expect(h.reload).toHaveBeenCalledTimes(1)
    expect(h.errors).toEqual([stale2])
    expect(h.saved).toEqual([])
    expect(h.saver.pending()).toBe(false)
    expect(h.saver.id()).toBe('server-id')
    expect(h.put).toHaveBeenCalledTimes(2)
  })

  it('does not retry an obsolete value after stale when a newer intent is queued', async () => {
    const h = saverHarness({ initialId: 'old-id' })
    const first = choice({ effort: 'low' })
    const second = choice({ effort: 'high' })
    h.saver.select(first)
    expect(h.put).toHaveBeenCalledTimes(1)
    h.saver.select(second)
    h.puts[0].deferred.reject(Object.assign(new Error('stale'), { code: 'STALE_PREFERENCE', status: 409 }))
    await settle()
    expect(h.reload).toHaveBeenCalledTimes(1)
    h.reloads[0].deferred.resolve({ id: 'server-id', value: first })
    await settle()
    expect(h.put).toHaveBeenCalledTimes(2)
    expect(h.put.mock.calls[1][1]).toEqual({ layer: 'L2', selection: second, expected_revision: 'server-id' })
    expect(h.put.mock.calls[1][2]).toBe('cmd-2')
    h.puts[1].deferred.resolve({ id: 'v2' })
    await h.saver.flush()
    expect(h.errors).toEqual([])
    expect(h.saved).toEqual([{ id: 'v2', selection: second }])
    expect(h.saver.id()).toBe('v2')
  })

  it('reports reload failures on the current intent without retrying the write', async () => {
    const h = saverHarness({ initialId: 'old-id' })
    const value = choice()
    h.saver.select(value)
    expect(h.put).toHaveBeenCalledTimes(1)
    h.puts[0].deferred.reject(Object.assign(new Error('stale'), { code: 'STALE_PREFERENCE', status: 409 }))
    await settle()
    expect(h.reload).toHaveBeenCalledTimes(1)
    const reloadError = new Error('reload failed')
    h.reloads[0].deferred.reject(reloadError)
    await h.saver.flush()
    expect(h.errors).toEqual([reloadError])
    expect(h.saved).toEqual([])
    expect(h.saver.id()).toBe('old-id')
    expect(h.saver.pending()).toBe(false)
    expect(h.put).toHaveBeenCalledTimes(1)
  })

  it('ignores an obsolete reload failure when a newer intent is queued', async () => {
    const h = saverHarness({ initialId: 'old-id' })
    const first = choice({ effort: 'low' })
    const second = choice({ effort: 'high' })
    h.saver.select(first)
    expect(h.put).toHaveBeenCalledTimes(1)
    h.saver.select(second)
    h.puts[0].deferred.reject(Object.assign(new Error('stale'), { code: 'STALE_PREFERENCE', status: 409 }))
    await settle()
    expect(h.reload).toHaveBeenCalledTimes(1)
    h.reloads[0].deferred.reject(new Error('old reload failed'))
    await settle()
    expect(h.errors).toEqual([])
    expect(h.put).toHaveBeenCalledTimes(2)
    expect(h.put.mock.calls[1][1]).toEqual({ layer: 'L2', selection: second, expected_revision: 'old-id' })
    h.puts[1].deferred.resolve({ id: 'v2' })
    await h.saver.flush()
    expect(h.saved).toEqual([{ id: 'v2', selection: second }])
  })

  it('treats a missing or invalid response id as a failure', async () => {
    const responses: unknown[] = [null, undefined, [], {}, { id: '' }, { id: '   ' }, { id: 42 }, { ok: true }]
    for (const response of responses) {
      const label = JSON.stringify(response) ?? String(response)
      const h = saverHarness()
      h.saver.select(choice())
      expect(h.put, label).toHaveBeenCalledTimes(1)
      h.puts[0].deferred.resolve(response)
      await h.saver.flush()
      expect(h.errors, label).toHaveLength(1)
      expect(h.errors[0], label).toBeInstanceOf(Error)
      expect(h.saved, label).toEqual([])
      expect(h.saver.id(), label).toBe('')
      expect(h.saver.pending(), label).toBe(false)
      expect(h.put, label).toHaveBeenCalledTimes(1)
    }
  })

  it('ignores in-flight results and stops writing after dispose', async () => {
    const h = saverHarness({ initialId: 'v0' })
    const first = choice({ effort: 'low' })
    const second = choice({ effort: 'high' })
    h.saver.select(first)
    expect(h.put).toHaveBeenCalledTimes(1)
    h.saver.select(second)
    h.saver.dispose()
    expect(h.saver.pending()).toBe(false)
    await expect(h.saver.flush()).resolves.toBeUndefined()
    h.puts[0].deferred.resolve({ id: 'v1' })
    await settle()
    expect(h.saved).toEqual([])
    expect(h.errors).toEqual([])
    expect(h.saver.id()).toBe('v0')
    expect(h.put).toHaveBeenCalledTimes(1)
    h.saver.select(choice({ effort: 'medium' }))
    await settle()
    expect(h.put).toHaveBeenCalledTimes(1)

    const rejected = saverHarness()
    rejected.saver.select(choice())
    expect(rejected.put).toHaveBeenCalledTimes(1)
    rejected.saver.dispose()
    rejected.puts[0].deferred.reject(new Error('late'))
    await settle()
    expect(rejected.errors).toEqual([])
    expect(rejected.saved).toEqual([])
  })

  it('resolves flush only after automatic retries settle', async () => {
    const h = saverHarness({ initialId: 'old-id' })
    const value = choice()
    h.saver.select(value)
    expect(h.put).toHaveBeenCalledTimes(1)
    let flushed = false
    const waiter = h.saver.flush().then(() => { flushed = true })
    h.puts[0].deferred.reject(Object.assign(new Error('stale'), { code: 'STALE_PREFERENCE', status: 409 }))
    await settle()
    expect(flushed).toBe(false)
    expect(h.reload).toHaveBeenCalledTimes(1)
    h.reloads[0].deferred.resolve({ id: 'server-id', value })
    await settle()
    expect(flushed).toBe(false)
    expect(h.put).toHaveBeenCalledTimes(2)
    h.puts[1].deferred.resolve({ id: 'v2' })
    await waiter
    expect(flushed).toBe(true)
    expect(h.saved).toEqual([{ id: 'v2', selection: value }])
    expect(h.saver.pending()).toBe(false)
  })

  it('generates a fresh command id for each attempt from the injected uuid', async () => {
    const h = saverHarness({ initialId: 'old-id' })
    const value = choice()
    h.saver.select(value)
    expect(h.put).toHaveBeenCalledTimes(1)
    expect(h.put.mock.calls[0][2]).toBe('cmd-1')
    h.puts[0].deferred.reject(Object.assign(new Error('stale'), { code: 'STALE_PREFERENCE', status: 409 }))
    await settle()
    h.reloads[0].deferred.resolve({ id: 'server-id', value })
    await settle()
    expect(h.put).toHaveBeenCalledTimes(2)
    expect(h.put.mock.calls[1][2]).toBe('cmd-2')
    h.puts[1].deferred.resolve({ id: 'v2' })
    await h.saver.flush()
    h.saver.select(choice({ effort: 'low' }))
    expect(h.put).toHaveBeenCalledTimes(3)
    expect(h.put.mock.calls[2][2]).toBe('cmd-3')
    h.saver.dispose()
  })

  it('defaults command ids to crypto.randomUUID and falls back when unavailable', async () => {
    const h = saverHarness({ uuid: undefined })
    h.saver.select(choice({ effort: 'low' }))
    expect(h.put).toHaveBeenCalledTimes(1)
    const first = h.put.mock.calls[0][2] as string
    expect(typeof first).toBe('string')
    expect(first.length).toBeGreaterThan(0)
    h.puts[0].deferred.resolve({ id: 'v1' })
    await h.saver.flush()
    h.saver.select(choice({ effort: 'high' }))
    expect(h.put).toHaveBeenCalledTimes(2)
    const second = h.put.mock.calls[1][2] as string
    expect(typeof second).toBe('string')
    expect(second.length).toBeGreaterThan(0)
    expect(second).not.toBe(first)
    h.puts[1].deferred.resolve({ id: 'v2' })
    await h.saver.flush()

    vi.stubGlobal('crypto', undefined)
    try {
      const fallback = saverHarness({ uuid: undefined })
      fallback.saver.select(choice())
      expect(fallback.put).toHaveBeenCalledTimes(1)
      const generated = fallback.put.mock.calls[0][2] as string
      expect(typeof generated).toBe('string')
      expect(generated.length).toBeGreaterThan(0)
      fallback.saver.dispose()
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('protects queued selections from later caller mutation', async () => {
    const selected = choice({ effort: 'low' })
    const h = saverHarness({ initialId: 'v0' })
    h.saver.select(selected)
    expect(h.put).toHaveBeenCalledTimes(1)
    selected.effort = 'max'
    selected.model = 'changed'
    const expected = choice({ effort: 'low' })
    expect(h.put.mock.calls[0][1]).toEqual({
      layer: 'L2',
      selection: expected,
      expected_revision: 'v0',
    })
    expect((h.put.mock.calls[0][1] as { selection?: unknown }).selection).not.toBe(selected)
    h.puts[0].deferred.resolve({ id: 'v1' })
    await h.saver.flush()
    expect(h.saved).toEqual([{ id: 'v1', selection: expected }])
    expect(h.saved[0].selection).not.toBe(selected)
  })
})
