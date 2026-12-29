<script setup lang="ts">
import ModelPicker, { type ModelPickerOption } from './ModelPicker.vue'

withDefaults(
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

function onNative(ev: Event) {
  emit('update:modelValue', (ev.target as HTMLSelectElement).value)
}
</script>

<template>
  <div class="responsive-model-select">
    <select
      class="responsive-model-select__native"
      :aria-label="ariaLabel"
      :value="modelValue"
      :disabled="disabled"
      :aria-invalid="invalid || undefined"
      @change="onNative"
    >
      <option v-for="option in options" :key="option.value || '__empty__'" :value="option.value">
        {{ option.label }}
      </option>
    </select>
    <ModelPicker
      class="responsive-model-select__picker"
      :ariaLabel="ariaLabel"
      :model-value="modelValue"
      :options="options"
      :disabled="disabled"
      :invalid="invalid"
      @update:model-value="emit('update:modelValue', $event)"
    />
  </div>
</template>

<style scoped>
.responsive-model-select {
  container-type: inline-size;
  width: 100%;
}
.responsive-model-select__native {
  width: 100%;
  display: none;
  font-weight: 400;
}
.responsive-model-select__picker {
  display: block;
}
@container (min-width: 641px) {
  .responsive-model-select__native {
    display: block;
  }
  .responsive-model-select__picker {
    display: none;
  }
}
</style>