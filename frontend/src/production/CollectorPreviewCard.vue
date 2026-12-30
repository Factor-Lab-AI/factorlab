<script setup lang="ts">
import CollectorReviewFields from './CollectorReviewFields.vue'
import { t } from '../studio/i18n'
import type { CollectorPreview } from './collector-types'
defineProps<{ preview: CollectorPreview }>()
</script>

<template>
  <section class="panel collector-preview" data-collector-preview>
    <h3>{{ t('采集脚本预览', 'Collector draft preview') }}</h3>
    <h4>{{ preview.spec.title }}</h4>
    <CollectorReviewFields :source="preview" preview />
    <pre tabindex="0" data-collector-preview-script>{{ preview.script }}</pre>
    <slot />
  </section>
</template>

<style scoped>
.collector-preview { display: grid; gap: 8px; min-width: 0; overflow-wrap: anywhere; }
h3, h4 { margin: 0; }
pre { margin: 0; padding: 12px; background: var(--control); border: 1px solid var(--line); border-radius: 8px; max-height: 24rem; overflow: auto; max-width: 100%; white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
