<script setup lang="ts">
import { computed, nextTick, ref, watch, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, ArrowRight, BookOpenText, ChevronRight, CornerDownLeft, Languages, Search, X } from 'lucide-vue-next'
import { t, toggleLocale } from './i18n'
import { articles } from './articles'
import { openHelp, closeHelp, normalizeTopic, type HelpMode, type GuideTopic } from './guide'
import { searchPages, searchTopics, pageLabel, topicLink } from './navigation'
import GuideArticle from './GuideArticle.vue'

const props = defineProps<{ mode?: HelpMode, topic?: GuideTopic }>()
const route = useRoute()
const router = useRouter()
const dialog = computed(() => !!props.mode)
const mode = computed(() => props.mode ?? 'library')
const search = ref('')
const chosen = ref<GuideTopic>('start')
const queryField = ref<HTMLInputElement>()
const reader = ref<HTMLDivElement>()
const items = ref<HTMLElement>()
const results = computed(() => searchTopics(search.value))
const pageResults = computed(() => mode.value==='search' ? searchPages(search.value) : [])
const current = computed(() => !search.value.trim() || results.value.includes(chosen.value) ?
  chosen.value : results.value[0])
const focusInput = () => queryField.value?.focus({preventScroll:true})
watch(() => [props.topic, props.mode,route.query.topic], () => {
  search.value = ''
  chosen.value = normalizeTopic(props.topic ?? route.query.topic)
  if (dialog.value) void nextTick(focusInput)
}, { immediate:true })
onMounted(() => { if (dialog.value) focusInput() })

function selectTopic(id:GuideTopic) {
  if (mode.value === 'search') {
    openHelp('guide',id)
    return
  }
  chosen.value = id
  if (!results.value.includes(id)) search.value = ''
  if (!dialog.value) void router.replace({path:'/help',query:{topic:id}})
  void nextTick(() => {
    const article = reader.value
    article?.focus({preventScroll:true})
    article?.scrollIntoView?.({block:'nearest'})
    const scroll = article?.closest('.guide-reader')
    if(scroll) scroll.scrollTop = 0
  })
}
function clearSearch() {
  search.value = ''
  focusInput()
}
function move(event:KeyboardEvent) {
  if(event.isComposing || event.altKey || event.metaKey || event.ctrlKey) return
  const rows = Array.from(items.value?.querySelectorAll<HTMLElement>('[data-topic],[data-page-link]') ?? [])
  const i = rows.indexOf(event.target as HTMLElement)
  if(event.key==='Enter' && event.target===queryField.value){
    event.preventDefault()
    rows[0]?.click()
  } else if(event.key==='ArrowDown' || event.key==='ArrowUp'){
    event.preventDefault()
    const offset=event.key==='ArrowDown'?1:-1
    const next=i===-1&&offset===-1?rows.length-1:i+offset
    if(!rows[next])focusInput()
    else rows[next].focus()
  }
}
function goToPage(path:string) {
  closeHelp()
  if(path==='/help')openHelp('library')
  else void router.push(path)
}
function relevantTarget(id:GuideTopic) {
  return document.querySelector<HTMLElement>('main [data-guide-target="'+id+'"]')
}
async function locate(id:GuideTopic) {
  const target = relevantTarget(id)
  if (!target) {
    goToPage(topicLink[id])
    return
  }
  closeHelp()
  target.dispatchEvent(new Event('studio-reveal'))
  await nextTick()
  target.scrollIntoView?.({block:'start'})
  const control = target.matches('button,input,select,textarea') ? target :
    target.querySelector<HTMLElement>('input:not(:disabled),select:not(:disabled),textarea:not(:disabled)') ??
      target.querySelector<HTMLElement>('button:not(:disabled)')
  control?.focus({preventScroll:true})
}
const currentTitle = computed(()=>mode.value==='search'?t('搜索工作区','Search workspace'):
  mode.value==='library'?t('帮助中心','Help center'):t('操作指南','Quick guide'))
