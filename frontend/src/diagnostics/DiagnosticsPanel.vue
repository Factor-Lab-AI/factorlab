<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { RefreshCw, Search } from 'lucide-vue-next'
import { get } from '../api'
import { locale, t } from '../studio/i18n'
import {
  FILTER_KEYS,
  LIMIT,
  RESULT_KINDS,
  RESULT_TYPES,
  describeError,
  diagnosticsPath,
  errorTopEntries,
  formatDuration,
  formatLocalTime,
  formatMetric,
  isDiagnosticsResponse,
  isPlainObject,
  isValidTraceId,
  numberOr,
  resultSummary,
  safeCode,
  textOf,
} from './format'
import type {
  DiagnosticsError,
  DiagnosticsEvent,
  DiagnosticsResponse,
  ErrorTopItem,
  FailureCode,
} from './types'

type FilterKey = (typeof FILTER_KEYS)[number]
type Filters = Record<FilterKey, string>
type CopyStatus = 'copied' | 'failed' | 'unavailable'
interface CopyFeedback { traceId: string; status: CopyStatus }

const LEVELS = ['INFO', 'WARN', 'ERROR'] as const
const COMPONENTS = ['cli', 'server', 'api', 'worker', 'model', 'browser'] as const
const SINCE_OPTIONS = ['1h', '24h', '7d'] as const
const LAYERS = ['L1', 'L2', 'L3', 'L4', 'L5', 'L6'] as const

const RESULT_LABELS: Record<string, [string, string]> = {
  success: ['成功', 'Success'],
  failure: ['失败', 'Failure'],
  refused: ['拒答', 'Refused'],
  cancelled: ['取消', 'Cancelled'],
  unknown: ['未知', 'Unknown'],
}
const TYPE_LABELS: Record<string, [string, string]> = {
  question: ['问答', 'Question'],
  recipe: ['配方', 'Recipe'],
  patch: ['补丁', 'Patch'],
  source: ['数据源定义', 'Data source definition'],
  spec: ['规格', 'Spec'],
  plugin: ['插件', 'Plugin'],
  proposal: ['提案', 'Proposal'],
  trial: ['试调', 'Trial'],
  invalid: ['无效', 'Invalid'],
  unavailable: ['不可用', 'Unavailable'],
}

function emptyFilters(): Filters {
  return { level: '', component: '', code: '', trace_id: '', since: '', layer: '', status: '' }
}

const props = withDefaults(defineProps<{ traceId?: string }>(), { traceId: '' })
const initialTraceId = isValidTraceId(props.traceId) ? props.traceId : ''
const form = reactive<Filters>({ ...emptyFilters(), trace_id: initialTraceId })
const applied = reactive<Filters>({ ...emptyFilters(), trace_id: initialTraceId })
const root = ref<HTMLElement | null>(null)
const offset = ref(0)
const data = ref<DiagnosticsResponse | null>(null)
const loading = ref(false)
const error = ref<DiagnosticsError | null>(null)
const copyFeedback = ref<CopyFeedback | null>(null)
let requestSeq = 0

async function runQuery(targetOffset: number) {
  const seq = ++requestSeq
  offset.value = targetOffset
  loading.value = true
  error.value = null
  try {
    const response: unknown = await get<unknown>(diagnosticsPath(applied, targetOffset))
    if (seq !== requestSeq) return
    if (!isDiagnosticsResponse(response)) {
      data.value = null
      error.value = { kind: 'malformed', code: '' }
      return
    }
    data.value = response
  } catch (failure) {
    if (seq !== requestSeq) return
    data.value = null
    error.value = describeError(failure)
  } finally {
    if (seq === requestSeq) loading.value = false
  }
}

function snapshotForm() {
  for (const key of FILTER_KEYS) applied[key] = form[key]
}

function submit() {
  snapshotForm()
  void runQuery(0)
}

function reset() {
  for (const key of FILTER_KEYS) {
    form[key] = ''
    applied[key] = ''
  }
  void runQuery(0)
}

function refresh() {
  if (loading.value) return
  void runQuery(offset.value)
}

function previousPage() {
  if (previousDisabled.value) return
  void runQuery(Math.max(0, currentOffset.value - LIMIT))
}

function nextPage() {
  if (nextDisabled.value) return
  void runQuery(currentOffset.value + LIMIT)
}

function setCode(code: string) {
  if (!code) return
  form.code = code
  submit()
}

