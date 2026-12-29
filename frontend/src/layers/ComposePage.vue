<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useQueryClient } from '@tanstack/vue-query'
import {
  ArrowLeft, ArrowUp, Check, ChevronDown, CircleAlert, Cpu, LoaderCircle,
  Lock, Puzzle, Sparkles, Square, SquarePen, X,
} from 'lucide-vue-next'
import { command, get } from '../api'
import { CommandNotice } from '../command-notice'
import { locale, t } from '../studio/i18n'
import GuideButton from '../studio/GuideButton.vue'
import ChatModelPicker from '../studio/ChatModelPicker.vue'
import { useLayerModel } from '../studio/preference-chat'
import PreferenceNotice from '../studio/PreferenceNotice.vue'
import ChatSendScope from '../studio/ChatSendScope.vue'
import { modelDisplayLabel } from '../studio/chat-model-display'
import { strategyLabel } from '../books/lib'
import {
  buildModelOptions, codePair, effortPair, localChannelPair, MAX_MESSAGE,
} from '../production/logic'
import type { ModelChoice, ModelOption } from '../production/types'
import {
  booksComposeRoute, composeQuery, resolveComposeRoute, researchComposeRoute, type ComposeContext, type ComposeLayer,
} from './route'
import {
  parseAssistantMeta, parseGenerateResult, parseStartResult, validateAssistantMessage, validateAssistantName,
} from './config'
import { assistantErrorPair } from './copy'
import { disclosureFields, type DisclosureField } from './disclosure'
import { previewFacts } from './diff'
import { suggestionItems } from './suggestions'
import LayerPreview from './LayerPreview.vue'
import type {
  AssistantGeneratePayload, AssistantInitial, AssistantMeta, AssistantModel, AssistantPreview, AssistantStartPayload,
  LayerCode, SuggestionItem,
} from './types'

type Pair = readonly [string, string]
type ModalKind = 'start' | 'reset' | 'switch' | 'skill'

interface UserMessage {
  id: number
  kind: 'user'
  text: string
  model: ModelChoice
}
interface AssistantMessage {
  id: number
  kind: 'assistant'
  status: 'working' | 'ready' | 'clarify' | 'cancelled' | 'error' | 'stopped'
  model: ModelChoice
  answer?: string
  errorCode?: string
  errorFallback?: string
  preview?: AssistantPreview
  draftCurrent?: boolean
}
type ChatMessage = UserMessage | AssistantMessage

interface AlertState {
  kind: 'error' | 'unknown'
  code: string
  fallback?: string
  status?: number
}
interface FatalState {
  code?: string
  fallback?: string
  pair?: Pair
}
interface StartState {
  name: string
  error: { code: string; fallback?: string } | null
}
interface SwitchState {
  kind: 'layer' | 'target'
  layer?: ComposeLayer
  target?: string
}
interface TargetOption {
  key: string
  label: string
  metaLine: string
}
interface Inflight {
  commandId: string
  payload: AssistantGeneratePayload
  choice: ModelChoice
  cancelled: boolean
  epoch: number
  token: number
  assistantId: number
  runId: string
}

const route = useRoute()
const router = useRouter()
const queryClient = useQueryClient()

const pageContext = ref<ComposeContext>(route.path === '/books/compose' ? 'books' : 'research')
const loading = ref(true)
const fatal = ref<FatalState | null>(null)
const meta = ref<AssistantMeta | null>(null)
const options = ref<ModelOption[]>([])
const modelPicker = useLayerModel()
const { selection, notice: modelNotice, saveError: saveWarning } = modelPicker
const channelsFailed = ref(false)
const input = ref('')
const messages = ref<ChatMessage[]>([])
const busy = ref(false)
const starting = ref(false)
const draft = ref<AssistantPreview | null>(null)
const contextPreview = ref<AssistantPreview | null>(null)
const prior = ref('')
const started = ref(false)
const picker = ref<'' | 'model' | 'target'>('')
const composerNotice = ref<Pair | null>(null)
const pageAlert = ref<AlertState | null>(null)
const promptComposing = ref(false)
const startDialog = ref<StartState | null>(null)
const resetOpen = ref(false)
const switchDialog = ref<SwitchState | null>(null)
const skillOpen = ref(false)
const pickerStyle = ref<Record<string, string>>({})
const panelEl = ref<HTMLElement | null>(null)
const targetTrigger = ref<HTMLButtonElement | null>(null)
const promptEl = ref<HTMLTextAreaElement | null>(null)
const threadEl = ref<HTMLElement | null>(null)

let nextId = 1
let disposed = false
let pageToken = 0
let sessionEpoch = 0
let activeInflight: Inflight | null = null

