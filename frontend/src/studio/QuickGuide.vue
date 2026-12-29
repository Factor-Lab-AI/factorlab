<script setup lang="ts">
import { inject, onBeforeUnmount, watch } from 'vue'
import { ArrowUpRight, BookOpenText } from 'lucide-vue-next'
import { guideContext, openGuide, type GuideTopic } from './guide'
import { t } from './i18n'
import GuideArticle from './GuideArticle.vue'

const props=defineProps<{topic: GuideTopic}>()
const context=inject(guideContext,null)
watch(()=>props.topic,topic=>{ if(context)context.value=topic },{immediate:true})
onBeforeUnmount(()=>{
  if(context?.value===props.topic)context.value=null
})
</script>

<template>
  <section class="panel quick-guide" :data-quick-guide="topic">
    <div class="headline">
      <span class="guide-label"><BookOpenText :size="17" aria-hidden="true"/>{{ t('操作指南','Quick guide') }}</span>
      <button type="button" class="textlink" aria-haspopup="dialog" :data-open-guide="topic"
        @click="openGuide(topic)">{{ t('详读','Read more') }} <ArrowUpRight :size="14" aria-hidden="true"/></button>
    </div>
    <GuideArticle :topic="topic" compact/>
  </section>
</template>
