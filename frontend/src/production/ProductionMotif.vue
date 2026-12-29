<script setup lang="ts">
import { computed } from 'vue'

const stems = [15, 21, 19, 28, 23, 31, 29, 42, 37, 44, 51, 46, 53, 50, 60, 61, 46, 39, 49, 53, 62, 52, 44, 39, 47, 45, 56, 70, 60, 72, 73, 78, 75, 85, 79, 89, 84]

const candles = computed(() => stems.slice(1).map((value, index) => {
  const x = 10 + index * 11
  const previous = stems[index]
  const y = 80 - value * 0.7
  const previousY = 80 - previous * 0.7
  const top = Math.min(y, previousY)
  const bottom = Math.max(y, previousY)
  const color = value > previous ? '#54ddc7' : '#77a9f8'
  return {
    x,
    top,
    height: Math.max(bottom - top, 2),
    color,
    line: `M${x} ${top - 2 - (index % 4)}V${bottom + 3 + (index % 5)}`,
  }
}))
</script>

<template>
  <div class="motif" aria-hidden="true">
    <svg class="tape" viewBox="0 0 408 100" aria-hidden="true">
      <defs>
        <linearGradient id="dim">
          <stop stop-color="white" stop-opacity="0"/>
          <stop offset=".32" stop-color="white"/>
          <stop offset=".5" stop-color="white" stop-opacity=".05"/>
          <stop offset=".68" stop-color="white"/>
          <stop offset="1" stop-color="white" stop-opacity="0"/>
        </linearGradient>
        <mask id="fade"><rect width="408" height="100" fill="url(#dim)"/></mask>
      </defs>
      <g mask="url(#fade)">
        <path fill="none" stroke="#26384e" stroke-width=".65" stroke-dasharray="2 4" d="M0 24H408M0 48H408M0 72H408"/>
        <g v-for="(candle, index) in candles" :key="index" :stroke="candle.color" :fill="candle.color" stroke-width="1">
          <path :d="candle.line"/>
          <rect :x="candle.x - 2" :y="candle.top" rx=".8" width="4" :height="candle.height"/>
        </g>
      </g>
    </svg>
    <svg class="core" viewBox="0 0 76 76" fill="none" aria-hidden="true">
      <defs>
        <linearGradient id="coreline" x2=".35" y2="1">
          <stop stop-color="#b2fff1"/>
          <stop offset=".56" stop-color="#4fe1cf"/>
          <stop offset="1" stop-color="#62abed"/>
        </linearGradient>
      </defs>
      <g fill="#0d242e" stroke="url(#coreline)" stroke-width="2.2" stroke-linejoin="round">
        <path d="M14 39L35 51L56 39V49L35 61L14 49Z"/>
        <path d="M14 27L35 39L56 27V37L35 49L14 37Z"/>
        <path d="M14 25L35 13L56 25L35 37Z" fill="#194849"/>
      </g>
      <path d="M35 40V47M35 52V59" stroke="#54d2cc" stroke-width="2"/>
      <path d="M57 4Q58 15 68 16Q58 17 57 28Q56 17 46 16Q56 15 57 4Z" fill="#8ffce9" stroke="#0c1924" stroke-width="2.7" stroke-linejoin="round"/>
      <path d="M64 31v8m-4-4h8" stroke="#8ffce9" stroke-width="2" stroke-linecap="round"/>
    </svg>
  </div>
</template>

<style scoped>
.motif {
  position: relative;
  width: min(412px, 96%);
  height: 102px;
  display: grid;
  place-items: center;
  pointer-events: none;
  margin-bottom: 4px;
}
.motif:before {
  content: "";
  position: absolute;
  inset: -68px -10%;
  background: radial-gradient(ellipse at center, rgba(38, 147, 154, .105), transparent 65%);
  z-index: -1;
}
.motif .tape {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  opacity: .58;
}
.motif .core {
  width: 81px;
  height: 81px;
  position: relative;
  display: block;
  filter: drop-shadow(0 3px 14px #32e6ca1d);
}
@media (max-width: 760px) {
  .motif { height: 82px; }
  .motif .core { width: 70px; height: 70px; }
}
@media (max-width: 650px) {
  .motif::before { inset-inline: 0; }
}
@media (max-width: 380px) {
  .motif { height: 64px; }
  .motif .core { width: 56px; height: 56px; }
}
</style>
