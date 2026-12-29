<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { AlertCircle, ArrowLeft, Copy, Pause, Play, RefreshCw, Sparkles, Square } from 'lucide-vue-next'
import { get } from '../api'
import { t } from '../studio/i18n'
import GuideButton from '../studio/GuideButton.vue'
import {
  buildDetailChart,
  canPause,
  canResume,
  canStop,
  errText,
  fillRows,
  fmtDate,
  fmtDateTime,
  fmtMoney,
  fmtPct,
  fmtPrice,
  fmtQty,
  modeHint,
  modeLabel,
  orderRows,
  positionRows,
  positionsValue,
  shortSha,
  strategyLabel,
  stateMeta,
  traceEntries,
} from './lib'
import type { BookDetail, ChartSeries, FillRow, OrderRow } from './types'
import LineChart from './LineChart.vue'

const props = defineProps<{ id: string; busy?: boolean }>()
const emit = defineEmits<{
  back: []
  duplicate: [book: BookDetail]
  'ai-edit': [book: BookDetail]
  action: [action: 'pause' | 'resume' | 'stop', book: BookDetail]
}>()

const { data, isPending, isError, error, refetch } = useQuery({
  queryKey: computed(() => ['books', props.id] as const),
  queryFn: () => get<BookDetail>(`/api/studio/books/${encodeURIComponent(props.id)}`),
})

const book = computed<BookDetail | undefined>(() => data.value)
const meta = computed(() => stateMeta(book.value?.state))
const chart = computed(() =>
  buildDetailChart({
    nav_history: book.value?.nav_history,
    nav: book.value?.nav,
    last_event_at: book.value?.last_event_at,
  }),
)
const benchmarkLastPct = computed<number | null>(() => {
  const values = chart.value.benchmarkPct
  return values && values.length ? values[values.length - 1] : null
})
const chartSeries = computed<ChartSeries[]>(() => {
  const list: ChartSeries[] = [
    { name: book.value?.name ?? t('账户', 'Account'), color: 'var(--accent)', values: chart.value.pct },
  ]
  if (chart.value.benchmarkPct) {
    list.push({
      name: `${t('基准', 'Benchmark')} · ${benchmark.value}`,
      color: 'var(--blue)',
      values: chart.value.benchmarkPct,
      dashed: true,
    })
  }
  return list
})
const positions = computed(() => positionRows({ positions: book.value?.positions }))
const positionsTotal = computed(() => positionsValue(positions.value))
const orders = computed(() => orderRows({ orders: book.value?.orders }))
const fills = computed(() => fillRows({ fills: book.value?.fills }))

const ORDER_COLUMNS = [
  'order_id',
  'seq',
  'at',
  'sid',
  'side',
  'quantity',
  'requested_quantity',
  'filled_quantity',
  'cancelled_quantity',
  'status',
  'reason',
]
const FILL_COLUMNS = ['fill_id', 'order_id', 'seq', 'at', 'sid', 'side', 'quantity', 'fill_price', 'fee', 'slippage']

const ordersView = computed(() =>
  orders.value.map((row) => ({ row, trace: traceEntries(row, ORDER_COLUMNS) })),
)
const fillsView = computed(() =>
  fills.value.map((row) => ({ row, trace: traceEntries(row, FILL_COLUMNS) })),
)

const config = computed(() => book.value?.config ?? {})
const modeValue = computed(
  () => book.value?.mode ?? (typeof config.value.mode === 'string' ? config.value.mode : ''),
)
const windowText = computed(() => {
  const start = typeof config.value.start === 'string' ? config.value.start : ''
  const end = typeof config.value.end_excl === 'string' ? config.value.end_excl : ''
  if (!start && !end) return '—'
  return `${start ? fmtDate(start) : '—'} ${t('至', 'to')} ${end ? fmtDate(end) : '—'}`
})
const benchmark = computed(() =>
  typeof config.value.benchmark === 'string' && config.value.benchmark ? config.value.benchmark : '—',
)
const feeBps = computed(() => (typeof config.value.fee_bps === 'number' ? config.value.fee_bps : null))
const slippageBps = computed(() =>
  typeof config.value.slippage_bps === 'number' ? config.value.slippage_bps : null,
)
const symbolCount = computed(() =>
  Array.isArray(config.value.symbols) ? config.value.symbols.length : null,
)
const eventProgress = computed(() => {
  const seq = book.value?.seq
  const total = book.value?.event_count
  if (seq === undefined) return '—'
  return typeof total === 'number' ? `${seq} / ${total}` : String(seq)
})
const drawdownText = computed(() => `${(chart.value.maxDrawdown * 100).toFixed(2)}%`)