function openTrace(traceId: string) {
  if (!traceId) return
  form.trace_id = traceId
  submit()
}

async function copyTrace(traceId: string) {
  if (!traceId) return
  const clipboard = typeof navigator !== 'undefined' ? navigator.clipboard : undefined
  if (!clipboard || typeof clipboard.writeText !== 'function') {
    copyFeedback.value = { traceId, status: 'unavailable' }
    return
  }
  try {
    await clipboard.writeText(traceId)
    copyFeedback.value = { traceId, status: 'copied' }
  } catch {
    copyFeedback.value = { traceId, status: 'failed' }
  }
}

const events = computed<DiagnosticsEvent[]>(() => {
  const items = data.value?.result.items
  if (!Array.isArray(items)) return []
  return items.filter((item): item is DiagnosticsEvent => isPlainObject(item))
})
const traceEvents = computed<DiagnosticsEvent[]>(() => {
  const items = data.value?.trace.events
  if (!Array.isArray(items)) return []
  return items.filter((item): item is DiagnosticsEvent => isPlainObject(item))
})
const traceComponents = computed<string[]>(() => {
  const components = data.value?.trace.components
  if (!Array.isArray(components)) return []
  return components.filter((component): component is string => typeof component === 'string' && component !== '')
})
const errorTop = computed<ErrorTopItem[]>(() => errorTopEntries(data.value?.errors.top))
const frequentCodes = computed<string[]>(() =>
  (data.value?.errors.frequent ?? []).filter((code): code is string => typeof code === 'string' && code !== ''))
const failureCodes = computed<FailureCode[]>(() =>
  (data.value?.models.failure_codes ?? []).filter((item): item is FailureCode =>
    isPlainObject(item) && typeof item.code === 'string' && item.code !== ''))

const hasItems = computed(() => events.value.length > 0)
const isEmpty = computed(() => !!data.value && !error.value && events.value.length === 0)
const activeFilters = computed(() => {
  const filters = data.value?.filters
  if (!filters) return false
  const source = filters as unknown as Record<string, unknown>
  return FILTER_KEYS.some(key => {
    const value = source[key]
    return typeof value === 'string' && value.trim() !== ''
  })
})

const errorText = computed(() => {
  if (!error.value) return ''
  switch (error.value.kind) {
    case 'invalid': return t('检查筛选条件。', 'Check the filter values.')
    case 'unavailable': return t('日志暂不可读。', 'Logs are temporarily unavailable.')
    case 'unsafe': return t('日志路径不安全。', 'The log path is unsafe.')
    case 'malformed': return t('诊断响应格式无效，无法显示。', 'The diagnostics response was malformed and cannot be shown.')
    default: return t('读取诊断信息失败。', 'Could not load diagnostics.')
  }
})

const partialReasonText = computed(() => {
  if (!data.value?.partial) return ''
  const reason = data.value.partial_reason
  if (reason === 'SCAN_LIMIT') {
    return t('达到扫描字节上限（SCAN_LIMIT），结果不完整。', 'Reached the scan byte limit (SCAN_LIMIT); results are incomplete.')
  }
  if (reason === 'TIME_LIMIT') {
    return t('达到查询时间上限（TIME_LIMIT），结果不完整。', 'Reached the query time limit (TIME_LIMIT); results are incomplete.')
  }
  return t('日志扫描未完成，结果不完整。', 'The log scan is incomplete; results are partial.')
})

const corruptCount = computed(() => numberOr(data.value?.summary.corrupt_lines))
const ignoredCount = computed(() => numberOr(data.value?.summary.ignored_files))
const healthDegraded = computed(() => !!data.value
  && (data.value.health.status === 'degraded' || numberOr(data.value.health.write_failures) > 0))
const healthErrorCode = computed(() => safeCode(data.value?.health.last_write_error))
const hasWriteFailureDetail = computed(() => !!data.value
  && (numberOr(data.value.health.write_failures) > 0 || textOf(data.value.health.last_write_error) !== ''))

const currentOffset = computed(() => numberOr(data.value?.result.offset))
const rangeText = computed(() => {
  const result = data.value?.result
  if (!result) return ''
  const count = events.value.length
  const body = count > 0
    ? `${numberOr(result.offset) + 1}–${numberOr(result.offset) + count} / ${numberOr(result.total)}`
    : `0 / ${numberOr(result.total)}`
  return data.value?.partial ? t(`已扫描范围 ${body}`, `Scanned range ${body}`) : body
})
const previousDisabled = computed(() => !data.value || currentOffset.value === 0 || loading.value)
const nextDisabled = computed(() => !data.value || !data.value.result.has_more || loading.value)

