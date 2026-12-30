<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useQueryClient } from '@tanstack/vue-query'
import {
  ArrowLeft, ArrowRight, ArrowUp, Check, ChevronDown,
  CircleAlert, CircleCheck, Database, FileCheck, FileCode2, FileSpreadsheet, LoaderCircle,
  PackageCheck, Paperclip, Puzzle, Sparkles, Square, SquarePen, X,
} from 'lucide-vue-next'
import { command, get } from '../api'
import { CommandNotice } from '../command-notice'
import { t } from '../studio/i18n'
import GuideButton from '../studio/GuideButton.vue'
import ChatSendScope from '../studio/ChatSendScope.vue'
import ChatModelPicker from '../studio/ChatModelPicker.vue'
import { useLayerModel } from '../studio/preference-chat'
import PreferenceNotice from '../studio/PreferenceNotice.vue'
import { modelDisplayLabel } from '../studio/chat-model-display'
import ProductionMotif from './ProductionMotif.vue'
import ProductionPreview from './ProductionPreview.vue'
import SourcePlanCard from './SourcePlanCard.vue'
import CollectorPreviewCard from './CollectorPreviewCard.vue'
import SuggestionChips from './SuggestionChips.vue'
import { collectorErrorCode, collectorErrorPair, isCollectorDraftInvalidatingError, saveCollector } from './collectors'
import {
  beginCollectorGenerate, beginCollectorSave, collectorSaveAllowed,
  createCollectorFlowState, invalidateCollectorFlow, resolveCollectorGenerate, resolveCollectorSave,
  saveRouteFor,
} from './collector-flow'
import type { CollectorFlowState, CollectorSaveResult } from './collector-flow'
import type { CollectorPreview } from './collector-types'
import {
  ATTACHMENT_LIMITS, MAX_MESSAGE, SOURCE_KEYS,
  answerPair, attachmentErrorPair, attachmentSizeText,
  buildGeneratePayload, buildModelOptions, codePair, commandFits,
  disclosureData, localChannelPair, parseGenerateResult, parsePreview,
  parseProductionMeta, parseSaveResult, previewAllChecksPassed, releaseLabel, resolveProduceRoute, savedSourceId,
  RELEASE_UNAVAILABLE_PAIR, previewWarningCodes, shortSha, sourceDescriptionPair, sourcePair, suggestionDefinitions,
  validateAttachmentBatch, validateMessage, warningPair,
} from './logic'
import type {
  Attachment, GeneratePayload, ModelChoice, ModelOption, Preview,
  PreviewTab, ProductionMeta, RunMode, SourceDraft, SourceKey, SuggestionItem,
} from './types'

interface UserMessage {
  id: number
  kind: 'user'
  source: SourceKey
  attachmentCount: number
  text: string
  model: ModelChoice
}
interface AssistantMessage {
  id: number
  kind: 'assistant'
  status: 'working' | 'ready' | 'source_ready' | 'collector_ready' | 'clarify' | 'cancelled' | 'error' | 'stopped'
  model: ModelChoice
  answer?: string
  errorCode?: string
  errorFallback?: string
  draft?: Preview
  plan?: SourceDraft
  collector?: CollectorPreview
  draftCurrent?: boolean
}
type ChatMessage = UserMessage | AssistantMessage
interface FatalState { code?: string; fallback?: string; pair?: readonly [string, string] }
interface AlertState { kind: 'error' | 'unknown'; code: string; fallback?: string; status?: number }
interface PreviewDialogState { kind: 'draft' | 'origin'; tab: PreviewTab }

const route = useRoute()
const router = useRouter()
const queryClient = useQueryClient()

const loading = ref(true)
const fatal = ref<FatalState | null>(null)
const meta = ref<ProductionMeta | null>(null)
const rawChannels = ref<unknown>([])
const channelsFailed = ref(false)
const context = ref<Preview | null>(null)
const mode = ref<RunMode>('new')
const release = ref('')
const source = ref<SourceKey>('auto')
const attachments = ref<Attachment[]>([])
const attachmentErrors = ref<Array<{ name: string; code: string }>>([])
const input = ref('')
const messages = ref<ChatMessage[]>([])
const modelPicker = useLayerModel()
const { selection, notice: modelNotice, saveError: saveWarning } = modelPicker
const busy = ref(false)
const saving = ref(false)
const draft = ref<Preview | null>(null)
const sourceDraft = ref<SourceDraft | null>(null)
const collectorDraft = ref<CollectorPreview | null>(null)
const collectorFlow = ref<CollectorFlowState>(createCollectorFlowState())
const lastDraftId = ref('')
const lastDraftPreview = ref<Preview | null>(null)
const picker = ref<'' | 'source' | 'model'>('')
const pageAlert = ref<AlertState | null>(null)
const previewDialog = ref<PreviewDialogState | null>(null)
const saveDialogOpen = ref(false)
const saveError = ref<{ code: string; fallback?: string } | null>(null)
const skillOpen = ref(false)
const resetOpen = ref(false)
const dragActive = ref(false)
const pickerStyle = ref<Record<string, string>>({})

const fileInput = ref<HTMLInputElement | null>(null)
const promptEl = ref<HTMLTextAreaElement | null>(null)
let composing = false
const threadEl = ref<HTMLElement | null>(null)
const sourceTrigger = ref<HTMLButtonElement | null>(null)
const sourcePanel = ref<HTMLElement | null>(null)
const modalBox = ref<HTMLElement | null>(null)

let nextId = 1
let pageToken = 0
let formEpoch = 0
let disposed = false
let lastFocus: HTMLElement | null = null
let activeInflight: { commandId: string; payload: GeneratePayload; choice: ModelChoice; cancelled: boolean } | null = null

function uuid(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, ch => {
    const value = Math.floor(Math.random() * 16)
    return (ch === 'x' ? value : (value & 0x3) | 0x8).toString(16)
  })
}

function errorCode(error: unknown, fallback = 'INVALID_REQUEST'): string {
  if (error && typeof error === 'object' && typeof (error as { code?: unknown }).code === 'string') {
    return (error as { code: string }).code
  }
  return fallback
}
function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : typeof error === 'string' ? error : ''
}
function pairText(code: string, fallback?: string): string {
  const pair = codePair(code)
  if (pair) return t(...pair)
  return fallback && fallback !== code ? fallback : code
}
function collectorPairText(code: string): string {
  return t(...collectorErrorPair(code))
}
function applyCollectorFlow(next: CollectorFlowState) {
  collectorFlow.value = next
  collectorDraft.value = next.draft
}
function collectorSaveResult(error: unknown): CollectorSaveResult {
  if (error instanceof CommandNotice) {
    return error.kind === 'unknown'
      ? { kind: 'error', code: 'PRODUCTION_UNKNOWN' }
      : { kind: 'error', code: 'CANCELLED_NO_SUBMIT' }
  }
  const code = errorCode(error, 'INVALID_RESPONSE')
  return { kind: 'error', code }
}
function alertText(alert: AlertState): string {
  const base = pairText(alert.code, alert.fallback)
  const status = alert.kind === 'unknown' && alert.status
    ? ' ' + t('（HTTP ' + alert.status + '）', '(HTTP ' + alert.status + ')')
    : ''
  return `${base}${status} · ${alert.code}`
}
const fatalText = computed(() => {
  const item = fatal.value
  if (!item) return ''
  if (item.pair) return t(...item.pair)
  const code = item.code ?? 'PRODUCTION_UNAVAILABLE'
  return `${pairText(code, item.fallback)} · ${code}`
})
const artifactCountLabel = computed(() => {
  const count = context.value?.files.length ?? 0
  return t(count + ' 个产物', count === 1 ? '1 artifact' : count + ' artifacts')
})
const originalScriptMode = computed<'reconstruction' | 'saved'>(() =>
  release.value === meta.value?.base ? 'reconstruction' : 'saved')

const options = computed<ModelOption[]>(() => meta.value
  ? buildModelOptions(meta.value, rawChannels.value, meta.value.calls_enabled)
  : [])
