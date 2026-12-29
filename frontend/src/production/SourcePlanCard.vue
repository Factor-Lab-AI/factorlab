<script setup lang="ts">
import { computed } from 'vue'
import { CalendarDays, Download, FileCode2, ChevronDown } from 'lucide-vue-next'
import { t } from '../studio/i18n'
import type { SourcePlan } from './types'

const props = defineProps<{ plan: SourcePlan, saved?: boolean }>()
const spec = computed(() => props.plan.spec)
const file = computed(() => 'yfinance_' + spec.value.symbol + '_' + spec.value.days + 'd.py')
const download = computed(() => 'data:text/plain;charset=utf-8,' + encodeURIComponent(props.plan.script))
</script>

<template>
  <section class="source-plan" data-source-plan>
    <div class="headline">
      <h3>{{ spec.symbol }} <span>· yfinance</span></h3>
      <span class="pill">{{ t('未采集', 'Not collected') }}</span>
    </div>
    <p class="window"><CalendarDays :size="16" aria-hidden="true" />
      {{ t('日 K 线', 'Daily OHLCV') }} · {{ t('最近', 'Last') }} {{ spec.days }}
      {{ spec.unit === 'sessions' ? t('个交易日', 'trading sessions') : t('个自然日', 'calendar days') }}
    </p>
    <p>{{ t('按纽约时间取今天之前的完整交易日，休市日不补数据。保存定义不会联网，也不会替换当前行情。',
      'Uses completed sessions before today in New York time. Closed days are skipped. Saving does not fetch data or replace existing prices.') }}</p>
    <details>
      <summary><FileCode2 :size="15" aria-hidden="true" /> {{ t('查看采集脚本', 'Review collection script') }} <ChevronDown :size="14" aria-hidden="true" /></summary>
      <pre tabindex="0">{{ plan.script }}</pre>
    </details>
    <template v-if="saved">
      <p>{{ t('如已获准访问行情，可下载并检查脚本，在独立目录执行以下命令。输出为原始日线和元数据，研究前需另行校验。',
        'With permission to access market data, download and inspect the script and run it in a separate folder. Validate the raw daily bars and metadata before using them in research.') }}</p>
      <code>uv run --script {{ file }} --collect</code>
      <a class="btn" :download="file" :href="download"><Download :size="15" aria-hidden="true" />{{ t('下载采集脚本', 'Download script') }}</a>
    </template>
    <slot />
  </section>
</template>

<style scoped>
.source-plan {
  display: flex; flex-direction: column; gap: 10px; min-width: 0; padding: 16px;
  border: 1px solid var(--line); border-radius: 12px; background: var(--surface);
  color: var(--soft); font-size: 13px; line-height: 1.6; overflow-wrap: anywhere;
}
h3 { color: var(--ink); }
h3 span { color: var(--muted); font-weight: 450; }
.window, summary { display: flex; align-items: center; gap: 6px; }
.window { color: var(--accent); }
summary { cursor: pointer; min-height: 34px; color: var(--ink); list-style: none; }
summary::-webkit-details-marker { display: none; }
[open] summary svg:last-child { transform: rotate(180deg); }
pre { max-height: min(40dvh, 330px); overflow: auto; margin-block: 6px; }
code { color: var(--accent); overflow-wrap: anywhere; }
a { align-self: flex-start; }
</style>
