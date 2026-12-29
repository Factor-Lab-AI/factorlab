<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { AlertCircle, ArrowLeft, Plus, RefreshCw } from 'lucide-vue-next'
import { locale, t } from '../studio/i18n'
import GuideButton from '../studio/GuideButton.vue'
import QuickGuide from '../studio/QuickGuide.vue'
import {
  buildStartPayload,
  defaultStartForm,
  fmtDate,
  fmtDateTime,
  fmtMoney,
  modeHint,
  modeLabel,
  parseSymbols,
  shortSha,
  strategyLabel,
  validateStartForm,
  withPlanDefaults,
} from './lib'
import type { Plan, StartDraft, StartForm, StartPayload } from './types'

const props = defineProps<{
  plans: Plan[]
  draft: StartDraft | null
  pending?: boolean
  error?: string
  plansPending?: boolean
  plansError?: string
}>()

const emit = defineEmits<{
  submit: [payload: StartPayload]
  cancel: []
  reloadPlans: []
}>()

function samePlan(a: Plan, b: Plan): boolean {
  return a.strategy === b.strategy && a.strategy_sha === b.strategy_sha
}

const planOptions = computed<Plan[]>(() => {
  const list = Array.isArray(props.plans) ? [...props.plans] : []
  const draftPlan = props.draft?.plan
  if (draftPlan && !list.some((p) => samePlan(p, draftPlan))) list.unshift(draftPlan)
  return list
})

const EMPTY_DEFAULT_NAME_ZH = '新模拟盘'
const EMPTY_DEFAULT_NAME_EN = 'New simulation'

function defaultFormForLocale(options: Plan[]): StartForm {
  const base = defaultStartForm(options)
  if (locale.value !== 'en') return base
  const first = options[0] ?? null
  const strategy = first && typeof first.strategy === 'string' ? first.strategy : ''
  base.name = strategy ? `${strategyLabel(strategy).slice(0, 49)} simulation` : EMPTY_DEFAULT_NAME_EN
  return base
}

function isUntouchedDefaultName(name: string): boolean {
  const trimmed = name.trim()
  return trimmed === '' || trimmed === EMPTY_DEFAULT_NAME_ZH || trimmed === EMPTY_DEFAULT_NAME_EN
}

function initForm(): StartForm {
  const draft = props.draft
  const options = planOptions.value
  if (draft) {
    const idx = draft.plan ? options.findIndex((p) => samePlan(p, draft.plan as Plan)) : -1
    const plan = draft.plan ?? options[idx]
    return withPlanDefaults(
      {
        name: draft.name,
        mode: draft.mode === 'daily' ? 'daily' : 'replay',
        initial_cash: draft.initial_cash,
        planIndex: idx,
        start: '',
        end_excl: '',
        symbolText: '',
        fee_bps: 0,
        slippage_bps: 0,
      },
      plan ?? null,
    )
  }
  return defaultFormForLocale(options)
}

const form = reactive<StartForm>(initForm())
const localErrors = ref<string[]>([])
// An explicit zero is an edit even when the loading placeholder was also zero.
const editedBeforeLoad = new Set<string>()
function rememberInput(event: Event) {
  if (form.planIndex < 0 && event.target instanceof HTMLInputElement) {
    editedBeforeLoad.add(event.target.name)
  }
}

watch(
  () => props.plans,
  (plans) => {
    if (props.draft || form.planIndex >= 0 || !plans.length) return
    const options = planOptions.value
    if (!options.length) return
    const defaults = defaultFormForLocale(options)
    form.planIndex = 0
    if (isUntouchedDefaultName(form.name)) form.name = defaults.name
    if (!editedBeforeLoad.has('initial_cash')) form.initial_cash = defaults.initial_cash
    if (!editedBeforeLoad.has('start')) form.start = defaults.start
    if (!editedBeforeLoad.has('end_excl')) form.end_excl = defaults.end_excl
    if (!editedBeforeLoad.has('symbols')) form.symbolText = defaults.symbolText
    if (!editedBeforeLoad.has('fee_bps')) form.fee_bps = defaults.fee_bps
    if (!editedBeforeLoad.has('slippage_bps')) form.slippage_bps = defaults.slippage_bps
    editedBeforeLoad.clear()
  },
  { immediate: true },
)

