<script setup lang="ts">
import { computed, nextTick, ref, useId, watch } from 'vue'
import { Bot, Check, ChevronDown, Cpu, Gem, Github, Plug, Search, Sparkles, SquareTerminal, Terminal } from 'lucide-vue-next'
import { applyEffortChoice, applyModelChoice, choiceFromOption, effortPair, issuePair, localChannelPair } from '../production/logic'
import type { ModelChoice, ModelOption } from '../production/types'
import { locale, t } from './i18n'
import { agentIconKind } from './chat-model-agent-icon'
import { modelDisplayLabel, railShortName } from './chat-model-display'
import { searchModelGroups, type ChatModelGroup } from './chat-model-groups'
import { computeModelPanelLayout, revealScrollTop } from './chat-model-layout'
import ChatModelEffort from './ChatModelEffort.vue'

const props = defineProps<{
  modelValue: ModelChoice | null
  options: readonly ModelOption[]
  open: boolean
  disabled?: boolean
}>()
const emit = defineEmits<{
  'update:modelValue': [choice: ModelChoice]
  'update:open': [open: boolean]
}>()

const icons = {
  local: Cpu, codex: SquareTerminal, codebuddy: Bot, copilot: Github, claude: Sparkles,
  gemini: Gem, terminal: Terminal, compatible: Plug,
}
const panelId = useId()
const root = ref<HTMLElement>()
const modelTrigger = ref<HTMLButtonElement>()
const effortTrigger = ref<HTMLButtonElement>()
const panel = ref<HTMLElement>()
const search = ref<HTMLInputElement>()
const rail = ref<HTMLElement>()
const list = ref<HTMLElement>()
const panelStyle = ref<Record<string, string>>({})

const query = ref('')
const browsing = ref('')
const localLabel = computed(() => t(...localChannelPair()))
const result = computed(() => searchModelGroups(props.options, query.value, localLabel.value))
const groups = computed(() => {
  // Keep the order of the catalog within each section, including disabled channels.
  const enabled: ChatModelGroup[] = []
  const unavailable: ChatModelGroup[] = []
  for (const group of result.value.groups) {
    const section = group.models.some(option => option.available) ? enabled : unavailable
    section.push(group)
  }
  return [...enabled, ...unavailable]
})

// Browsing and filtering never write to modelValue. Only the two choose handlers can do that.
const activeGroup = computed(() =>
  groups.value.find(group => group.provider === browsing.value)
  ?? groups.value.find(group => group.provider === props.modelValue?.provider)
  ?? groups.value[0])
const selected = computed(() => props.options.find(option =>
  option.provider === props.modelValue?.provider && option.model === props.modelValue.model))
const selectionVisible = computed(() => !!selected.value && activeGroup.value?.models.includes(selected.value))
const entryRow = computed(() => selectionVisible.value && selected.value?.available
  ? selected.value : activeGroup.value?.models.find(option => option.available))
const hasEffort = computed(() => !!selected.value?.efforts.length)
const effortLabel = computed(() => t(...effortPair(props.modelValue?.effort ?? '')))
const triggerIcon = computed(() => icons[agentIconKind(selected.value ?? props.modelValue ?? { provider: '' })])
const channel = computed(() => props.modelValue?.local ? localLabel.value
  : selected.value?.channelName.trim() || props.modelValue?.provider || '')
const model = computed(() => modelDisplayLabel(props.modelValue?.model ?? '', t))
const title = computed(() => [t('选择模型', 'Choose model'), channel.value, model.value].filter(Boolean).join(' · '))
const emptyMessage = computed(() => result.value.emptyCatalog
  ? t('暂无可选模型，请检查模型目录或稍后重试。', 'No models are available. Check the model catalog or try again later.')
  : t('没有匹配“' + result.value.query + '”的模型或智能体。', 'No models or agents match “' + result.value.query + '”.'))

