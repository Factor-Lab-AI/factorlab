<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query'
import {
  AlertCircle,
  CheckCircle2,
  Copy,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Sparkles,
  Square,
} from 'lucide-vue-next'
import { command, get } from '../api'
import { t } from '../studio/i18n'
import { StudioError } from '../command-notice'
import GuideButton from '../studio/GuideButton.vue'
import { booksComposeRoute } from '../layers/route'
import {
  accountIdFromResult,
  canPause,
  canResume,
  canStop,
  deriveDraftFromBook,
  errText,
  fmtDateTime,
  fmtMoney,
  fmtPct,
  strategyLabel,
  modeLabel,
  shortSha,
  stateMeta,
} from './lib'
import type { BookSummary, Plan, StartDraft, StartPayload } from './types'
import CommonCompare from './CommonCompare.vue'
import CreateForm from './CreateForm.vue'
import DetailPanel from './DetailPanel.vue'

type LifecycleAction = 'pause' | 'resume' | 'stop'
type Message = { zh: string; en: string }

const route = useRoute()
const router = useRouter()
const queryClient = useQueryClient()

function firstQuery(value: unknown): string {
  if (Array.isArray(value)) value = value[0]
  return typeof value === 'string' ? value : ''
}

const selectedId = computed(() => firstQuery(route.query.id))
const view = computed<'list' | 'new' | 'detail'>(() => {
  if (firstQuery(route.query.new) === '1') return 'new'
  return selectedId.value ? 'detail' : 'list'
})

const {
  data: booksData,
  isPending: booksPending,
  isError: booksError,
  error: booksErrorValue,
  isFetching: booksFetching,
  refetch: refetchBooks,
} = useQuery({
  queryKey: ['books'],
  queryFn: () => get<BookSummary[]>('/api/studio/books'),
})

const {
  data: plansData,
  isPending: plansPending,
  isError: plansError,
  error: plansErrorValue,
  refetch: refetchPlans,
} = useQuery({
  queryKey: ['plans'],
  queryFn: () => get<Plan[]>('/api/studio/plans'),
})

const books = computed<BookSummary[]>(() => (Array.isArray(booksData.value) ? booksData.value : []))
const plans = computed<Plan[]>(() => (Array.isArray(plansData.value) ? plansData.value : []))

const selected = ref<string[]>([])
watch(booksData, (list) => {
  if (!Array.isArray(list)) return
  const ids = new Set(list.map((b) => b.account_id))
  selected.value = selected.value.filter((id) => ids.has(id))
})

const draft = ref<StartDraft | null>(null)
const notice = ref<Message | null>(null)
const actionError = ref<Message | null>(null)
const startError = ref<Message | null>(null)
const confirmStopId = ref('')
const pendingId = ref('')

watch(
  () => [view.value, selectedId.value],
  () => {
    actionError.value = null
    confirmStopId.value = ''
  },
)

function errorMessage(err: unknown): Message {
  if (err instanceof StudioError) return {zh:err.zh,en:err.en}
  const raw = errText(err)
  if (raw === '请求失败') return { zh: raw, en: 'Request failed' }
  if (raw === '请先核对待确认的操作') return { zh: raw, en: 'Review the pending action first' }
  return { zh: raw, en: raw }
}

function errorText(err: unknown): string {
  const message = errorMessage(err)
  return t(message.zh, message.en)
}

const booksErrorText = computed(() => errorText(booksErrorValue.value))
const plansErrorText = computed(() => errorText(plansErrorValue.value))

const STATE_EN: Record<string, string> = {
  '运行中': 'Running',
  '已暂停': 'Paused',
  '已停止': 'Stopped',
  '已完成': 'Completed',
  '异常': 'Error',
  '待启动': 'Pending start',
  '空闲': 'Idle',
  '未知': 'Unknown',
}
const MODE_EN: Record<string, string> = {
  '历史回放': 'Historical replay',
  '每日模拟': 'Daily simulation',
}

function stateLabel(state: string | null | undefined): string {
  const label = stateMeta(state).label
  const english = STATE_EN[label]
  return english ? t(label, english) : label
}

function modeText(mode: string | null | undefined): string {
  const label = modeLabel(mode)
  const english = MODE_EN[label]
  return english ? t(label, english) : label
}