const sourceOptions = computed(() => mode.value === 'new' ? SOURCE_KEYS : SOURCE_KEYS.filter(key => key !== 'auto'))
const scope = computed(() => disclosureData({
  source: source.value,
  attachments: attachments.value,
  contextPreview: source.value === 'current' ? context.value : null,
  priorPreview: lastDraftPreview.value,
}))
const contextLabel = computed(() => context.value ? releaseLabel(context.value) : '')
const draftBaseline = computed(() => {
  const parent = draft.value?.parent
  if (!parent) return ''
  return context.value?.release_sha256 === parent ? contextLabel.value : shortSha(parent)
})
const sourceDisplay = computed(() => {
  if (source.value === 'current' && contextLabel.value) return contextLabel.value
  return t(...sourcePair(source.value))
})
const placeholder = computed(() => messages.value.length
  ? t('继续描述需要调整的地方…', 'Describe the next adjustment…')
  : mode.value === 'edit'
    ? t('描述想修改的数据、生产脚本或产物…', 'Describe changes to the data, production script or artifacts…')
    : source.value === 'auto'
      ? t('例如，用 yfinance 创建 QQQ 最近 10 个交易日的日线数据源…', 'Use yfinance for QQQ over the last 10 trading sessions…')
      : t('描述你需要的行情，例如证券范围、交易日和字段规则…', 'Describe the market data you need, including symbols, sessions and field rules…'))
const suggestions = computed<SuggestionItem[]>(() => suggestionDefinitions(mode.value).map(item => ({
  id: item.id,
  label: t(...item.label),
  prompt: t(...item.prompt),
  source: item.source,
})))
const canSend = computed(() => !busy.value && !saving.value && input.value.trim().length > 0)
const pageTitle = computed(() => mode.value === 'edit' ? t('AI 修改', 'AI edit') : t('新建行情数据', 'New market data'))
const allChecksPassed = computed(() => draft.value ? previewAllChecksPassed(draft.value) : false)
const canSave = computed(() =>
  ((allChecksPassed.value || !!sourceDraft.value || collectorSaveAllowed(collectorFlow.value)) && !busy.value && !saving.value))
const activeModal = computed(() =>
  previewDialog.value ? 'preview' : saveDialogOpen.value ? 'save'
    : skillOpen.value ? 'skill' : resetOpen.value ? 'reset' : null)
const modalPreview = computed<Preview | null>(() => {
  if (!previewDialog.value) return null
  return previewDialog.value.kind === 'draft' ? draft.value : context.value
})
const modalTitle = computed(() => {
  if (previewDialog.value) {
    const item = modalPreview.value
    if (!item) return ''
    const prefix = previewDialog.value.kind === 'draft' ? t('草稿', 'Draft') : t('原始版本', 'Original version')
    return `${prefix} · ${item.name} · ${item.version}`
  }
  if (saveDialogOpen.value) {
    return (sourceDraft.value || collectorDraft.value) ? t('保存数据源', 'Save data source') : t('保存为新版本', 'Save as new version')
  }
  if (skillOpen.value) return t('数据生成 Skill', 'Data generation skill')
  if (resetOpen.value) return t('重新开始对话？', 'Restart conversation?')
  return ''
})

function sourceText(key: SourceKey): string {
  if (key === 'current' && contextLabel.value) return contextLabel.value
  return t(...sourcePair(key))
}
function sourceOptionLabel(key: SourceKey): string {
  return sourceText(key)
}
function sourceOptionDescription(key: SourceKey): string {
  if (key === 'current' && mode.value === 'edit') {
    return t('本次修改的原版本，保持只读', 'The original version being edited stays read-only')
  }
  return t(...sourceDescriptionPair(key))
}
function modelLabel(choice: ModelChoice): string {
  const channel = choice.local ? t(...localChannelPair()) : selectedOptionFor(choice)?.channelName || choice.provider
  return `${channel} · ${modelDisplayLabel(choice.model, t)}`
}
function answerText(message: AssistantMessage): string {
  if (message.status === 'stopped') {
    return t('已停止生成。输入已保留，可以编辑后再发送。', 'Generation stopped. Your input is kept for editing.')
  }
  if (message.status === 'error') {
    const code = message.errorCode ?? 'INVALID_REQUEST'
    return `${pairText(code, message.errorFallback)} · ${code}`
  }
  const raw = (message.answer ?? '').trim()
  if (message.status === 'source_ready') return message.draftCurrent
    ? t('已生成采集方案。请核对标的和时间范围，保存后可下载脚本。', 'Review the symbol and date window. Save the source to download its script.')
    : t('此采集方案已失效。', 'This collection plan is no longer current.')
  if (message.status === 'collector_ready') return message.draftCurrent
    ? t('已生成采集脚本草稿。请核对来源、脚本和依赖，保存后写入 production/collectors/<id>/collect.py，由你在本机终端运行 factorlab collect。', 'Review the source, script and dependencies. After saving, the script is placed at production/collectors/<id>/collect.py and you run factorlab collect in your local terminal.')
    : t('此采集脚本草稿已失效。', 'This collector draft is no longer current.')
  if (message.status === 'ready') {
    const preview = message.draft
    if (!preview) return raw && raw !== 'PRODUCTION_READY' ? raw : ''
    if (!previewAllChecksPassed(preview)) {
      return t('草稿缺少必要的校验结果。请查看校验项，调整需求后重新生成。', 'Required checks are missing. Review the checks, adjust your request and generate a new draft.')
    }
    let text: string
    if (preview.previous) {
      const relation = context.value ? `${context.value.version} → ${preview.version}` : preview.version
      text = t(
        `已生成 ${preview.name}（${relation}）：交易日 ${preview.previous.days} → ${preview.days}，行情行数 ${preview.previous.rows} → ${preview.rows}。原版本保持不变，可预览草稿或保存为新版本。`,
        `Generated ${preview.name} (${relation}): sessions ${preview.previous.days} → ${preview.days}, market rows ${preview.previous.rows} → ${preview.rows}. The original version stays unchanged; preview the draft or save it as a new version.`,
      )
    } else {
      text = t(
        `已生成 ${preview.name} ${preview.version}：${preview.days} 个交易日、${preview.symbols} 个标的、${preview.rows} 行行情。可预览草稿或保存为新版本。`,
        `Generated ${preview.name} ${preview.version}: ${preview.days} sessions, ${preview.symbols} symbols and ${preview.rows} market rows. Preview the draft or save it as a new version.`,
      )
    }
    if (raw && raw !== 'PRODUCTION_READY' && !answerPair(raw)) return `${text} ${raw}`
    return text
  }
  if (message.status === 'clarify') {
    if (!raw || raw === 'PRODUCTION_READY') {
      return t('需要补充更多信息，请说明交易日、证券范围或字段规则。', 'Please provide more details, such as sessions, symbols or field rules.')
    }
    const pair = answerPair(raw)
    if (pair) {
      const localized = t(...pair)
      if (!/通过|Passed/i.test(localized)) return localized
      return t('需要补充更多信息，请说明交易日、证券范围或字段规则。', 'Please provide more details, such as sessions, symbols or field rules.')
    }
    return raw
  }
  const pair = answerPair(raw)
  if (raw && raw !== 'PRODUCTION_READY' && !pair) return raw
  return t('已取消本次生成。', 'This generation was cancelled.')
}
function warningItems(preview: Preview | null | undefined) {
  if (!preview) return []
  return previewWarningCodes(preview).map(code => ({ code, text: t(...warningPair(code)) }))
}
function summaryMetrics(preview: Preview) {
  return [
    { key: 'days', label: t('交易日', 'Sessions'), value: preview.days, previous: preview.previous?.days ?? null },
    { key: 'symbols', label: t('标的', 'Symbols'), value: preview.symbols, previous: preview.previous?.symbols ?? null },
    { key: 'rows', label: t('行情行数', 'Market rows'), value: preview.rows, previous: preview.previous?.rows ?? null },
  ]
}
function summaryVersion(preview: Preview): string {
  if (preview.previous && context.value) return `${context.value.version} → ${preview.version}`
  return preview.version
}

// ---------------------------------------------------------------------------
// Loading and route validation

