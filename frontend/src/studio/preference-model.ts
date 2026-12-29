// Pure chat preference parsing, invalidation checks and serial save queue.
// No timers, network, storage or DOM side effects; all I/O is injected.
import type { ModelChoice, ModelOption } from '../production/types'

export const PREFERENCE_LAYERS = ['L1', 'L2', 'L3', 'L4', 'L5'] as const
export type PreferenceLayer = typeof PREFERENCE_LAYERS[number]

export interface StoredChatPreference { id: string; value: ModelChoice; updated_at?: string }
export interface ChatHistoryEntry { id: string; at: string; action: string; actor?: string; value: ModelChoice }
export interface PreferencesSnapshot {
  schema: number
  project_id: string
  revision: string
  chat: Record<PreferenceLayer, StoredChatPreference | null>
  history: { chat: Record<PreferenceLayer, ChatHistoryEntry[]> }
}

export const STALE_CHAT_NOTICE = Object.freeze([
  '上次保存的模型选择已失效，请重新选择；不会自动改用其他模型。',
  'Your saved model selection is no longer available. Choose again; no other model is used automatically.',
]) as unknown as readonly [string, string]

const CHOICE_KEYS = ['provider', 'mode', 'model', 'effort', 'revision', 'local'] as const
const LAYER_SET: ReadonlySet<string> = new Set(PREFERENCE_LAYERS)

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === 'string' && value.trim() !== ''
}

// Safe identity strings: bounded length, no control/whitespace, no path-like bits.
const UNSAFE_TEXT = /[\u0000-\u001F\u007F-\u009F\s]/

function safeText(value: unknown, max: number, allowEmpty: boolean): value is string {
  if (typeof value !== 'string') return false
  if (!allowEmpty && value === '') return false
  if (value.length > max) return false
  if (UNSAFE_TEXT.test(value)) return false
  if (value.includes('..') || value.includes('/') || value.includes('\\')) return false
  return true
}

function copyChoice(choice: ModelChoice): ModelChoice {
  return {
    provider: choice.provider,
    mode: choice.mode,
    model: choice.model,
    effort: choice.effort,
    revision: choice.revision,
    local: choice.local,
  }
}

function hasExactKeys(raw: Record<string, unknown>, keys: readonly string[]): boolean {
  const names = Object.keys(raw)
  return names.length === keys.length && names.every(name => keys.includes(name))
}

export function parseModelChoice(raw: unknown): ModelChoice | null {
  if (!isRecord(raw) || !hasExactKeys(raw, CHOICE_KEYS)) return null
  const { provider, mode, model, effort, revision, local } = raw
  if (typeof local !== 'boolean') return null
  if (!safeText(provider, 32, false)) return null
  if (!safeText(mode, 32, false)) return null
  if (!safeText(model, 128, false)) return null
  if (!safeText(effort, 32, true)) return null
  if (!safeText(revision, 128, false)) return null
  return { provider, mode, model, effort, revision, local }
}

type ParsedStored = { valid: true; value: StoredChatPreference | null } | { valid: false }

function parseStoredPreference(raw: unknown): ParsedStored {
  if (raw === null || raw === undefined) return { valid: true, value: null }
  if (!isRecord(raw)) return { valid: false }
  if (Object.keys(raw).some(key => key !== 'id' && key !== 'value' && key !== 'updated_at')) {
    return { valid: false }
  }
  const { id, value, updated_at } = raw
  if (!isNonEmptyString(id)) return { valid: false }
  const parsed = parseModelChoice(value)
  if (!parsed) return { valid: false }
  if (updated_at !== undefined && typeof updated_at !== 'string') return { valid: false }
  return {
    valid: true,
    value: updated_at === undefined ? { id, value: parsed } : { id, value: parsed, updated_at },
  }
}

function parseHistoryEntry(raw: unknown): ChatHistoryEntry | null {
  if (!isRecord(raw)) return null
  if (Object.keys(raw).some(key =>
    key !== 'id' && key !== 'at' && key !== 'action' && key !== 'actor' && key !== 'value')) {
    return null
  }
  const { id, at, action, actor, value } = raw
  if (!isNonEmptyString(id) || !isNonEmptyString(at) || !isNonEmptyString(action)) return null
  if (actor !== undefined && typeof actor !== 'string') return null
  const parsed = parseModelChoice(value)
  if (!parsed) return null
  return {
    id,
    at,
    action,
    ...(actor !== undefined ? { actor } : {}),
    value: parsed,
  }
}

function parseChatLayers(rawChat: Record<string, unknown>): Record<PreferenceLayer, StoredChatPreference | null> | null {
  if (Object.keys(rawChat).some(key => !LAYER_SET.has(key))) return null
  const chat = {} as Record<PreferenceLayer, StoredChatPreference | null>
  for (const layer of PREFERENCE_LAYERS) {
    const parsed = parseStoredPreference(rawChat[layer])
    if (!parsed.valid) return null
    chat[layer] = parsed.value
  }
  return chat
}

