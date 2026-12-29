<script setup lang="ts">
import { toRaw, type Component } from 'vue'
import {
  CalendarDays, ChartCandlestick, FileCode2, FileSpreadsheet, GitBranch, PackageCheck, Sparkles,
} from 'lucide-vue-next'
import { t } from '../studio/i18n'
import type { SuggestionItem } from './types'

const props = defineProps<{ items: readonly SuggestionItem[]; disabled?: boolean }>()
const emit = defineEmits<{ (e: 'pick', item: SuggestionItem): void }>()

const ICONS: Record<string, Component> = {
  example: FileSpreadsheet,
  sample: ChartCandlestick,
  current: GitBranch,
  append: CalendarDays,
  delay: FileCode2,
  rebuild: PackageCheck,
  csv: FileSpreadsheet,
}

function iconFor(item: SuggestionItem): Component {
  return ICONS[item.id] ?? Sparkles
}
function pick(item: SuggestionItem) {
  emit('pick', toRaw(item))
}
</script>

<template>
  <div v-if="props.items.length" class="suggestions" role="group" :aria-label="t('示例建议', 'Example prompts')">
    <button
      v-for="item in props.items"
      :key="item.id"
      type="button"
      class="hint-btn"
      :disabled="props.disabled"
      :aria-label="item.label"
      :title="item.label"
      @click="pick(item)"
    >
      <component :is="iconFor(item)" :size="16" aria-hidden="true" />
      <span>{{ item.label }}</span>
    </button>
  </div>
</template>

<style scoped>
.suggestions {
  display: flex; flex-wrap: wrap; align-items: center; justify-content: center;
  gap: 9px; min-width: 0;
}
.hint-btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 8px; min-height: 35px; max-width: 100%;
  padding: 7px 13px; border: 1px solid #253449; border-radius: 9px; background: #101a28;
  color: #b9cbe1; font-size: 13px; line-height: 1.35; text-align: center; overflow-wrap: anywhere;
}
.hint-btn svg { flex: none; color: #87add5; }
.hint-btn:nth-child(2) svg { color: #65d6c4; }
.hint-btn:nth-child(3) svg { color: #b0a5e8; }
.hint-btn:hover:not(:disabled) { border-color: #4a6581; background: #142335; color: #f3f8ff; }
@media (max-width: 760px) {
  .hint-btn { font-size: 12px; padding: 7px 11px; }
}
@media (max-width: 520px) {
  .suggestions { gap: 7px; }
  .hint-btn { padding: 7px 10px; min-height: 34px; gap: 5px; }
}
@media (max-width: 380px) {
  .hint-btn { font-size: 11px; padding: 5px 8px; }
  .hint-btn svg { width: 14px; height: 14px; }
}
</style>