watch(
  () => form.planIndex,
  (idx, prev) => {
    // Initial hydration already merged the user's edits. Only switching plans resets them.
    if (idx === prev || (prev < 0 && !props.draft)) return
    const next = planOptions.value[idx] ?? null
    if (next) Object.assign(form, withPlanDefaults(form, next))
  },
)

watch(
  () => [
    form.name,
    form.mode,
    form.initial_cash,
    form.planIndex,
    form.start,
    form.end_excl,
    form.symbolText,
    form.fee_bps,
    form.slippage_bps,
  ],
  () => {
    localErrors.value = []
  },
)

const selectedPlan = computed<Plan | null>(() => planOptions.value[form.planIndex] ?? null)
const allErrors = computed(() => [...localErrors.value, ...(props.error ? [props.error] : [])])
const symbols = computed(() => parseSymbols(form.symbolText ?? ''))
const shownSymbols = computed(() => symbols.value.slice(0, 16))
const hiddenSymbols = computed(() => Math.max(0, symbols.value.length - shownSymbols.value.length))
const planSymbolCount = computed(() => selectedPlan.value?.symbols.length ?? 0)

function dateValue(v: string | null | undefined): string {
  const d = fmtDate(v)
  return /^\d{4}-\d{2}-\d{2}$/.test(d) ? d : ''
}

function onDate(field: 'start' | 'end_excl', event: Event) {
  const value = (event.target as HTMLInputElement).value
  form[field] = value
}

function onSubmit() {
  if (props.pending) return
  const errors = validateStartForm(form, planOptions.value)
  localErrors.value = errors
  if (errors.length) return
  const payload = buildStartPayload(form, planOptions.value)
  if (!payload) {
    localErrors.value = ['请选择可用的策略方案']
    return
  }
  emit('submit', payload)
}