const runningCount = computed(() => books.value.filter((b) => canPause(b.state)).length)
const pausedCount = computed(() => books.value.filter((b) => canResume(b.state)).length)
const stoppedCount = computed(
  () => books.value.filter((b) => stateMeta(b.state).label === '已停止').length,
)

function modeOf(book: BookSummary): string {
  if (book.mode) return book.mode
  return typeof book.config?.mode === 'string' ? book.config.mode : ''
}

function progressText(book: BookSummary): string {
  if (typeof book.seq !== 'number') return '—'
  return typeof book.event_count === 'number' ? `${book.seq} / ${book.event_count}` : String(book.seq)
}

function goList() {
  draft.value = null
  actionError.value = null
  confirmStopId.value = ''
  void router.push({ path: '/books' })
}

function goNew(prefill: StartDraft | null) {
  draft.value = prefill
  actionError.value = null
  startError.value = null
  confirmStopId.value = ''
  void router.push({ path: '/books', query: { new: '1' } })
}

function goCompose(accountId: string | null = null) {
  draft.value = null
  actionError.value = null
  startError.value = null
  confirmStopId.value = ''
  void router.push(booksComposeRoute(accountId ?? ''))
}

function editBook(book: BookSummary) {
  goCompose(book.account_id)
}

function goDetail(id: string) {
  draft.value = null
  actionError.value = null
  confirmStopId.value = ''
  void router.push({ path: '/books', query: { id } })
}

function toggleSelect(id: string) {
  selected.value = selected.value.includes(id)
    ? selected.value.filter((x) => x !== id)
    : [...selected.value, id]
}

function clearSelection() {
  selected.value = []
}

function askStop(id: string) {
  confirmStopId.value = id
}

function cancelStop() {
  confirmStopId.value = ''
}

function refreshAll() {
  void queryClient.invalidateQueries({ queryKey: ['books'] })
  void queryClient.invalidateQueries({ queryKey: ['plans'] })
}

const lifecycleMutation = useMutation({
  mutationFn: ({action, book}: { action: LifecycleAction; book: BookSummary }) => {
    const prior = book.pending_control
    if (prior && prior.action !== action) throw new Error('请先核对待确认的操作')
    const payload = { account_id: book.account_id, expected_revision: prior?.expected_revision ?? book.revision }
    return prior ? command('books', action, payload, prior.command_id) : command('books', action, payload)
  },
})

async function runAction(action: LifecycleAction, book: BookSummary) {
  if (pendingId.value) return
  actionError.value = null
  notice.value = null
  confirmStopId.value = ''
  pendingId.value = book.account_id
  try {
    await lifecycleMutation.mutateAsync({ action, book })
    const verb = action === 'pause'
      ? { zh: '已暂停', en: 'paused' }
      : action === 'resume'
        ? { zh: '已恢复', en: 'resumed' }
        : { zh: '已停止', en: 'stopped' }
    notice.value = { zh: `${book.name} ${verb.zh}`, en: `${book.name} ${verb.en}` }
    await queryClient.invalidateQueries({ queryKey: ['books'] })
  } catch (err) {
    const base = errorMessage(err)
    actionError.value = base.zh.includes('STALE_REVISION')
      ? {
          zh: base.zh + '。账户已推进，请核对最新状态后重试。',
          en: base.en + '. The account has advanced; check the latest state and retry.',
        }
      : base
    await queryClient.invalidateQueries({ queryKey: ['books'] })
  } finally {
    pendingId.value = ''
  }
}

function confirmStop(book: BookSummary) {
  void runAction('stop', book)
}

function duplicate(book: BookSummary) {
  const next = deriveDraftFromBook(book, plans.value)
  goNew(next)
}

const startMutation = useMutation({
  mutationFn: (payload: StartPayload) => command<unknown>('books', 'start', payload),
})

const startBusy = computed(() => startMutation.isPending.value)

async function onStart(payload: StartPayload) {
  if (startBusy.value) return
  startError.value = null
  notice.value = null
  try {
    const result = await startMutation.mutateAsync(payload)
    await queryClient.invalidateQueries({ queryKey: ['books'] })
    draft.value = null
    const id = accountIdFromResult(result)
    notice.value = {
      zh: `已启动模拟盘「${payload.name}」`,
      en: `Started simulation "${payload.name}"`,
    }
    if (id) goDetail(id)
    else goList()
  } catch (err) {
    startError.value = errorMessage(err)
  }
}
</script>

