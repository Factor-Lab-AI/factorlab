<script setup lang="ts">
import { computed } from 'vue'
import { useQueries } from '@tanstack/vue-query'
import { X } from 'lucide-vue-next'
import { get } from '../api'
import { t } from '../studio/i18n'
import { buildCommonCompare, errText, fmtDate, fmtDateTime, fmtPct, shortSha } from './lib'
import type { CompareLine } from './lib'
import type { BookDetail } from './types'
import LineChart from './LineChart.vue'

const SERIES_TOKENS = [
  'var(--accent)',
  'var(--blue)',
  'var(--amber)',
  'var(--violet)',
  'var(--red)',
  'var(--soft)',
]

const props = defineProps<{ ids: string[] }>()
const emit = defineEmits<{ clear: [] }>()

const combined = useQueries({
  queries: () =>
    props.ids.map((id) => ({
      queryKey: ['books', id] as const,
      queryFn: () => get<BookDetail>(`/api/studio/books/${encodeURIComponent(id)}`),
    })),
  combine: (rows) => {
    const inputs = rows.flatMap((row) => {
      const data = row.data
      if (!data) return []
      return [{ account_id: data.account_id, name: data.name, points: data.nav_history ?? [] }]
    })
    return {
      compare: buildCommonCompare(inputs),
      pending: rows.some((row) => row.isPending),
      errors: rows.filter((row) => row.isError).map((row) => errText(row.error)),
    }
  },
})

const view = computed(() => combined.value)
const compare = computed(() => view.value.compare)
const displayLines = computed(() =>
  compare.value.lines.map((line, index) => ({
    ...line,
    color: SERIES_TOKENS[index % SERIES_TOKENS.length],
  })),
)
const series = computed(() =>
  displayLines.value.map((line) => ({
    name: line.name,
    color: line.color,
    values: line.values,
    markerIndices: line.carried,
  })),
)
const tradingDays = computed(() => (compare.value.status === 'ok' ? Math.max(0, compare.value.axis.length - 1) : 0))
const hasCarried = computed(() => displayLines.value.some((line) => line.carried.length > 0))

function errorText(msg: string): string {
  return msg === '请求失败' ? t('请求失败', 'Request failed') : msg
}

function carriedDates(line: CompareLine): string {
  const dates = line.carried.map((i) => fmtDate(compare.value.axis[i] ?? ''))
  const sep = t('、', ', ')
  if (dates.length <= 8) return dates.join(sep)
  return t(
    `${dates.slice(0, 8).join(sep)} 等 ${dates.length} 点`,
    `${dates.slice(0, 8).join(sep)}, ${dates.length} points total`,
  )
}

function carriedPill(count: number): string {
  return t(`沿用 ${count} 点`, `${count} ${count === 1 ? 'carried point' : 'carried points'}`)
}

function carriedPointCount(count: number): string {
  return t(`${count} 点`, `${count} ${count === 1 ? 'point' : 'points'}`)
}
</script>