function clearModals() {
  previewDialog.value = null
  saveDialogOpen.value = false
  saveError.value = null
  skillOpen.value = false
  resetOpen.value = false
}
function resetState() {
  composing = false
  sourceDraft.value = null
  applyCollectorFlow(createCollectorFlowState())
  busy.value = false
  activeInflight = null
  saving.value = false
  source.value = 'auto'
  attachments.value = []
  attachmentErrors.value = []
  input.value = ''
  messages.value = []
  draft.value = null
  applyCollectorFlow(createCollectorFlowState())
  lastDraftId.value = ''
  lastDraftPreview.value = null
  picker.value = ''
  pageAlert.value = null
  selection.value = null
  clearModals()
}
async function initialize() {
  const token = ++pageToken
  formEpoch++
  pickerStyle.value = {}
  loading.value = true
  fatal.value = null
  meta.value = null
  context.value = null
  rawChannels.value = []
  channelsFailed.value = false
  resetState()
  const [metaResult, channelResult, saved] = await Promise.allSettled([
    get<unknown>('/api/studio/production'),
    get<unknown>('/api/studio/channels'),
    modelPicker.begin('L1'),
  ])
  if (token !== pageToken || disposed) return
  if (metaResult.status === 'rejected') {
    loading.value = false
    fatal.value = { code: errorCode(metaResult.reason, 'PRODUCTION_UNAVAILABLE'), fallback: errorMessage(metaResult.reason) }
    return
  }
  let parsed: ProductionMeta
  try {
    parsed = parseProductionMeta(metaResult.value)
  } catch {
    loading.value = false
    fatal.value = { code: 'PRODUCTION_UNAVAILABLE' }
    return
  }
  const resolved = resolveProduceRoute(route.query.mode, route.query.release, parsed)
  if (resolved.error) {
    loading.value = false
    fatal.value = resolved.error === 'unknown'
      ? { pair: RELEASE_UNAVAILABLE_PAIR }
      : { pair: ['链接缺少有效的模式或行情版本，请从数据中心重新进入。', 'The link is missing a valid mode or market data release. Re-enter from Data center.'] }
    return
  }
  if (route.query.release !== undefined) {
    try {
      const preview = await readContext(resolved.release)
      if (token !== pageToken || disposed) return
      if (!preview) {
        loading.value = false
        fatal.value = { code: 'INVALID_RESPONSE' }
        return
      }
      context.value = preview
    } catch (error) {
      if (token !== pageToken || disposed) return
      loading.value = false
      const code = errorCode(error, 'PRODUCTION_UNKNOWN')
      fatal.value = code === 'PRODUCTION_UNKNOWN'
        ? { pair: RELEASE_UNAVAILABLE_PAIR }
        : { code, fallback: errorMessage(error) }
      return
    }
  }
  meta.value = parsed
  mode.value = resolved.mode as RunMode
  release.value = resolved.release
  if (channelResult.status === 'fulfilled') rawChannels.value = channelResult.value
  else {
    rawChannels.value = []
    channelsFailed.value = true
  }
  source.value = mode.value === 'edit' ? 'current' : 'auto'
  modelPicker.open(saved, options.value)
  loading.value = false
  await nextTick()
  promptEl.value?.focus({ preventScroll: true })
}

async function refreshProductionMeta() {
  const token = pageToken
  try {
    const parsed = parseProductionMeta(await get<unknown>('/api/studio/production'))
    if (disposed || token !== pageToken) return
    const previous = meta.value
    meta.value = parsed
    if (previous && parsed.revision !== previous.revision) {
      invalidateDraft(true)
      clearModals()
    }
    modelPicker.recheck(options.value)
  } catch {
    // Keep the current metadata; the failed action already reported the error.
  }
}

onMounted(() => {
  void initialize()
  document.addEventListener('keydown', onDocumentKeydown)
  window.addEventListener('resize', positionPicker)
})
onBeforeUnmount(() => {
  disposed = true
  pageToken++
  formEpoch++
  applyCollectorFlow(invalidateCollectorFlow(collectorFlow.value, source.value))
  if (activeInflight) activeInflight.cancelled = true
  activeInflight = null
  document.removeEventListener('keydown', onDocumentKeydown)
  window.removeEventListener('resize', positionPicker)
})
watch(() => [route.path, route.query.mode, route.query.release] as const, (next, previous) => {
  if (route.path !== '/data/produce') return
  if (previous && next[0] === previous[0] && next[1] === previous[1] && next[2] === previous[2]) return
  void initialize()
})

// ---------------------------------------------------------------------------
// Form changes, draft invalidation and pickers

function invalidateDraft(clearPrior = false) {
  draft.value = null
  sourceDraft.value = null
  applyCollectorFlow(invalidateCollectorFlow(collectorFlow.value, source.value))
  for (const message of messages.value) {
    if (message.kind === 'assistant' && message.draftCurrent) message.draftCurrent = false
  }
  saveDialogOpen.value = false
  saveError.value = null
  previewDialog.value = null
  if (clearPrior) {
    lastDraftId.value = ''
    lastDraftPreview.value = null
  }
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
async function readContext(pin: string) {
  const preview = parsePreview(await get<unknown>('/api/studio/production/' + encodeURIComponent(pin)))
  return preview?.release_sha256 === pin ? preview : null
}
async function loadCurrent() {
  const epoch = ++formEpoch
  const initialInput = input.value
  const preview = await readContext(release.value).catch(() => null)
  if (disposed || busy.value || saving.value || epoch !== formEpoch || input.value !== initialInput) return false
  if (!preview) {
    pageAlert.value = { kind: 'error', code: 'SOURCE_UNAVAILABLE' }
    return false
  }
  if (pageAlert.value?.code === 'SOURCE_UNAVAILABLE') pageAlert.value = null
  context.value = preview
  return true
}
async function chooseSource(next: SourceKey) {
  if (busy.value || saving.value) return
  picker.value = ''
  if (next === 'current' && !context.value && !await loadCurrent()) return
  if (next === source.value) {
    focusPrompt()
    return
  }
  formEpoch++
  source.value = next
  attachments.value = []
  attachmentErrors.value = []
  pickerStyle.value = {}
  invalidateDraft(true)
  focusPrompt()
}
async function applySuggestion(item: SuggestionItem) {
  if (busy.value || saving.value) return
  if (item.source === 'current' && !context.value && !await loadCurrent()) return
  const changedInputs = source.value !== item.source || attachments.value.length > 0
  input.value = item.prompt
  if (changedInputs) {
    formEpoch++
    source.value = item.source
    attachments.value = []
    attachmentErrors.value = []
    invalidateDraft(true)
  }
  pickerStyle.value = {}
  picker.value = ''
  focusPrompt()
}
function setModelOpen(open: boolean) {
  if (open || picker.value === 'model') picker.value = open ? 'model' : ''
}
function positionPicker() {
  if (picker.value !== 'source' || typeof window === 'undefined') return
  const trigger = sourceTrigger.value
  if (!trigger) return
  const rect = trigger.getBoundingClientRect()
  const viewportW = window.innerWidth || 1024
  const viewportH = window.innerHeight || 768
  const margin = 10
  const gap = 6
  const width = Math.min(330, viewportW - margin * 2)
  const left = Math.max(margin, Math.min(rect.left, viewportW - width - margin))
  const panel = sourcePanel.value
  const natural = Math.min(310, Math.max(140, panel?.scrollHeight || 260))
  const roomBelow = viewportH - rect.bottom - gap - margin
  const roomAbove = rect.top - gap - margin
  const openUp = roomBelow < natural && roomAbove > roomBelow
  const maxHeight = Math.max(120, Math.min(310, openUp ? roomAbove : roomBelow))
  const top = openUp
    ? Math.max(margin, rect.top - gap - maxHeight)
    : Math.min(viewportH - margin - maxHeight, rect.bottom + gap)
  pickerStyle.value = {
    position: 'fixed',
    left: `${Math.round(left)}px`,
    top: `${Math.max(margin, Math.round(top))}px`,
    width: `${Math.round(width)}px`,
    maxHeight: `${Math.round(maxHeight)}px`,
  }
}
function toggleSource() {
  if (busy.value || saving.value) return
  picker.value = picker.value === 'source' ? '' : 'source'
  if (!picker.value) {
    pickerStyle.value = {}
    return
  }
  void nextTick(() => {
    positionPicker()
    const panel = sourcePanel.value
    const target = panel?.querySelector<HTMLElement>('.pick.selected') ?? panel?.querySelector<HTMLElement>('.pick:not([disabled])')
    target?.focus({ preventScroll: true })
  })
}
watch(input, () => {
  if (draft.value || sourceDraft.value || collectorDraft.value) invalidateDraft(false)
})

function readFileBytes(file: File): Promise<Uint8Array> {
  if (typeof file.arrayBuffer === 'function') {
    return file.arrayBuffer().then(buffer => new Uint8Array(buffer))
  }
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(new Uint8Array(reader.result as ArrayBuffer))
    reader.onerror = () => reject(reader.error)
    reader.readAsArrayBuffer(file)
  })
}
function decodeUtf8(bytes: Uint8Array): string {
  return new TextDecoder('utf-8', { fatal: true }).decode(bytes)
}