<template>
  <div class="books-page" data-guide-target="books">
    <template v-if="view === 'new'">
      <CreateForm
        :plans="plans"
        :draft="draft"
        :pending="startBusy"
        :error="startError ? t(startError.zh, startError.en) : ''"
        :plans-pending="plansPending"
        :plans-error="plansError ? plansErrorText : ''"
        @submit="onStart"
        @cancel="goList"
        @reload-plans="refetchPlans()"
      />
    </template>

    <template v-else-if="view === 'detail'">
      <div v-if="notice" class="note" role="status">
        <CheckCircle2 :size="15" aria-hidden="true" /> {{ t(notice.zh, notice.en) }}
      </div>
      <div v-if="actionError" class="alert" role="alert">
        <AlertCircle :size="15" aria-hidden="true" /> {{ t(actionError.zh, actionError.en) }}
      </div>
      <DetailPanel
        :id="selectedId"
        :busy="pendingId === selectedId"
        @back="goList"
        @duplicate="duplicate"
        @ai-edit="editBook"
        @action="runAction"
      />
    </template>

    <template v-else>
      <header class="bar top">
        <div class="intro">
          <div class="eyebrow">{{ t('FactorLab · L5 模拟交易', 'FactorLab · L5 simulated trading') }}</div>
          <h1>{{ t('模拟盘', 'Simulations') }}</h1>
          <p class="muted lead">
            {{ t('多个独立账本并行控制：创建、复制、开始与停止，查看净值曲线、持仓、订单和成交追溯，并在共同时间区间归一对比。', 'Control multiple independent ledgers: create, duplicate, start and stop; inspect NAV curves, positions, orders and fill trace; compare normalized returns over a shared window.') }}
          </p>
        </div>
        <div class="row actions">
          <GuideButton topic="books" />
          <button type="button" class="btn" :disabled="booksFetching" @click="refreshAll">
            <RefreshCw :size="14" :class="{ spin: booksFetching }" aria-hidden="true" /> {{ t('刷新', 'Refresh') }}
          </button>
          <button type="button" class="btn" @click="goCompose(null)">
            <Sparkles :size="15" aria-hidden="true" /> {{ t('AI 新建模拟盘', 'AI new simulation') }}
          </button>
          <button type="button" class="btn primary" @click="goNew(null)">
            <Plus :size="15" aria-hidden="true" /> {{ t('新建模拟盘', 'New simulation') }}
          </button>
        </div>
      </header>

      <div v-if="notice" class="note" role="status">
        <CheckCircle2 :size="15" aria-hidden="true" /> {{ t(notice.zh, notice.en) }}
      </div>
      <div v-if="actionError" class="alert" role="alert">
        <AlertCircle :size="15" aria-hidden="true" /> {{ t(actionError.zh, actionError.en) }}
      </div>

      <div v-if="!booksPending && books.length" class="row counts">
        <span class="pill">{{ t(`全部 ${books.length}`, `All ${books.length}`) }}</span>
        <span v-if="runningCount" class="pill tone-ok">{{ t(`运行中 ${runningCount}`, `Running ${runningCount}`) }}</span>
        <span v-if="pausedCount" class="pill tone-wait">{{ t(`已暂停 ${pausedCount}`, `Paused ${pausedCount}`) }}</span>
        <span v-if="stoppedCount" class="pill">{{ t(`已停止 ${stoppedCount}`, `Stopped ${stoppedCount}`) }}</span>
        <span class="muted count-hint">{{ t('操作仅作用于本地模拟盘，不连接实盘或实时行情', 'Actions affect local simulations only; no broker or live quotes.') }}</span>
      </div>

      <CommonCompare :ids="selected" @clear="clearSelection" />

      <section class="panel list-panel" :aria-label="t('模拟盘列表', 'Simulation list')">
        <div class="bar list-head">
          <div>
            <h2>{{ t('账户列表', 'Accounts') }}</h2>
            <p class="muted sub">
              {{ t('每盘独立本金、持仓与成交记录；暂停或停止单个账户不影响其他盘。勾选两个以上账户可查看共同区间对比。', 'Each book has its own cash, positions and fills; pausing or stopping one does not affect others. Select two or more accounts to compare a shared window.') }}
            </p>
          </div>
          <span v-if="selected.length" class="pill">{{ t(`已选 ${selected.length} 个对比`, `${selected.length} selected for comparison`) }}</span>
        </div>

        <div v-if="booksPending && !booksData" class="banner">{{ t('正在读取模拟盘列表…', 'Loading simulations…') }}</div>

        <div v-else-if="booksError && !booksData" class="banner error-box" role="alert">
          <span class="row error-text">
            <AlertCircle :size="15" aria-hidden="true" /> {{ booksErrorText }}
          </span>
          <button type="button" class="btn mini" :disabled="booksFetching" @click="refetchBooks()">
            <RefreshCw :size="13" aria-hidden="true" /> {{ t('重试', 'Retry') }}
          </button>
        </div>

        <div v-else-if="!books.length" class="banner empty-box">
          <div>
            <b>{{ t('还没有模拟盘', 'No simulations yet') }}</b>
            <p class="muted sub">{{ t('选择已冻结的策略方案、运行方式和初始资金即可创建并启动。每日模拟为存档每日推进，不提供实时行情。', 'Choose a frozen strategy plan, run mode and initial cash to create and start. Daily simulation advances archived days; no live quotes.') }}</p>
          </div>
          <button type="button" class="btn primary" @click="goNew(null)">
            <Plus :size="15" aria-hidden="true" /> {{ t('新建模拟盘', 'New simulation') }}
          </button>
        </div>

        <ul v-else class="book-list">
          <li v-for="b in books" :key="b.account_id" class="book-item">
            <div class="book-row">
              <div class="book-main">
                <input
                  type="checkbox"
                  class="pick"
                  :checked="selected.includes(b.account_id)"
                  :aria-label="t('对比', 'Compare') + ' ' + b.name"
                  @change="toggleSelect(b.account_id)"
                />
                <div class="book-info">
                  <div class="row name-line">
                    <button type="button" class="link" @click="goDetail(b.account_id)">
                      {{ b.name }}
                    </button>
                    <span class="pill" :class="`tone-${stateMeta(b.state).tone}`">
                      {{ stateLabel(b.state) }}
                    </span>
                    <span class="pill">{{ modeText(modeOf(b)) }}</span>
                    <span v-if="b.fault" class="negative">{{ t('账本已隔离', 'Ledger isolated') }} · {{ b.fault.code }}</span>
                    <span v-else-if="b.pending_control" class="negative">{{ t('操作等待确认，已暂停推进', 'Action awaiting confirmation; progress paused') }}</span>
                    <span v-else-if="b.tick_error" class="negative">{{ t('推进失败 · 等待重试', 'Advance failed · retry pending') }}</span>
                  </div>
                  <span class="muted meta">
                    <span class="mono">{{ b.account_id }}</span> · <span :title="b.strategy">{{ strategyLabel(b.strategy) }}</span> · SHA
                    {{ shortSha(b.strategy_sha) }} · {{ t('最近事件', 'Last event') }} {{ fmtDateTime(b.last_event_at) }}
                  </span>
                </div>
              </div>

              <div class="metric">
                <b
                  :class="
                    (b.total_return ?? 0) > 0 ? 'positive' : (b.total_return ?? 0) < 0 ? 'negative' : ''
                  "
                >
                  {{ fmtPct(b.total_return) }}
                </b>
                <span class="muted small">{{ t('累计收益', 'Total return') }}</span>
              </div>

              <div class="metric">
                <b>{{ fmtMoney(b.nav) }}</b>
                <span class="muted small">{{ t('权益 · 初始', 'Equity · initial') }} {{ fmtMoney(b.initial_cash) }}</span>
              </div>

              <div class="metric">
                <b>{{ progressText(b) }}</b>
                <span class="muted small">{{ t('事件进度', 'Progress') }} · r{{ b.revision }}</span>
              </div>

              <div class="row row-actions">
                <button type="button" class="btn mini" @click="goDetail(b.account_id)">{{ t('详情', 'Details') }}</button>
                <button
                  v-if="b.pending_control ? b.pending_control.action === 'pause' : canPause(b.state)"
                  type="button"
                  class="btn mini"
                  :disabled="pendingId === b.account_id"
                  @click="runAction('pause', b)"
                >
                  <Pause :size="13" aria-hidden="true" /> {{ b.pending_control ? t('重试暂停', 'Retry pause') : t('暂停', 'Pause') }}
                </button>
                <button
                  v-if="b.pending_control ? b.pending_control.action === 'resume' : canResume(b.state)"
                  type="button"
                  class="btn mini"
                  :disabled="pendingId === b.account_id"
                  @click="runAction('resume', b)"
                >
                  <Play :size="13" aria-hidden="true" /> {{ b.pending_control ? t('重试恢复', 'Retry resume') : t('恢复', 'Resume') }}
                </button>
                <button
                  v-if="b.pending_control ? b.pending_control.action === 'stop' : canStop(b.state)"
                  type="button"
                  class="btn mini danger"
                  :disabled="pendingId === b.account_id"
                  @click="askStop(b.account_id)"
                >
                  <Square :size="13" aria-hidden="true" /> {{ b.pending_control ? t('重试停止', 'Retry stop') : t('停止', 'Stop') }}
                </button>
                <button
                  type="button"
                  class="btn mini"
                  :disabled="pendingId === b.account_id"
                  @click="duplicate(b)"
                >
                  <Copy :size="13" aria-hidden="true" /> {{ t('复制', 'Duplicate') }}
                </button>
                <span v-if="pendingId === b.account_id" class="pill">{{ t('处理中…', 'Working…') }}</span>
              </div>
            </div>

            <div
              v-if="confirmStopId === b.account_id"
              class="confirm"
              role="alertdialog"
              :aria-label="t('确认停止', 'Confirm stop') + ' ' + b.name"
            >
              <span>{{ t('停止后保留已有持仓、成交与追溯记录，本账户不能恢复；可复制为新账户重新开始。', 'Stopping keeps existing positions, fills and trace records; this account cannot resume. Duplicate it as a new account to start again.') }}</span>
              <div class="row">
                <button
                  type="button"
                  class="btn mini"
                  :disabled="pendingId === b.account_id"
                  @click="cancelStop"
                >
                  {{ t('取消', 'Cancel') }}
                </button>
                <button
                  type="button"
                  class="btn mini danger"
                  :disabled="pendingId === b.account_id"
                  @click="confirmStop(b)"
                >
                  {{ t('确认停止', 'Confirm stop') }}
                </button>
              </div>
            </div>
          </li>
        </ul>
      </section>

      <footer class="foot muted">
        {{ t('模拟盘仅做本地历史回放与存档每日模拟，不连接实盘、不提供实时行情；关闭页面不影响后台任务。', 'Simulations run local historical replay and archived daily simulation only: no broker, no live quotes. Closing the page does not stop background work.') }}
      </footer>
    </template>
  </div>