function groupLabel(group: ChatModelGroup) {
  return group.provider === group.name ? group.name : group.name + ' · ' + group.provider
}
function rowLabel(option: ModelOption) {
  return modelDisplayLabel(option.model, t) || t('暂无可用模型', 'No available model')
}
function chooseModel(option: ModelOption) {
  if (props.disabled || !option.available) return
  const next = props.modelValue ? applyModelChoice(props.options, props.modelValue, option.key) : choiceFromOption(option)
  if (next) emit('update:modelValue', next)
  close(modelTrigger.value)
}
function chooseEffort(level: string, closeAfter: boolean) {
  if (props.disabled) return
  const next = applyEffortChoice(props.options, props.modelValue, level)
  if (next) emit('update:modelValue', next)
  if (closeAfter) close(effortTrigger.value)
}

// Keep the search field stationary when the result count changes.
function positionPanel(event?: Event) {
  if (!modelTrigger.value || (event?.target instanceof Node && panel.value?.contains(event.target))) return
  const vv = window.visualViewport
  const layout = computeModelPanelLayout({
    trigger: modelTrigger.value.getBoundingClientRect(),
    viewport: {
      left: vv?.offsetLeft ?? 0, top: vv?.offsetTop ?? 0,
      width: vv?.width || window.innerWidth, height: vv?.height || window.innerHeight,
    },
    naturalHeight: 340,
  })
  panelStyle.value = {
    position: 'fixed', top: layout.top + 'px', left: layout.left + 'px',
    width: layout.width + 'px', height: layout.height + 'px', maxHeight: layout.maxHeight + 'px',
  }
}

function reveal(container: HTMLElement | undefined, item?: HTMLElement | null, align: 'center' | 'nearest' = 'center') {
  if (!container) return
  container.scrollTop = item
    ? revealScrollTop(item.offsetTop, item.offsetTop + item.offsetHeight, container, align)
    : 0
}
function revealSelection() {
  reveal(rail.value, rail.value?.querySelector<HTMLElement>('.active'))
  reveal(list.value, list.value?.querySelector<HTMLElement>('.selected'))
}

type Opener = 'model' | 'effort'
let openedFrom: Opener = 'model'
let pointerType = ''
let touch = false
let composing = false

