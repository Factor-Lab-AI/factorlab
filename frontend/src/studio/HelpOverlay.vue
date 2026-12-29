<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { closeHelp, currentTopic, guideContext, help, openHelp } from './guide'
import HelpContent from './HelpContent.vue'

const route = useRoute()
const box = ref<HTMLDialogElement>()
const quickTopic=inject(guideContext,null)
const section = computed(() => quickTopic?.value ?? currentTopic(route.path, route.query))
let restore: HTMLElement | null = null

function keys(event: KeyboardEvent) {
  if (event.defaultPrevented || event.isComposing) return
  if (event.key==='Escape' && help.value) {
    event.preventDefault()
    closeHelp()
    return
  }
  if (help.value || event.altKey) return
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase()==='k') {
    event.preventDefault()
    openHelp('search')
  } else if(event.key==='?' && !(event.target as Element)?.closest?.('input,textarea,select,[contenteditable]')) {
    event.preventDefault()
    openHelp('guide',section.value)
  }
}

watch(() => !!help.value, async open => {
  const dialog = box.value
  if (!dialog) return
  if (open) {
    restore = document.activeElement instanceof HTMLElement ? document.activeElement : null
    if (dialog.showModal) dialog.showModal()
    else dialog.setAttribute('open','')
    await nextTick()
    const first = dialog.querySelector<HTMLElement>('[data-doc-search]') ?? dialog.querySelector('button')
    first?.focus({ preventScroll:true })
  } else {
    if (dialog.close) dialog.close()
    else dialog.removeAttribute('open')
    if (restore?.isConnected) restore.focus({preventScroll:true})
    restore = null
  }
})
watch(() => route.fullPath,closeHelp)
onMounted(() => document.addEventListener('keydown',keys))
onBeforeUnmount(() => {
  document.removeEventListener('keydown',keys)
  box.value?.close?.()
  closeHelp()
})
</script>

<template>
  <dialog ref="box" :role="help ? 'dialog' : undefined" class="studio-modal" :class="'help-'+help?.mode"
    aria-labelledby="studio-help-title" @cancel.prevent="closeHelp" @click.self="closeHelp">
    <HelpContent v-if="help" :mode="help.mode" :topic="help.topic"/>
  </dialog>
</template>