function q(value: unknown): string {
  const raw = Array.isArray(value) ? value[0] : value
  if (raw === null || raw === undefined) return ''
  return String(raw).trim()
}
function isComposePath(path: string): boolean {
  return path === '/research/compose' || path === '/books/compose'
}
function uuid(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, ch => {
    const value = Math.floor(Math.random() * 16)
    return (ch === 'x' ? value : (value & 0x3) | 0x8).toString(16)
  })
}
function errorCode(error: unknown, fallback = 'INVALID_REQUEST'): string {
  if (error && typeof error === 'object' && typeof (error as { code?: unknown }).code === 'string') {
    const code = (error as { code: string }).code
    if (/^[A-Z][A-Z0-9_]*$/.test(code)) return code
  }
  return fallback
}
function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : typeof error === 'string' ? error : ''
}
function errorPair(code: string): Pair | null {
  return assistantErrorPair(code) ?? codePair(code)
}
function errorText(code: string, fallback?: string): string {
  const pair = errorPair(code)
  const base = pair ? t(pair[0], pair[1]) : (fallback && fallback !== code ? fallback : t('请求失败', 'Request failed'))
  return `${base} · ${code}`
}
function alertText(alert: AlertState): string {
  const status = alert.kind === 'unknown' && alert.status
    ? ' ' + t(`（HTTP ${alert.status}）`, `(HTTP ${alert.status})`)
    : ''
  return `${errorText(alert.code, alert.fallback)}${status}`
}
function fatalText(): string {
  const item = fatal.value
  if (!item) return ''
  if (item.pair) return t(item.pair[0], item.pair[1])
  return errorText(item.code ?? 'INVALID_REQUEST', item.fallback)
}
const editMode = computed(() => meta.value ? meta.value.source !== '' : q(route.query.source) !== '')
const locked = computed(() => !!meta.value?.source)
const sourceLabel = computed(() => meta.value?.source_name || meta.value?.source || '')
const listPath = computed(() => pageContext.value === 'books' ? '/books' : '/research')
const fatalBackPath = computed(() => pageContext.value === 'books' ? '/books' : '/research')
const pageTitle = computed(() => {
  if (pageContext.value === 'books') {
    return editMode.value ? t('AI 修改模拟盘', 'AI edit simulation') : t('AI 新建模拟盘', 'AI new simulation')
  }
  return editMode.value ? t('AI 修改研究', 'AI edit research') : t('AI 新建研究', 'AI new research')
})
const noTargets = computed(() => {
  const info = meta.value
  if (!info) return false
  if (info.layer === 'L5') return info.plans.length === 0 || info.target === ''
  return info.catalog.length === 0 || info.target === ''
})
const layers = computed(() => {
  const info = meta.value
  if (!info || info.layer === 'L5') return [] as Array<{ layer: ComposeLayer; label: string }>
  return [
    { layer: 'L2' as const, label: t('L2 因子', 'L2 Factor') },
    { layer: 'L3' as const, label: t('L3 模型', 'L3 Model') },
    { layer: 'L4' as const, label: t('L4 策略', 'L4 Strategy') },
  ]
})
const targetLabel = computed(() => {
  const info = meta.value
  if (!info) return ''
  if (info.layer === 'L5') {
    const plan = info.plans.find(item => item.strategy === info.target) ?? info.plans[0]
    return plan ? strategyLabel(plan.strategy) : info.target || t('选择冻结计划', 'Choose frozen plan')
  }
  const plugin = info.catalog.find(item => item.id === info.target)
  return plugin ? plugin.id : info.target || t('选择插件', 'Choose plugin')
})
const targetOptions = computed<TargetOption[]>(() => {
  const info = meta.value
  if (!info) return []
  if (info.layer === 'L5') {
    return info.plans.map(plan => ({
      key: plan.strategy,
      label: strategyLabel(plan.strategy),
      metaLine: `${plan.start} → ${plan.end_excl} · ${plan.symbols.join(', ')}`,
    }))
  }
  return info.catalog.map(plugin => ({
    key: plugin.id,
    label: plugin.id,
    metaLine: `${t('版本', 'Version')} ${plugin.version}`,
  }))
})
const manualLink = computed(() => {
  if (pageContext.value === 'books') return { path: '/books', query: { new: '1' } }
  const source = meta.value?.source ?? ''
  return { path: '/research', query: source ? { new: '1', clone: source } : { new: '1' } }
})
const offlineNote = computed(() => t(
  '内置离线规则：不调用外部模型，仅本地确定性规则。',
  'Built-in offline rules: no external model calls; deterministic local rules only.',
))
const scopeFields = computed<DisclosureField[]>(() => {
  const info = meta.value
  if (!info) return []
  return disclosureFields(info, contextPreview.value?.config ?? info.initial)
})
const scopeNotice = computed(() => t(
  '本轮文本（含本轮文本中主动输入的名称）会发送给模型；已有名称不会作为隐式上下文发送，项目标识、账本、原始行情、源码、路径、历史原话和角色团队也不会隐式发送。发送只授权本轮；修改输入、模型或强度后，下一轮会按最新选择重新披露，不会沿用本轮授权。',
  'This round’s text—including any name you type in it—is sent to the model. Existing names are not sent implicitly, and neither are project ids, ledgers, raw market data, source code, paths, earlier messages or role teams. Sending authorizes this round only; after changing the text, model or effort, the next round is disclosed from the latest selection and never reuses this round’s authorization.',
))
const placeholder = computed(() => messages.value.length
  ? t('继续描述需要调整的地方…', 'Describe the next adjustment…')
  : editMode.value
    ? t('描述想修改的配置…', 'Describe the changes you want…')
    : t('描述你想创建的配置，先预览差异再确认启动…', 'Describe the configuration you want; preview the diff before starting…'))
const welcomeTitle = computed(() => {
  const info = meta.value
  if (editMode.value) return t(`想怎么修改 ${sourceLabel.value}？`, `How should we change ${sourceLabel.value}?`)
  if (!info || info.layer === 'L5') return t('想用对话新建什么模拟盘？', 'What simulation should we create with chat?')
  if (info.layer === 'L2') return t('想用对话新建什么因子配置？', 'What factor configuration should we create with chat?')
  if (info.layer === 'L3') return t('想用对话新建什么模型配置？', 'What model configuration should we create with chat?')
  return t('想用对话新建什么策略配置？', 'What strategy configuration should we create with chat?')
})
const welcomeSubtitle = computed(() => {
  const info = meta.value
  if (!info || info.layer === 'L5') {
    return t('基于当前项目的冻结策略方案生成模拟账户草稿，先预览差异再确认启动。', 'Draft a simulation account from the current project’s frozen plans; preview the changes before confirming start.')
  }
  if (info.layer === 'L2') {
    return t('基于当前项目已注册的因子插件与声明参数生成配置草稿，先预览差异再确认启动。', 'Draft a configuration from the current project’s registered factor plugins and declared parameters; preview the changes before confirming start.')
  }
  if (info.layer === 'L3') {
    return t('基于当前项目已注册的模型插件与声明参数生成配置草稿，先预览差异再确认启动。', 'Draft a configuration from the current project’s registered model plugins and declared parameters; preview the changes before confirming start.')
  }
  return t('基于当前项目已注册的策略规则与声明参数生成配置草稿，先预览差异再确认启动。', 'Draft a configuration from the current project’s registered strategy rules and declared parameters; preview the changes before confirming start.')
})
const noticeText = computed(() => {
  const info = meta.value
  if (!info) return ''
  if (info.layer === 'L5') {
    return t(
      '仅可调整冻结计划允许的参数；修改只复制起始配置，不复制持仓或账本，原账户不变。',
      'Only frozen-plan parameters can change; edits copy starting settings, not positions or the ledger; the old account stays unchanged.',
    )
  }
  if (editMode.value) {
    return t(
      'L2–L4 仅脚本评估，不继承自动角色、手工交接或模型权限；修改会复制配置创建新任务，旧任务保持不变。',
      'L2–L4 evaluate scripts only; roles, handoffs and model permissions are not inherited. Edits copy the configuration; the old study stays unchanged.',
    )
  }
  return t(
    'L2–L4 仅脚本评估，不继承自动角色、手工交接或模型权限。',
    'L2–L4 evaluate scripts only and do not inherit automated roles, manual handoffs or model permissions.',
  )
})
const suggestions = computed<SuggestionItem[]>(() => meta.value ? suggestionItems(meta.value.layer, meta.value) : [])
const canSend = computed(() => !loading.value && !busy.value && !starting.value && !noTargets.value && !fatal.value && input.value.trim().length > 0)
const canStart = computed(() => !!meta.value && !!draft.value && !loading.value && !busy.value && !starting.value
  && !started.value && !noTargets.value && input.value.trim() === '')