</script>

<template>
  <div class="docs-view" :class="['docs-'+mode,{ 'docs-page': !dialog }]">
    <header class="headline doc-head">
      <component :is="dialog?'h2':'h1'" id="studio-help-title">
        <BookOpenText v-if="mode!=='search'" :size="20" aria-hidden="true"/>{{ currentTitle }}
      </component>
      <div v-if="dialog" class="row">
        <button data-help-language type="button" class="lang-switch" :aria-label="t('Switch to English','切换到中文')" @click="toggleLocale">
          <Languages :size="16" aria-hidden="true"/>{{ t('EN','中文') }}
        </button>
        <button type="button" class="icon-btn" :aria-label="t('关闭','Close')" @click="closeHelp">
          <X :size="19" aria-hidden="true"/>
        </button>
      </div>
      <RouterLink v-else class="textlink" to="/"><ArrowLeft :size="15"/> {{t('工作台','Overview')}}</RouterLink>
    </header>
    <div v-if="mode!=='guide'" class="doc-search" @keydown="move">
      <Search :size="18" aria-hidden="true"/>
      <input ref="queryField" v-model="search" data-doc-search type="search" autocomplete="off"
        :aria-label="currentTitle" :placeholder="mode==='search'?t('查找页面、配置或指南','Find pages, settings or guides'):t('中英文检索，例如预算、slippage','Search in either language, e.g. budget or slippage')" />
    </div>
    <div class="docs-body">
      <div v-if="mode!=='guide'" ref="items" class="doc-index" @keydown="move">
        <template v-if="pageResults.length">
          <div class="eyebrow">{{ t('前往','Go to') }}</div>
          <button v-for="page in pageResults" :key="page.path" type="button" class="doc-item"
            :data-page-link="page.path" @click="goToPage(page.path)">
            <component :is="page.icon" :size="16" aria-hidden="true"/>{{ pageLabel(page) }}
            <CornerDownLeft :size="14" aria-hidden="true"/>
          </button>
        </template>
        <div v-if="results.length" class="eyebrow">{{ t('文档目录','Guides') }} · {{ results.length }}</div>
        <button v-for="id in results" :key="id" type="button" class="doc-item" :data-topic="id"
          :aria-current="mode!=='search' && current===id ? 'page' : undefined" @click="selectTopic(id)">
          {{ t(...articles[id].title) }}<ChevronRight :size="15" aria-hidden="true"/>
        </button>
        <div v-if="!results.length && !pageResults.length" class="docs-none" role="status">
          <p>{{t('没有找到相关内容。试试「预算」或「滑点」。','No matches. Try budget or slippage.')}}</p>
          <button type="button" class="textlink" @click="clearSearch">{{ t('清除搜索','Clear search') }}</button>
        </div>
      </div>
      <div v-if="mode!=='search' && current" class="guide-reader">
        <div ref="reader" tabindex="-1">
          <GuideArticle :topic="current"/>
          <div class="doc-actions">
            <button v-if="dialog" type="button" class="btn primary" @click="closeHelp">
              {{ t('返回当前页面','Return to workspace') }}
            </button>
            <button v-if="!dialog || relevantTarget(current)" data-guide-locate type="button" class="btn" @click="locate(current)">
              {{ dialog?t('定位到配置','Go to field'):t('前往相关页面','Open related page') }}<ArrowRight :size="15"/>
            </button>
            <button v-if="mode==='guide'" type="button" class="textlink" data-full-guide
              @click="openHelp('library',current)">{{ t('打开完整帮助中心','Open Help center') }}<ArrowRight :size="15"/></button>
          </div>
          <div class="doc-related">
            <h3>{{ t('继续阅读','Related guides') }}</h3>
            <button v-for="other in articles[current].related" :key="other" type="button" class="doc-item"
              @click="selectTopic(other)">{{ t(...articles[other].title) }}<ChevronRight :size="14"/></button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
