<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowRight, ChevronDown, ChevronUp, Sparkles } from 'lucide-vue-next'
import { t } from '../studio/i18n'
import { diffRows, previewFacts } from './diff'
import type { AssistantMeta, AssistantPreview, PreviewFact, ResearchAssistantConfig } from './types'

const props = defineProps<{
  meta: AssistantMeta
  preview: AssistantPreview
  canStart: boolean
}>()

const emit = defineEmits<{ (e: 'start'): void }>()

interface DisplayFact extends PreviewFact {
  hidden: boolean
}

const RESEARCH_CORE_KEYS = new Set(['plugin', 'budget', 'trials', 'plan', 'seed'])
const L5_CORE_KEYS = new Set([
  'mode', 'window', 'symbols', 'initial_cash', 'fee_bps', 'slippage_bps', 'benchmark',
])
const SHORT_SHA = 12
const SHORT_VALUE = 28

const expanded = ref(false)

const rows = computed(() => diffRows(props.meta.layer, props.meta, props.preview))
const changedRows = computed(() => rows.value.filter(row => row.changed))

const allFacts = computed<DisplayFact[]>(() => {
  const base = previewFacts(props.meta.layer, props.meta, props.preview)
  if (props.meta.layer === 'L5') {
    const core = base
      .filter(fact => L5_CORE_KEYS.has(fact.key))
      .map(fact => ({ ...fact, hidden: false }))
    const byKey = new Map(base.map(fact => [fact.key, fact]))
    const plan = props.meta.plans.find(entry => entry.strategy === props.meta.target) ?? props.meta.plans[0] ?? null
    const planSymbols = plan && plan.symbols.length > 0 ? plan.symbols.join(', ') : '—'
    const planWindow = plan ? `${plan.start} → ${plan.end_excl}` : '—'
    const hidden: DisplayFact[] = []
    const strategy = byKey.get('strategy')
    if (strategy) hidden.push({ ...strategy, hidden: true })
    const strategySha = byKey.get('strategy_sha')
    if (strategySha) hidden.push({ ...strategySha, hidden: true })
    hidden.push({
      key: 'plan_symbols',
      label: t('计划标的', 'Plan symbols'),
      value: planSymbols,
      changed: false,
      hidden: true,
    })
    hidden.push({
      key: 'plan_window',
      label: t('计划区间', 'Plan range'),
      value: planWindow,
      changed: false,
      hidden: true,
    })
    const frequency = byKey.get('frequency')
    if (frequency) hidden.push({ ...frequency, hidden: true })
    return [...core, ...hidden]
  }
  const initial = props.meta.initial as ResearchAssistantConfig
  const config = props.preview.config as ResearchAssistantConfig
  const core = base
    .filter(fact => RESEARCH_CORE_KEYS.has(fact.key) || fact.key.startsWith('param.'))
    .map(fact => ({ ...fact, hidden: false }))
  const secondary = base
    .filter(fact => !RESEARCH_CORE_KEYS.has(fact.key) && !fact.key.startsWith('param.'))
    .map(fact => ({ ...fact, hidden: true }))
  const detail: DisplayFact[] = [
    {
      key: 'generations',
      label: t('最大代数', 'Max generations'),
      value: String(config.generations),
      changed: config.generations !== initial.generations,
      hidden: true,
    },
    {
      key: 'iterations',
      label: t('每代轮数', 'Iterations per generation'),
      value: String(config.iterations),
      changed: config.iterations !== initial.iterations,
      hidden: true,
    },
    {
      key: 'candidates',
      label: t('每轮候选', 'Candidates per iteration'),
      value: String(config.candidates),
      changed: config.candidates !== initial.candidates,
      hidden: true,
    },
  ]
  return [...core, ...detail, ...secondary]
})

const coreFacts = computed(() => allFacts.value.filter(fact => !fact.hidden))
const hiddenFacts = computed(() => allFacts.value.filter(fact => fact.hidden))
const toggleLabel = computed(() => expanded.value ? t('收起', 'Show less') : t('展开全部', 'Show all'))
const statusText = computed(() => changedRows.value.length === 0
  ? t('无变更', 'No changes')
  : t(`已修改 ${changedRows.value.length} 项`, `${changedRows.value.length} changed`))
