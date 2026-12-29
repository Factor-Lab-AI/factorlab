<script setup lang="ts">
import { computed } from 'vue'
import { t } from '../studio/i18n'
import { fmtDate, fmtMoney } from './lib'
import type { ChartSeries } from './types'

const props = withDefaults(
  defineProps<{
    axis: string[]
    series: ChartSeries[]
    unit?: 'pct' | 'money'
    height?: number
    ariaLabel?: string
  }>(),
  { unit: 'pct', height: 240 },
)

const W = 720
const PAD = { left: 68, right: 20, top: 16, bottom: 30 }
const plotW = W - PAD.left - PAD.right
const plotH = computed(() => Math.max(80, props.height - PAD.top - PAD.bottom))

const count = computed(() => props.axis.length)
const label = computed(() => props.ariaLabel ?? t('收益曲线', 'Return curve'))

const bounds = computed(() => {
  const values = props.series.flatMap((s) => s.values).filter((v) => Number.isFinite(v))
  if (!values.length) return { min: 0, max: 1 }
  let lo = Math.min(...values)
  let hi = Math.max(...values)
  if (props.unit === 'pct') {
    lo = Math.min(lo, 0)
    hi = Math.max(hi, 0)
  }
  if (lo === hi) {
    const pad = Math.abs(lo) * 0.02 || 1
    return { min: lo - pad, max: hi + pad }
  }
  const pad = (hi - lo) * 0.08
  return { min: lo - pad, max: hi + pad }
})

function xAt(i: number): number {
  if (count.value <= 1) return PAD.left + plotW / 2
  return PAD.left + (plotW * i) / (count.value - 1)
}

function yAt(v: number): number {
  const { min, max } = bounds.value
  if (max === min) return PAD.top + plotH.value / 2
  return PAD.top + (plotH.value * (max - v)) / (max - min)
}

const ticks = computed(() => {
  const { min, max } = bounds.value
  const list: number[] = []
  for (let i = 0; i <= 4; i++) list.push(max - ((max - min) * i) / 4)
  return list
})

function tickLabel(v: number): string {
  if (props.unit === 'money') return fmtMoney(v, 0)
  const sign = v > 0 ? '+' : ''
  return `${sign}${v.toFixed(1)}%`
}

const lines = computed(() =>
  props.series.map((s) => ({
    ...s,
    points: s.values
      .slice(0, count.value)
      .map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`)
      .join(' '),
    endX: xAt(Math.min(s.values.length, count.value) - 1),
    endY: yAt(s.values[Math.min(s.values.length, count.value) - 1] ?? 0),
    markers: (s.markerIndices ?? [])
      .filter((i) => Number.isInteger(i) && i >= 0 && i < count.value && i < s.values.length)
      .map((i) => ({ x: xAt(i), y: yAt(s.values[i] ?? 0) })),
  })),
)

const zeroY = computed(() => {
  const { min, max } = bounds.value
  return props.unit === 'pct' && min < 0 && max > 0 ? yAt(0) : null
})
</script>

<template>
  <div class="chart-wrap">
    <div v-if="!axis.length || !series.length" class="banner">
      {{ t('暂无可用曲线数据。', 'No curve data available.') }}
    </div>
    <svg
      v-else
      class="chart"
      :viewBox="`0 0 ${W} ${height}`"
      role="img"
      :aria-label="label"
      preserveAspectRatio="xMidYMid meet"
    >
      <g class="grid">
        <template v-for="(tick, i) in ticks" :key="i">
          <line :x1="PAD.left" :x2="W - PAD.right" :y1="yAt(tick)" :y2="yAt(tick)" />
          <text :x="PAD.left - 8" :y="yAt(tick) + 4" text-anchor="end">{{ tickLabel(tick) }}</text>
        </template>
      </g>
      <line
        v-if="zeroY !== null"
        class="zero"
        :x1="PAD.left"
        :x2="W - PAD.right"
        :y1="zeroY"
        :y2="zeroY"
      />
      <g v-for="line in lines" :key="line.name">
        <polyline
          :points="line.points"
          fill="none"
          :style="{ stroke: line.color }"
          :stroke-width="line.dashed ? 1.6 : 2.2"
          :stroke-dasharray="line.dashed ? '5 4' : undefined"
          stroke-linejoin="round"
          stroke-linecap="round"
        />
        <circle
          v-if="line.values.length"
          :cx="line.endX"
          :cy="line.endY"
          r="3.2"
          :style="{ fill: line.color }"
        />
        <circle
          v-for="(m, mi) in line.markers"
          :key="`m-${mi}`"
          class="marker-dot"
          :cx="m.x"
          :cy="m.y"
          r="3.6"
          :style="{ stroke: line.color }"
          stroke-width="1.8"
        >
          <title>{{ t('沿用上一净值', 'Carried forward from prior NAV') }}</title>
        </circle>
      </g>
      <text :x="xAt(0)" :y="height - 10" :text-anchor="count > 1 ? 'start' : 'middle'">
        {{ fmtDate(axis[0]) }}
      </text>
      <text
        v-if="count > 1"
        :x="xAt(count - 1)"
        :y="height - 10"
        text-anchor="end"
      >
        {{ fmtDate(axis[count - 1]) }}
      </text>
    </svg>
  </div>
</template>

<style scoped>
.chart-wrap {
  width: 100%;
  min-width: 0;
}
.chart {
  display: block;
  width: 100%;
  height: auto;
  overflow: visible;
}
.chart text {
  fill: var(--muted);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}
.chart .grid line {
  stroke: var(--line);
  stroke-width: 1;
  stroke-dasharray: 3 3;
}
.chart .zero {
  stroke: var(--muted);
  stroke-width: 1;
  opacity: 0.45;
}
.marker-dot {
  fill: var(--surface);
}
</style>