const activeModal = computed<ModalKind | null>(() => {
  if (startDialog.value) return 'start'
  if (resetOpen.value) return 'reset'
  if (switchDialog.value) return 'switch'
  if (skillOpen.value) return 'skill'
  return null
})
const modalTitle = computed(() => {
  if (activeModal.value === 'start') {
    return meta.value?.layer === 'L5' ? t('启动新模拟账户', 'Start new simulation') : t('启动新任务', 'Start new study')
  }
  if (activeModal.value === 'reset') return t('重新开始', 'Restart')
  if (activeModal.value === 'switch') return t('切换会话', 'Switch session')
  if (activeModal.value === 'skill') return t('对话 Skill', 'Chat Skill')
  return ''
})
const startFacts = computed(() => meta.value && draft.value ? previewFacts(meta.value.layer, meta.value, draft.value) : [])

function findAssistant(id: number): AssistantMessage | undefined {
  return messages.value.find((item): item is AssistantMessage => item.kind === 'assistant' && item.id === id)
}
function modelLabel(choice: ModelChoice): string {
  const channel = choice.local ? t(...localChannelPair()) : selectedOptionFor(choice)?.channelName || choice.provider
  const effort = choice.effort ? ` · ${t(...effortPair(choice.effort))}` : ''
  return `${channel} · ${modelDisplayLabel(choice.model, t)}${effort}`
}
function answerText(message: AssistantMessage): string {
  if (message.status === 'ready') {
    return t('已生成草稿，请核对差异后确认启动。', 'Draft ready. Review the changes before confirming start.')
  }
  if (message.status === 'clarify') return message.answer ?? ''
  if (message.status === 'cancelled') return t('本轮已取消，未生成草稿。', 'This round was cancelled; no draft was created.')
  if (message.status === 'stopped') {
    return t('已停止生成，本次结果已弃用；已发出的调用可能仍会计费。', 'Generation stopped. This result was discarded; a sent call may still be billed.')
  }
  return errorText(message.errorCode ?? 'INVALID_REQUEST', message.errorFallback)
}
function startErrorText(error: { code: string; fallback?: string }): string {
  if (error.code === 'NAME_INVALID') {
    return t('名称去除两端空白后需为 1–80 个字符。', 'Enter a name of 1–80 characters after trimming.')
  }
  return errorText(error.code, error.fallback)
}
function focusPrompt() {
  void nextTick(() => promptEl.value?.focus({ preventScroll: true }))
}
function scrollThreadToBottom() {
  void nextTick(() => {
    const el = threadEl.value
    if (el) el.scrollTop = el.scrollHeight
  })
}
function scrollToLatestPreview() {
  void nextTick(() => {
    const thread = threadEl.value
    if (!thread) return
    const cards = thread.querySelectorAll<HTMLElement>('[data-preview-card]')
    const card = cards[cards.length - 1]
    if (!card) {
      thread.scrollTop = thread.scrollHeight
      return
    }
    const threadRect = thread.getBoundingClientRect()
    const cardRect = card.getBoundingClientRect()
    const target = cardRect.top - threadRect.top + thread.scrollTop - 10
    thread.scrollTop = Math.max(0, target)
  })
}
function disposeInflight() {
  if (activeInflight) {
    activeInflight.cancelled = true
    activeInflight = null
  }
  busy.value = false
}
function invalidateDraft(clearPrior = false) {
  draft.value = null
  for (const message of messages.value) {
    if (message.kind === 'assistant' && message.draftCurrent) message.draftCurrent = false
  }
  startDialog.value = null
  if (clearPrior) {
    prior.value = ''
    contextPreview.value = null
  }
}
function restoreInput(text: string) {
  if (input.value === '') input.value = text
}
function clearTransient() {
  closePicker()
  composerNotice.value = null
  promptComposing.value = false
  startDialog.value = null
  resetOpen.value = false
  switchDialog.value = null
  skillOpen.value = false
}

async function initialize() {
  const token = ++pageToken
  sessionEpoch++
  disposeInflight()
  const resolved = resolveComposeRoute(contextFromPath(route.path), route.query as Record<string, unknown>)
  pageContext.value = contextFromPath(route.path)
  loading.value = true
  fatal.value = null
  meta.value = null
  options.value = []
  selection.value = null
  channelsFailed.value = false
  starting.value = false
  started.value = false
  input.value = ''
  messages.value = []
  draft.value = null
  contextPreview.value = null
  prior.value = ''
  pageAlert.value = null
  clearTransient()
  if (!resolved.ok) {
    loading.value = false
    fatal.value = {
      pair: [
        '链接缺少有效的层级或参数，请从研究/模拟盘列表重新进入。',
        'The link is missing a valid layer or parameters. Re-enter from the research or simulation list.',
      ],
    }
    return
  }
  const query = resolved.query
  const params = new URLSearchParams({ layer: query.layer })
  if (query.source) params.set('source', query.source)
  if (query.target) params.set('target', query.target)
  const [metaResult, channelResult, saved] = await Promise.allSettled([
    get<unknown>('/api/studio/assistant?' + params.toString()),
    get<unknown>('/api/studio/channels'),
    modelPicker.begin(query.layer),
  ])
  if (disposed || token !== pageToken) return
  if (metaResult.status === 'rejected') {
    loading.value = false
    fatal.value = { code: errorCode(metaResult.reason, 'INVALID_REQUEST'), fallback: errorMessage(metaResult.reason) }
    return
  }
  let parsed: AssistantMeta | null = null
  try {
    parsed = parseAssistantMeta(metaResult.value, query)
  } catch {
    parsed = null
  }
  if (!parsed) {
    loading.value = false
    fatal.value = {
      code: 'INVALID_RESPONSE',
      pair: ['响应格式未通过校验，请返回重试。', 'The response failed validation. Go back and try again.'],
    }
    return
  }
  meta.value = parsed
  const rawChannels = channelResult.status === 'fulfilled' ? channelResult.value : []
  channelsFailed.value = channelResult.status === 'rejected'
  options.value = buildModelOptions(parsed, rawChannels, parsed.calls_enabled)
  modelPicker.open(saved, options.value)
  loading.value = false
  await nextTick()
  promptEl.value?.focus({ preventScroll: true })
}
function contextFromPath(path: string): ComposeContext {
  return path === '/books/compose' ? 'books' : 'research'
}