const startLabel = computed(() => props.meta.layer === 'L5'
  ? t('启动新模拟账户', 'Start new simulation')
  : t('启动新任务', 'Start new study'))

function displayedValue(fact: PreviewFact): string {
  if (expanded.value) return fact.value
  if (fact.key === 'strategy_sha' && fact.value.length > SHORT_SHA) {
    return `${fact.value.slice(0, SHORT_SHA)}…`
  }
  if (fact.value.length > SHORT_VALUE) return `${fact.value.slice(0, SHORT_VALUE)}…`
  return fact.value
}

function start(): void {
  if (!props.canStart) return
  emit('start')
}
</script>

<template>
  <section class="summary-card" data-preview-card>
    <header class="headline">
      <h3>
        <Sparkles class="head-icon" :size="17" aria-hidden="true" />
        <span class="draft-name">{{ preview.config.name }}</span>
        <span class="stage-tag">{{ meta.layer }}</span>
      </h3>
      <span class="preview-status" :class="{ empty: changedRows.length === 0 }">{{ statusText }}</span>
    </header>

    <div class="diff-section" data-diff>
      <h4>{{ t('变更（原值 → 草稿）', 'Changes (original → draft)') }}</h4>
      <div v-if="changedRows.length" class="diff-list">
        <div v-for="row in changedRows" :key="row.key" class="diff-row" :data-key="row.key">
          <span class="diff-label">{{ row.label }}</span>
          <del class="before">{{ row.before }}</del>
          <ArrowRight class="diff-arrow" :size="14" aria-hidden="true" />
          <strong class="after">{{ row.after }}</strong>
        </div>
      </div>
      <p v-else class="diff-empty">{{ t('与原配置一致', 'Same as original settings') }}</p>
    </div>

    <div class="preview-facts" data-facts>
      <div
        v-for="fact in coreFacts"
        :key="fact.key"
        class="fact"
        :class="{ changed: fact.changed }"
        :data-key="fact.key"
        :title="fact.value"
      >
        <small>{{ fact.label }}</small>
        <span :title="fact.value">{{ displayedValue(fact) }}</span>
      </div>
      <template v-if="expanded">
        <div
          v-for="fact in hiddenFacts"
          :key="fact.key"
          class="fact secondary"
          :class="{ changed: fact.changed }"
          :data-key="fact.key"
          :title="fact.value"
        >
          <small>{{ fact.label }}</small>
          <span :title="fact.value">{{ displayedValue(fact) }}</span>
        </div>
      </template>
    </div>

    <div v-if="hiddenFacts.length" class="facts-toggle-row">
      <button
        type="button"
        class="facts-toggle"
        data-action="facts-toggle"
        :aria-expanded="expanded ? 'true' : 'false'"
        :aria-label="toggleLabel"
        @click="expanded = !expanded"
      >
        <ChevronUp v-if="expanded" :size="14" aria-hidden="true" />
        <ChevronDown v-else :size="14" aria-hidden="true" />
        <span>{{ toggleLabel }}</span>
      </button>
    </div>

    <div class="summary-actions">
      <button
        type="button"
        class="btn primary"
        data-action="start-draft"
        :disabled="!canStart"
        @click="start"
      >
        <Sparkles :size="15" aria-hidden="true" />
        {{ startLabel }}
      </button>
    </div>
  </section>
</template>