async function onFilesChosen(event: Event) {
  const element = event.target as HTMLInputElement
  const files = Array.from(element.files ?? [])
  try {
    await attachFiles(files)
  } finally {
    try { element.value = '' } catch { /* file inputs may be read-only in some engines */ }
  }
}
async function attachFiles(files: File[]) {
  if (busy.value || saving.value || !files.length) return
  const epoch = formEpoch
  const candidates: Array<{ name: string; content: string; bytes: number; invalidUtf8: boolean; readError: boolean }> = []
  for (const file of files) {
    const lower = file.name.toLowerCase()
    const isCsv = lower.endsWith('.csv')
    const isNote = lower.endsWith('.txt') || lower.endsWith('.md')
    const withinLimit = (isCsv && file.size <= ATTACHMENT_LIMITS.maxCsvBytes) ||
      (isNote && file.size <= ATTACHMENT_LIMITS.maxNoteBytes)
    let content = ''
    let invalidUtf8 = false
    let readError = false
    if (withinLimit) {
      try {
        const bytes = await readFileBytes(file)
        try { content = decodeUtf8(bytes) } catch { invalidUtf8 = true }
      } catch {
        readError = true
      }
    }
    candidates.push({ name: file.name, content, bytes: file.size, invalidUtf8, readError })
  }
  if (disposed || busy.value || saving.value || epoch !== formEpoch) return
  const result = validateAttachmentBatch(attachments.value, candidates)
  attachmentErrors.value = result.errors
  if (!result.accepted.length) return
  if (source.value !== 'csv') {
    source.value = 'csv'
    attachments.value = [...result.accepted]
  } else {
    attachments.value = [...attachments.value, ...result.accepted]
  }
  picker.value = ''
  pickerStyle.value = {}
  invalidateDraft(true)
  await nextTick()
  promptEl.value?.focus({ preventScroll: true })
}

function onDragOver() {
  if (!busy.value && !saving.value) dragActive.value = true
}
function onDragLeave() {
  dragActive.value = false
}
function onDropFiles(event: DragEvent) {
  dragActive.value = false
  if (busy.value || saving.value) return
  const files = Array.from(event.dataTransfer?.files ?? [])
  if (files.length) void attachFiles(files)
}
function removeAttachment(index: number) {
  if (busy.value || saving.value) return
  formEpoch++
  attachments.value = attachments.value.filter((_, i) => i !== index)
  attachmentErrors.value = []
  if (source.value === 'csv' && attachments.value.length === 0) {
    source.value = mode.value === 'edit' ? 'current' : 'auto'
  }
  invalidateDraft(true)
}

// ---------------------------------------------------------------------------
// Only the explicit send gesture authorizes this payload.