type Tab = 'nav' | 'positions' | 'orders' | 'fills'
const tab = ref<Tab>('nav')
const confirmStop = ref(false)

watch(
  () => props.id,
  () => {
    tab.value = 'nav'
    confirmStop.value = false
  },
)

function errorText(value: unknown): string {
  const raw = errText(value)
  return raw === '请求失败' ? t(raw, 'Request failed') : raw
}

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
const MODE_HINT_EN: Record<string, string> = {
  '按历史事件顺序回放，可暂停、恢复与停止。': 'Replays events in historical order; pause, resume and stop are supported.',
  '存档每日模拟，按交易日推进，不提供实时行情。': 'Archived daily simulation advances by trading day; no live quotes.',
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

function modeHintText(mode: string | null | undefined): string {
  const hint = modeHint(mode)
  const english = MODE_HINT_EN[hint]
  return english ? t(hint, english) : hint
}

function sideLabel(side: unknown): string {
  const raw = typeof side === 'string' ? side.trim() : ''
  const key = raw.toLowerCase()
  if (key === 'buy' || key === 'b') return t('买入', 'Buy')
  if (key === 'sell' || key === 's') return t('卖出', 'Sell')
  return raw || '—'
}

function sideClass(side: unknown): string {
  const key = typeof side === 'string' ? side.trim().toLowerCase() : ''
  if (key === 'buy' || key === 'b') return 'positive'
  if (key === 'sell' || key === 's') return 'negative'
  return ''
}

function orderRef(row: OrderRow): string {
  return row.order_id ?? '—'
}

function fillRef(row: FillRow): string {
  return row.fill_id ?? '—'
}

function symbolCountText(count: number): string {
  return t(`${count} 只标的`, count === 1 ? '1 symbol' : `${count} symbols`)
}

function positionCountText(count: number): string {
  return t(`${count} 只持仓`, count === 1 ? '1 position' : `${count} positions`)
}

function askStop() {
  confirmStop.value = true
}

function confirmStopNow() {
  if (book.value) emit('action', 'stop', book.value)
  confirmStop.value = false
}
</script>

<template>
  <section class="detail" :aria-label="t('模拟盘明细', 'Simulation details')" data-guide-target="books">
    <div class="head row">
      <button type="button" class="btn back" @click="emit('back')">
        <ArrowLeft :size="15" aria-hidden="true" /> {{ t('返回模拟盘', 'Back to simulations') }}
      </button>
      <GuideButton topic="books" />
    </div>

    <div v-if="isPending && !book" class="panel state-box">{{ t('正在读取账户明细…', 'Loading account details…') }}</div>

    <div v-else-if="isError && !book" class="panel state-box">
      <div class="alert" role="alert">
        <AlertCircle :size="15" aria-hidden="true" /> {{ errorText(error) }}
      </div>
      <button type="button" class="btn" @click="refetch()">
        <RefreshCw :size="14" aria-hidden="true" /> {{ t('重试', 'Retry') }}
      </button>
    </div>

    <template v-else-if="book">
      <header class="bar title-row">
        <div class="title-block">
          <div class="eyebrow">{{ t('模拟盘明细', 'Simulation details') }}</div>
          <div class="row title-line">
            <h1>{{ book.name }}</h1>
            <span v-if="book.fault" class="negative">{{ t('账本已隔离', 'Ledger isolated') }} · {{ book.fault.code }}</span>
            <span v-else-if="book.pending_control" class="negative">{{ t('操作等待确认，已暂停推进', 'Action awaiting confirmation; progress paused') }}</span>
            <span v-else-if="book.tick_error" class="negative">{{ t('推进失败 · 等待重试', 'Advance failed · retry pending') }}</span>
            <span class="pill" :class="`tone-${meta.tone}`">{{ stateLabel(book.state) }}</span>
            <span class="pill">{{ modeText(modeValue) }}</span>
          </div>
          <p class="muted meta-line">
            <span :title="book.strategy">{{ strategyLabel(book.strategy) }}</span> · {{ t('策略摘要', 'Strategy digest') }} <span class="mono">{{ shortSha(book.strategy_sha, 12) }}</span>
            · {{ t('账户', 'Account') }} <span class="mono">{{ book.account_id }}</span>
            · {{ t('最近事件', 'Last event') }} {{ fmtDateTime(book.last_event_at) }}
          </p>
        </div>
        <div class="row actions">
          <button
            v-if="book.pending_control ? book.pending_control.action === 'pause' : canPause(book.state)"
            type="button"
            class="btn"
            :disabled="busy"
            @click="emit('action', 'pause', book)"
          >
            <Pause :size="14" aria-hidden="true" /> {{ book.pending_control ? t('重试暂停', 'Retry pause') : t('暂停', 'Pause') }}
          </button>
          <button
            v-if="book.pending_control ? book.pending_control.action === 'resume' : canResume(book.state)"
            type="button"
            class="btn"
            :disabled="busy"
            @click="emit('action', 'resume', book)"
          >
            <Play :size="14" aria-hidden="true" /> {{ book.pending_control ? t('重试恢复', 'Retry resume') : t('恢复', 'Resume') }}
          </button>
          <button
            v-if="book.pending_control ? book.pending_control.action === 'stop' : canStop(book.state)"
            type="button"
            class="btn danger"
            :disabled="busy"
            @click="askStop()"
          >
            <Square :size="14" aria-hidden="true" /> {{ book.pending_control ? t('重试停止', 'Retry stop') : t('停止', 'Stop') }}
          </button>
          <button type="button" class="btn" :disabled="busy" @click="emit('ai-edit', book)">
            <Sparkles :size="14" aria-hidden="true" /> {{ t('AI 修改', 'AI edit') }}
          </button>
          <button type="button" class="btn" :disabled="busy" @click="emit('duplicate', book)">
            <Copy :size="14" aria-hidden="true" /> {{ t('复制', 'Duplicate') }}
          </button>
          <span v-if="busy" class="pill">{{ t('处理中…', 'Working…') }}</span>
        </div>
      </header>

      <div v-if="confirmStop" class="banner confirm" role="alertdialog" :aria-label="t('确认停止模拟盘', 'Confirm stopping simulation')">
        <div>
          <b>{{ t(`确认停止「${book.name}」？`, `Stop "${book.name}"?`) }}</b>
          {{ t('停止后保留已有持仓、成交与追溯记录，本账户不能恢复；可复制为新账户重新开始。', 'Stopping keeps existing positions, fills and trace records; this account cannot resume. Duplicate it as a new account to start again.') }}
        </div>
        <div class="row">
          <button type="button" class="btn" :disabled="busy" @click="confirmStop = false">{{ t('取消', 'Cancel') }}</button>
          <button type="button" class="btn danger" :disabled="busy" @click="confirmStopNow">
            {{ t('确认停止', 'Confirm stop') }}
          </button>
        </div>
      </div>

      <div class="cards">
        <div class="card">
          <span class="eyebrow">{{ t('账户权益', 'Account equity') }}</span>
          <b class="big">{{ fmtMoney(book.nav) }}</b>
          <span class="muted small">{{ t('本币 · 初始', 'Local currency · initial') }} {{ fmtMoney(book.initial_cash) }}</span>
        </div>
        <div class="card">
          <span class="eyebrow">{{ t('累计收益', 'Total return') }}</span>
          <b
            class="big"
            :class="(book.total_return ?? 0) > 0 ? 'positive' : (book.total_return ?? 0) < 0 ? 'negative' : ''"
          >
            {{ fmtPct(book.total_return) }}
          </b>
          <span class="muted small">{{ t('相对初始资金', 'Relative to initial cash') }}</span>
        </div>
        <div class="card">
          <span class="eyebrow">{{ t('最大回撤', 'Max drawdown') }}</span>
          <b class="big" :class="chart.maxDrawdown > 0 ? 'negative' : ''">{{ drawdownText }}</b>
          <span class="muted small">{{ t('净值峰谷幅度', 'Peak-to-trough NAV move') }}</span>
        </div>
        <div class="card">
          <span class="eyebrow">{{ t('现金', 'Cash') }}</span>
          <b class="big">{{ fmtMoney(book.cash) }}</b>
          <span class="muted small">{{ t('可用现金', 'Available cash') }}</span>
        </div>
        <div class="card">
          <span class="eyebrow">{{ t('持仓市值', 'Position value') }}</span>
          <b class="big">{{ fmtMoney(positionsTotal) }}</b>
          <span class="muted small">{{ positionCountText(positions.length) }}</span>
        </div>
        <div class="card">
          <span class="eyebrow">{{ t('事件进度', 'Event progress') }}</span>
          <b class="big">{{ eventProgress }}</b>
          <span class="muted small">{{ t('seq / 事件数', 'seq / events') }} · revision {{ book.revision }}</span>
        </div>
      </div>

      <div class="panel config-panel">
        <div class="config-grid">
          <div><span class="eyebrow">{{ t('策略方案', 'Strategy plan') }}</span><b><span :title="book.strategy">{{ strategyLabel(book.strategy) }}</span></b></div>
          <div><span class="eyebrow">{{ t('策略摘要', 'Strategy digest') }}</span><span class="mono">{{ shortSha(book.strategy_sha, 16) }}</span></div>
          <div><span class="eyebrow">{{ t('运行区间', 'Window') }}</span><span>{{ windowText }}</span></div>
          <div><span class="eyebrow">{{ t('比较基准', 'Benchmark') }}</span><span>{{ benchmark }}</span></div>
          <div>
            <span class="eyebrow">{{ t('交易成本', 'Trading costs') }}</span>
            <span>
              {{ t('佣金', 'Fee') }} {{ feeBps === null ? '—' : `${feeBps} bp` }} · {{ t('滑点', 'Slippage') }}
              {{ slippageBps === null ? '—' : `${slippageBps} bp` }}
            </span>
          </div>
          <div>
            <span class="eyebrow">{{ t('标的范围', 'Symbols') }}</span>
            <span>{{ symbolCount === null ? '—' : symbolCountText(symbolCount) }}</span>
          </div>
        </div>
        <p class="muted hint">{{ modeHintText(modeValue) }} {{ t('每盘独立账本，暂停或关闭页面不影响后台记录。', 'Each book has its own ledger; pausing or closing the page does not affect background records.') }}</p>
      </div>

      <div class="panel tabs-panel">
        <div class="tabs" role="tablist" :aria-label="t('账户明细', 'Account details')">
          <button
            type="button"
            role="tab"
            class="tab"
            :class="{ on: tab === 'nav' }"
            :aria-selected="tab === 'nav'"
            @click="tab = 'nav'"
          >
            {{ t('净值曲线', 'NAV curve') }}
          </button>
          <button
            type="button"
            role="tab"
            class="tab"
            :class="{ on: tab === 'positions' }"
            :aria-selected="tab === 'positions'"
            @click="tab = 'positions'"
          >
            {{ t('持仓', 'Positions') }} <span class="count">{{ positions.length }}</span>
          </button>
          <button
            type="button"
            role="tab"
            class="tab"
            :class="{ on: tab === 'orders' }"
            :aria-selected="tab === 'orders'"
            @click="tab = 'orders'"
          >
            {{ t('订单', 'Orders') }} <span class="count">{{ orders.length }}</span>
          </button>
          <button
            type="button"
            role="tab"
            class="tab"
            :class="{ on: tab === 'fills' }"
            :aria-selected="tab === 'fills'"
            @click="tab = 'fills'"
          >
            {{ t('成交与追溯', 'Fills & trace') }} <span class="count">{{ fills.length }}</span>
          </button>
        </div>

        <div v-if="tab === 'nav'" class="tab-body" role="tabpanel">
          <div v-if="chart.status === 'empty'" class="banner">{{ t('暂无净值记录。账户产生事件后这里会显示收益曲线。', 'No NAV records yet. The return curve appears once the account processes events.') }}</div>
          <template v-else>
            <div class="bar chart-head">
              <div class="row summary-line">
                <span>
                  {{ t('区间收益', 'Window return') }}
                  <b :class="chart.lastPct >= 0 ? 'positive' : 'negative'">
                    {{ fmtPct(chart.lastPct / 100) }}
                  </b>
                </span>
                <span v-if="chart.benchmarkPct && benchmarkLastPct !== null">
                  {{ t('基准收益', 'Benchmark return') }}
                  <b :class="benchmarkLastPct >= 0 ? 'positive' : 'negative'">
                    {{ fmtPct(benchmarkLastPct / 100) }}
                  </b>
                </span>
                <span>{{ t('最大回撤', 'Max drawdown') }} <b :class="chart.maxDrawdown > 0 ? 'negative' : ''">{{ drawdownText }}</b></span>
                <span class="muted">{{ t(`${chart.axis.length} 个净值快照`, `${chart.axis.length} NAV snapshots`) }} · {{ fmtDate(chart.axis[0]) }} {{ t('至', 'to') }} {{ fmtDate(chart.axis[chart.axis.length - 1]) }}</span>
              </div>
            </div>
            <div class="row legend-line">
              <span class="legend-item"><i class="line-dot" aria-hidden="true"></i>{{ t('账户净值（首日归一）', 'Account NAV (normalized to day one)') }}</span>
              <span v-if="chart.benchmarkPct" class="legend-item">
                <i class="line-dot dashed" aria-hidden="true"></i>{{ t(`基准 ${benchmark}（首日归一）`, `Benchmark ${benchmark} (normalized to day one)`) }}
              </span>
              <span v-else class="muted">{{ t('该账户净值记录未包含基准数据', "This account's NAV records do not include benchmark data") }}</span>
            </div>
            <LineChart
              :axis="chart.axis"
              :series="chartSeries"
              unit="pct"
              :aria-label="t(`${book.name} 净值累计收益曲线`, `${book.name} cumulative return curve`)"
            />
          </template>
        </div>

        <div v-else-if="tab === 'positions'" class="tab-body" role="tabpanel">
          <div v-if="!positions.length" class="banner">{{ t('当前没有持仓。', 'No open positions.') }}</div>
          <div v-else class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{{ t('证券', 'Symbol') }}</th>
                  <th class="num">{{ t('数量', 'Quantity') }}</th>
                  <th class="num">{{ t('最新价', 'Last price') }}</th>
                  <th class="num">{{ t('市值', 'Market value') }}</th>
                  <th>{{ t('价格时间', 'Price time') }}</th>
                  <th>{{ t('估值状态', 'Valuation') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="pos in positions" :key="pos.sid">
                  <td class="mono">{{ pos.sid }}</td>
                  <td class="num">{{ fmtQty(pos.quantity) }}</td>
                  <td class="num">{{ fmtPrice(pos.last_price) }}</td>
                  <td class="num">{{ fmtMoney(pos.market_value) }}</td>
                  <td>{{ fmtDateTime(pos.last_price_at) }}</td>
                  <td>
                    <span v-if="pos.stale" class="pill tone-wait">{{ t('陈旧价格', 'Stale price') }}</span>
                    <span v-else class="pill tone-ok">{{ t('正常', 'Normal') }}</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div v-else-if="tab === 'orders'" class="tab-body" role="tabpanel">
          <div v-if="!ordersView.length" class="banner">{{ t('暂无订单记录。', 'No orders yet.') }}</div>
          <div v-else class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{{ t('时间', 'Time') }}</th>
                  <th>{{ t('订单号', 'Order ID') }}</th>
                  <th>{{ t('证券', 'Symbol') }}</th>
                  <th>{{ t('方向', 'Side') }}</th>
                  <th class="num">{{ t('数量', 'Quantity') }}</th>
                  <th class="num">{{ t('已成交', 'Filled') }}</th>
                  <th class="num">{{ t('已撤', 'Cancelled') }}</th>
                  <th>{{ t('状态', 'Status') }}</th>
                  <th>{{ t('原因', 'Reason') }}</th>
                  <th>{{ t('追溯', 'Trace') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="item in ordersView" :key="orderRef(item.row) + ':' + (item.row.seq ?? '')">
                  <td class="nowrap">{{ fmtDateTime(item.row.at) }}</td>
                  <td class="mono">{{ orderRef(item.row) }}</td>
                  <td class="mono">{{ item.row.sid ?? '—' }}</td>
                  <td :class="sideClass(item.row.side)">{{ sideLabel(item.row.side) }}</td>
                  <td class="num">{{ fmtQty(item.row.quantity) }}</td>
                  <td class="num">{{ fmtQty(item.row.filled_quantity) }}</td>
                  <td class="num">{{ fmtQty(item.row.cancelled_quantity) }}</td>
                  <td>{{ item.row.status ?? '—' }}</td>
                  <td>{{ item.row.reason ?? '—' }}</td>
                  <td>
                    <details v-if="item.trace.length" class="trace">
                      <summary>{{ t('查看', 'View') }}</summary>
                      <dl>
                        <template v-for="entry in item.trace" :key="entry.key">
                          <dt>{{ entry.key }}</dt>
                          <dd>{{ entry.value }}</dd>
                        </template>
                      </dl>
                    </details>
                    <span v-else class="muted">—</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div v-else class="tab-body" role="tabpanel">
          <div v-if="!fillsView.length" class="banner">{{ t('暂无成交记录。', 'No fills yet.') }}</div>
          <div v-else class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{{ t('时间', 'Time') }}</th>
                  <th>{{ t('成交号', 'Fill ID') }}</th>
                  <th>{{ t('订单号', 'Order ID') }}</th>
                  <th>{{ t('证券', 'Symbol') }}</th>
                  <th>{{ t('方向', 'Side') }}</th>
                  <th class="num">{{ t('数量', 'Quantity') }}</th>
                  <th class="num">{{ t('成交价', 'Fill price') }}</th>
                  <th class="num">{{ t('费用', 'Fee') }}</th>
                  <th class="num">{{ t('滑点', 'Slippage') }}</th>
                  <th>{{ t('追溯', 'Trace') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="item in fillsView" :key="fillRef(item.row) + ':' + (item.row.seq ?? '')">
                  <td class="nowrap">{{ fmtDateTime(item.row.at) }}</td>
                  <td class="mono">{{ fillRef(item.row) }}</td>
                  <td class="mono">{{ item.row.order_id ?? '—' }}</td>
                  <td class="mono">{{ item.row.sid ?? '—' }}</td>
                  <td :class="sideClass(item.row.side)">{{ sideLabel(item.row.side) }}</td>
                  <td class="num">{{ fmtQty(item.row.quantity) }}</td>
                  <td class="num">{{ fmtPrice(item.row.fill_price) }}</td>
                  <td class="num">{{ fmtMoney(item.row.fee) }}</td>
                  <td class="num">{{ fmtMoney(item.row.slippage) }}</td>
                  <td>
                    <details v-if="item.trace.length" class="trace">
                      <summary>{{ t('查看追溯', 'View trace') }}</summary>
                      <dl>
                        <template v-for="entry in item.trace" :key="entry.key">
                          <dt>{{ entry.key }}</dt>
                          <dd>{{ entry.value }}</dd>
                        </template>
                      </dl>
                    </details>
                    <span v-else class="muted">{{ t('无附加追溯', 'No extra trace') }}</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
.detail {
  display: block;
  min-width: 0;
}
.head {
  margin: 4px 0 8px;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.back {
  padding-left: 8px;
}
.title-row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}
.title-block {
  min-width: 0;
}
.title-line {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 2px;
}
.title-line h1 {
  margin: 0;
  font-size: 22px;
  letter-spacing: -0.02em;
  color: var(--ink);
}
.meta-line {
  margin: 5px 0 0;
  font-size: 12px;
}
.mono {
  font-family: var(--mono);
  font-size: 12px;
}
.actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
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
  background: var(--paper);
  color: var(--muted);
}
.banner {
  padding: 14px 16px;
  border-radius: 10px;
  background: var(--surface-alt);
  font-size: 13px;
  margin: 10px 0;
}
.confirm {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  border-left: 3px solid var(--red);
}
.cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
  margin: 12px 0;
}
.card {
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--surface);
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}
.card .big {
  font-size: 21px;
  font-weight: 660;
  letter-spacing: -0.02em;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}
.small {
  font-size: 11px;
}
.eyebrow {
  font-size: 11px;
  letter-spacing: 0.04em;
  color: var(--muted);
  display: block;
}
.config-panel {
  margin: 12px 0;
}
.config-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 12px 18px;
}
.config-grid > div {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 13px;
  min-width: 0;
  overflow-wrap: anywhere;
}
.hint {
  margin: 12px 0 0;
  font-size: 12px;
}
.tabs-panel {
  margin-top: 12px;
}
.tabs {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
  border-bottom: 1px solid var(--line);
  margin-bottom: 12px;
}
.tab {
  appearance: none;
  border: 0;
  border-bottom: 2px solid transparent;
  background: transparent;
  padding: 8px 10px;
  font: inherit;
  font-size: 13px;
  color: var(--muted);
  cursor: pointer;
  border-radius: 6px 6px 0 0;
  white-space: nowrap;
}
.tab:hover {
  color: var(--ink);
  background: var(--surface-alt);
}
.tab.on {
  color: var(--ink);
  border-bottom-color: var(--accent);
  font-weight: 660;
}
.tab .count {
  display: inline-block;
  min-width: 18px;
  padding: 0 5px;
  border-radius: 999px;
  background: var(--surface-alt);
  font-size: 11px;
  text-align: center;
  color: var(--muted);
}
.chart-head {
  margin-bottom: 6px;
}
.summary-line {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
  font-size: 13px;
  align-items: center;
}
.legend-line {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
  font-size: 12px;
  margin: 6px 0 8px;
}
.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.line-dot {
  display: inline-block;
  width: 20px;
  height: 0;
  border-top: 2.2px solid var(--accent);
  vertical-align: middle;
}
.line-dot.dashed {
  border-top: 2px dashed var(--blue);
}
.chart-box {
  min-width: 0;
}
.table-wrap {
  width: 100%;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  min-width: 640px;
}
th,
td {
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid var(--line);
  vertical-align: top;
  white-space: nowrap;
}
th {
  font-size: 11px;
  font-weight: 620;
  letter-spacing: 0.03em;
  color: var(--muted);
}
tbody tr:last-child td {
  border-bottom: 0;
}
th.num,
td.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.nowrap {
  white-space: nowrap;
}
.trace summary {
  cursor: pointer;
  color: var(--accent);
  font-size: 12px;
}
.trace dl {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 3px 10px;
  margin: 8px 0 2px;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--surface-alt);
  white-space: normal;
  max-width: 360px;
}
.trace dt {
  color: var(--muted);
  font-size: 11px;
}
.trace dd {
  margin: 0;
  font-family: var(--mono);
  font-size: 11px;
  overflow-wrap: anywhere;
}
.state-box {
  padding: 24px 20px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  align-items: flex-start;
}
.alert {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--red);
  font-size: 13px;
}
@media (max-width: 620px) {
  .title-line h1 {
    font-size: 19px;
  }
  .card .big {
    font-size: 18px;
  }
  .card {
    padding: 11px;
  }
  .cards {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
  }
}
</style>