function parseHistoryLayers(rawHistoryChat: Record<string, unknown>): Record<PreferenceLayer, ChatHistoryEntry[]> | null {
  if (Object.keys(rawHistoryChat).some(key => !LAYER_SET.has(key))) return null
  const historyChat = {} as Record<PreferenceLayer, ChatHistoryEntry[]>
  for (const layer of PREFERENCE_LAYERS) {
    const listRaw = rawHistoryChat[layer]
    if (listRaw === undefined) {
      historyChat[layer] = []
      continue
    }
    if (!Array.isArray(listRaw)) return null
    const entries: ChatHistoryEntry[] = []
    for (const item of listRaw) {
      const entry = parseHistoryEntry(item)
      if (!entry) return null
      entries.push(entry)
    }
    historyChat[layer] = entries
  }
  return historyChat
}

export function parseChatPreferences(raw: unknown): PreferencesSnapshot | null {
  if (!isRecord(raw)) return null
  if (raw.schema !== 1) return null
  if (!isNonEmptyString(raw.project_id)) return null
  if (!isNonEmptyString(raw.revision)) return null
  if (!isRecord(raw.chat)) return null
  const chat = parseChatLayers(raw.chat)
  if (!chat) return null

  let rawHistoryChat: Record<string, unknown> = {}
  if (raw.history !== undefined) {
    if (!isRecord(raw.history)) return null
    if (raw.history.chat !== undefined) {
      if (!isRecord(raw.history.chat)) return null
      rawHistoryChat = raw.history.chat
    }
  }
  const historyChat = parseHistoryLayers(rawHistoryChat)
  if (!historyChat) return null

  return {
    schema: 1,
    project_id: raw.project_id,
    revision: raw.revision,
    chat,
    history: { chat: historyChat },
  }
}

export function storedChat(prefs: PreferencesSnapshot | null, layer: PreferenceLayer): StoredChatPreference | null {
  if (!prefs) return null
  const stored = prefs.chat[layer]
  if (!stored) return null
  return {
    id: stored.id,
    value: copyChoice(stored.value),
    ...(stored.updated_at !== undefined ? { updated_at: stored.updated_at } : {}),
  }
}

export function chatHistory(prefs: PreferencesSnapshot | null, layer: PreferenceLayer): ChatHistoryEntry[] {
  if (!prefs) return []
  const entries = prefs.history?.chat?.[layer] ?? []
  return entries.map(entry => ({
    id: entry.id,
    at: entry.at,
    action: entry.action,
    ...(entry.actor !== undefined ? { actor: entry.actor } : {}),
    value: copyChoice(entry.value),
  }))
}

export function sameModelChoice(a: ModelChoice | null | undefined, b: ModelChoice | null | undefined): boolean {
  if (a === null || a === undefined || b === null || b === undefined) {
    return (a === null || a === undefined) && (b === null || b === undefined)
  }
  return a.provider === b.provider
    && a.mode === b.mode
    && a.model === b.model
    && a.effort === b.effort
    && a.revision === b.revision
    && a.local === b.local
}

export interface ChatResolution {
  choice: ModelChoice | null
  status: 'none' | 'valid' | 'stale'
  stored: ModelChoice | null
  notice: readonly [string, string] | null
}

function optionMatchesChoice(option: ModelOption, value: ModelChoice): boolean {
  return option.provider === value.provider
    && option.model === value.model
    && option.local === value.local
    && option.available === true
    && option.mode === value.mode
    && option.revision === value.revision
    && (value.effort === '' || option.efforts.includes(value.effort))
}

export function resolveChatSelection(
  options: readonly ModelOption[],
  stored: StoredChatPreference | null,
  defaultChoice?: (options: readonly ModelOption[]) => ModelChoice | null,
): ChatResolution {
  if (!stored) {
    return { choice: defaultChoice ? defaultChoice(options) : null, status: 'none', stored: null, notice: null }
  }
  const value = stored.value
  if (options.some(option => optionMatchesChoice(option, value))) {
    return { choice: copyChoice(value), status: 'valid', stored: copyChoice(value), notice: null }
  }
  return { choice: null, status: 'stale', stored: copyChoice(value), notice: STALE_CHAT_NOTICE }
}

export interface ChatPreferenceSaverOptions {
  layer: PreferenceLayer
  initialId: string
  put: (action: string, payload: object, commandId?: string) => Promise<unknown>
  reload: () => Promise<StoredChatPreference | null>
  onSaved?: (result: { id: string; selection: ModelChoice }) => void
  onError?: (error: unknown) => void
  uuid?: () => string
}