function currentPayload(choice: ModelChoice): GeneratePayload | null {
  if (!meta.value) return null
  return buildGeneratePayload({
    meta: meta.value,
    revision: meta.value.revision,
    mode: mode.value,
    release: source.value === 'auto' ? '' : release.value,
    source: source.value,
    message: input.value,
    attachments: attachments.value,
    choice,
    prior: lastDraftId.value,
    confirmCalls: !choice.local,
  })
}
function restoreInput(text: string) {
  if (input.value === '') input.value = text
}
function selectedOptionFor(choice: ModelChoice): ModelOption | null {
  return options.value.find(item => item.provider === choice.provider && item.model === choice.model) ?? null
}
async function send() {
  if (busy.value || saving.value) return
  if (!validateMessage(input.value)) return
  const choice = selection.value
  if (!choice) {
    pageAlert.value = { kind: 'error', ...modelPicker.missingChoice() }
    return
  }
  if (!choice.local && !meta.value?.calls_enabled) {
    pageAlert.value = { kind: 'error', code: 'MODEL_CALLS_DISABLED' }
    return
  }
  if (!choice.local) {
    const option = selectedOptionFor(choice)
    if (!option || !option.available) {
      pageAlert.value = { kind: 'error', code: option?.issue === 'calls_disabled' ? 'MODEL_CALLS_DISABLED' : 'MODEL_UNAVAILABLE' }
      return
    }
  }
  const payload = currentPayload(choice)
  if (!payload) return
  if (!commandFits(payload, 'generate')) {
    pageAlert.value = { kind: 'error', code: 'TOO_LARGE' }
    return
  }
  picker.value = ''
  void dispatchGenerate(payload, { ...choice }, source.value, payload.message, payload.files.length, uuid())
}
async function dispatchGenerate(
  payload: GeneratePayload,
  choice: ModelChoice,
  sourceKey: SourceKey,
  text: string,
  attachmentCount: number,
  commandId: string,
) {
  invalidateDraft(false)
  applyCollectorFlow(beginCollectorGenerate(collectorFlow.value))
  pageAlert.value = null
  input.value = ''
  busy.value = true
  picker.value = ''
  const userMessage: UserMessage = { id: nextId++, kind: 'user', source: sourceKey, attachmentCount, text, model: { ...choice } }
  const assistantMessage: AssistantMessage = { id: nextId++, kind: 'assistant', status: 'working', model: { ...choice } }
  messages.value.push(userMessage, assistantMessage)
  scrollThreadToBottom()
  const inflight = { commandId, payload, choice: { ...choice }, cancelled: false }
  activeInflight = inflight
  try {
    const raw = await command<unknown>('production', 'generate', payload, commandId, used => {
      if (activeInflight === inflight) inflight.commandId = used
    })
    if (disposed || inflight.cancelled || activeInflight !== inflight) return
    activeInflight = null
    busy.value = false
    const target = messages.value.find(item => item.kind === 'assistant' && item.id === assistantMessage.id) as AssistantMessage | undefined
    const generation = collectorFlow.value.generation
    const resolved = resolveCollectorGenerate(collectorFlow.value, raw, sourceKey, generation)
    if (resolved.result === 'stale') return
    if (resolved.result === 'applied') {
      applyCollectorFlow(resolved.state)
      if (target) {
        target.status = 'collector_ready'
        target.collector = resolved.state.draft ?? undefined
        target.draftCurrent = true
      }
      scrollThreadToBottom()
      return
    }
    if (resolved.result === 'error') {
      applyCollectorFlow(resolved.state)
      if (target) { target.status = 'error'; target.errorCode = resolved.state.errorCode ?? 'INVALID_RESPONSE' }
      restoreInput(payload.message)
      scrollThreadToBottom()
      return
    }
    const result = parseGenerateResult(raw)
    if (!result || (result.status === 'source_ready' && sourceKey !== 'auto')) {
      if (target) { target.status = 'error'; target.errorCode = 'INVALID_RESPONSE' }
      restoreInput(payload.message)
      scrollThreadToBottom()
      return
    }
    if (result.status === 'source_ready' && result.sourceDraft) {
      invalidateDraft(true)
      sourceDraft.value = result.sourceDraft
      if (target) {
        target.status = 'source_ready'
        target.plan = result.sourceDraft
        target.draftCurrent = true
      }
      scrollThreadToBottom()
      return
    }
    if (result.status === 'ready' && result.preview) {
      if (target) {
        target.status = 'ready'
        target.answer = result.answer
        target.draft = result.preview
        target.draftCurrent = true
      }
      draft.value = result.preview
      lastDraftId.value = allChecksPassed.value ? result.preview.draft_id : ''
      lastDraftPreview.value = allChecksPassed.value ? result.preview : null
      scrollThreadToBottom()
      return
    }
    if (result.status === 'clarify') {
      if (target) { target.status = 'clarify'; target.answer = result.answer }
      invalidateDraft(false)
      scrollThreadToBottom()
      return
    }
    if (target) { target.status = 'cancelled'; target.answer = result.answer }
    invalidateDraft(false)
    restoreInput(payload.message)
    scrollThreadToBottom()
  } catch (error) {
    if (disposed || inflight.cancelled || activeInflight !== inflight) return
    activeInflight = null
    busy.value = false
    const target = messages.value.find(item => item.kind === 'assistant' && item.id === assistantMessage.id) as AssistantMessage | undefined
    if (error instanceof CommandNotice) {
      if (error.kind === 'unknown') {
        if (target) { target.status = 'error'; target.errorCode = 'PRODUCTION_UNKNOWN'; target.errorFallback = error.message }
        pageAlert.value = { kind: 'unknown', code: 'PRODUCTION_UNKNOWN', status: error.status }
      } else if (target) {
        target.status = 'error'
        target.errorCode = 'CANCELLED_NO_SUBMIT'
        target.errorFallback = error.message
      }
      restoreInput(payload.message)
      scrollThreadToBottom()
      return
    }
    const rawCode = errorCode(error)
    const code = sourceKey === 'auto' && !codePair(rawCode) ? collectorErrorCode(error) : rawCode
    const fallback = sourceKey === 'auto' ? collectorPairText(code) : errorMessage(error)
    if (target) { target.status = 'error'; target.errorCode = code; target.errorFallback = fallback }
    restoreInput(payload.message)
    if (code === 'PRODUCTION_UNKNOWN') {
      pageAlert.value = { kind: 'unknown', code: 'PRODUCTION_UNKNOWN' }
    } else if (code === 'STALE_REVISION') {
      invalidateDraft(true)
      clearModals()
      void refreshProductionMeta()
    }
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
  void registerCancel(inflight.commandId)
}
async function registerCancel(target: string) {
  if (!meta.value) return
  try {
    await command('production', 'cancel', { run_id: meta.value.run_id, target }, uuid())
  } catch (error) {
    if (disposed) return
    if (error instanceof CommandNotice) {
      if (error.kind === 'unknown') pageAlert.value = { kind: 'unknown', code: 'PRODUCTION_UNKNOWN', status: error.status }
      return
    }
    const code = errorCode(error, 'PRODUCTION_UNAVAILABLE')
    if (code === 'PRODUCTION_UNKNOWN') {
      pageAlert.value = { kind: 'unknown', code: 'PRODUCTION_UNKNOWN' }
      return
    }
    pageAlert.value = { kind: 'error', code, fallback: errorMessage(error) }
  }
}

// ---------------------------------------------------------------------------
// Preview, save and reset

function openDraftPreview(tab: PreviewTab = 'rows') {
  if (!draft.value) return
  picker.value = ''
  previewDialog.value = { kind: 'draft', tab }
}
function openOriginal(tab: PreviewTab) {
  if (!context.value) return
  picker.value = ''
  previewDialog.value = { kind: 'origin', tab }
}
function openSaveDialog() {
  if (!canSave.value) return
  saveError.value = null
  previewDialog.value = null
  saveDialogOpen.value = true
}
async function confirmSaveCollector(collector: CollectorPreview) {
  if (!canSave.value || !saveDialogOpen.value || !meta.value) return
  if (!collectorFlow.value.draft || collectorFlow.value.draft.pin !== collector.pin) return
  const started = beginCollectorSave(collectorFlow.value, meta.value.run_id)
  if (!started.request) return
  applyCollectorFlow(started.state)
  const epoch = pageToken
  saving.value = true
  saveError.value = null
  try {
    const summary = await saveCollector(asStrictPayload(started.request.payload), uuid())
    if (disposed || epoch !== pageToken || started.request.generation !== collectorFlow.value.saveGeneration) return
    const resolved = resolveCollectorSave(collectorFlow.value, started.request.generation, { kind: 'success', pin: summary.pin })
    applyCollectorFlow(resolved)
    if (resolved.status !== 'saved' || !resolved.savedPin) {
      saveDialogOpen.value = false
      pageAlert.value = { kind: 'error', code: 'INVALID_RESPONSE' }
      return
    }
    const route = saveRouteFor('collector', resolved.savedPin)
    if (!route) {
      saveDialogOpen.value = false
      pageAlert.value = { kind: 'error', code: 'INVALID_RESPONSE' }
      return
    }
    saveDialogOpen.value = false
    void queryClient.invalidateQueries({ queryKey: ['production'] })
    await router.push(route)
  } catch (error) {
    if (disposed || epoch !== pageToken || started.request.generation !== collectorFlow.value.saveGeneration) return
    if (error instanceof CommandNotice && error.kind === 'unknown') {
      const resolved = resolveCollectorSave(collectorFlow.value, started.request.generation, { kind: 'error', code: 'PRODUCTION_UNKNOWN' })
      applyCollectorFlow(resolved)
      saveDialogOpen.value = false
      pageAlert.value = { kind: 'unknown', code: 'PRODUCTION_UNKNOWN', status: error.status }
      return
    }
    const resolved = resolveCollectorSave(collectorFlow.value, started.request.generation, collectorSaveResult(error))
    const code = resolved.errorCode ?? 'INVALID_RESPONSE'
    if (resolved.draft) {
      applyCollectorFlow(resolved)
      saveError.value = { code }
      return
    }
    saveDialogOpen.value = false
    invalidateDraft(true)
    pageAlert.value = { kind: 'error', code, fallback: collectorPairText(code) }
    if (code === 'STALE_REVISION') void refreshProductionMeta()
  } finally {
    saving.value = false
  }
}
function asStrictPayload(payload: { run_id: string; draft_id: string; revision: number; pin: string }) {
  return { run_id: payload.run_id, draft_id: payload.draft_id, revision: payload.revision, pin: payload.pin }
}
async function confirmSave() {
  const collector = collectorDraft.value
  if (collector) {
    await confirmSaveCollector(collector)
    return
  }
  const plan = sourceDraft.value
  const candidate = plan ?? draft.value
  if (!canSave.value || !saveDialogOpen.value || !meta.value || !candidate) return
  const epoch = pageToken
  saving.value = true
  saveError.value = null
  const payload = {
    run_id: meta.value.run_id,
    revision: meta.value.revision,
    draft_id: candidate.draft_id,
    digest: candidate.digest,
    confirm: true as const,
  }
  try {
    const raw = await command<unknown>('production', plan ? 'save_source' : 'save', payload, uuid())
    if (disposed || epoch !== pageToken) return
    if (plan) {
      const id = savedSourceId(raw, plan.source_id)
      if (!id) {
        saveError.value = { code: 'INVALID_RESPONSE' }
        return
      }
      saveDialogOpen.value = false
      void queryClient.invalidateQueries({ queryKey: ['production'] })
      await router.push({ path: '/data', query: { source: id } })
      return
    }
    const result = parseSaveResult(raw)
    if (!result) {
      saveError.value = { code: 'INVALID_RESPONSE' }
      return
    }
    saveDialogOpen.value = false
    void queryClient.invalidateQueries({ queryKey: ['artifacts'] })
    void queryClient.invalidateQueries({ queryKey: ['production'] })
    await router.push({ path: '/data', query: { release: result.release.release_sha256 } })
  } catch (error) {
    if (disposed || epoch !== pageToken) return
    if (error instanceof CommandNotice) {
      if (error.kind === 'unknown') {
        saveDialogOpen.value = false
        pageAlert.value = { kind: 'unknown', code: 'PRODUCTION_UNKNOWN', status: error.status }
      } else {
        saveError.value = { code: 'CANCELLED_NO_SUBMIT' }
      }
      return
    }
    const code = plan ? collectorErrorCode(error) : errorCode(error, 'INVALID_REQUEST')
    const fallback = plan ? collectorPairText(code) : errorMessage(error)
    if (code === 'PRODUCTION_UNKNOWN') {
      saveDialogOpen.value = false
      pageAlert.value = { kind: 'unknown', code: 'PRODUCTION_UNKNOWN' }
    } else if (isCollectorDraftInvalidatingError(code)) {
      saveDialogOpen.value = false
      invalidateDraft(true)
      pageAlert.value = { kind: 'error', code, fallback }
      if (code === 'STALE_REVISION') void refreshProductionMeta()
    } else {
      saveError.value = { code, fallback }
    }
  } finally {
    saving.value = false
  }
}
function resetConversation() {
  formEpoch++
  pickerStyle.value = {}
  if (activeInflight) activeInflight.cancelled = true
  activeInflight = null
  busy.value = false
  saving.value = false
  source.value = mode.value === 'edit' ? 'current' : 'auto'
  attachments.value = []
  attachmentErrors.value = []
  input.value = ''
  messages.value = []
  draft.value = null
  lastDraftId.value = ''
  lastDraftPreview.value = null
  picker.value = ''
  pageAlert.value = null
  previewDialog.value = null
  saveDialogOpen.value = false
  saveError.value = null
  skillOpen.value = false
  resetOpen.value = false
  modelPicker.restore(options.value)
  focusPrompt()
}
function confirmReset() {
  sourceDraft.value = null
  applyCollectorFlow(createCollectorFlowState())
  composing = false
  resetConversation()
}
function goBack() {
  picker.value = ''
  if (activeInflight) activeInflight.cancelled = true
  activeInflight = null
  busy.value = false
  clearModals()
  const query = !fatal.value && release.value ? { release: release.value } : {}
  void router.push({ path: '/data', query })
}

// ---------------------------------------------------------------------------
// Modal focus and keyboard handling

function modalFocusable(): HTMLElement[] {
  return Array.from(modalBox.value?.querySelectorAll<HTMLElement>(
    'button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),[tabindex="0"]',
  ) ?? [])
}
function focusModal() {
  void nextTick(() => {
    const box = modalBox.value
    if (!box) return
    const first = box.querySelector<HTMLElement>('[data-modal-autofocus]') ?? modalFocusable()[0] ?? box
    first.focus({ preventScroll: true })
  })
}
watch(activeModal, (open, previous) => {
  if (open && open !== previous) {
    picker.value = ''
    pickerStyle.value = {}
    if (previous === null) {
      lastFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    }
    focusModal()
  } else if (!open && previous) {
    const target = lastFocus
    lastFocus = null
    void nextTick(() => { if (target?.isConnected) target.focus({ preventScroll: true }) })
  }
})
function closeModal() {
  if (activeModal.value === 'save' && saving.value) return
  clearModals()
}
function trapModalFocus(event: KeyboardEvent) {
  if (event.key !== 'Tab') return
  const list = modalFocusable()
  if (!list.length) return
  const first = list[0]
  const last = list[list.length - 1]
  const active = document.activeElement as HTMLElement | null
  if (event.shiftKey && (active === first || !modalBox.value?.contains(active))) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && (active === last || !modalBox.value?.contains(active))) {
    event.preventDefault()
    first.focus()
  }
}
function onDocumentKeydown(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229) return
  if (event.key === 'Escape') {
    if (activeModal.value) {
      event.preventDefault()
      closeModal()
    } else if (picker.value === 'source') {
      event.preventDefault()
      picker.value = ''
      pickerStyle.value = {}
      void nextTick(() => sourceTrigger.value?.focus({ preventScroll: true }))
    }
  }
}
function onPromptKeydown(event: KeyboardEvent) {
  if (composing || event.isComposing || event.keyCode === 229 || event.repeat) return
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    void send()
  }
}
</script>