</template>

<style scoped>
.books-page {
  display: block;
  min-width: 0;
  color: var(--ink);
}
.bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.top {
  align-items: flex-start;
  margin: 4px 0 12px;
}
.intro {
  min-width: 0;
}
.eyebrow {
  display: block;
  font-size: 11px;
  letter-spacing: 0.05em;
  color: var(--muted);
}
h1 {
  margin: 2px 0 0;
  font-size: 24px;
  font-weight: 720;
  letter-spacing: -0.025em;
  color: var(--ink);
}
h2 {
  margin: 0;
  font-size: 16px;
  font-weight: 660;
  letter-spacing: -0.01em;
  color: var(--ink);
}
.lead {
  margin: 5px 0 0;
  font-size: 12px;
  max-width: 640px;
  color: var(--muted);
}
.muted {
  color: var(--muted);
}
.row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.btn {
  appearance: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  font: inherit;
  font-size: 13px;
  font-weight: 540;
  line-height: 1.45;
  padding: 7px 11px;
  border-radius: 8px;
  border: 1px solid var(--line);
  background: var(--control);
  color: var(--ink);
  cursor: pointer;
  white-space: nowrap;
}
.btn:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--accent);
}
.btn:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
}
.btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.btn.primary {
  background: var(--accent);
  border-color: var(--accent);
  color: var(--paper);
  font-weight: 620;
}
.btn.primary:hover:not(:disabled) {
  filter: brightness(1.08);
  color: var(--paper);
}
.btn.danger {
  color: var(--red);
}
.btn.danger:hover:not(:disabled) {
  border-color: var(--red);
  color: var(--red);
}
.btn.mini {
  padding: 4px 8px;
  font-size: 12px;
}
.panel {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 14px;
  padding: 20px;
}
.pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 560;
  line-height: 1.55;
  white-space: nowrap;
  background: var(--paper);
  color: var(--muted);
}
.tone-ok {
  background: color-mix(in srgb, var(--accent) 16%, transparent);
  color: var(--accent);
}
.tone-wait {
  background: color-mix(in srgb, var(--amber) 16%, transparent);
  color: var(--amber);
}
.tone-bad {
  background: color-mix(in srgb, var(--red) 16%, transparent);
  color: var(--red);
}
.tone-blue {
  background: color-mix(in srgb, var(--blue) 16%, transparent);
  color: var(--blue);
}
.tone-neutral {
  background: var(--surface-alt);
  color: var(--muted);
}
.positive {
  color: var(--accent);
}
.negative {
  color: var(--red);
}
.note {
  display: flex;
  align-items: center;
  gap: 6px;
  border-left: 3px solid var(--accent);
  padding: 4px 0 4px 12px;
  margin: 10px 0;
  font-size: 13px;
  color: var(--ink);
}
.alert {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 10px 0;
  font-size: 13px;
  color: var(--red);
}
.counts {
  margin: 10px 0 2px;
  gap: 6px;
}
.count-hint {
  font-size: 12px;
}
.list-panel {
  margin: 12px 0;
  padding: 18px 20px;
}
.list-head {
  align-items: flex-start;
  margin-bottom: 8px;
}
.sub {
  margin: 3px 0 0;
  font-size: 12px;
}
.banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 14px 16px;
  border-radius: 10px;
  background: var(--surface-alt);
  font-size: 13px;
  margin: 12px 0 0;
}
.error-box {
  color: var(--red);
}
.error-text {
  gap: 5px;
}
.empty-box {
  align-items: center;
}
.empty-box p {
  margin: 3px 0 0;
}
.book-list {
  list-style: none;
  margin: 6px 0 0;
  padding: 0;
}
.book-item {
  border-top: 1px solid var(--line);
  padding: 12px 0;
}
.book-item:first-child {
  border-top: 0;
}
.book-item:last-child {
  padding-bottom: 2px;
}
.book-row {
  display: grid;
  grid-template-columns: minmax(220px, 2.2fr) repeat(3, minmax(92px, 1fr)) auto;
  gap: 12px;
  align-items: center;
}
.book-main {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  min-width: 0;
}
.pick {
  width: 16px;
  height: 16px;
  margin: 2px 0 0;
  accent-color: var(--accent);
  flex: none;
  cursor: pointer;
}
.book-info {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.name-line {
  gap: 6px;
  min-width: 0;
}
.link {
  appearance: none;
  border: 0;
  background: none;
  padding: 0;
  margin: 0;
  font: inherit;
  font-size: 15px;
  font-weight: 650;
  color: var(--ink);
  cursor: pointer;
  text-align: left;
  white-space: normal;
  line-height: 1.35;
}
.link:hover {
  color: var(--accent);
  text-decoration: underline;
}
.link:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
  border-radius: 3px;
}
.meta {
  font-size: 11px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}