function selectedOptionFor(choice: ModelChoice): ModelOption | null {
  return options.value.find(item => item.provider === choice.provider && item.model === choice.model) ?? null
}
function buildPayload(choice: ModelChoice, confirmCalls: boolean): AssistantGeneratePayload | null {
  const info = meta.value
  if (!info) return null
  const model: AssistantModel = {
    mode: choice.mode,
    provider: choice.provider,
    model: choice.model,
    effort: choice.effort,
    revision: choice.revision,
  }
  return {
    run_id: info.run_id,
    layer: info.layer,
    source: info.source,
    target: info.target,
    binding: info.binding,
    message: input.value,
    model,
    confirm_calls: confirmCalls,
    prior: prior.value,
  }
}

function setModelOpen(open: boolean) {
  if (open || picker.value === 'model') picker.value = open ? 'model' : ''
}
function positionPicker() {
  if (picker.value !== 'target' || typeof window === 'undefined') return
  const trigger = targetTrigger.value
  if (!trigger) return
  const rect = trigger.getBoundingClientRect()
  const viewportW = window.innerWidth || document.documentElement.clientWidth || 1024
  const viewportH = window.innerHeight || document.documentElement.clientHeight || 768
  const margin = 8
  const gap = 6
  const width = Math.max(160, Math.min(360, viewportW - margin * 2))
  const left = Math.max(margin, Math.min(rect.left, viewportW - width - margin))
  const panel = panelEl.value
  const natural = panel ? Math.min(340, Math.max(120, panel.scrollHeight)) : 260
  const roomBelow = viewportH - rect.bottom - gap - margin
  const roomAbove = rect.top - gap - margin
  const openUp = roomBelow < natural && roomAbove > roomBelow
  const maxHeight = Math.max(96, Math.min(340, openUp ? roomAbove : roomBelow))
  const height = Math.min(natural, maxHeight)
  const top = openUp
    ? Math.max(margin, rect.top - gap - height)
    : Math.min(viewportH - margin - height, rect.bottom + gap)
  pickerStyle.value = {
    position: 'fixed',
    zIndex: '55',
    left: `${Math.round(left)}px`,
    top: `${Math.max(margin, Math.round(top))}px`,
    width: `${Math.round(width)}px`,
    maxHeight: `${Math.round(maxHeight)}px`,
  }
}
function closePicker(restoreFocus = false) {
  if (!picker.value) return
  picker.value = ''
  pickerStyle.value = {}
  panelEl.value = null
  if (restoreFocus) {
    void nextTick(() => targetTrigger.value?.focus({ preventScroll: true }))
  }
}
function toggleTarget() {
  if (!meta.value || starting.value || locked.value || noTargets.value) return
  if (picker.value === 'target') {
    closePicker(true)
    return
  }
  picker.value = 'target'
  pickerStyle.value = {}
  void nextTick(() => {
    positionPicker()
    const panel = panelEl.value
    const target = panel?.querySelector<HTMLElement>('.pick.selected')
      ?? panel?.querySelector<HTMLElement>('.pick:not([disabled])')
    target?.focus({ preventScroll: true })
  })
}
function chooseTarget(key: string) {
  const info = meta.value
  if (!info || locked.value || starting.value || key === info.target) {
    closePicker()
    return
  }
  closePicker()
  if (input.value.trim() !== '') {
    switchDialog.value = { kind: 'target', target: key }
    return
  }
  applySwitch({ kind: 'target', target: key })
}
function switchLayer(layer: ComposeLayer) {
  const info = meta.value
  if (!info || locked.value || starting.value || layer === info.layer) return
  if (input.value.trim() !== '') {
    switchDialog.value = { kind: 'layer', layer }
    return
  }
  applySwitch({ kind: 'layer', layer })
}
function applySwitch(pending: SwitchState) {
  const info = meta.value
  switchDialog.value = null
  closePicker()
  if (!info) return
  if (pending.kind === 'layer' && pending.layer) {
    if (pending.layer === info.layer) return
    void router.push(researchComposeRoute('', pending.layer))
    return
  }
  if (pending.kind === 'target' && pending.target) {
    if (pending.target === info.target) return
    const base = info.layer === 'L5' ? booksComposeRoute('') : researchComposeRoute('', info.layer)
    void router.push({ path: base.path, query: composeQuery(info.layer, { target: pending.target }) })
  }
}
function confirmSwitch() {
  if (!switchDialog.value) return
  applySwitch(switchDialog.value)
}

function applySuggestion(item: SuggestionItem) {
  if (busy.value || starting.value || loading.value || noTargets.value) return
  input.value = item.prompt
  closePicker()
  composerNotice.value = null
  focusPrompt()
}

async function send() {
  if (busy.value || starting.value || loading.value || !meta.value || noTargets.value) return
  if (input.value.trim() === '') return
  if (!validateAssistantMessage(input.value)) {
    pageAlert.value = { kind: 'error', code: 'ASSISTANT_INPUT_INVALID' }
    return
  }
  const choice = selection.value
  if (!choice) {
    pageAlert.value = { kind: 'error', ...modelPicker.missingChoice() }
    return
  }
  if (!choice.local && !meta.value.calls_enabled) {
    pageAlert.value = { kind: 'error', code: 'MODEL_CALLS_DISABLED' }
    return
  }
  const option = selectedOptionFor(choice)
  if (!choice.local && (!option || !option.available)) {
    pageAlert.value = {
      kind: 'error',
      code: option?.issue === 'calls_disabled' ? 'MODEL_CALLS_DISABLED' : 'MODEL_UNAVAILABLE',
    }
    return
  }
  const payload = buildPayload(choice, !choice.local)
  if (!payload) return
  closePicker()
  composerNotice.value = null
  void dispatchGenerate(payload, { ...choice }, payload.message)
}

