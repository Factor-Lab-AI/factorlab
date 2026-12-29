<script setup lang="ts">
import type { PreferenceMessage } from './preference-chat'
import { t } from './i18n'

defineProps<{ notice:PreferenceMessage | null; error:PreferenceMessage | null }>()
</script>

<template>
  <small v-if="notice" class="preference-feedback" role="status" data-preference-notice>{{ t(...notice) }}</small>
  <small v-if="error" class="preference-feedback" role="status" data-preference-error>{{ t(...error) }}</small>
</template>

<style scoped>
.preference-feedback { display:block; padding:6px 0; font-size:12px; color:var(--amber); overflow-wrap:anywhere }
</style>