.mono {
  font-family: var(--mono);
  font-size: 11px;
}
.metric {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
}
.metric b {
  font-size: 14px;
  font-weight: 640;
  font-variant-numeric: tabular-nums;
  color: var(--ink);
  overflow-wrap: anywhere;
}
.metric b.positive {
  color: var(--accent);
}
.metric b.negative {
  color: var(--red);
}
.small {
  font-size: 11px;
  line-height: 1.4;
}
.row-actions {
  justify-content: flex-end;
  gap: 5px;
}
.confirm {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 10px;
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--surface-alt);
  border-left: 3px solid var(--red);
  font-size: 12px;
}
.foot {
  margin: 14px 0 4px;
  padding-top: 10px;
  border-top: 1px solid var(--line);
  font-size: 11px;
}
.spin {
  animation: spin 1s linear infinite;
}
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
@media (prefers-reduced-motion: reduce) {
  .spin {
    animation: none;
  }
}
@media (max-width: 980px) {
  .book-row {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 8px 12px;
  }
  .book-main {
    grid-column: 1 / -1;
  }
  .row-actions {
    grid-column: 1 / -1;
    justify-content: flex-start;
  }
}
@media (max-width: 620px) {
  h1 {
    font-size: 20px;
  }
  .panel {
    padding: 14px;
  }
  .list-panel {
    padding: 14px;
  }
  .book-row {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .actions {
    width: 100%;
  }
  .actions .btn {
    flex: 1 1 auto;
  }
  .metric b {
    font-size: 13px;
  }
}
</style>
