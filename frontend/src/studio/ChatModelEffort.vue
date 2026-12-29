<script setup lang="ts">
import { computed, ref } from 'vue'
import { effortPair } from '../production/logic'
import { effortControlMode, effortIndex, effortLevels, effortTickPosition } from './chat-model-display'
import { t } from './i18n'

const props = defineProps<{ efforts: readonly string[], value: string, disabled: boolean }>()
const emit = defineEmits<{ choose: [level: string, close: boolean] }>()
const levels = computed(() => effortLevels(props.efforts))
const mode = computed(() => effortControlMode(props.efforts))
const last = computed(() => levels.value.length - 1)
const dragging = ref<number | null>(null)
const index = computed(() => dragging.value ?? effortIndex(levels.value, props.value))
const label = (level: string) => t(...effortPair(level))
const current = computed(() => label(levels.value[index.value]))

function update(event: Event) {
  const value = (event.target as HTMLInputElement).valueAsNumber
  if (event.type === 'input') {
    dragging.value = value
  } else {
    dragging.value = null
    emit('choose', levels.value[value], true)
  }
}

// Keep focus on the slider for consecutive keyboard steps. Pointer release closes it.
function step(event: KeyboardEvent) {
  const { key } = event
  if (event.isComposing || event.keyCode === 229) return
  let next = index.value
  if (['ArrowRight', 'ArrowUp', 'PageUp'].includes(key)) next++
  else if (['ArrowLeft', 'ArrowDown', 'PageDown'].includes(key)) next--
  else if (key === 'Home') next = 0
  else if (key === 'End') next = last.value
  else return
  event.preventDefault()
  event.stopPropagation()
  if (next !== index.value && next >= 0 && next <= last.value) {
    dragging.value = null
    emit('choose', levels.value[next], false)
  }
}
</script>

<template>
  <div class="pick-effort" :class="'mode-' + mode" role="group" :aria-label="t('推理强度', 'Reasoning effort')">
    <span class="pick-effort-label">{{ t('推理强度', 'Reasoning effort') }}</span>
    <div v-if="mode === 'buttons'" class="pick-effort-options">
      <button v-for="level in levels" :key="level" type="button" class="pick effort-pick"
        :class="{ selected: value === level }" :data-effort="level" :aria-pressed="value === level"
        :disabled="disabled" :title="label(level)" @click="emit('choose', level, true)">
        <span class="effort-button-label" :title="label(level)">{{ label(level) }}</span>
      </button>
    </div>
    <template v-else>
      <div class="effort-scale" :style="{ '--progress': effortTickPosition(index, levels.length) }">
        <div aria-hidden="true" class="effort-ticks">
          <span v-for="(level, i) in levels" :key="level" class="effort-tick"
            :class="{ selected: i === index }" :style="{ left: effortTickPosition(i, levels.length) }" />
        </div>
        <input type="range" class="pick effort-range" data-effort-range min="0" :max="last" step="1"
          :value="index" :disabled="disabled" :aria-label="t('推理强度', 'Reasoning effort')" :aria-valuetext="current"
          @input="update" @change="update" @pointercancel="dragging = null" @keydown="step" />
      </div>
      <output class="pick-effort-value" :title="current">{{ current }}</output>
    </template>
  </div>
</template>

<style scoped>
.pick-effort {
  flex: none; min-width: 0; display: flex; align-items: center; gap: 12px; padding: 7px 12px;
  border-top: 1px solid var(--line); background: #111d2c;
}
.pick-effort-label { flex: none; font-size: 12px; color: var(--muted); }
.pick-effort-options { display: flex; gap: 4px; justify-content: flex-end; flex: 1; min-width: 0; }
.effort-pick {
  min-height: 32px; min-width: 0; padding: 4px 11px; font-size: 12px; color: var(--soft);
  border: 1px solid transparent; border-radius: 6px;
}
.effort-button-label, .pick-effort-value {
  display: block; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.effort-pick:hover, .effort-pick:focus-visible { background: #22344b; color: white; outline-offset: -2px; }
.effort-pick.selected { background: #153339; border-color: #2f5659; color: var(--accent); }
.effort-scale {
  position: relative; display: flex; align-items: center; flex: 1; min-width: 0;
  --track: linear-gradient(to right, var(--accent) var(--progress), #38516b var(--progress));
}
.effort-scale .effort-range {
  appearance: none; width: 100%; height: 32px; min-height: 32px; margin: 0;
  padding: 0; border: 0; border-radius: 4px; background: transparent; cursor: pointer; touch-action: pan-y;
}
.effort-range:focus-visible { outline-offset: 1px; }
.effort-range::-webkit-slider-runnable-track { height: 6px; border-radius: 4px; background: var(--track); }
.effort-range::-moz-range-track { height: 6px; border-radius: 4px; background: var(--track); }
.effort-range::-webkit-slider-thumb {
  appearance: none; width: 18px; height: 18px; margin-top: -6px;
  border: 2px solid var(--accent); border-radius: 50%; background: #102630;
}
.effort-range::-moz-range-thumb {
  width: 14px; height: 14px; border: 2px solid var(--accent); border-radius: 50%; background: #102630;
}
.effort-ticks { position: absolute; inset-inline: 9px; pointer-events: none; z-index: 1; }
.effort-tick {
  position: absolute; width: 3px; height: 3px; transform: translate(-50%, -50%);
  background: #101e2e; border-radius: 50%;
}
.effort-tick.selected { visibility: hidden; }
.pick-effort-value { min-width: 3em; max-width: 38%; text-align: right; font-size: 12px; color: var(--accent); }
@media (pointer: coarse) {
  .effort-pick, .effort-scale .effort-range { min-height: 40px; }
}
@media (max-width: 430px) {
  .pick-effort { gap: 8px; padding: 5px 10px; }
  .pick-effort-label { display: none; }
  .effort-pick { padding-inline: 8px; }
}
</style>