const frequentText = computed(() => {
  const codes = frequentCodes.value
  if (!codes.length) return ''
  const counts = new Map(errorTop.value.map(item => [item.code, numberOr(item.trace_count ?? item.count)]))
  const parts = codes.map(code => {
    const count = counts.get(code)
    return count === undefined ? code : t(`${code} 出现 ${count} 次`, `${code} occurred ${count} times`)
  })
  return t('频繁错误：', 'Frequent errors: ') + parts.join(t('；', '; '))
})

function resultLabel(key: string): string {
  const pair = RESULT_LABELS[key]
  return pair ? t(pair[0], pair[1]) : key
}
function typeLabel(key: string): string {
  const pair = TYPE_LABELS[key]
  return `${pair ? t(pair[0], pair[1]) : key} · ${key}`
}
function levelCount(level: string): number {
  const by = data.value?.summary.by_level as unknown as Record<string, unknown> | undefined
  return numberOr(by?.[level])
}
function modelResultCount(key: string): number {
  const by = data.value?.models.by_result as unknown as Record<string, unknown> | undefined
  return numberOr(by?.[key])
}
function modelTypeCount(key: string): number {
  const by = data.value?.models.by_type as unknown as Record<string, unknown> | undefined
  return numberOr(by?.[key])
}
function levelLabel(value: unknown): string {
  return value === 'INFO' || value === 'WARN' || value === 'ERROR' ? value : '—'
}
function levelClass(value: unknown): string {
  if (value === 'ERROR') return 'level-error'
  if (value === 'WARN') return 'level-warn'
  return 'level-info'
}
function traceIdOf(row: DiagnosticsEvent): string {
  return textOf(row.trace_id)
}
function copyButtonLabel(traceId: string): string {
  const feedback = copyFeedback.value
  if (feedback && feedback.traceId === traceId && feedback.status === 'copied') return t('已复制', 'Copied')
  return t('复制', 'Copy')
}
function copyStatusText(status: CopyStatus): string {
  if (status === 'copied') return t('已复制', 'Copied')
  if (status === 'failed') return t('复制失败', 'Copy failed')
  return t('复制不可用', 'Copy unavailable')
}

