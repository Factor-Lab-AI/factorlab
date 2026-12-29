<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { ChevronDown } from 'lucide-vue-next'
import { closeModelPicker, openModelPicker } from './model-picker-group'

export type ModelPickerOption = { value: string; label: string }

const props = withDefaults(
  defineProps<{
    modelValue: string
    options: ModelPickerOption[]
    ariaLabel: string
    disabled?: boolean
    invalid?: boolean
  }>(),
  { disabled: false, invalid: false },
)

const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const uid = useId()
const triggerId = `model-picker-${uid}`
const choicesId = `model-picker-choices-${uid}`
const expanded = ref(false)
const triggerEl = ref<HTMLButtonElement | null>(null)

const selectedLabel = computed(() => {
  const hit = props.options.find((item) => item.value === props.modelValue)
  return hit?.label ?? props.modelValue
})

function close() {
  if (!expanded.value) return
  expanded.value = false
  closeModelPicker(close)
}

function toggle() {
  if (props.disabled) return
  if (expanded.value) {
    close()
    triggerEl.value?.focus({ preventScroll: true })
    return
  }
  expanded.value = true
  openModelPicker(close)
}

function pick(value: string) {
  if (props.disabled) return
  if (value !== props.modelValue) emit('update:modelValue', value)
  else triggerEl.value?.focus({ preventScroll: true })
  close()
}

function onDocClick(ev: MouseEvent) {
  const root = triggerEl.value?.closest('.model-picker')
  if (!root || root.contains(ev.target as Node)) return
  if (expanded.value) {
    close()
    triggerEl.value?.focus({ preventScroll: true })
  }
}

function onDocKey(ev: KeyboardEvent) {
  if (ev.key !== 'Escape' || !expanded.value) return
  ev.preventDefault()
  close()
  triggerEl.value?.focus({ preventScroll: true })
}

watch(
  () => props.disabled,
  (disabled) => {
    if (disabled) close()
  },
)

onMounted(() => {
  document.addEventListener('click', onDocClick)
  document.addEventListener('keydown', onDocKey)
})

onBeforeUnmount(() => {
  document.removeEventListener('click', onDocClick)
  document.removeEventListener('keydown', onDocKey)
  closeModelPicker(close)
})
</script>

<template>
  <div class="model-picker">
    <button
      :id="triggerId"
      ref="triggerEl"
      type="button"
      class="model-picker-trigger"
      data-model-picker
      :value="modelValue"
      :aria-expanded="expanded"
      :aria-controls="choicesId"
      :aria-label="ariaLabel"
      :aria-invalid="invalid || undefined"
      :disabled="disabled"
      @click.stop="toggle"
    >
      <span class="model-picker-value">{{ selectedLabel }}</span>
      <ChevronDown :size="16" aria-hidden="true" />
    </button>
    <div
      :id="choicesId"
      class="model-picker-choices"
      role="group"
      :aria-label="ariaLabel"
      :hidden="!expanded"
    >
      <button
        v-for="option in options"
        :key="option.value || '__empty__'"
        type="button"
        data-model-choice
        :value="option.value"
        :aria-pressed="option.value === modelValue"
        @click.stop="pick(option.value)"
      >
        {{ option.label }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.model-picker {
  width: 100%;
}
.model-picker-trigger {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  min-height: 42px;
  padding: 10px 12px;
  text-align: left;
  background: var(--control, #0b131f);
  border: 1px solid #324256;
  border-radius: 8px;
  line-height: 1.5;
  font-weight: 400;
}
.model-picker-trigger[aria-expanded='true'] {
  border-color: #42bfae;
}
.model-picker-trigger[aria-invalid='true'] {
  border-color: var(--red);
}
.model-picker-value {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}
.model-picker-choices:not([hidden]) {
  display: grid;
  gap: 4px;
  margin-top: 6px;
  padding: 4px;
  background: var(--control, #0b131f);
  border: 1px solid #324256;
  border-radius: 8px;
}
.model-picker-choices button {
  min-height: 44px;
  padding: 8px 10px;
  text-align: left;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  font-weight: 400;
}
.model-picker-choices button[aria-pressed='true'] {
  background: #102d33;
  border-color: #42bfae;
  color: var(--accent);
}
</style>