function touchOpening() {
  if (pointerType) return pointerType === 'touch' || pointerType === 'pen'
  try {
    return window.matchMedia?.('(pointer: coarse)').matches ?? false
  } catch {
    return false
  }
}
async function focusPanel() {
  await nextTick()
  if (!props.open) return
  positionPanel()
  await nextTick()
  if (!props.open) return
  revealSelection()
  if (openedFrom === 'effort') {
    const footer = panel.value?.querySelector('.pick-effort')
    const target = footer?.querySelector<HTMLElement>('input, button.selected') ?? footer?.querySelector('button')
    target?.focus({ preventScroll: true })
  } else if (!touch) search.value?.focus({ preventScroll: true })
}
function toggle(kind: Opener) {
  if (props.disabled) return
  touch = touchOpening()
  pointerType = ''
  if (props.open && kind === openedFrom && (kind === 'model' || (!query.value && selectionVisible.value))) {
    close(opener())
    return
  }
  openedFrom = kind
  if (!props.open || kind === 'effort') {
    query.value = ''
    browsing.value = props.modelValue?.provider ?? ''
  }
  if (props.open) void focusPanel()
  else emit('update:open', true)
}
function opener() {
  return openedFrom === 'effort' ? effortTrigger.value : modelTrigger.value
}
function close(restore?: HTMLElement) {
  emit('update:open', false)
  if (restore) void nextTick(() => restore.focus({ preventScroll: true }))
}
function clearSearch() {
  query.value = ''
  if (!touch) search.value?.focus({ preventScroll: true })
}
function onOutside(event: Event) {
  // Clearing the search can remove its button before the event bubbles to document.
  if (root.value && !event.composedPath().includes(root.value)) close()
}
function isComposing(event: KeyboardEvent) {
  return composing || event.isComposing || event.keyCode === 229
}
function onEscape(event: KeyboardEvent) {
  if (event.key !== 'Escape' || isComposing(event)) return
  event.preventDefault()
  event.stopPropagation()
  close(opener())
}
function onKeydown(event: KeyboardEvent) {
  const target = event.target
  if (isComposing(event) || !(target instanceof HTMLElement) || event.altKey || event.ctrlKey || event.metaKey) return
  const { key } = event
  if (key === 'Escape') return onEscape(event)
  if (target instanceof HTMLButtonElement && (key === 'Enter' || key === ' ')) {
    event.preventDefault()
    if (!event.repeat) target.click()
    return
  }
  if (target === search.value && key === 'Enter') {
    event.preventDefault()
    return
  }
  const onRail = rail.value?.contains(target)
  const onList = list.value?.contains(target)
  const agent = rail.value?.querySelector<HTMLElement>('.active')
  const row = list.value?.querySelector<HTMLElement>('[tabindex="0"]')
  let next: HTMLElement | undefined | null
  if (target === search.value && key === 'ArrowDown') next = row ?? agent
  else if (onRail && key === 'ArrowRight') next = row
  else if (onList && key === 'ArrowLeft') next = agent
  else if ((onRail || onList) && ['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(key)) {
    const container = onRail ? rail.value : list.value
    const items = Array.from(container!.querySelectorAll<HTMLElement>('button:enabled'))
    const index = items.indexOf(target)
    if (key === 'Home') next = items[0]
    if (key === 'End') next = items.at(-1)
    if (key === 'ArrowDown') next = items[index + 1] ?? target
    if (key === 'ArrowUp') next = items[index - 1] ?? search.value
    if (next?.dataset.provider) browsing.value = next.dataset.provider
  }
  if (!next) return
  event.preventDefault()
  next.focus({ preventScroll: true })
  if (list.value?.contains(next)) reveal(list.value, next, 'nearest')
}

watch(() => props.open, (open, _, cleanup) => {
  if (!open) return
  const viewport = window.visualViewport
  document.addEventListener('click', onOutside)
  document.addEventListener('keydown', onEscape)
  window.addEventListener('resize', positionPanel)
  window.addEventListener('scroll', positionPanel, true)
  viewport?.addEventListener?.('resize', positionPanel)
  viewport?.addEventListener?.('scroll', positionPanel)
  void focusPanel()
  cleanup(() => {
    document.removeEventListener('click', onOutside)
    document.removeEventListener('keydown', onEscape)
    window.removeEventListener('resize', positionPanel)
    window.removeEventListener('scroll', positionPanel, true)
    viewport?.removeEventListener?.('resize', positionPanel)
    viewport?.removeEventListener?.('scroll', positionPanel)
    composing = false
  })
}, { immediate: true })
watch(() => props.open && activeGroup.value, revealSelection, { flush: 'post' })
watch(locale, () => { if (props.open) positionPanel() }, { flush: 'post' })
watch(() => props.disabled, locked => { if (locked && props.open) close() })
</script>

<template>
  <div ref="root" class="chat-model-picker" :class="{ open, disabled }" @keydown="onKeydown">
    <button ref="modelTrigger" type="button" class="model-trigger" :aria-label="t('选择模型', 'Choose model')"
      :title="title" :aria-description="title" aria-haspopup="dialog" :aria-controls="open ? panelId : undefined"
      :aria-expanded="open" :disabled="disabled" @pointerdown="pointerType = $event.pointerType"
      @touchstart.passive="pointerType = 'touch'" @click="toggle('model')">
      <component :is="triggerIcon" :size="15" aria-hidden="true" class="model-trigger-icon" />
      <span class="model-trigger-text">
        <span v-if="channel" class="model-trigger-channel">{{ channel }}</span>
        <span v-if="channel && model" class="trigger-sep" aria-hidden="true">·</span>
        <span v-if="model || !channel" class="model-trigger-model">{{ model || t('选择模型', 'Choose model') }}</span>
      </span>
      <ChevronDown :size="13" aria-hidden="true" class="trigger-chevron" />
    </button>
    <button v-if="hasEffort" ref="effortTrigger" type="button" class="effort-trigger"
      :aria-label="t('推理强度', 'Reasoning effort')" :title="t('推理强度', 'Reasoning effort') + ' · ' + effortLabel"
      :aria-description="effortLabel" aria-haspopup="dialog" :aria-controls="open ? panelId : undefined"
      :aria-expanded="open" :disabled="disabled" @pointerdown="pointerType = $event.pointerType"
      @touchstart.passive="pointerType = 'touch'" @click="toggle('effort')">
      <span class="effort-trigger-label">{{ effortLabel }}</span>
    </button>

    <div v-if="open" :id="panelId" ref="panel" class="pick-panel model-panel pick-model"
      :style="panelStyle" role="dialog" :aria-label="t('选择模型', 'Choose model')">
      <div class="pick-search">
        <Search :size="16" aria-hidden="true" />
        <input ref="search" v-model="query" type="search" :aria-label="t('搜索所有模型和智能体', 'Search all models and agents')"
          :placeholder="t('搜索所有模型和智能体…', 'Search all models and agents…')"
          autocomplete="off" autocapitalize="off" spellcheck="false" enterkeyhint="search"
          @compositionstart="composing = true" @compositionend="composing = false" />
      </div>

      <div class="pick-body">
        <div v-if="groups.length" ref="rail" class="pick-rail" role="group" :aria-label="t('智能体', 'Agents')">
          <button v-for="group in groups" :key="group.provider" type="button" class="pick-agent"
            :class="['kind-' + agentIconKind(group.options[0]), { active: group === activeGroup }]"
            :data-provider="group.provider" :tabindex="group === activeGroup ? 0 : -1"
            :aria-pressed="group === activeGroup" :aria-label="groupLabel(group)" :title="groupLabel(group)"
            :disabled="disabled" @click="browsing = group.provider">
            <component :is="icons[agentIconKind(group.options[0])]" :size="17" aria-hidden="true" />
            <span class="pick-agent-name">{{ railShortName(group.name, group.provider, group.local, t) }}</span>
          </button>
        </div>

        <div v-if="activeGroup" class="pick-models">
          <div class="pick-group-head" :title="groupLabel(activeGroup)">{{ activeGroup.name }}</div>
          <p v-if="activeGroup.local" class="group-note local">{{ t('不调用外部模型', 'No external model calls') }}</p>
          <p v-for="issue in activeGroup.issues" :key="issue" class="group-note negative">{{ t(...issuePair(issue)) }}</p>
          <p v-if="!entryRow" class="group-note unavailable">{{ t('当前没有可用的模型', 'No models are currently available') }}</p>
          <div ref="list" class="pick-model-list" role="group" :aria-label="activeGroup.name">
            <button v-for="option in activeGroup.models" :key="option.key" type="button" class="pick model-row"
              :class="{ selected: option === selected }" :aria-pressed="option === selected" :data-model-key="option.key"
              :tabindex="entryRow === option ? 0 : -1" :disabled="!option.available || disabled"
              :title="[rowLabel(option), t(...issuePair(option.issue))].filter(Boolean).join(' · ')" @click="chooseModel(option)">
              <span class="model-row-name">{{ rowLabel(option) }}</span>
              <Check v-if="option === selected" :size="16" aria-hidden="true" class="positive model-row-check" />
            </button>
          </div>
        </div>
        <div v-else class="pick-empty" role="status">
          <p>{{ emptyMessage }}</p>
          <button v-if="result.query" type="button" class="pick-clear-search" @click="clearSearch">
            {{ t('清除搜索', 'Clear search') }}
          </button>
        </div>
      </div>

      <ChatModelEffort v-if="selectionVisible && selected?.available && hasEffort"
        :efforts="selected.efforts" :value="modelValue?.effort ?? ''" :disabled="!!disabled" @choose="chooseEffort" />
    </div>
  </div>
</template>

<style scoped src="./chat-model-picker.css"></style>
