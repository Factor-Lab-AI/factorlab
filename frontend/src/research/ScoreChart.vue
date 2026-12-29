<script setup lang="ts">
import { computed } from 'vue'
import { t } from '../studio/i18n'
import type { Trial } from './types'
import { formatScore, scoreSeries } from './logic'

const props = defineProps<{ trials: Trial[] }>()

const W = 640
const H = 190
const PAD = { left: 64, right: 16, top: 14, bottom: 24 }

const series = computed(() => scoreSeries(props.trials))

const chart = computed(() => {
  const points = series.value.points
  if (!points.length) return null
  const first = points[0].index
  const last = points[points.length - 1].index
  const innerW = W - PAD.left - PAD.right
  const innerH = H - PAD.top - PAD.bottom
  const rawMin = series.value.min
  const rawMax = series.value.max
  const pad = rawMax === rawMin ? Math.max(0.5, Math.abs(rawMax) * 0.1) : (rawMax - rawMin) * 0.12
  const lo = rawMin - pad
  const hi = rawMax + pad
  const x = (index: number) =>
    points.length === 1 || last === first
      ? PAD.left + innerW / 2
      : PAD.left + ((index - first) / (last - first)) * innerW
  const y = (value: number) => PAD.top + ((hi - value) / (hi - lo)) * innerH
  const coords = points.map((point) => ({ point, cx: x(point.index), cy: y(point.score) }))
  let best = coords[0]
  for (const coord of coords) {
    if (coord.point.score > best.point.score) best = coord
  }
  const ticks = [hi, (hi + lo) / 2, lo].map((value) => ({ value, y: y(value) }))
  return {
    coords,
    best,
    polyline: coords.map((c) => `${c.cx.toFixed(1)},${c.cy.toFixed(1)}`).join(' '),
    ticks,
  }
})
</script>

<template>
  <div class="score-chart">
    <div class="row chart-head">
      <span class="muted">{{ t('分数趋势（按试验顺序）', 'Score trend (trial order)') }}</span>
      <span class="muted">{{ t('最佳', 'Best') }} <b class="positive">{{ formatScore(series.best) }}</b></span>
    </div>
    <template v-if="chart">
      <svg
        :viewBox="`0 0 ${W} ${H}`"
        role="img"
        :aria-label="t('试验分数趋势图', 'Trial score trend chart')"
        preserveAspectRatio="xMidYMid meet"
      >
        <g v-for="tick in chart.ticks" :key="tick.value">
          <line
            :x1="PAD.left"
            :x2="W - PAD.right"
            :y1="tick.y"
            :y2="tick.y"
            class="grid"
            :class="{ zero: Math.abs(tick.value) < 1e-12 }"
          />
          <text :x="PAD.left - 8" :y="tick.y + 4" text-anchor="end">{{ formatScore(tick.value) }}</text>
        </g>
        <polyline v-if="chart.coords.length > 1" :points="chart.polyline" class="line" />
        <circle
          v-for="coord in chart.coords"
          :key="coord.point.index"
          :cx="coord.cx"
          :cy="coord.cy"
          :r="coord === chart.best ? 5 : 3"
          :class="coord === chart.best ? 'dot best' : 'dot'"
        >
          <title>{{ coord.point.label }} · {{ formatScore(coord.point.score) }}</title>
        </circle>
      </svg>
      <details class="chart-data">
        <summary>{{ t('试验分数读数', 'Trial score values') }}</summary>
        <ol>
          <li v-for="coord in chart.coords" :key="coord.point.index">
            {{ coord.point.label }} · {{ formatScore(coord.point.score) }}
          </li>
        </ol>
      </details>
    </template>
    <p v-else class="muted chart-empty">
      {{ t('暂无可绘制的分数数据。', 'No scores available to plot yet.') }}
    </p>
  </div>
</template>

<style scoped>
.score-chart {
  display: grid;
  gap: 6px;
  margin: 4px 0 14px;
}
.chart-head {
  justify-content: space-between;
  font-size: 12px;
}
svg {
  display: block;
  width: 100%;
  height: auto;
  overflow: visible;
}
svg text {
  fill: var(--muted);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}
.grid {
  stroke: var(--line);
  stroke-width: 1;
  stroke-dasharray: 3 3;
}
.grid.zero {
  stroke-dasharray: none;
}
.line {
  fill: none;
  stroke: var(--accent);
  stroke-width: 2;
  stroke-linejoin: round;
  stroke-linecap: round;
}
.dot {
  fill: var(--accent);
  stroke: var(--paper);
  stroke-width: 1.5;
}
.dot.best {
  fill: var(--paper);
  stroke: var(--accent);
  stroke-width: 2.5;
}
.chart-empty {
  margin: 0;
  font-size: 13px;
}
.chart-data {
  font-size: 12px;
  color: var(--soft);
}
.chart-data summary {
  cursor: pointer;
  color: var(--accent);
  font-size: 12px;
}
.chart-data ol {
  margin: 6px 0 0;
  padding-left: 20px;
  display: grid;
  gap: 2px;
}
.chart-data li {
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}
</style>