async function dispatchGenerate(payload: AssistantGeneratePayload, choice: ModelChoice, text: string) {
  if (!meta.value) return
  const epoch = sessionEpoch
  const token = pageToken
  const runId = meta.value.run_id
  invalidateDraft(false)
  pageAlert.value = null
  input.value = ''
  busy.value = true
  closePicker()
  composerNotice.value = null
  const userMessage: UserMessage = { id: nextId++, kind: 'user', text, model: { ...choice } }
  const assistantId = nextId++
  const assistantMessage: AssistantMessage = { id: assistantId, kind: 'assistant', status: 'working', model: { ...choice } }
  messages.value.push(userMessage, assistantMessage)
  scrollThreadToBottom()
  const inflight: Inflight = {
    commandId: uuid(), payload, choice: { ...choice }, cancelled: false, epoch, token, assistantId, runId,
  }
  activeInflight = inflight
  try {
    const raw = await command<unknown>('assistant', 'generate', payload, inflight.commandId, used => {
      if (activeInflight === inflight) inflight.commandId = used
    })
    if (disposed || inflight.cancelled || activeInflight !== inflight || epoch !== sessionEpoch || token !== pageToken) return
    activeInflight = null
    busy.value = false
    const target = findAssistant(assistantId)
    const currentMeta = meta.value
    const result = currentMeta ? parseGenerateResult(raw, currentMeta) : null
    if (!result) {
      if (target) {
        target.status = 'error'
        target.errorCode = 'INVALID_RESPONSE'
      }
      restoreInput(payload.message)
      scrollThreadToBottom()
      return
    }
    if (result.status === 'ready' && result.preview) {
      if (target) {
        target.status = 'ready'
        target.answer = result.answer
        target.preview = result.preview
        target.draftCurrent = true
      }
      draft.value = result.preview
      contextPreview.value = result.preview
      prior.value = result.preview.draft_id
      started.value = false
      scrollToLatestPreview()
      return
    }
    if (result.status === 'clarify') {
      if (target) {
        target.status = 'clarify'
        target.answer = result.answer
      }
      invalidateDraft(false)
      scrollThreadToBottom()
      return
    }
    if (target) {
      target.status = 'cancelled'
      target.answer = result.answer
    }
    invalidateDraft(false)
    restoreInput(payload.message)
    scrollThreadToBottom()
  } catch (error) {
    if (disposed || inflight.cancelled || activeInflight !== inflight || epoch !== sessionEpoch || token !== pageToken) return
    activeInflight = null
    busy.value = false
    const target = findAssistant(assistantId)
    if (error instanceof CommandNotice) {
      if (error.kind === 'unknown') {
        if (target) {
          target.status = 'error'
          target.errorCode = 'ASSISTANT_UNKNOWN'
          target.errorFallback = error.message
        }
        pageAlert.value = { kind: 'unknown', code: 'ASSISTANT_UNKNOWN', status: error.status }
      } else if (target) {
        target.status = 'error'
        target.errorCode = 'CANCELLED_NO_SUBMIT'
        target.errorFallback = error.message
      }
      restoreInput(payload.message)
      scrollThreadToBottom()
      return
    }
    const code = errorCode(error, 'INVALID_REQUEST')
    const fallback = errorMessage(error)
    if (target) {
      target.status = 'error'
      target.errorCode = code
      target.errorFallback = fallback
    }
    restoreInput(payload.message)
    if (code === 'ASSISTANT_UNKNOWN') pageAlert.value = { kind: 'unknown', code }
    else if (code === 'ASSISTANT_SCOPE') pageAlert.value = { kind: 'error', code, fallback }
    scrollThreadToBottom()
  }
}

function stopGeneration() {
  if (!busy.value || !activeInflight) return
  const inflight = activeInflight
  inflight.cancelled = true
  activeInflight = null
  busy.value = false
  const working = [...messages.value].reverse().find(
    (message): message is AssistantMessage => message.kind === 'assistant' && message.status === 'working',
  )
  if (working) working.status = 'stopped'
  restoreInput(inflight.payload.message)
  scrollThreadToBottom()
  void registerCancel(inflight)
}
async function registerCancel(inflight: Inflight) {
  const epoch = sessionEpoch
  try {
    await command('assistant', 'cancel', { run_id: inflight.runId, target: inflight.commandId }, uuid())
  } catch (error) {
    if (disposed || epoch !== sessionEpoch) return
    if (error instanceof CommandNotice) {
      if (error.kind === 'unknown') pageAlert.value = { kind: 'unknown', code: 'ASSISTANT_UNKNOWN', status: error.status }
      return
    }
    const code = errorCode(error, 'ASSISTANT_UNKNOWN')
    if (code === 'ASSISTANT_UNKNOWN') {
      pageAlert.value = { kind: 'unknown', code }
      return
    }
    pageAlert.value = { kind: 'error', code, fallback: errorMessage(error) }
  }
}

function startDraft() {
  const current = draft.value
  if (!current || !canStart.value) return
  closePicker()
  startDialog.value = { name: current.config.name, error: null }
}
function applyUnknownStart(code: string, status?: number) {
  startDialog.value = null
  invalidateDraft(false)
  started.value = true
  pageAlert.value = { kind: 'unknown', code, status }
}
async function confirmStart() {
  const dialog = startDialog.value
  const currentMeta = meta.value
  const current = draft.value
  if (!dialog || !currentMeta || !current || starting.value || busy.value || started.value || input.value.trim() !== '') return
  const name = dialog.name.trim()
  if (!validateAssistantName(name)) {
    dialog.error = { code: 'NAME_INVALID' }
    return
  }
  const payload: AssistantStartPayload = {
    run_id: currentMeta.run_id,
    draft_id: current.draft_id,
    digest: current.digest,
    name,
    confirm: true,
  }
  const epoch = sessionEpoch
  const token = pageToken
  starting.value = true
  dialog.error = null
  try {
    const raw = await command<unknown>('assistant', 'start', payload, uuid())
    if (disposed || epoch !== sessionEpoch || token !== pageToken) return
    starting.value = false
    const result = parseStartResult(raw, currentMeta.layer)
    if (!result) {
      applyUnknownStart('INVALID_RESPONSE')
      return
    }
    started.value = true
    startDialog.value = null
    draft.value = null
    for (const message of messages.value) {
      if (message.kind === 'assistant' && message.draftCurrent) message.draftCurrent = false
    }
    if (currentMeta.layer === 'L5') {
      void queryClient.invalidateQueries({ queryKey: ['books'] })
      void queryClient.invalidateQueries({ queryKey: ['records'] })
      await router.push({ path: '/books', query: { id: result.account_id ?? '' } })
    } else {
      void queryClient.invalidateQueries({ queryKey: ['jobs'] })
      void queryClient.invalidateQueries({ queryKey: ['records'] })
      await router.push({ path: '/research', query: { id: result.run_id ?? '' } })
    }
  } catch (error) {
    if (disposed || epoch !== sessionEpoch || token !== pageToken) return
    starting.value = false
    if (error instanceof CommandNotice) {
      if (error.kind === 'unknown') {
        applyUnknownStart('ASSISTANT_UNKNOWN', error.status)
        return
      }
      dialog.error = { code: 'CANCELLED_NO_SUBMIT', fallback: error.message }
      return
    }
    const code = errorCode(error, 'INVALID_REQUEST')
    const fallback = errorMessage(error)
    if (code === 'ASSISTANT_UNKNOWN') {
      applyUnknownStart('ASSISTANT_UNKNOWN')
      return
    }
    if (['ASSISTANT_INVALID_DRAFT', 'ASSISTANT_SCOPE', 'INVALID_PARAMS', 'BUDGET_LIMIT', 'INVALID_PLAN', 'INVALID_CONFIG', 'SEARCH_SPACE_EXHAUSTED'].includes(code)) {
      startDialog.value = null
      invalidateDraft(true)
      pageAlert.value = { kind: 'error', code, fallback }
      return
    }
    dialog.error = { code, fallback }
  }
}

