import { computed, onScopeDispose, shallowRef } from 'vue'
import { get, putPreference } from '../api'
import { defaultModelChoice } from '../production/logic'
import type { ModelChoice, ModelOption } from '../production/types'
import { t } from './i18n'
import {
  createChatPreferenceSaver, parseChatPreferences, resolveChatSelection, storedChat, STALE_CHAT_NOTICE,
  type ChatPreferenceSaver, type ChatResolution, type PreferenceLayer, type StoredChatPreference,
} from './preference-model'

export type PreferenceMessage = readonly [string, string]
type LayerSource = PreferenceLayer | (() => PreferenceLayer)
type Catalog = readonly ModelOption[]
type DefaultChoice = (options: Catalog) => ModelChoice | null
interface PreferenceIo {
  load(): Promise<unknown>
  put(action: string, payload: object, id?: string): Promise<unknown>
}

const unreadable: PreferenceMessage = [
  '无法读取项目偏好，请刷新页面或选择本次使用的模型。',
  'Project preferences could not be loaded. Refresh the page or choose a model for this session.',
]
const failures = new Map<string, PreferenceMessage>([
  ['STALE_PREFERENCE', ['其他页面已更新偏好，本次未覆盖。请刷新后核对。', 'Preferences changed in another tab. Refresh to review the saved choice.']],
  ['PREFERENCE_CONFLICT', ['项目已改变，偏好未保存。', 'The project changed. Preferences were not saved.']],
  ['PREFERENCE_CORRUPT', ['偏好未保存，请核对项目备份。', 'Check your project backup. Preferences were not saved.']],
  ['PREFERENCE_UNAVAILABLE', ['偏好未保存，请检查写入权限和磁盘空间。', 'Check permissions and free space. Preferences were not saved.']],
  ['PREFERENCE_INVALID', ['偏好未保存，请重新选择模型和强度。', 'Choose the model and effort again. Preferences were not saved.']],
])

export function preferenceErrorPair(error: unknown): PreferenceMessage {
  const code = error && typeof error === 'object' && 'code' in error ? error.code : null
  return (typeof code === 'string' ? failures.get(code) : null)
    ?? ['偏好未保存，本次选择仅在当前页面有效。', 'This choice is active on this page only. Preferences were not saved.']
}

// A route owns its UI, but leaving a route must not discard the last queued pick.
// Store only completion signals here, never the choice or an authorization.
const saving = new Map<PreferenceLayer, Promise<void>>()

export async function readLayerPreferences(layer: PreferenceLayer) {
  const draining = saving.get(layer)
  if (draining) await draining
  return get<unknown>('/api/studio/preferences')
}

export function createChatPreferenceController(source: LayerSource, io: PreferenceIo) {
  const stored = shallowRef<StoredChatPreference | null>(null)
  const notice = shallowRef<PreferenceMessage | null>(null)
  const saveError = shallowRef<PreferenceMessage | null>(null)
  let queue: ChatPreferenceSaver | undefined
  let validSnapshot = true
  let closed = false

  function reset() {
    const old = queue
    queue = undefined
    if (old) void old.flush().then(() => old.dispose())
    validSnapshot = true
    stored.value = null
    notice.value = null
    saveError.value = null
  }

  function resolveCurrent(options: Catalog, fallback: DefaultChoice): ChatResolution {
    if (!validSnapshot) {
      notice.value = unreadable
      return { status: 'stale', choice: null, stored: null, notice: unreadable }
    }
    const result = resolveChatSelection(options, stored.value, fallback)
    notice.value = result.notice
    return result
  }

  function apply(raw: unknown, options: Catalog, fallback: DefaultChoice): ChatResolution {
    if (closed) return resolveChatSelection([], null)
    reset()
    const layer = typeof source === 'string' ? source : source()
    const response = parseChatPreferences(raw)
    validSnapshot = response !== null
    stored.value = storedChat(response, layer)
    const writer = createChatPreferenceSaver({
      layer,
      initialId: stored.value?.id ?? '',
      put: io.put,
      async reload() {
        const snapshot = parseChatPreferences(await io.load())
        if (!snapshot) throw new Error('PREFERENCE_UNAVAILABLE')
        return storedChat(snapshot, layer)
      },
      onSaved({ id, selection }) {
        if (writer !== queue) return
        validSnapshot = true
        stored.value = { id, value: selection }
        saveError.value = null
      },
      onError(error) {
        if (writer === queue) saveError.value = preferenceErrorPair(error)
      },
    })
    queue = writer
    return resolveCurrent(options, fallback)
  }

  function pick(choice: ModelChoice) {
    if (!queue) return
    const layer = typeof source === 'string' ? source : source()
    saveError.value = null
    notice.value = null
    queue.select(choice)
    const done = queue.flush()
    saving.set(layer, done)
    void done.then(() => {
      if (saving.get(layer) === done) saving.delete(layer)
    })
  }

  return {
    stored, notice, saveError, apply, resolveCurrent, pick, reset,
    markStale() { notice.value = STALE_CHAT_NOTICE },
    dispose() { closed = true; reset() },
  }
}

export function useLayerModel() {
  let layer: PreferenceLayer = 'L1'
  const project = createChatPreferenceController(() => layer, {
    load: () => get('/api/studio/preferences'),
    put: (action, payload, key) => putPreference(action, payload, key),
  })
  const active = shallowRef<ModelChoice | null>(null)
  const selection = computed({
    get: () => active.value,
    set(choice: ModelChoice | null) {
      active.value = choice
      if (choice) project.pick(choice)
    },
  })

  onScopeDispose(project.dispose)
  return {
    selection, notice: project.notice, saveError: project.saveError,
    begin(next: PreferenceLayer) {
      project.reset()
      layer = next
      active.value = null
      return readLayerPreferences(layer)
    },
    open(result: PromiseSettledResult<unknown>, options: Catalog) {
      const data = result.status === 'fulfilled' ? result.value : null
      active.value = project.apply(data, options, defaultModelChoice).choice
    },
    restore(options: Catalog) {
      active.value = project.resolveCurrent(options, defaultModelChoice).choice
    },
    recheck(options: Catalog) {
      const current = active.value
      if (!current) return
      const result = resolveChatSelection(options, { id: '', value: current })
      if (result.status === 'stale') {
        active.value = null
        project.markStale()
      }
    },
    missingChoice() {
      const reason = project.notice.value
      if (reason) return { code: 'PREFERENCE_STALE', fallback: t(...reason) }
      return { code: 'MODEL_UNAVAILABLE' }
    },
  }
}