<template>
  <section class="panel compare" :aria-label="t('共同区间归一对比', 'Normalized comparison over shared window')">
    <div class="bar">
      <div>
        <h2>{{ t('共同区间归一对比', 'Shared-window normalized comparison') }}</h2>
        <p class="muted sub">
          <template v-if="compare.status === 'ok'">
            {{ t('共同区间：', 'Shared window:') }}<b class="window">{{ fmtDateTime(compare.start) }} {{ t('至', 'to') }} {{ fmtDateTime(compare.end) }}</b>
            · {{ t('起点归零', 'Rebased to zero') }} · {{ t(`${tradingDays} 个交易日`, `${tradingDays} trading days`) }} · {{ t('在此区间外的时间点不参与对比', 'Points outside this window are excluded') }}
          </template>
          <template v-else>{{ t('仅比较所选账户时间区间的交集（各账户首尾净值时间的交集）', "Compares only the overlap of selected accounts' windows (intersection of their first and last NAV times)") }}</template>
        </p>
      </div>
      <div class="row">
        <span v-if="view.pending && props.ids.length" class="pill">{{ t('读取中…', 'Loading…') }}</span>
        <button v-if="props.ids.length" type="button" class="btn mini" @click="emit('clear')">
          <X :size="14" aria-hidden="true" /> {{ t('清空对比', 'Clear comparison') }}
        </button>
      </div>
    </div>

    <div v-if="!props.ids.length" class="banner">
      {{ t('勾选下方账户，在同一段时间区间内比较累计收益。', 'Select accounts below to compare cumulative returns over a shared window.') }}
    </div>
    <template v-else>
      <div v-if="view.errors.length" class="alert" role="alert">
        <div v-for="(msg, i) in view.errors" :key="i">{{ errorText(msg) }}</div>
      </div>
      <div v-if="compare.status === 'empty'" class="banner">
        <template v-if="view.pending">{{ t('正在读取所选账户的净值…', 'Loading NAV for selected accounts…') }}</template>
        <template v-else>{{ t('所选账户暂无可用净值记录。', 'Selected accounts have no usable NAV records yet.') }}</template>
      </div>
      <div v-else-if="compare.status === 'no-overlap'" class="banner">
        {{ t('所选账户尚无共同的时间区间（各盘起止时间不同，或尚未推进到同一交易日）。', 'Selected accounts have no shared window yet (their start/end times differ, or they have not advanced to the same trading day).') }}
      </div>
      <template v-else>
        <div class="chart-box">
          <LineChart
            :axis="compare.axis"
            :series="series"
            unit="pct"
            :aria-label="t('所选模拟盘共同区间累计收益曲线', 'Cumulative return curves of selected simulations over the shared window')"
          />
        </div>
        <div class="legend">
          <div v-for="line in displayLines" :key="line.account_id" class="legend-item">
            <i class="dot" :style="{ background: line.color }" aria-hidden="true"></i>
            <span class="legend-name">{{ line.name }}</span>
            <span class="code">{{ shortSha(line.account_id, 12) }}</span>
            <span v-if="line.carried.length" class="pill carry-pill">{{ carriedPill(line.carried.length) }}</span>
            <b :class="line.lastPct >= 0 ? 'positive' : 'negative'">{{ fmtPct(line.lastPct / 100) }}</b>
          </div>
        </div>
        <div class="carry-note" role="note">
          <template v-if="hasCarried">
            <b>{{ t('沿用净值点', 'Carried NAV points') }}</b>{{ t('（空心圆点）：账户在该共同区间时间点没有自身净值快照，沿用上一可得净值，非当日新估值。', ' (hollow circles): the account has no NAV snapshot at that shared-window time, so the previous available NAV is carried forward; it is not a new valuation for that day.') }}
            <ul class="carry-list">
              <li v-for="line in displayLines" :key="line.account_id">
                <i class="dot" :style="{ background: line.color }" aria-hidden="true"></i>
                {{ line.name }}{{ t('：', ': ') }}<template v-if="line.carried.length">{{ carriedPointCount(line.carried.length) }}{{ t('（', ' (') }}{{ carriedDates(line) }}{{ t('）', ')') }}</template><template v-else>{{ t('无沿用点（时间点完全对齐）', 'No carried points (timestamps fully aligned)') }}</template>
              </li>
            </ul>
          </template>
          <template v-else>
            <b>{{ t('沿用净值点', 'Carried NAV points') }}</b>{{ t('：无。所选账户在共同区间内的时间点完全对齐，每条曲线均为各账户自身净值快照。', ": none. Selected accounts align exactly on all timestamps in the shared window; every curve uses each account's own NAV snapshot.") }}
          </template>
        </div>
      </template>
    </template>
  </section>
</template>

<style scoped>
.compare {
  margin: 14px 0;
}
.sub {
  margin: 3px 0 0;
  font-size: 12px;
}
.bar {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.chart-box {
  margin-top: 12px;
  min-width: 0;
}
.legend {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 18px;
  margin-top: 10px;
  font-size: 13px;
}
.carry-pill {
  font-size: 10px;
  padding: 1px 6px;
}
.window {
  color: var(--ink);
  font-weight: 600;
}
.carry-note {
  margin-top: 10px;
  padding: 9px 12px;
  border-radius: 9px;
  background: var(--surface-alt);
  font-size: 12px;
  color: var(--muted);
  line-height: 1.6;
}
.carry-note b {
  color: var(--ink);
}
.carry-list {
  list-style: none;
  margin: 4px 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.carry-list .dot {
  display: inline-block;
  margin-right: 4px;
}
.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex: none;
}
.legend-name {
  font-weight: 600;
}
.code {
  font-size: 11px;
  color: var(--muted);
}
.banner {
  margin-top: 12px;
  padding: 14px 16px;
  border-radius: 10px;
  background: var(--surface-alt);
  color: var(--muted);
  font-size: 13px;
}
.alert {
  margin-top: 10px;
  color: var(--red);
  font-size: 13px;
}
@media (max-width: 620px) {
  .legend {
    flex-direction: column;
    gap: 6px;
  }
}
</style>