<style scoped>
.summary-card {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
  max-width: 100%;
  padding: 16px;
  border: 1px solid var(--line, #28374a);
  border-radius: 14px;
  background: var(--surface, #101b29);
  color: var(--ink, #eff5ff);
  overflow-wrap: anywhere;
}
.headline {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  min-width: 0;
}
.headline h3 {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
  min-width: 0;
  margin: 0;
  font-size: 16px;
  line-height: 1.4;
  font-weight: 600;
}
.head-icon { flex: none; color: var(--accent, #4ae3ce); }
.draft-name { min-width: 0; overflow-wrap: anywhere; }
.stage-tag {
  flex: none;
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border: 1px solid #295553;
  border-radius: 999px;
  background: #143639;
  color: var(--accent, #4ae3ce);
  font-size: 11px;
  font-weight: 650;
  letter-spacing: .04em;
}
.preview-status {
  flex: none;
  display: inline-flex;
  align-items: center;
  padding: 4px 9px;
  border: 1px solid #6a3547;
  border-radius: 999px;
  background: #3e2332;
  color: #ffd7dd;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}
.preview-status.empty {
  border-color: #2c3c50;
  background: #172435;
  color: var(--muted, #9badc2);
}
.diff-section {
  min-width: 0;
  padding: 12px;
  border: 1px solid var(--line, #28374a);
  border-radius: 10px;
  background: #0d1724;
}
.diff-section h4 {
  margin: 0 0 10px;
  color: var(--muted, #9badc2);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: .02em;
}
.diff-list { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.diff-row {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 5px 8px;
  min-width: 0;
  font-size: 13px;
  line-height: 1.5;
}
.diff-label {
  flex: none;
  max-width: 100%;
  color: var(--soft, #bbcadb);
  font-weight: 550;
  overflow-wrap: anywhere;
}
.diff-row del.before {
  min-width: 0;
  color: #ffa1ae;
  text-decoration: line-through;
  overflow-wrap: anywhere;
}
.diff-row .diff-arrow {
  flex: none;
  align-self: center;
  color: var(--muted, #9badc2);
}
.diff-row strong.after {
  min-width: 0;
  color: #76e6cb;
  font-weight: 600;
  overflow-wrap: anywhere;
}
.diff-empty {
  margin: 0;
  color: var(--muted, #9badc2);
  font-size: 13px;
}
.preview-facts {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(118px, 1fr));
  gap: 8px;
  min-width: 0;
  max-width: 100%;
}
.fact {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  max-width: 100%;
  padding: 9px 10px;
  border: 1px solid var(--line, #28374a);
  border-radius: 9px;
  background: #101b29;
  overflow-wrap: anywhere;
}
.fact.secondary { background: #0f1a28; }
.fact small {
  display: block;
  color: var(--muted, #9badc2);
  font-size: 11px;
  line-height: 1.35;
  overflow-wrap: anywhere;
}
.fact span {
  display: block;
  min-width: 0;
  color: var(--ink, #eff5ff);
  font-size: 13px;
  line-height: 1.45;
  font-weight: 560;
  overflow-wrap: anywhere;
  word-break: break-word;
}
.fact.changed { border-color: #295553; }
.fact.changed span { color: var(--accent, #4ae3ce); }
.facts-toggle-row {
  display: flex;
  justify-content: flex-start;
  min-width: 0;
  max-width: 100%;
}
.facts-toggle {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 32px;
  max-width: 100%;
  padding: 6px 11px;
  border: 1px solid var(--line, #28374a);
  border-radius: 8px;
  background: var(--control, #16263a);
  color: var(--soft, #bbcadb);
  font-size: 12px;
  font-weight: 560;
  line-height: 1.35;
  overflow-wrap: anywhere;
  cursor: pointer;
}
.facts-toggle:hover { border-color: #4a6581; color: var(--ink, #eff5ff); }
.facts-toggle svg { flex: none; }
.summary-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  min-width: 0;
}
.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-height: 38px;
  max-width: 100%;
  padding: 8px 15px;
  border: 1px solid var(--line, #28374a);
  border-radius: 9px;
  background: var(--control, #16263a);
  color: var(--ink, #eff5ff);
  font-size: 13px;
  font-weight: 600;
  line-height: 1.35;
  overflow-wrap: anywhere;
  cursor: pointer;
}
.btn.primary {
  border-color: #2f6f68;
  background: #143639;
  color: var(--accent, #4ae3ce);
}
.btn.primary:hover:not(:disabled) { background: #18454a; }
.btn:disabled {
  cursor: not-allowed;
  opacity: .55;
}
@media (max-width: 360px) {
  .summary-card { padding: 12px; gap: 11px; }
  .preview-facts { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; }
  .summary-actions .btn { width: 100%; }
}
</style>