const MODE_EN: Record<string, string> = {
  '历史回放': 'Historical replay',
  '每日模拟': 'Daily simulation',
}
const MODE_HINT_EN: Record<string, string> = {
  '按历史事件顺序回放，可暂停、恢复与停止。': 'Replays events in historical order; pause, resume and stop are supported.',
  '存档每日模拟，按交易日推进，不提供实时行情。': 'Archived daily simulation advances by trading day; no live quotes.',
}
const STATIC_ERRORS_EN: Record<string, string> = {
  '请求失败': 'Request failed',
  '请选择可用的策略方案': 'Select an available strategy plan',
  '请填写账户名称': 'Enter an account name',
  '账户名称不能超过 60 个字符': 'Account name must be 60 characters or fewer',
  '初始资金必须大于 0': 'Initial cash must be greater than 0',
  '运行方式无效': 'Invalid run mode',
  '起始日期格式无效（YYYY-MM-DD）': 'Invalid start date (YYYY-MM-DD)',
  '结束日期格式无效（YYYY-MM-DD）': 'Invalid end date (YYYY-MM-DD)',
  '起始日期必须早于结束日期（不含）': 'Start date must be before the end date (exclusive)',
  '起始日期不能早于方案区间开始': 'Start date cannot be earlier than the plan start',
  '结束日期不能晚于方案区间结束': 'End date cannot be later than the plan end',
  '请至少填写一个标的': 'Enter at least one symbol',
  '费率必须是不小于 0 的数字': 'Fee must be a number ≥ 0',
  '滑点必须是不小于 0 的数字': 'Slippage must be a number ≥ 0',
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

function errorText(msg: string): string {
  const english = STATIC_ERRORS_EN[msg]
  if (english) return t(msg, english)
  const invalidSymbol = /^标的代码格式无效：(.+)$/.exec(msg)
  if (invalidSymbol) return t(msg, `Invalid symbol code: ${invalidSymbol[1]}`)
  const outside = /^标的不在方案范围内：(.+)$/.exec(msg)
  if (outside) return t(msg, `Symbol not in plan range: ${outside[1]}`)
  return msg
}

function symbolCountText(count: number): string {
  return t(`${count} 只标的`, count === 1 ? '1 symbol' : `${count} symbols`)
}

const oneWayCost = computed<number | null>(() => {
  const fee: unknown = form.fee_bps
  const slippage: unknown = form.slippage_bps
  if (
    typeof fee !== 'number' ||
    typeof slippage !== 'number' ||
    !Number.isFinite(fee) ||
    !Number.isFinite(slippage) ||
    fee < 0 ||
    slippage < 0
  ) {
    return null
  }
  return (10000 * (fee + slippage)) / 10000
})
</script>

<template>
  <section class="create" :aria-label="t('新建模拟盘', 'New simulation')" data-guide-target="books">
    <header class="bar title-row">
      <div class="title-block">
        <div class="eyebrow">{{ t('L5 模拟交易', 'L5 simulated trading') }}</div>
        <h1>{{ props.draft ? t('复制模拟盘', 'Duplicate simulation') : t('新建模拟盘', 'New simulation') }}</h1>
        <p class="muted lead">
          {{
            props.draft
              ? t('沿用来源盘的策略、区间、标的、成本与初始资金生成新账户，可修改名称、运行方式与参数后独立启动。', 'Create a new account from the source book strategy, window, symbols, costs and initial cash; edit the name, run mode and parameters before starting independently.')
              : t('选择已冻结的策略方案，可编辑区间、标的范围、费率与滑点，并设置本金与运行方式。每个模拟盘使用独立账本，可并行开停与对比。', 'Choose a frozen strategy plan, edit the window, symbols, fees and slippage, and set cash and run mode. Each book has an independent ledger for parallel control and comparison.')
          }}
        </p>
      </div>
      <div class="row title-actions">
        <GuideButton topic="books" />
        <button type="button" class="btn" :disabled="props.pending" @click="emit('cancel')">
          <ArrowLeft :size="14" aria-hidden="true" /> {{ t('返回列表', 'Back to list') }}
        </button>
      </div>
    </header>

    <div class="config-layout">
      <form class="panel form-panel" novalidate @input="rememberInput" @submit.prevent="onSubmit">
        <div v-if="props.plansPending && !planOptions.length" class="banner">{{ t('正在读取策略方案…', 'Loading strategy plans…') }}</div>

        <div v-else-if="props.plansError" class="banner error-banner" role="alert">
          <span><AlertCircle :size="14" aria-hidden="true" /> {{ errorText(props.plansError) }}</span>
          <button type="button" class="btn mini" :disabled="props.plansPending" @click="emit('reloadPlans')">
            <RefreshCw :size="13" aria-hidden="true" /> {{ t('重新读取', 'Reload') }}
          </button>
        </div>

        <div v-else-if="!planOptions.length" class="banner">
          {{ t('暂无可用的策略方案。请先在策略层发布回放方案，再回到这里创建模拟盘。', 'No strategy plans available. Publish a replay plan in the strategy layer first, then return to create a simulation.') }}
        </div>

        <div class="field-grid">
          <label class="field wide">
            <span>{{ t('账户名称', 'Account name') }}</span>
            <input
              v-model="form.name"
              name="name"
              type="text"
              maxlength="60"
              autocomplete="off"
              :placeholder="t('例如：核心动量 · 历史回放', 'e.g. Core momentum · Historical replay')"
              :disabled="props.pending"
            />
          </label>

          <label class="field wide">
            <span>{{ t('策略方案', 'Strategy plan') }}</span>
            <select v-model.number="form.planIndex" name="plan" :disabled="props.pending || !planOptions.length">
              <option v-if="form.planIndex < 0" :value="-1" disabled>{{ t('请选择策略方案', 'Select a strategy plan') }}</option>
              <option v-for="(plan, i) in planOptions" :key="plan.strategy + ':' + plan.strategy_sha" :value="i">
                {{ strategyLabel(plan.strategy) }} · {{ fmtDate(plan.start) }} → {{ fmtDate(plan.end_excl) }}
              </option>
            </select>
          </label>

          <label class="field">
            <span>{{ t('运行方式', 'Run mode') }}</span>
            <select v-model="form.mode" name="mode" :disabled="props.pending">
              <option value="replay">{{ modeText('replay') }}</option>
              <option value="daily">{{ modeText('daily') }}</option>
            </select>
          </label>

          <label class="field">
            <span>{{ t('每盘初始资金（本币）', 'Initial cash per book (local currency)') }}</span>
            <input
              v-model.number="form.initial_cash"
              name="initial_cash"
              type="number"
              min="1"
              step="0.01"
              inputmode="decimal"
              :disabled="props.pending"
            />
          </label>
        </div>

        <p class="muted hint">{{ modeHintText(form.mode) }}</p>

        <h2 class="form-section-title">{{ t('区间、标的与成本（可编辑）', 'Window, symbols and costs (editable)') }}</h2>
        <p class="muted hint section-hint">
          {{ t('仅按日粒度', 'Daily granularity only') }} <b>1d</b> {{ t('运行；比较基准由策略方案固定，不可在此修改。切换策略方案时下方可编辑项会重置为该方案默认值。', '; the benchmark is fixed by the strategy plan and cannot be changed here. Switching the plan resets the editable fields below to defaults for that plan.') }}
        </p>

        <div class="field-grid">
          <label class="field">
            <span>{{ t('起始日期（UTC，含）', 'Start date (UTC, inclusive)') }}</span>
            <input
              :value="dateValue(form.start)"
              name="start"
              type="date"
              :disabled="props.pending"
              @input="onDate('start', $event)"
            />
            <small class="muted tiny">{{ t('当前值：', 'Current: ') }}{{ form.start || '—' }}</small>
          </label>

          <label class="field">
            <span>{{ t('结束日期（UTC，不含）', 'End date (UTC, exclusive)') }}</span>
            <input
              :value="dateValue(form.end_excl)"
              name="end_excl"
              type="date"
              :disabled="props.pending"
              @input="onDate('end_excl', $event)"
            />
            <small class="muted tiny">{{ t('当前值：', 'Current: ') }}{{ form.end_excl || '—' }}</small>
          </label>

          <label class="field wide">
            <span>{{ t('标的范围', 'Symbols') }}</span>
            <input
              v-model="form.symbolText"
              name="symbols"
              type="text"
              autocomplete="off"
              spellcheck="false"
              :placeholder="t('用逗号或空格分隔，例如 AAPL, MSFT', 'Separate with commas or spaces, e.g. AAPL, MSFT')"
              :disabled="props.pending"
            />
            <small class="muted tiny">
              {{ t('用逗号或空格分隔；每个标的须为非空代码且在方案范围内', 'Separate with commas or spaces; each symbol must be a non-empty code within the plan range') }}{{ planSymbolCount ? t(`（方案共 ${planSymbolCount} 只可选）`, ` (${planSymbolCount} available)`) : '' }}{{ t('。', '.') }}
            </small>
          </label>

          <div class="cost-group" data-guide-target="costs">
            <label class="field">
              <span>{{ t('费率（bps）', 'Fee (bps)') }}</span>
              <input
                v-model.number="form.fee_bps"
                name="fee_bps"
                type="number"
                min="0"
                step="0.1"
                inputmode="decimal"
                :disabled="props.pending"
              />
            </label>

            <label class="field">
              <span>{{ t('滑点（bps）', 'Slippage (bps)') }}</span>
              <input
                v-model.number="form.slippage_bps"
                name="slippage_bps"
                type="number"
                min="0"
                step="0.1"
                inputmode="decimal"
                :disabled="props.pending"
              />
            </label>
          </div>

          <label class="field">
            <span>{{ t('比较基准（固定）', 'Benchmark (fixed)') }}</span>
            <input :value="selectedPlan?.benchmark ?? '—'" type="text" name="benchmark" readonly disabled />
          </label>

          <label class="field">
            <span>{{ t('运行粒度（固定）', 'Frequency (fixed)') }}</span>
            <input :value="t('1d（日线）', '1d (daily)')" type="text" name="frequency" readonly disabled />
          </label>
        </div>

        <div v-if="selectedPlan" class="plan-box">
          <div class="bar plan-head">
            <div class="row plan-title">
              <b :title="selectedPlan.strategy">{{ strategyLabel(selectedPlan.strategy) }}</b>
              <span class="pill">{{ t('频率 1d（固定）', 'Frequency 1d (fixed)') }}</span>
              <span class="pill">{{ t('基准', 'Benchmark') }} {{ selectedPlan.benchmark || '—' }}{{ t('（固定）', ' (fixed)') }}</span>
            </div>
            <span class="mono muted">SHA {{ shortSha(selectedPlan.strategy_sha, 16) }}</span>
          </div>
          <div class="plan-grid">
            <div>
              <span class="eyebrow">{{ t('运行区间（UTC，右端不含）', 'Window (UTC, end exclusive)') }}</span>
              <span>{{ fmtDate(form.start) }} {{ t('至', 'to') }} {{ fmtDate(form.end_excl) }}</span>
              <span class="muted tiny">{{ fmtDateTime(form.start) }} → {{ fmtDateTime(form.end_excl) }}</span>
            </div>
            <div>
              <span class="eyebrow">{{ t('比较基准（固定）', 'Benchmark (fixed)') }}</span>
              <span>{{ selectedPlan.benchmark || '—' }}</span>
            </div>
            <div>
              <span class="eyebrow">{{ t('交易成本', 'Trading costs') }}</span>
              <span>{{ t('佣金', 'Fee') }} {{ form.fee_bps }} bp · {{ t('滑点', 'Slippage') }} {{ form.slippage_bps }} bp</span>
            </div>
            <div>
              <span class="eyebrow">{{ t('标的范围', 'Symbols') }}</span>
              <span>{{ symbols.length ? symbolCountText(symbols.length) : t('尚未填写标的', 'No symbols yet') }}</span>
            </div>
          </div>
          <div v-if="symbols.length" class="symbols">
            <span v-for="sid in shownSymbols" :key="sid" class="pill mono">{{ sid }}</span>
            <span v-if="hiddenSymbols" class="pill">+{{ hiddenSymbols }}</span>
          </div>
          <p class="muted hint">
            {{ t('每个模拟盘独立记账，可并行创建多个盘测试不同区间、标的、成本或本金；创建后立即启动，暂停和停止不会删除已有记录。', 'Each book keeps its own ledger; create several in parallel to test different windows, symbols, costs or cash. Creation starts immediately; pausing and stopping never delete existing records.') }}
          </p>
        </div>

        <div v-if="allErrors.length" class="form-errors" role="alert">
          <div v-for="(msg, i) in allErrors" :key="i" class="error-line">
            <AlertCircle :size="14" aria-hidden="true" /> {{ errorText(msg) }}
          </div>
        </div>

        <div class="bar form-actions">
          <button type="button" class="btn" :disabled="props.pending" @click="emit('cancel')">{{ t('取消', 'Cancel') }}</button>
          <button type="submit" class="btn primary" :disabled="props.pending || !planOptions.length">
            <Plus :size="15" aria-hidden="true" />
            {{ props.pending ? t('创建中…', 'Creating…') : t('创建并启动', 'Create and start') }}
          </button>
        </div>
      </form>

      <div class="config-context">
        <QuickGuide topic="books" />
        <section class="panel form-summary" data-form-summary :aria-label="t('方案摘要', 'Plan summary')">
          <div class="headline">
            <h2>{{ t('方案摘要', 'Plan summary') }}</h2>
          </div>
          <dl class="summary-list">
            <div class="summary-row">
              <dt>{{ t('策略方案', 'Plan') }}</dt>
              <dd data-summary="plan">{{ selectedPlan ? strategyLabel(selectedPlan.strategy) : '—' }}</dd>
            </div>
            <div class="summary-row">
              <dt>{{ t('运行方式', 'Mode') }}</dt>
              <dd data-summary="mode">{{ modeText(form.mode) }}</dd>
            </div>
            <div class="summary-row">
              <dt>{{ t('区间', 'Window') }}</dt>
              <dd data-summary="window">{{ fmtDate(form.start) }} → {{ fmtDate(form.end_excl) }}</dd>
            </div>
            <div class="summary-row">
              <dt>{{ t('标的数量', 'Symbols') }}</dt>
              <dd data-summary="symbols">{{ symbolCountText(symbols.length) }}</dd>
            </div>
            <div class="summary-row">
              <dt>{{ t('费率 / 滑点', 'Fee / slippage') }}</dt>
              <dd data-summary="fee">{{ t(`佣金 ${form.fee_bps} bp · 滑点 ${form.slippage_bps} bp`, `Fee ${form.fee_bps} bp · Slippage ${form.slippage_bps} bp`) }}</dd>
            </div>
            <div class="summary-row">
              <dt>{{ t('初始资金', 'Initial cash') }}</dt>
              <dd data-summary="cash">{{ fmtMoney(form.initial_cash) }}</dd>
            </div>
            <div class="summary-row summary-cost">
              <dt>{{ t('单边成本估算', 'One-way cost estimate') }}</dt>
              <dd>
                <span data-summary="cost">{{ oneWayCost === null ? '—' : fmtMoney(oneWayCost) }}</span>
                <GuideButton topic="costs" compact />
              </dd>
            </div>
          </dl>
          <p class="muted hint summary-note">
            {{ t('按 10,000 名义金额估算单边成本：名义金额 ×（费率 + 滑点）÷ 10,000；仅用于比较参数，不代表实际成交成本。', 'One-way cost estimate on 10,000 notional: notional × (fee + slippage) ÷ 10,000; for comparing parameters only, not an actual fill cost.') }}
          </p>
        </section>
      </div>
    </div>
  </section>
</template>

<style scoped>
.create {
  display: block;
  min-width: 0;
}
.title-row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.title-block {
  min-width: 0;
}
.title-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.title-row h1 {
  margin: 2px 0 0;
  font-size: 22px;
  letter-spacing: -0.02em;
  color: var(--ink);
}
.lead {
  margin: 5px 0 0;
  font-size: 12px;
  max-width: 640px;
}
.eyebrow {
  font-size: 11px;
  letter-spacing: 0.04em;
  color: var(--muted);
  display: block;
}
.config-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 300px;
  gap: 20px;
  align-items: start;
  min-width: 0;
}
.config-context {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}
.form-panel {
  margin: 0;
}
.field-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 14px;
}
.cost-group {
  grid-column: 1 / -1;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 14px;
  min-width: 0;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
  font-size: 12px;
  color: var(--muted);
}
.field.wide {
  grid-column: 1 / -1;
}
.field input,
.field select {
  width: 100%;
  min-width: 0;
  height: 38px;
  padding: 7px 10px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--control);
  color: var(--ink);
  font: inherit;
  font-size: 14px;
}
.field input:focus,
.field select:focus {
  outline: 2px solid color-mix(in srgb, var(--accent) 45%, transparent);
  outline-offset: 1px;
  border-color: var(--accent);
}
.field input:disabled,
.field select:disabled {
  opacity: 0.6;
  cursor: not-allowed;
  background: var(--paper);
  color: var(--muted);
}
.field input[readonly] {
  font-size: 13px;
}
.form-section-title {
  margin: 18px 0 0;
  font-size: 14px;
  font-weight: 660;
  color: var(--ink);
}
.section-hint {
  margin-top: 3px;
}
.hint {
  margin: 10px 0 0;
  font-size: 12px;
}
.tiny {
  font-size: 11px;
  line-height: 1.45;
  color: var(--soft);
}
.plan-box {
  overflow-wrap: anywhere;
  margin-top: 14px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--surface-alt);
  padding: 14px;
}
.plan-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.plan-title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  min-width: 0;
}
.plan-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px 16px;
  margin-top: 12px;
}
.plan-grid > div {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 13px;
  min-width: 0;
  overflow-wrap: anywhere;
}
.symbols {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 12px;
}
.mono {
  font-family: var(--mono);
  font-size: 12px;
}
.symbols .pill {
  font-size: 11px;
}
.form-errors {
  margin-top: 12px;
  border: 1px solid color-mix(in srgb, var(--red) 35%, transparent);
  background: color-mix(in srgb, var(--red) 10%, transparent);
  border-radius: 10px;
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.error-line {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--red);
  font-size: 13px;
}
.banner {
  padding: 13px 14px;
  border-radius: 10px;
  background: var(--surface-alt);
  font-size: 13px;
  margin-bottom: 12px;
}
.error-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  color: var(--red);
}
.form-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 16px;
}
.form-summary {
  min-width: 0;
}
.form-summary h2 {
  margin: 0;
  font-size: 15px;
  font-weight: 660;
  color: var(--ink);
}
.summary-list {
  margin: 10px 0 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.summary-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  min-width: 0;
  border-top: 1px solid var(--line);
  padding-top: 8px;
}
.summary-row:first-child {
  border-top: 0;
  padding-top: 0;
}
.summary-row dt {
  color: var(--muted);
  font-size: 12px;
  flex: none;
}
.summary-row dd {
  margin: 0;
  min-width: 0;
  text-align: right;
  color: var(--ink);
  font-size: 12px;
  overflow-wrap: anywhere;
}
.summary-cost dd {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--accent);
  font-weight: 640;
}
.summary-note {
  margin-top: 10px;
  line-height: 1.55;
}
@media (max-width: 1100px) {
  .config-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 620px) {
  .field-grid {
    grid-template-columns: 1fr;
  }
  .cost-group {
    grid-template-columns: 1fr;
  }
  .title-row h1 {
    font-size: 19px;
  }
  .form-actions {
    justify-content: stretch;
  }
  .form-actions :deep(.btn) {
    flex: 1 1 auto;
    justify-content: center;
  }
}
</style>