function resetConversation() {
  sessionEpoch++
  disposeInflight()
  starting.value = false
  started.value = false
  input.value = ''
  messages.value = []
  draft.value = null
  contextPreview.value = null
  prior.value = ''
  pageAlert.value = null
  clearTransient()
  modelPicker.restore(options.value)
  focusPrompt()
}
function goBack() {
  sessionEpoch++
  disposeInflight()
  starting.value = false
  clearTransient()
  const source = meta.value?.source || q(route.query.source)
  void router.push({ path: listPath.value, query: source ? { id: source } : {} })
}
function closeModal() {
  if (starting.value) return
  startDialog.value = null
  resetOpen.value = false
  switchDialog.value = null
  skillOpen.value = false
}
function onDocumentKeydown(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229) return
  if (event.key !== 'Escape') return
  if (activeModal.value) {
    event.preventDefault()
    closeModal()
  } else if (picker.value === 'target') {
    event.preventDefault()
    closePicker(true)
  }
}
function openSkill() {
  closePicker()
  skillOpen.value = true
}
function onDocumentClick(event: MouseEvent) {
  if (picker.value !== 'target') return
  const target = event.target as Node | null
  if (!target) return
  if (panelEl.value?.contains(target)) return
  if (targetTrigger.value?.contains(target)) return
  closePicker()
}
function onPromptKeydown(event: KeyboardEvent) {
  if (promptComposing.value || event.isComposing || event.keyCode === 229) return
  if (event.key !== 'Enter' || event.shiftKey || event.repeat) return
  event.preventDefault()
  void send()
}

watch(input, () => {
  if (composerNotice.value) composerNotice.value = null
  if (draft.value) invalidateDraft(false)
})
watch(picker, value => {
  if (!value) {
    pickerStyle.value = {}
    panelEl.value = null
  }
})
watch(locale, () => {
  if (picker.value === 'target') void nextTick(() => positionPicker())
})
watch(
  () => [route.path, q(route.query.layer), q(route.query.source), q(route.query.target)] as const,
  (next, previous) => {
    if (previous && next.join('\u0000') === previous.join('\u0000')) return
    if (!isComposePath(route.path)) return
    void initialize()
  },
)

onMounted(() => {
  void initialize()
  document.addEventListener('keydown', onDocumentKeydown)
  document.addEventListener('click', onDocumentClick)
  window.addEventListener('resize', positionPicker)
  window.addEventListener('scroll', positionPicker, true)
})
onBeforeUnmount(() => {
  disposed = true
  pageToken++
  sessionEpoch++
  disposeInflight()
  document.removeEventListener('keydown', onDocumentKeydown)
  document.removeEventListener('click', onDocumentClick)
  window.removeEventListener('resize', positionPicker)
  window.removeEventListener('scroll', positionPicker, true)
})
</script>

