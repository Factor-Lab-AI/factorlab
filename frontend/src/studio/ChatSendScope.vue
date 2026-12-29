<script setup lang="ts">
import { ref, watch } from 'vue'
import { ChevronDown } from 'lucide-vue-next'
import type { ModelChoice } from '../production/types'
import { effortPair, shortSha } from '../production/logic'
import { modelDisplayLabel } from './chat-model-display'
import { t } from './i18n'

const props = defineProps<{
  choice: ModelChoice
  channelName: string
  message: string
  skill: { name: string, sha256: string }
  layer: string
}>()
const details = ref<HTMLDetailsElement>()
function collapse(restoreFocus = false) {
  if (!details.value?.open) return
  details.value.open = false
  if (restoreFocus) details.value.querySelector('summary')?.focus({ preventScroll: true })
}
watch(() => props.message, text => { if (!text) collapse() })
</script>

<template>
  <details ref="details" class="model-note send-scope" data-send-scope @keydown.esc.stop="collapse(true)">
    <summary data-scope-toggle>
      <span>{{ t('发送至 ', 'Send to ') }}<strong>{{ channelName }}</strong></span>
      <span class="scope-context">{{ layer === 'L1' ? t('本轮文本与数据摘要', 'Message and data summary')
        : t('本轮文本与配置', 'Message and settings') }}</span>
      <span class="scope-link"><span class="more">{{ t('查看范围', 'View scope') }}</span><span class="less">{{ t('收起范围', 'Hide scope') }}</span>
        <ChevronDown :size="12" aria-hidden="true" /></span>
    </summary>
    <div class="confirm-scope" tabindex="0">
      <p>{{ t('点击发送或按 Enter 即确认将本轮内容发送至外部模型，可能产生费用。', 'Click Send or press Enter to send this turn to the external model. Charges may apply.') }}</p>
      <dl class="confirm-model">
        <dt>{{ t('通道', 'Channel') }}</dt><dd>{{ channelName }} · {{ choice.provider }}</dd>
        <dt>{{ t('模型', 'Model') }}</dt><dd>{{ modelDisplayLabel(choice.model, t) }} · {{ t(...effortPair(choice.effort)) }}</dd>
        <dt>{{ t('配置版本', 'Revision') }}</dt><dd><code>{{ choice.revision }}</code></dd>
        <dt>{{ t('层级与 Skill', 'Layer and Skill') }}</dt><dd>{{ layer }} · {{ skill.name }} · {{ shortSha(skill.sha256) }}</dd>
      </dl>
      <h3>{{ t('本轮文本', 'Message for this round') }}</h3>
      <pre class="confirm-message">{{ message || t('尚未输入', 'No message yet') }}</pre>
      <slot />
    </div>
  </details>
</template>

<style scoped>
.model-note.send-scope { text-align: left; min-width: 0; font-size: 12px; color: var(--muted); }
summary {
  display: flex; align-items: center; justify-content: center; gap: 10px; min-height: 26px;
  cursor: pointer; list-style: none; flex-wrap: wrap; row-gap: 1px; overflow-wrap: anywhere;
}
summary::-webkit-details-marker { display: none; }
strong { font-weight: 550; color: var(--soft); }
.scope-link { display: inline-flex; gap: 3px; align-items: center; color: var(--accent); white-space: nowrap; }
.less, [open] .more { display: none; }
[open] .less { display: inline; }
[open] svg { transform: rotate(180deg); }
.confirm-scope {
  margin-top: 5px; max-height: min(260px, 30dvh); padding: 14px 16px; background: var(--surface);
  border: 1px solid var(--line); border-radius: 10px; color: var(--soft); text-align: left;
  overflow: auto; overflow-wrap: anywhere; overscroll-behavior: contain;
}
.confirm-model { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 4px 14px; margin-block: 10px; }
dt { color: var(--muted); }
dd { min-width: 0; margin: 0; }
h3 { font-size: 13px; margin-bottom: 4px; }
.confirm-message { white-space: pre-wrap; margin: 0; padding: 8px; overflow-wrap: anywhere; }
@media (pointer: coarse) { summary { min-height: 34px; } }
@media (max-width: 440px) {
  summary { gap: 6px; font-size: 11px; }
  .confirm-scope { padding: 10px; }
}
</style>