export interface ChatPreferenceSaver {
  select(selection: ModelChoice): void
  id(): string
  pending(): boolean
  flush(): Promise<void>
  dispose(): void
}

function defaultCommandId(): string {
  const cryptoApi = (globalThis as { crypto?: { randomUUID?: () => string } }).crypto
  if (cryptoApi && typeof cryptoApi.randomUUID === 'function') return cryptoApi.randomUUID()
  const chunk = () => Math.floor(Math.random() * 0x10000).toString(16).padStart(4, '0')
  return `${chunk()}${chunk()}-${chunk()}-${chunk()}-${chunk()}-${chunk()}${chunk()}${chunk()}`
}

function isStalePreferenceError(error: unknown): boolean {
  if (typeof error !== 'object' || error === null) return false
  return (error as { code?: unknown }).code === 'STALE_PREFERENCE'
}

function savedReceiptId(raw: unknown): string | null {
  if (!isRecord(raw)) return null
  const id = raw.id
  return typeof id === 'string' && id.trim() !== '' ? id : null
}

interface PendingIntent {
  selection: ModelChoice
}

export function createChatPreferenceSaver(options: ChatPreferenceSaverOptions): ChatPreferenceSaver {
  const { layer, put, reload } = options
  const makeCommandId = options.uuid ?? defaultCommandId
  let confirmedId = options.initialId
  let disposed = false
  let running = false
  let latest: PendingIntent | null = null
  let flushResolvers: Array<() => void> = []

  function settleFlush(): void {
    if (flushResolvers.length === 0) return
    const resolvers = flushResolvers
    flushResolvers = []
    for (const resolve of resolvers) resolve()
  }

  function notifySaved(result: { id: string; selection: ModelChoice }): void {
    if (disposed) return
    try {
      options.onSaved?.(result)
    } catch {
      // Callback failures must not break the queue.
    }
  }

  function notifyError(error: unknown): void {
    if (disposed) return
    try {
      options.onError?.(error)
    } catch {
      // Callback failures must not break the queue.
    }
  }

  async function writeIntent(intent: PendingIntent): Promise<void> {
    let retried = false
    while (!disposed) {
      if (latest !== intent) return
      let response: unknown
      try {
        const commandId = makeCommandId()
        response = await put('chat', {
          layer,
          selection: copyChoice(intent.selection),
          expected_revision: confirmedId,
        }, commandId)
      } catch (error) {
        if (disposed) return
        if (isStalePreferenceError(error)) {
          if (latest === intent && retried) {
            latest = null
            notifyError(error)
            return
          }
          let reloaded: StoredChatPreference | null
          try {
            reloaded = await reload()
          } catch (reloadError) {
            if (disposed) return
            if (latest !== intent) return
            latest = null
            notifyError(reloadError)
            return
          }
          if (disposed) return
          confirmedId = reloaded && typeof reloaded.id === 'string' ? reloaded.id : ''
          // A different value is another editor's decision. Keep it intact until
          // the user makes a new selection with the updated revision.
          if (reloaded && !sameModelChoice(reloaded.value, intent.selection)
              && !sameModelChoice(reloaded.value, latest?.selection)) {
            latest = null
            notifyError(error)
            return
          }
          if (latest !== intent) return
          retried = true
          continue
        }
        if (latest !== intent) return
        latest = null
        notifyError(error)
        return
      }
      if (disposed) return
      const id = savedReceiptId(response)
      if (id === null) {
        if (latest !== intent) return
        latest = null
        notifyError(new Error('INVALID_PREFERENCE_RESPONSE'))
        return
      }
      confirmedId = id
      if (latest === intent) {
        latest = null
        notifySaved({ id, selection: copyChoice(intent.selection) })
      }
      return
    }
  }

  async function pump(): Promise<void> {
    if (running || disposed) return
    running = true
    try {
      while (!disposed && latest !== null) {
        const intent = latest
        await writeIntent(intent)
      }
    } finally {
      running = false
      if (disposed || latest === null) settleFlush()
    }
  }

  function select(selection: ModelChoice): void {
    if (disposed) return
    const copy = copyChoice(selection)
    if (latest !== null && sameModelChoice(latest.selection, copy)) return
    latest = { selection: copy }
    void pump()
  }

  function id(): string {
    return confirmedId
  }

  function pending(): boolean {
    return !disposed && latest !== null
  }

  function flush(): Promise<void> {
    if (disposed || (!running && latest === null)) return Promise.resolve()
    return new Promise(resolve => { flushResolvers.push(resolve) })
  }

  function dispose(): void {
    if (disposed) return
    disposed = true
    latest = null
    settleFlush()
  }

  return { select, id, pending, flush, dispose }
}