<template>
  <div class="production-page compose-page" data-guide-target="compose">
    <div class="produce-head">
      <div class="row">
        <button type="button" class="icon-btn back-btn" :aria-label="t('返回', 'Back')" :title="t('返回', 'Back')" @click="goBack">
          <ArrowLeft :size="19" aria-hidden="true" />
        </button>
        <h1>{{ pageTitle }}</h1>
        <span v-if="meta" class="stage-tag">{{ meta.layer }}</span>
      </div>
      <div class="row">
        <button v-if="(messages.length || input) && !busy && !starting" type="button" class="quiet reset-btn"
          :aria-label="t('重新开始', 'Restart')" :title="t('重新开始', 'Restart')" @click="resetOpen = true">
          <SquarePen :size="16" aria-hidden="true" /><span>{{ t('重新开始', 'Restart') }}</span>
        </button>
        <GuideButton topic="compose" />
      </div>
    </div>

    <p v-if="loading" class="panel loading" role="status">{{ t('正在加载…', 'Loading…') }}</p>

    <section v-else-if="fatal" class="panel fatal stack" role="alert">
      <p class="negative">{{ fatalText() }}</p>
      <RouterLink class="btn back-link" :to="fatalBackPath">{{ t('返回列表', 'Back to list') }}</RouterLink>
    </section>

    <template v-else-if="meta">
      <div class="compose-bar">
        <div v-if="meta.layer !== 'L5'" class="layer-tabs" role="group" :aria-label="t('研究层级', 'Research layer')">
          <button
            v-for="item in layers" :key="item.layer" type="button" class="layer-tab"
            :class="{ active: meta.layer === item.layer }" :data-layer="item.layer"
            :aria-pressed="meta.layer === item.layer ? 'true' : 'false'"
            :disabled="locked || starting" @click="switchLayer(item.layer)"
          >
            {{ item.label }}
          </button>
          <span v-if="locked" class="locked-note"><Lock :size="12" aria-hidden="true" />{{ t('锁定原层级', 'Original layer locked') }}</span>
        </div>
        <div class="compose-bar-side">
          <span v-if="editMode && sourceLabel" class="source-chip" :title="sourceLabel">{{ t('来源', 'Source') }} · {{ sourceLabel }}</span>
          <RouterLink class="btn manual-link" :to="manualLink">
            <SquarePen :size="14" aria-hidden="true" />{{ t('手工表单', 'Manual form') }}
          </RouterLink>
        </div>
      </div>

      <div class="compose-notice" role="note">
        <p>{{ noticeText }}</p>
      </div>

      <div v-if="pageAlert" class="panel page-alert" :class="pageAlert.kind" role="alert">
        <span class="alert-text">{{ alertText(pageAlert) }}</span>
        <template v-if="pageAlert.kind === 'unknown'">
          <RouterLink class="textlink to-records" to="/records">{{ t('查看操作记录', 'Open activity log') }}</RouterLink>
          <RouterLink class="textlink to-list" :to="listPath">
            {{ pageContext === 'books' ? t('查看模拟盘列表', 'Open simulations') : t('查看研究列表', 'Open research') }}
          </RouterLink>
        </template>
        <button type="button" class="icon-btn alert-close" :aria-label="t('关闭提示', 'Dismiss')" :title="t('关闭提示', 'Dismiss')"
          @click="pageAlert = null"><X :size="16" aria-hidden="true" /></button>
      </div>

      <div v-if="noTargets" class="compose-empty" role="status">
        <template v-if="meta.layer === 'L5'">
          {{ t('当前项目没有可用的冻结计划，无法用对话创建模拟账户。请返回使用手工表单或先完成上游发布。', 'No frozen plans are available in this project, so chat cannot create a simulation account. Go back to use the manual form or publish an upstream result first.') }}
        </template>
        <template v-else>
          {{ t('当前项目没有可用的可选插件，无法用对话创建草稿。请返回使用手工表单或先完成上游发布。', 'No selectable plugins are available in this project, so chat cannot draft a configuration. Go back to use the manual form or publish an upstream result first.') }}
        </template>
      </div>

      <div class="work work-A" :class="{ engaged: messages.length > 0 }">
        <div class="work-body" :class="{ empty: !messages.length && !noTargets }">
          <div v-if="!messages.length && !noTargets" class="start-stage">
            <div class="welcome">
              <div class="compose-mark"><Sparkles :size="28" aria-hidden="true" /></div>
              <h2>{{ welcomeTitle }}</h2>
              <p>{{ welcomeSubtitle }}</p>
            </div>
          </div>

          <div v-else-if="messages.length" class="conversation">
            <div ref="threadEl" class="thread" role="log" aria-live="polite">
              <div class="stream">
                <template v-for="message in messages" :key="message.id">
                  <div v-if="message.kind === 'user'" class="user-line">
                    <div class="user-bubble">
                      <small><Cpu :size="13" aria-hidden="true" />{{ modelLabel(message.model) }}</small>
                      <p>{{ message.text }}</p>
                    </div>
                  </div>
                  <div v-else class="response">
                    <div class="author"><Sparkles :size="17" aria-hidden="true" />{{ t('层助手', 'Layer assistant') }} <small>{{ modelLabel(message.model) }}</small></div>
                    <div v-if="message.status === 'working'" class="working" role="status">
                      <LoaderCircle :size="16" class="spin" aria-hidden="true" /><span>{{ t('正在生成草稿…', 'Generating draft…') }}</span>
                    </div>
                    <p v-if="message.status !== 'working'" class="answer"
                      :class="{ warning: message.status !== 'ready' }">{{ answerText(message) }}</p>
                    <LayerPreview
                      v-if="message.status === 'ready' && message.preview && message.draftCurrent"
                      :meta="meta" :preview="message.preview" :can-start="canStart" @start="startDraft"
                    />
                    <small v-else-if="message.status === 'ready' && message.preview" class="old-draft">
                      {{ t('旧草稿', 'Older draft') }} · {{ message.preview.config.name }} · {{ message.preview.draft_id }}
                    </small>
                  </div>
                </template>
              </div>
            </div>
          </div>

          <div class="composer-dock" :class="{ center: !messages.length }" data-guide-target="compose">
            <div class="composer-wrap">
              <div class="composer" role="group" :aria-label="t('层对话', 'Layer conversation')">
                <div class="context-line">
                  <button
                    ref="targetTrigger" data-role="target" type="button" class="source-trigger target-trigger" :class="{ picked: !!meta.target }"
                    :aria-label="t('选择目标', 'Choose target')" :title="targetLabel"
                    aria-haspopup="true" :aria-expanded="picker === 'target' ? 'true' : 'false'"
                    :disabled="locked || starting || noTargets" @click="toggleTarget"
                  >
                    <Sparkles :size="15" aria-hidden="true" /><span>{{ targetLabel }}</span>
                    <ChevronDown v-if="!locked" :size="14" aria-hidden="true" />
                  </button>
                  <button data-role="skill" type="button" class="skill-chip" :aria-label="t('对话 Skill', 'Chat Skill')"
                    :title="`${meta.skill.name} · ${t('对话 Skill', 'Chat Skill')}`" aria-haspopup="dialog" @click="openSkill">
                    <Puzzle :size="15" aria-hidden="true" /><span>{{ meta.skill.name }}</span>
                    <span class="status-dot" aria-hidden="true" /><span class="skill-label">{{ t('已加载', 'Loaded') }}</span>
                  </button>
                </div>

                <textarea
                  id="prompt" ref="promptEl" v-model="input" :aria-label="t('描述需求', 'Describe the request')"
                  :placeholder="placeholder" rows="2" :maxlength="MAX_MESSAGE" :readonly="busy || starting"
                  :disabled="noTargets || loading" @keydown="onPromptKeydown"
                  @compositionstart="promptComposing = true" @compositionend="promptComposing = false"
                ></textarea>

                <div class="tools">
                  <ChatModelPicker v-model="selection" :options="options" :open="picker === 'model'"
                    :disabled="busy || starting || noTargets || !meta" @update:open="setModelOpen" />
                  <button v-if="busy" type="button" class="send stop" :aria-label="t('停止生成', 'Stop generating')"
                    :title="t('停止生成', 'Stop generating')" @click="stopGeneration"><Square :size="15" aria-hidden="true" /></button>
                  <button v-else type="button" class="send" :aria-label="t('发送', 'Send')" :title="t('发送', 'Send')"
                    :disabled="!canSend" @click="send"><ArrowUp :size="21" aria-hidden="true" /></button>
                </div>

                <div v-if="picker === 'target'" ref="panelEl" class="pick-panel target-panel" :style="pickerStyle" role="group" :aria-label="t('选择目标', 'Choose target')">
                  <div class="pick-title">{{ meta.layer === 'L5' ? t('选择冻结计划', 'Choose frozen plan') : t('选择插件', 'Choose plugin') }}</div>
                  <button
                    v-for="option in targetOptions" :key="option.key" type="button" class="pick"
                    :class="{ selected: option.key === meta.target }" :aria-pressed="option.key === meta.target ? 'true' : 'false'"
                    :data-target-option="option.key" @click="chooseTarget(option.key)"
                  >
                    <span class="pick-label"><b>{{ option.label }}</b><small>{{ option.metaLine }}</small></span>
                    <Check v-if="option.key === meta.target" :size="16" class="positive" aria-hidden="true" />
                  </button>
                </div>
              </div>

              <PreferenceNotice :notice="modelNotice" :error="saveWarning" />
              <p v-if="channelsFailed && !modelNotice" class="channels-warning"><small>{{ t('模型目录读取失败，已使用内置离线规则。', 'Unable to load the model catalog; using built-in offline rules.') }}</small></p>
              <ChatSendScope
                v-if="selection && !selection.local && meta"
                :choice="selection"
                :channel-name="selectedOptionFor(selection)?.channelName || selection.provider"
                :message="input.trim()"
                :skill="meta.skill"
                :layer="meta.layer"
              >
                <section class="confirm-section confirm-data">
                  <h3>{{ t('结构化参数范围', 'Structured parameter scope') }}</h3>
                  <div v-for="field in scopeFields" :key="field.key" class="confirm-field" :data-scope-key="field.key">
                    <span class="confirm-label">{{ field.label }}</span><code class="confirm-value">{{ field.value }}</code>
                  </div>
                </section>
                <p class="notice-copy">{{ scopeNotice }}</p>
              </ChatSendScope>
              <p v-else-if="!modelNotice" class="model-note local"><small>{{ offlineNote }}</small></p>
              <p v-if="composerNotice" class="composer-notice" role="status"><small>{{ t(...composerNotice) }}</small></p>
            </div>

            <div v-if="!messages.length && !noTargets" class="suggestions" role="group" :aria-label="t('示例建议', 'Example prompts')">
              <button
                v-for="item in suggestions" :key="item.id" type="button" class="hint-btn suggestion-chip"
                :disabled="busy || starting" :aria-label="item.label" :title="item.label" @click="applySuggestion(item)"
              >
                <Sparkles :size="16" aria-hidden="true" /><span>{{ item.label }}</span>
              </button>
            </div>
          </div>
        </div>
      </div>
    </template>

    <div v-if="activeModal" class="veil" @click.self="closeModal">
      <section class="popup" :data-modal="activeModal"
        role="dialog" aria-modal="true" tabindex="-1">
        <header class="headline modal-head">
          <h2>{{ modalTitle }}</h2>
          <button type="button" class="icon-btn modal-close" :aria-label="t('关闭', 'Close')" :title="t('关闭', 'Close')" @click="closeModal">
            <X :size="19" aria-hidden="true" />
          </button>
        </header>
        <div class="popup-body">
          <template v-if="activeModal === 'start' && startDialog && draft">
            <p class="lead">{{ meta?.layer === 'L5'
              ? t('将基于当前草稿启动一个新的模拟账户；原账户的持仓、成交与账本保持不变。', 'Starts a new simulation account from this draft; the existing account’s positions, fills and ledger stay unchanged.')
              : t('将基于当前草稿启动一个新的研究任务；原任务与历史结果保持不变。', 'Starts a new study from this draft; existing studies and results stay unchanged.') }}</p>
            <label class="field-label" for="start-name">{{ t('名称', 'Name') }}</label>
            <input id="start-name" v-model="startDialog.name" class="start-name" type="text" maxlength="80"
              :aria-label="t('名称', 'Name')" data-modal-autofocus @keydown.enter.prevent="confirmStart" />
            <div class="save-info">
              <div v-for="fact in startFacts" :key="fact.key"><small>{{ fact.label }}</small><span>{{ fact.value }}</span></div>
            </div>
            <p v-if="startDialog.error" class="negative start-error" role="alert">{{ startErrorText(startDialog.error) }} · {{ startDialog.error.code }}</p>
          </template>

          <template v-else-if="activeModal === 'reset'">
            <p class="lead">{{ t('清空当前会话、输入和草稿，已启动或历史的对象保留。', 'Clear this conversation’s input and draft; started and historical objects stay.') }}</p>
          </template>

          <template v-else-if="activeModal === 'switch'">
            <p class="lead">{{ t('切换将清空当前会话和未发送的输入，确认继续？', 'Switching clears this conversation and unsaved input. Continue?') }}</p>
          </template>

          <template v-else-if="activeModal === 'skill' && meta">
            <div class="skill-name">
              <Puzzle :size="20" aria-hidden="true" /><b>{{ meta.skill.name }}</b>
              <span class="pass positive"><Check :size="15" aria-hidden="true" />{{ t('默认加载', 'Loaded by default') }}</span>
            </div>
            <p class="lead">{{ t('进入对话即加载对应层的受限 Skill 指令，模型只能返回结构化参数建议或简短澄清。', 'The layer’s restricted Skill instructions load with this chat. The model returns only structured parameter suggestions or a brief clarification.') }}</p>
            <p><small>SHA-256</small> <code>{{ meta.skill.sha256 }}</code></p>
            <p class="notice-copy">{{ t('模型不执行代码、SQL 或任意脚本；命令行 Skill 的写入、发布与仓库修改能力不在本页开放。', 'The model never executes code, SQL or arbitrary scripts; command-line Skill write, publish and repository abilities are not available in this chat.') }}</p>
          </template>
        </div>
        <footer>
          <template v-if="activeModal === 'start'">
            <button type="button" class="btn" data-action="cancel-modal" :disabled="starting" @click="closeModal">{{ t('取消', 'Cancel') }}</button>
            <button type="button" class="btn primary" data-action="confirm-start" :disabled="starting" :aria-busy="starting" @click="confirmStart">
              <LoaderCircle v-if="starting" :size="15" class="spin" aria-hidden="true" />{{ starting ? t('启动中…', 'Starting…') : t('确认启动', 'Confirm start') }}
            </button>
          </template>
          <template v-else-if="activeModal === 'reset'">
            <button type="button" class="btn" data-action="cancel-modal" @click="closeModal">{{ t('取消', 'Cancel') }}</button>
            <button type="button" class="btn primary" data-action="confirm-reset" @click="resetConversation">{{ t('重新开始', 'Restart') }}</button>
          </template>
          <template v-else-if="activeModal === 'switch'">
            <button type="button" class="btn" data-action="cancel-modal" @click="closeModal">{{ t('取消', 'Cancel') }}</button>
            <button type="button" class="btn primary" data-action="confirm-switch" @click="confirmSwitch">{{ t('确认切换', 'Switch') }}</button>
          </template>
          <template v-else>
            <button type="button" class="btn" data-action="cancel-modal" @click="closeModal">{{ t('关闭', 'Close') }}</button>
          </template>
        </footer>
      </section>
    </div>
  </div>
</template>

<style scoped src="../production/production.css"></style>
<style scoped src="./compose.css"></style>
