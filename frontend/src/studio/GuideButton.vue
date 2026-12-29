<script setup lang="ts">
import { BookOpenText, Info } from 'lucide-vue-next'
import { openGuide, type GuideTopic } from './guide'
import { t } from './i18n'
defineProps<{topic: GuideTopic, compact?: boolean}>()
</script>

<template>
  <button type="button" :class="compact ? 'studio-info' : 'btn guide-button'"
    :data-open-guide="topic" :title="t('操作指南', 'Quick guide')" aria-haspopup="dialog"
    :aria-label="compact ? t('查看操作指南', 'Open quick guide') : t('操作指南', 'Quick guide')"
    @click="openGuide(topic)">
    <Info v-if="compact" :size="15" aria-hidden="true"/>
    <template v-else><BookOpenText :size="16" aria-hidden="true"/><span>{{ t('操作指南', 'Quick guide') }}</span></template>
  </button>
</template>
