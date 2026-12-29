<script setup lang="ts">
import { computed } from 'vue'
import { Lightbulb } from 'lucide-vue-next'
import { articles } from './articles'
import { normalizeTopic, type GuideTopic } from './guide'
import { t } from './i18n'

const props = defineProps<{topic: GuideTopic, compact?: boolean}>()
const article = computed(() => articles[normalizeTopic(props.topic)])
</script>

<template>
  <article :class="['guide-article',{compact}]" :data-doc-article="topic">
    <component :is="compact ? 'h3' : 'h2'">{{ t(...article.title) }}</component>
    <p>{{ t(...article.intro) }}</p>
    <ol><li v-for="(step, index) in article.steps" :key="index">{{ t(...step) }}</li></ol>
    <div class="guide-example"><Lightbulb :size="17" aria-hidden="true"/>
      <div><b>{{ t('示例','Example') }}</b><p>{{ t(...article.example) }}</p></div>
    </div>
    <div v-if="!compact" class="guide-fix">
      <b>{{ t('遇到问题？','Troubleshooting') }}</b><p>{{ t(...article.fix) }}</p>
    </div>
  </article>
</template>