function scrollPanelIntoView() {
  try {
    const element = root.value
    if (element && typeof element.scrollIntoView === 'function') {
      element.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  } catch {
    // Scrolling is a convenience only; an unavailable or blocked scroll must not break the panel.
  }
}

onMounted(() => {
  void runQuery(0)
  if (initialTraceId) scrollPanelIntoView()
})

watch(() => props.traceId, nextTraceId => {
  if (!isValidTraceId(nextTraceId)) return
  if (nextTraceId === applied.trace_id) return
  form.trace_id = nextTraceId
  applied.trace_id = nextTraceId
  void runQuery(0)
  scrollPanelIntoView()
})
</script>

<template>
  <section ref="root" class="panel stack diagnostics" data-diagnostics>
    <header class="headline">
      <div class="diag-heading">
        <h2>{{ t('应用日志与诊断', 'Application logs & diagnostics') }}</h2>
        <p class="muted diag-desc">
          {{ t(
            '滚动应用日志：保留 7 天，总容量上限 100MB；只读查询，仅包含当前运行；不包含业务回执或原始日志正文。',
            'Rolling application logs: 7-day retention, 100MB cap; Read-only for the current run only; excludes business receipts and raw log text.',
          ) }}
        </p>
      </div>
      <button type="button" class="btn" data-diag-refresh :disabled="loading" @click="refresh">
        <RefreshCw :size="16" aria-hidden="true"/>{{ t('刷新诊断', 'Refresh diagnostics') }}
      </button>
    </header>

    <form class="diag-form" data-diag-form @submit.prevent="submit" @keydown.enter.prevent="submit">
      <label class="diag-field">
        <span>{{ t('错误码', 'Error code') }}</span>
        <input type="text" v-model="form.code" data-diag-code :aria-label="t('错误码', 'Error code')"
          :placeholder="t('例如 MODEL_FAILED', 'e.g. MODEL_FAILED')"/>
      </label>
      <label class="diag-field">
        <span>{{ t('追踪 ID', 'Trace ID') }}</span>
        <input type="text" v-model="form.trace_id" data-diag-trace :aria-label="t('追踪 ID', 'Trace ID')"
          :placeholder="t('32 位十六进制', '32-char hex')"/>
      </label>
      <label class="diag-field">
        <span>{{ t('级别', 'Level') }}</span>
        <select v-model="form.level" data-diag-level :aria-label="t('级别', 'Level')">
          <option value="">{{ t('全部', 'All') }}</option>
          <option v-for="level in LEVELS" :key="level" :value="level">{{ level }}</option>
        </select>
      </label>
      <label class="diag-field">
        <span>{{ t('组件', 'Component') }}</span>
        <select v-model="form.component" data-diag-component :aria-label="t('组件', 'Component')">
          <option value="">{{ t('全部', 'All') }}</option>
          <option v-for="component in COMPONENTS" :key="component" :value="component">{{ component }}</option>
        </select>
      </label>
      <label class="diag-field">
        <span>{{ t('时段', 'Time range') }}</span>
        <select v-model="form.since" data-diag-since :aria-label="t('时段', 'Time range')">
          <option value="">{{ t('全部', 'All') }}</option>
          <option v-for="option in SINCE_OPTIONS" :key="option" :value="option">{{ option }}</option>
        </select>
      </label>
      <label class="diag-field">
        <span>{{ t('层级', 'Layer') }}</span>
        <select v-model="form.layer" data-diag-layer :aria-label="t('层级', 'Layer')">
          <option value="">{{ t('全部', 'All') }}</option>
          <option v-for="layer in LAYERS" :key="layer" :value="layer">{{ layer }}</option>
        </select>
      </label>
      <label class="diag-field">
        <span>{{ t('状态', 'Status') }}</span>
        <input type="text" v-model="form.status" data-diag-status :aria-label="t('状态', 'Status')"
          :placeholder="t('例如 success、failed', 'e.g. success, failed')"/>
      </label>
      <div class="diag-actions">
        <button type="button" class="btn primary" data-diag-submit @click="submit">
          <Search :size="16" aria-hidden="true"/>{{ t('查询', 'Search') }}
        </button>
        <button type="button" class="btn" data-diag-reset @click="reset">{{ t('重置', 'Reset') }}</button>
      </div>
    </form>

    <div v-if="loading" class="row muted" role="status" data-diag-loading>
      <RefreshCw :size="16" aria-hidden="true"/>{{ t('正在读取诊断日志…', 'Loading diagnostics…') }}
    </div>

    <div v-if="error" class="notice error" role="alert" data-diag-error>
      <span>{{ errorText }}</span>
      <code v-if="error.code">{{ error.code }}</code>
    </div>

    <template v-if="data && !error">
      <div v-if="data.partial" class="notice warn" role="status" data-diag-partial
        :data-reason="data.partial_reason">
        <strong>{{ partialReasonText }}</strong>
        <span>
          {{ t(
            `已扫描 ${numberOr(data.summary.scanned_segments)} 段，跳过 ${numberOr(data.summary.skipped_segments)} 段；仅显示已扫描范围，不代表全部日志。`,
            `Scanned ${numberOr(data.summary.scanned_segments)} segments, skipped ${numberOr(data.summary.skipped_segments)} segments; this is the scanned range only, not the full log.`,
          ) }}
        </span>
      </div>
      <div v-if="corruptCount > 0" class="notice" role="status" data-diag-corrupt>
        {{ t(
          `损坏行：已跳过 ${corruptCount} 行，结果可能不完整。`,
          `Corrupt lines skipped: ${corruptCount}; results may be incomplete.`,
        ) }}
      </div>
      <div v-if="ignoredCount > 0" class="notice" role="status" data-diag-ignored>
        {{ t(`非受管文件：已忽略 ${ignoredCount} 个。`, `Unmanaged files ignored: ${ignoredCount}.`) }}
      </div>
      <div v-if="healthDegraded" class="notice warn" role="status" data-diag-health>
        <template v-if="hasWriteFailureDetail">
          <strong>{{ t('健康状态降级（degraded）：', 'Health degraded: ') }}</strong>
          <span>
            {{ t(
              `落盘失败 ${numberOr(data.health.write_failures)} 次，最近安全错误码：`,
              `${numberOr(data.health.write_failures)} write failure(s), last safe error code: `,
            ) }}
          </span>
          <code>{{ healthErrorCode || '—' }}</code>
        </template>
        <span v-else>
          {{ t(
            '日志健康状态降级（degraded）：请查看损坏行、非受管文件或部分结果提示。',
            'Log health is degraded; see the corrupt line, unmanaged file or partial-result notices.',
          ) }}
        </span>
      </div>

      <section v-if="data.trace && data.trace.trace_id" class="diag-section trace-panel"
        data-diag-timeline :aria-label="t('关联追踪', 'Trace timeline')">
        <div class="headline">
          <h3>{{ t('关联追踪', 'Trace timeline') }}</h3>
          <code class="diag-write">{{ data.trace.trace_id }}</code>
        </div>
        <p class="muted">
          {{ t(
            `共 ${numberOr(data.trace.count)} 条事件，按时间从旧到新排列。`,
            `${numberOr(data.trace.count)} events, ordered oldest to newest.`,
          ) }}
        </p>
        <div v-if="traceComponents.length" class="trace-components" data-diag-trace-components role="list"
          :aria-label="t('组件阶段', 'Component stages')">
          <template v-for="(component, index) in traceComponents" :key="component + ':' + index">
            <span class="trace-component" role="listitem" data-diag-trace-component
              :aria-label="t('组件：', 'Component: ') + component"><code>{{ component }}</code></span><span v-if="index < traceComponents.length - 1" class="trace-arrow" aria-hidden="true"> → </span>
          </template>
        </div>
        <div v-if="data.trace.truncated" class="notice warn" role="status" data-diag-trace-truncated>
          {{ t('仅显示最近 200 条事件，还有更多事件未显示。', 'Showing only the latest 200 events; more events exist.') }}
        </div>
        <p v-if="!traceEvents.length" class="muted">{{ t('该追踪暂无事件。', 'No events for this trace.') }}</p>
        <ol v-else class="trace-list">
          <li v-for="(event, index) in traceEvents" :key="index + ':' + textOf(event.ts)" data-diag-trace-event>
            <div class="row trace-head">
              <time v-if="textOf(event.ts)" :datetime="textOf(event.ts)" :title="textOf(event.ts)">
                {{ formatLocalTime(event.ts, locale) }}
              </time>
              <span class="diag-level" :class="levelClass(event.level)">{{ levelLabel(event.level) }}</span>
              <code>{{ textOf(event.component) || '—' }}</code>
              <code>{{ textOf(event.event) || '—' }}</code>
              <code>{{ textOf(event.code) || '—' }}</code>
              <span>{{ formatDuration(event.duration_ms) }}</span>
            </div>
            <div class="summary-cell">{{ resultSummary(event) || '—' }}</div>
          </li>
        </ol>
      </section>

      <section class="diag-section" data-diag-overview :aria-label="t('概览', 'Overview')">
        <h3>{{ t('概览', 'Overview') }}</h3>
        <div class="diag-stats">
          <div class="stat-card" data-stat="matched">
            <span class="eyebrow">{{ t('匹配事件', 'Matched events') }}</span>
            <strong>{{ numberOr(data.summary.matched_events) }}</strong>
          </div>
          <div v-for="level in LEVELS" :key="level" class="stat-card" :data-stat="level">
            <span class="eyebrow">{{ level }}</span>
            <strong>{{ levelCount(level) }}</strong>
          </div>
          <div class="stat-card" data-stat="model-calls">
            <span class="eyebrow">{{ t('模型调用', 'Model calls') }}</span>
            <strong>{{ numberOr(data.models.total) }}</strong>
          </div>
          <div class="stat-card" data-stat="model-failure">
            <span class="eyebrow">{{ t('模型失败', 'Model failures') }}</span>
            <strong>{{ modelResultCount('failure') }}</strong>
          </div>
          <div class="stat-card" data-stat="model-refused">
            <span class="eyebrow">{{ t('拒答', 'Refused') }}</span>
            <strong>{{ modelResultCount('refused') }}</strong>
          </div>
          <div class="stat-card" data-stat="model-cancelled">
            <span class="eyebrow">{{ t('取消', 'Cancelled') }}</span>
            <strong>{{ modelResultCount('cancelled') }}</strong>
          </div>
          <div class="stat-card" data-stat="model-unknown">
            <span class="eyebrow">{{ t('未知', 'Unknown') }}</span>
            <strong>{{ modelResultCount('unknown') }}</strong>
          </div>
          <div class="stat-card" data-stat="avg-duration">
            <span class="eyebrow">{{ t('平均耗时', 'Avg duration') }}</span>
            <strong>{{ formatDuration(data.models.duration_ms.avg) }}</strong>
          </div>
          <div class="stat-card" data-stat="max-duration">
            <span class="eyebrow">{{ t('最大耗时', 'Max duration') }}</span>
            <strong>{{ formatDuration(data.models.duration_ms.max) }}</strong>
          </div>
          <div class="stat-card" data-metric="cost_usd">
            <span class="eyebrow">{{ t('费用', 'Cost') }}</span>
            <strong>{{ formatMetric(data.models.cost_usd, 'cost', t) }}</strong>
          </div>
          <div class="stat-card" data-metric="input_tokens">
            <span class="eyebrow">{{ t('输入 Token', 'Input tokens') }}</span>
            <strong>{{ formatMetric(data.models.input_tokens, 'tokens', t) }}</strong>
          </div>
          <div class="stat-card" data-metric="output_tokens">
            <span class="eyebrow">{{ t('输出 Token', 'Output tokens') }}</span>
            <strong>{{ formatMetric(data.models.output_tokens, 'tokens', t) }}</strong>
          </div>
        </div>
      </section>

      <section class="diag-section" data-diag-errors :aria-label="t('错误聚合', 'Error summary')">
        <h3>{{ t('错误聚合', 'Error summary') }}</h3>
        <div v-if="frequentText" class="notice warn" role="status" data-diag-frequent>{{ frequentText }}</div>
        <p v-if="!errorTop.length" class="muted">{{ t('没有警告或错误码记录。', 'No warning or error codes recorded.') }}</p>
        <ul v-else class="error-list">
          <li v-for="item in errorTop" :key="item.code">
            <button type="button" class="chip" data-diag-code-chip
              :aria-label="t('按错误码筛选 ', 'Filter by error code ') + item.code" @click="setCode(item.code)">
              <code>{{ item.code }}</code>
            </button>
            <span v-if="item.trace_count">{{ t(
              `${numberOr(item.trace_count)} 条追踪 · ${numberOr(item.count)} 条事件`,
              `${numberOr(item.trace_count)} trace(s) · ${numberOr(item.count)} events`,
            ) }}</span>
            <span v-else>× {{ numberOr(item.count) }}</span>
            <time v-if="item.last_ts" :datetime="item.last_ts" :title="item.last_ts">
              {{ formatLocalTime(item.last_ts, locale) }}
            </time>
          </li>
        </ul>
      </section>

      <section class="diag-section" data-diag-models :aria-label="t('模型分析', 'Model analysis')">
        <h3>{{ t('模型分析', 'Model analysis') }}</h3>
        <div class="diag-stats">
          <div v-for="key in RESULT_KINDS" :key="'result-' + key" class="stat-card" :data-model-result="key">
            <span class="eyebrow">{{ resultLabel(key) }}</span>
            <strong>{{ modelResultCount(key) }}</strong>
          </div>
        </div>
        <div class="diag-stats">
          <div v-for="key in RESULT_TYPES" :key="'type-' + key" class="stat-card" :data-model-type="key">
            <span class="eyebrow">{{ typeLabel(key) }}</span>
            <strong>{{ modelTypeCount(key) }}</strong>
          </div>
        </div>
        <dl class="metric-list">
          <div data-model-duration="count">
            <dt>{{ t('耗时样本', 'Duration samples') }}</dt>
            <dd>{{ numberOr(data.models.duration_ms.count) }}</dd>
          </div>
          <div data-model-duration="avg">
            <dt>{{ t('平均耗时', 'Avg duration') }}</dt>
            <dd>{{ formatDuration(data.models.duration_ms.avg) }}</dd>
          </div>
          <div data-model-duration="max">
            <dt>{{ t('最大耗时', 'Max duration') }}</dt>
            <dd>{{ formatDuration(data.models.duration_ms.max) }}</dd>
          </div>
          <div data-model-duration="success_avg">
            <dt>{{ t('成功平均耗时', 'Success avg duration') }}</dt>
            <dd>{{ formatDuration(data.models.duration_ms.success_avg) }}</dd>
          </div>
          <div data-model-duration="failure_avg">
            <dt>{{ t('失败平均耗时', 'Failure avg duration') }}</dt>
            <dd>{{ formatDuration(data.models.duration_ms.failure_avg) }}</dd>
          </div>
        </dl>
        <div data-model-failure-codes>
          <span class="eyebrow">{{ t('失败错误码', 'Failure codes') }}</span>
          <p v-if="!failureCodes.length" class="muted">{{ t('没有失败错误码。', 'No failure codes.') }}</p>
          <ul v-else class="chip-list">
            <li v-for="item in failureCodes" :key="item.code">
              <code>{{ item.code }}</code> × {{ numberOr(item.count) }}
            </li>
          </ul>
        </div>
      </section>

      <div v-if="isEmpty && !activeFilters" class="empty" data-diag-empty="no-logs">
        {{ t('还没有应用日志。', 'No application logs yet.') }}
      </div>
      <div v-else-if="isEmpty" class="empty" data-diag-empty="no-match">
        <span>{{ t('暂无匹配的日志。', 'No matching log events.') }}</span>
        <button type="button" class="textlink" data-diag-clear @click="reset">{{ t('清除筛选', 'Clear filters') }}</button>
      </div>

      <div v-if="hasItems" class="scroll table-box diag-table-wrap" tabindex="0">
        <table class="diag-table" data-diag-table>
          <thead>
            <tr>
              <th>{{ t('时间', 'Time') }}</th>
              <th>{{ t('级别', 'Level') }}</th>
              <th>{{ t('组件', 'Component') }}</th>
              <th>{{ t('事件', 'Event') }}</th>
              <th>{{ t('错误码', 'Code') }}</th>
              <th>{{ t('结果摘要', 'Result summary') }}</th>
              <th>{{ t('耗时', 'Duration') }}</th>
              <th>{{ t('追踪 ID', 'Trace ID') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, index) in events" :key="index + ':' + textOf(row.ts) + ':' + textOf(row.trace_id)" data-diag-row>
              <td class="nowrap-cell">
                <time v-if="textOf(row.ts)" :datetime="textOf(row.ts)" :title="textOf(row.ts)">
                  {{ formatLocalTime(row.ts, locale) }}
                </time>
                <span v-else>—</span>
              </td>
              <td>
                <span class="diag-level" :class="levelClass(row.level)">{{ levelLabel(row.level) }}</span>
              </td>
              <td><code>{{ textOf(row.component) || '—' }}</code></td>
              <td><code>{{ textOf(row.event) || '—' }}</code></td>
              <td>
                <code v-if="textOf(row.code)">{{ textOf(row.code) }}</code>
                <span v-else>—</span>
              </td>
              <td>
                <span class="summary-cell">{{ resultSummary(row) || '—' }}</span>
              </td>
              <td class="nowrap-cell">{{ formatDuration(row.duration_ms) }}</td>
              <td class="trace-cell">
                <template v-if="traceIdOf(row)">
                  <button type="button" class="textlink mono trace-id" data-diag-trace-id
                    :title="traceIdOf(row)"
                    :aria-label="t('查看追踪 ', 'View trace ') + traceIdOf(row)" @click="openTrace(traceIdOf(row))">
                    {{ traceIdOf(row) }}
                  </button>
                  <div class="row diag-trace-actions">
                    <button type="button" class="textlink" data-diag-trace-open
                      :aria-label="t('查看追踪 ', 'View trace ') + traceIdOf(row)" @click="openTrace(traceIdOf(row))">
                      {{ t('查看追踪', 'View trace') }}
                    </button>
                    <button type="button" class="textlink" data-diag-copy
                      :aria-label="t('复制追踪 ID', 'Copy trace ID')" @click="copyTrace(traceIdOf(row))">
                      {{ copyButtonLabel(traceIdOf(row)) }}
                    </button>
                  </div>
                  <span v-if="copyFeedback && copyFeedback.traceId === traceIdOf(row)" role="status"
                    data-diag-copy-status :class="copyFeedback.status === 'copied' ? 'positive' : 'negative'">
                    {{ copyStatusText(copyFeedback.status) }}
                  </span>
                </template>
                <span v-else>—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="row diag-pagination" data-diag-pagination>
        <button type="button" class="btn" data-diag-prev :disabled="previousDisabled" @click="previousPage">
          {{ t('上一页', 'Previous') }}
        </button>
        <span data-diag-range>{{ rangeText }}</span>
        <button type="button" class="btn" data-diag-next :disabled="nextDisabled" @click="nextPage">
          {{ t('下一页', 'Next') }}
        </button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.diagnostics { gap: 14px }
.diag-heading { min-width: 0; flex: 1 1 320px }
.diag-desc { margin-top: 5px; font-size: 12px; overflow-wrap: anywhere }
.diag-form { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; align-items: end; min-width: 0 }
.diag-field { display: flex; flex-direction: column; gap: 5px; min-width: 0; font-size: 12px; color: var(--muted); font-weight: 550 }
.diag-field input, .diag-field select { width: 100% }
.diag-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-width: 0 }
.diag-section { display: flex; flex-direction: column; gap: 10px; padding-top: 4px; border-top: 1px solid var(--divider); min-width: 0 }
.diag-section > h3 { font-size: 14px }
.notice { padding: 10px 12px; border: 1px solid var(--line); border-radius: 8px; background: var(--surface-alt); color: var(--soft); font-size: 12px; display: flex; flex-wrap: wrap; gap: 6px; align-items: baseline; overflow-wrap: anywhere }
.notice.warn { border-color: #5c4a2b; color: var(--amber) }
.notice.error { border-color: #5d2c3c; color: var(--red) }
.diag-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(132px, 1fr)); gap: 9px; min-width: 0 }
.stat-card { display: flex; flex-direction: column; gap: 5px; padding: 10px 12px; border: 1px solid var(--line); border-radius: 9px; background: var(--control); min-width: 0 }
.stat-card strong { font-size: 18px; font-weight: 590; line-height: 1.25; overflow-wrap: anywhere }
.stat-card .eyebrow { overflow-wrap: anywhere }
.metric-list { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; margin: 0 }
.metric-list > div { padding: 8px 10px; border: 1px solid var(--divider); border-radius: 8px; min-width: 0 }
.metric-list dt { font-size: 11px; color: var(--muted) }
.metric-list dd { margin: 3px 0 0; overflow-wrap: anywhere }
.error-list, .chip-list, .trace-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; min-width: 0 }
.error-list li, .chip-list li { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; overflow-wrap: anywhere; min-width: 0 }
.chip { display: inline-flex; align-items: center; padding: 4px 10px; border-radius: 999px; background: #143639; color: var(--accent); max-width: 100%; overflow-wrap: anywhere; text-align: left }
.chip:hover { background: #1b4b4d }
.chip code { color: inherit; overflow-wrap: anywhere }
.trace-panel { gap: 9px }
.trace-panel .headline code { overflow-wrap: anywhere }
.trace-components { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; min-width: 0 }
.trace-component { display: inline-flex; padding: 2px 8px; border: 1px solid var(--line); border-radius: 6px; background: var(--control) }
.trace-component code { color: var(--soft) }
.trace-arrow { color: var(--muted) }
.diag-write { overflow-wrap: anywhere }
.trace-list { border-left: 2px solid var(--line); padding-left: 14px; margin-left: 3px }
.trace-list li { display: flex; flex-direction: column; gap: 4px; min-width: 0 }
.trace-head { gap: 8px; font-size: 12px }
.trace-head time { font: 400 11px/1.5 var(--mono); color: var(--muted) }
.diag-table-wrap { min-width: 0; overflow-x: auto }
.diag-table { min-width: 860px }
.diag-table td { white-space: normal; vertical-align: top }
.nowrap-cell { white-space: nowrap }
.summary-cell { display: inline-block; max-width: 42ch; overflow-wrap: anywhere }
.trace-cell { min-width: 150px; max-width: 260px }
.trace-id { display: block; text-align: left; padding: 0; overflow-wrap: anywhere; word-break: break-all }
.diag-trace-actions { gap: 10px; margin-top: 3px }
.diag-level { display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 6px; font-size: 11px; font-weight: 620; letter-spacing: .02em }
.level-info { color: var(--soft); background: #212d3f }
.level-warn { color: var(--amber); background: #382f25 }
.level-error { color: var(--red); background: #3e2332 }
.diag-pagination { justify-content: space-between; flex-wrap: wrap; gap: 10px }
[data-diag-range] { font: 400 12px/1.5 var(--mono); color: var(--soft); overflow-wrap: anywhere }
@media (max-width: 760px) {
  .diag-form { grid-template-columns: minmax(0, 1fr) }
  .diag-actions .btn { flex: 1 1 auto }
  .summary-cell { max-width: 100% }
}
</style>