<template>
  <div class="production-page">
    <div class="produce-head">
      <div class="row">
        <button type="button" class="icon-btn back-btn" :aria-label="t('返回数据中心','Back to data center')"
          :title="t('返回数据中心','Back to data center')" @click="goBack"><ArrowLeft :size="19" aria-hidden="true"/></button>
        <h1>{{ pageTitle }}</h1><span class="stage-tag">L1</span>
      </div>
      <div class="row">
        <button v-if="messages.length && !busy && !saving" type="button" class="quiet reset-btn"
          :aria-label="t('重新开始','Restart')" :title="t('重新开始','Restart')" @click="resetOpen=true">
          <SquarePen :size="16" aria-hidden="true"/><span>{{t('重新开始','Restart')}}</span>
        </button>
        <GuideButton topic="produce"/>
      </div>
    </div>

    <p v-if="loading" class="panel loading" role="status">{{t('正在加载…','Loading…')}}</p>

    <section v-else-if="fatal" class="panel fatal stack" role="alert">
      <p class="negative">{{ fatalText }}</p>
    </section>

    <template v-else>
      <div v-if="pageAlert" class="panel page-alert" :class="pageAlert.kind" role="alert">
        <span class="alert-text">{{ alertText(pageAlert) }}</span>
        <template v-if="pageAlert.kind==='unknown'">
          <RouterLink class="textlink" to="/records">{{t('查看操作记录','Open activity log')}}</RouterLink>
          <RouterLink class="textlink" to="/data">{{t('查看数据中心','Open data center')}}</RouterLink>
        </template>
        <button type="button" class="icon-btn alert-close" :aria-label="t('关闭提示','Dismiss')"
          :title="t('关闭提示','Dismiss')" @click="pageAlert=null"><X :size="16" aria-hidden="true"/></button>
      </div>

      <div class="work work-A" :class="{engaged:messages.length>0}">
        <div class="work-body" :class="{empty:!messages.length}">
          <div v-if="!messages.length" class="start-stage">
            <div class="welcome">
              <ProductionMotif/>
              <h2 v-if="mode==='edit'">{{t('想怎么修改','How should we change')}} <span>{{contextLabel}}</span>{{t('？','?')}}</h2>
              <h2 v-else>{{t('想生成什么行情数据？','What market data do you want to generate?')}}</h2>
              <div v-if="mode==='edit'" class="refs context-chips">
                <button type="button" class="ref" :aria-label="t('查看原始数据','View original data')" :title="t('查看原始数据','View original data')" @click="openOriginal('rows')">
                  <Database :size="15" aria-hidden="true"/><span>{{ contextLabel }}</span>
                </button>
                <button type="button" class="ref" :aria-label="t('查看原始脚本','View original script')" :title="t('查看原始脚本','View original script')" @click="openOriginal('code')">
                  <FileCode2 :size="15" aria-hidden="true"/><span>{{ context?.module }}.py</span>
                </button>
                <button type="button" class="ref" :aria-label="t('查看原始产物','View original artifacts')" :title="t('查看原始产物','View original artifacts')" @click="openOriginal('files')">
                  <PackageCheck :size="15" aria-hidden="true"/><span>{{ artifactCountLabel }}</span>
                </button>
              </div>
              <p v-else>{{t('直接描述新数据源，或选用已有行情和 CSV。','Describe a new source or choose existing prices or CSV files.')}}</p>
            </div>
          </div>

          <div v-else class="conversation">
            <div ref="threadEl" class="thread" role="log" aria-live="polite">
              <div class="stream">
              <template v-for="message in messages" :key="message.id">
                <div v-if="message.kind==='user'" class="user-line">
                  <div class="user-bubble">
                    <small><Database :size="13" aria-hidden="true"/>{{ sourceText(message.source) }}<template v-if="message.attachmentCount"> · {{ message.attachmentCount }} {{t('个附件','attachments')}}</template></small>
                    <p>{{ message.text }}</p>
                  </div>
                </div>
                <div v-else class="response">
                  <div class="author"><Sparkles :size="17" aria-hidden="true"/>{{t('数据助手','Data assistant')}} <small>{{ modelLabel(message.model) }}</small></div>
                  <div v-if="message.status==='working'" class="working" role="status">
                    <LoaderCircle :size="16" class="spin" aria-hidden="true"/><span>{{t('正在生成草稿…','Generating draft…')}}</span>
                  </div>
                  <p v-if="message.status!=='working'" class="answer" :class="{warning:message.status==='error'||message.status==='stopped'||message.status==='cancelled'}">{{ answerText(message) }}</p>
                  <SourcePlanCard v-if="message.status==='source_ready' && message.draftCurrent && message.plan" :plan="message.plan">
                    <div class="summary-actions">
                      <button class="btn primary" type="button" data-save-source :disabled="!canSave" @click="openSaveDialog">
                        {{ t('保存数据源', 'Save data source') }}
                      </button>
                    </div>
                  </SourcePlanCard>
                  <CollectorPreviewCard v-if="message.status==='collector_ready' && message.draftCurrent && message.collector" :preview="message.collector">
                    <div class="summary-actions">
                      <button class="btn primary" type="button" data-save-collector :disabled="!canSave" @click="openSaveDialog">
                        {{ t('保存数据源', 'Save data source') }}
                      </button>
                    </div>
                  </CollectorPreviewCard>
                  <div v-if="message.status==='ready' && message.draft && message.draftCurrent" class="summary-card">
                    <div class="headline">
                      <h3><Database :size="17" aria-hidden="true"/>{{ message.draft.name }} <small>{{ summaryVersion(message.draft) }}</small></h3>
                      <span class="preview-status" :class="previewAllChecksPassed(message.draft)?'pass positive':'warning negative'">
                        <CircleCheck v-if="previewAllChecksPassed(message.draft)" :size="14" aria-hidden="true"/>{{ previewAllChecksPassed(message.draft)?t('校验通过','Checks passed'):t('校验未通过','Checks failed') }}
                      </span>
                    </div>
                    <div v-if="warningItems(message.draft).length" class="preview-warning warning-banner" role="status">
                      <CircleAlert :size="16" aria-hidden="true"/>
                      <div>
                        <p v-for="warning in warningItems(message.draft)" :key="warning.code">{{ warning.text }}</p>
                      </div>
                    </div>
                    <div class="metrics">
                      <div v-for="metric in summaryMetrics(message.draft)" :key="metric.key">
                        <small>{{ metric.label }}</small>
                        <div>
                          <template v-if="metric.previous!==null && metric.previous!==metric.value">
                            <del>{{ metric.previous }}</del><ArrowRight :size="13" aria-hidden="true"/>
                          </template>
                          <strong>{{ metric.value }}</strong>
                        </div>
                      </div>
                    </div>
                    <div class="jump-row">
                      <button type="button" class="quiet" @click="openDraftPreview('rows')"><Database :size="15" aria-hidden="true"/>{{t('数据','Data')}}</button>
                      <button type="button" class="quiet" @click="openDraftPreview('code')"><FileCheck :size="15" aria-hidden="true"/>{{t('生产脚本','Production script')}}</button>
                      <button type="button" class="quiet" @click="openDraftPreview('files')"><FileSpreadsheet :size="15" aria-hidden="true"/>{{t('产物','Artifacts')}}</button>
                      <button type="button" class="quiet" @click="openDraftPreview('checks')"><Check :size="15" aria-hidden="true"/>{{t('校验','Checks')}}</button>
                    </div>
                    <div class="summary-actions">
                      <button type="button" class="btn" @click="openDraftPreview('rows')">{{t('预览草稿','Preview draft')}}</button>
                      <button type="button" class="btn primary" :disabled="!canSave" @click="openSaveDialog">
                        <Check :size="15" aria-hidden="true"/>{{t('保存为新版本','Save as new version')}}
                      </button>
                    </div>
                  </div>
                  <small v-else-if="message.status==='ready' && message.draft" class="old-draft">
                    {{t('草稿','Draft')}} · {{ message.draft.name }} {{ message.draft.version }} · {{ message.draft.rows }} {{t('条行情','rows')}}
                  </small>
                </div>
              </template>
              </div>
            </div>
          </div>

          <div class="composer-dock" :class="{center:!messages.length}" data-guide-target="produce">
            <div class="composer-wrap">
              <div class="composer" :class="{drop:dragActive}" role="group" :aria-label="t('数据生成对话','Data generation conversation')"
                @dragover.prevent="onDragOver" @dragleave="onDragLeave" @drop.prevent="onDropFiles">
                <div class="context-line">
                  <button ref="sourceTrigger" type="button" class="source-trigger" :class="{picked:source!=='auto'}"
                    :aria-label="t('选择数据源','Choose data source')" :title="t('选择数据源','Choose data source')"
                    aria-haspopup="true" :aria-expanded="picker==='source' ? 'true' : 'false'" :disabled="busy || saving"
                    @click="toggleSource">
                    <Database :size="15" aria-hidden="true"/><span>{{ sourceDisplay }}</span><ChevronDown :size="14" aria-hidden="true"/>
                  </button>
                  <button v-if="draft" type="button" class="draft-link" :aria-label="t('草稿预览','Draft preview')"
                    :title="t('草稿预览','Draft preview')" @click="openDraftPreview('rows')">
                    <FileCheck :size="15" aria-hidden="true"/><span>{{t('草稿','Draft')}}</span>
                  </button>
                  <button type="button" class="skill-chip" :aria-label="t('数据生成 Skill','Data generation skill')"
                    :title="t('数据生成 Skill','Data generation skill')" aria-haspopup="dialog" @click="skillOpen=true">
                    <Puzzle :size="15" aria-hidden="true"/><span>{{ meta?.skill.name }}</span>
                    <span class="status-dot" aria-hidden="true"></span><span class="skill-label">{{t('已加载','Loaded')}}</span>
                  </button>
                </div>

                <div v-if="attachments.length" class="file-list">
                  <div v-for="(file, index) in attachments" :key="file.name" class="file-chip">
                    <FileSpreadsheet :size="15" aria-hidden="true"/><span :title="file.name">{{ file.name }}</span>
                    <small>{{ attachmentSizeText(file.bytes) }}</small>
                    <button type="button" class="remove-file" :aria-label="t('移除 '+file.name,'Remove '+file.name)"
                      :title="t('移除 '+file.name,'Remove '+file.name)" :disabled="busy || saving" @click="removeAttachment(index)">
                      <X :size="13" aria-hidden="true"/>
                    </button>
                  </div>
                </div>

                <textarea id="prompt" ref="promptEl" v-model="input" :aria-label="t('描述需求','Describe the request')"
                  :placeholder="placeholder" rows="2" :maxlength="MAX_MESSAGE" :readonly="busy || saving"
                  @compositionstart="composing = true" @compositionend="composing = false" @keydown="onPromptKeydown"></textarea>

                <div class="tools">
                  <button type="button" class="attach-icon" :aria-label="t('添加文件','Add files')" :title="t('添加文件','Add files')"
                    :disabled="busy || saving" @click="fileInput?.click()"><Paperclip :size="18" aria-hidden="true"/></button>
                  <input ref="fileInput" class="file-input" type="file" accept=".csv,.txt,.md" multiple hidden
                    :aria-label="t('选择附件','Choose attachments')" @change="onFilesChosen"/>
                  <span class="vline" aria-hidden="true"></span>
                  <ChatModelPicker v-model="selection" :options="options" :open="picker === 'model'"
                    :disabled="busy || saving" @update:open="setModelOpen" />
                  <button v-if="busy" type="button" class="send stop" :aria-label="t('停止生成','Stop generating')"
                    :title="t('停止生成','Stop generating')" @click="stopGeneration"><Square :size="15" aria-hidden="true"/></button>
                  <button v-else type="button" class="send" :aria-label="t('发送','Send')" :title="t('发送','Send')"
                    :disabled="!canSend" @click="send"><ArrowUp :size="21" aria-hidden="true"/></button>
                </div>

                <span v-if="dragActive" class="drop-hint">{{t('放开以添加文件','Drop to add files')}}</span>
                <div v-if="picker==='source'" ref="sourcePanel" class="pick-panel pick-source" :style="pickerStyle" role="group" :aria-label="t('选择数据源','Choose data source')">
                  <div class="pick-title">{{t('选择数据源','Choose data source')}}</div>
                  <button v-for="key in sourceOptions" :key="key" type="button" class="pick" :class="{selected:source===key}"
                    :aria-pressed="source===key" @click="chooseSource(key)">
                    <span class="pick-label"><b>{{ sourceOptionLabel(key) }}</b><small>{{ sourceOptionDescription(key) }}</small></span>
                    <Check v-if="source===key" :size="16" class="positive" aria-hidden="true"/>
                  </button>
                </div>
              </div>

              <PreferenceNotice :notice="modelNotice" :error="saveWarning" />
              <p v-if="channelsFailed && !modelNotice" class="channels-warning"><small>{{t('模型目录读取失败，已使用内置离线规则。','Unable to load the model catalog; using built-in offline rules.')}}</small></p>
              <ChatSendScope v-if="selection && !selection.local && meta" :choice="selection"
                :channel-name="selectedOptionFor(selection)?.channelName || selection.provider"
                :message="input.trim()" :skill="meta.skill" layer="L1">
                <section class="confirm-section confirm-data">
                  <h3>{{ t('数据披露范围', 'Disclosed data') }}</h3>
                  <p>{{ t('来源', 'Source') }} · {{ t(...sourcePair(source)) }}</p>
                  <div v-for="item in scope.csv" :key="item.name" class="confirm-file">
                    <code>{{ item.name }}</code>
                    <span>{{ item.headers.join(', ') || '—' }} · {{ item.rows }} {{ t('条记录', 'rows') }}</span>
                  </div>
                  <p v-if="scope.contextRows !== null">{{ t('当前行情仅提供字段与计数，规划提示会说明本地核验的可用操作', 'Only field names and counts from current market data, with locally verified operations in the planning instructions') }} · {{ scope.contextFields.join(', ') }} · {{ scope.contextRows }} {{ t('条已有记录', 'existing rows') }}</p>
                  <p v-if="scope.noteCount">{{ t('本地字段映射', 'Local field mapping') }} · {{ scope.noteCount }} {{ t('份，仅在本机处理', 'file(s), processed locally only') }}</p>
                  <p v-if="scope.prior">{{ t('上次受控配方（仅设置与计数，不含样例或历史原文）', 'Previous controlled recipe (settings and counts only)') }} · {{ scope.prior.name }} {{ scope.prior.version }} · {{ scope.prior.days }} {{ t('个交易日', 'sessions') }} · {{ scope.prior.symbols }} {{ t('个标的', 'symbols') }} · {{ scope.prior.rows }} {{ t('条行情', 'rows') }}</p>
                  <p v-else>{{ t('本轮未附带上次配方', 'No prior recipe attached') }}</p>
                  <p>{{ t('不会发送附件原文、原始数据行、原脚本、本地路径或项目标识。', 'Attachment text, raw rows, original scripts, local paths and project identifiers stay local.') }}</p>
                </section>
              </ChatSendScope>
              <p v-else-if="selection?.local" class="model-note local"><small>{{ t('内置离线规则不调用外部模型。', 'Built-in offline rules make no external model calls.') }}</small></p>
              <div v-if="attachmentErrors.length" class="attachment-errors negative" role="alert">
                <small v-for="item in attachmentErrors" :key="item.name+item.code">
                  <code>{{ item.name }}</code> · {{ t(...attachmentErrorPair(item.code)) }} · {{ item.code }}
                </small>
              </div>
            </div>

            <SuggestionChips v-if="!messages.length" :items="suggestions" :disabled="busy || saving" @pick="applySuggestion"/>
          </div>
        </div>
      </div>
    </template>

    <div v-if="activeModal" class="veil" @click.self="closeModal">
      <section ref="modalBox" class="popup" :class="{large:activeModal==='preview'}" role="dialog" aria-modal="true"
        aria-labelledby="production-modal-title" tabindex="-1" @keydown="trapModalFocus">
        <header class="headline modal-head">
          <h2 id="production-modal-title">{{ modalTitle }}</h2>
          <button type="button" class="icon-btn modal-close" :aria-label="t('关闭','Close')" :title="t('关闭','Close')" @click="closeModal">
            <X :size="19" aria-hidden="true"/>
          </button>
        </header>
        <div class="popup-body">
          <template v-if="activeModal==='preview' && modalPreview">
            <ProductionPreview :key="(previewDialog?.kind ?? '') + ':' + (previewDialog?.tab ?? 'rows')"
              :preview="modalPreview" :initial-tab="previewDialog?.tab ?? 'rows'"
              :mode="previewDialog?.kind==='draft' ? 'draft' : originalScriptMode"/>
          </template>

          <div v-else-if="activeModal==='save' && sourceDraft" class="save-dialog">
            <p class="lead">{{ t('仅保存数据源定义，不会联网采集，也不会改变当前行情或研究。', 'Save the definition only. This will not fetch data or change current prices or studies.') }}</p>
            <SourcePlanCard :plan="sourceDraft" />
            <p v-if="saveError" class="negative" role="alert">{{ collectorPairText(saveError.code) }} · {{ saveError.code }}</p>
          </div>
          <div v-else-if="activeModal==='save' && collectorDraft" class="save-dialog">
            <p class="lead">{{ t('仅保存采集脚本定义，不会联网采集，也不会改变当前行情或研究。保存后由你在本机终端自行运行 factorlab collect。', 'Save the collector definition only. This will not fetch data or change current prices or studies. After saving, run the printed command yourself in a local terminal.') }}</p>
            <CollectorPreviewCard :preview="collectorDraft" />
            <p v-if="saveError" class="negative" role="alert">{{ collectorPairText(saveError.code) }} · {{ saveError.code }}</p>
          </div>
          <div v-else-if="activeModal==='save'" class="save-dialog">
            <p class="lead">{{ draftBaseline
              ? t('以 '+draftBaseline+' 为基础生成新版本。旧版本及其研究引用保持不变。','Create a new version based on '+draftBaseline+'. The original version and study references stay unchanged.')
              : t('在当前项目中新增一份行情。旧版本及其研究引用保持不变。','Add new market data to this project. Existing versions and study references stay unchanged.') }}</p>
            <div class="save-info">
              <div><small>{{t('新版本','New version')}}</small><span>{{ draft?.name }} · {{ draft?.version }}</span></div>
              <div><small>{{t('基准版本','Baseline')}}</small><span :title="draft?.parent || undefined">{{ draftBaseline || t('无','None') }}</span></div>
              <div><small>{{t('行情范围','Range')}}</small><span>{{ draft?.days }} {{t('个交易日','sessions')}} · {{ draft?.rows }} {{t('条行情','rows')}} · {{ draft?.symbols }} {{t('个标的','symbols')}}</span></div>
              <div><small>{{t('生产脚本','Production script')}}</small><span><code>production/{{ draft?.module }}.py</code></span></div>
              <div><small>{{t('校验','Checks')}}</small><span>{{ allChecksPassed ? t('校验通过','Checks passed') : t('校验未通过','Checks failed') }} · <code>{{ draft?.checks.join(', ') }}</code></span></div>
              <div><small>{{t('产物','Artifacts')}}</small><span>{{ draft?.files.length }} {{t('个文件','files')}} · {{ draft?.files.map(file => file.name).join(', ') }}</span></div>
              <div><small>{{t('草稿摘要','Draft digest')}}</small><span><code>{{ draft?.digest }}</code></span></div>
            </div>
            <div v-if="warningItems(draft).length" class="save-warning preview-warning warning-banner" role="status">
              <CircleAlert :size="16" aria-hidden="true"/>
              <div>
                <p v-for="warning in warningItems(draft)" :key="warning.code">{{ warning.text }}</p>
              </div>
            </div>
            <p v-if="draft?.independent || draft?.source === 'auto'" class="notice-copy">{{ t('独立数据源会加入数据中心，原行情和研究保持不变。', 'The independent source appears in Data center. Original prices and studies stay unchanged.') }}</p>
            <p v-else class="notice-copy">{{t('保存只切换此运行数据中心的 L1 选择；历史研究、回放、模拟账户和它们绑定的输入保持不变。','Saving switches only the L1 selection in Data center for this run. Historical studies, replays, simulation accounts and their pinned inputs stay unchanged.')}}</p>
            <p v-if="saveError" class="negative save-error" role="alert">{{ pairText(saveError.code, saveError.fallback) }} · {{ saveError.code }}</p>
          </div>

          <div v-else-if="activeModal==='skill'" class="skill-dialog">
            <div class="skill-name">
              <Puzzle :size="20" aria-hidden="true"/><b>{{ meta?.skill.name }}</b>
              <span class="pass positive"><Check :size="15" aria-hidden="true"/>{{t('默认加载','Loaded by default')}}</span>
            </div>
            <p class="lead">{{t('新建和修改使用同一个 Skill。进入对话就绪，无需手动选择。','Create and edit use the same skill. It is ready when the chat opens.')}}</p>
            <p><small>SHA-256</small> <code>{{ meta?.skill.sha256 }}</code></p>
            <ol class="flow-list">
              <li>{{t('读取随包日频数据规则与 CSV 契约。','Read the bundled daily data rules and CSV contract.')}}</li>
              <li>{{t('由受控流程准备或修订生产规则，并检查 DailyData 输入。','Prepare or revise production rules in the controlled flow and check DailyData inputs.')}}</li>
              <li>{{t('生成行情时，核对数据差异、SQLite 快照和发布清单后再确认保存。','For prices, review the data changes, SQLite snapshot and release manifest before saving.')}}</li>
              <li>{{t('新建任意数据来源的采集脚本时，核对来源、采集脚本和依赖；保存后脚本写入 production/collectors/<id>/collect.py，由你在本机终端运行 factorlab collect。','For a collector from any data source, review the source, collection script and dependencies. Saving places the script at production/collectors/<id>/collect.py; run factorlab collect in your local terminal yourself.')}}</li>
            </ol>
            <p class="notice-copy">{{t('保存数据源定义不会联网采集。模型仅可返回受控的采集脚本草稿、旧版数据源定义、结构化配方或澄清问题。采集脚本草稿由你确认保存后写入仓库，并由你在本机终端运行；本页不会联网采集，也不提供网页采集、定时任务和自由修改仓库的功能，不执行采集脚本、SQL 或任意 Python。','Saving a source definition does not fetch data. Models may only return a controlled collector draft, a legacy source definition, a structured recipe or a clarifying question. A collector draft is written to the repository only after you confirm saving, and you run it from a local terminal; this page does not fetch data or scrape websites for you, cannot schedule tasks or edit the repository, and does not execute collectors, SQL or arbitrary Python.')}}</p>
          </div>

          <div v-else-if="activeModal==='reset'" class="reset-dialog">
            <p class="lead">{{t('清空本轮输入、附件和草稿，已保存的版本会保留。','Clear this conversation’s input, attachments and draft; saved versions stay.')}}</p>
          </div>
        </div>

        <footer v-if="activeModal==='preview' && previewDialog?.kind==='draft'">
          <button type="button" class="btn" @click="closeModal">{{t('继续对话','Continue chat')}}</button>
          <button type="button" class="btn primary" :disabled="!canSave" @click="openSaveDialog">{{t('保存为新版本','Save as new version')}}</button>
        </footer>
        <footer v-else-if="activeModal==='save'">
          <button type="button" class="btn" :disabled="saving" @click="closeModal">{{t('取消','Cancel')}}</button>
          <button type="button" class="btn primary" :data-confirm-source="sourceDraft ? '' : undefined"
            :data-confirm-collector="collectorDraft ? '' : undefined" :disabled="!canSave" :aria-busy="saving" @click="confirmSave">
            <LoaderCircle v-if="saving" :size="15" class="spin" aria-hidden="true"/>{{t('确认保存','Confirm save')}}
          </button>
        </footer>
        <footer v-else-if="activeModal==='reset'">
          <button type="button" class="btn" @click="closeModal">{{t('取消','Cancel')}}</button>
          <button type="button" class="btn primary" @click="confirmReset">{{t('重新开始','Restart')}}</button>
        </footer>
      </section>
    </div>
  </div>
</template>

<style scoped src="./production.css"></style>
