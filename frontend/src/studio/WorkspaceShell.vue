<script setup lang="ts">
import { computed, provide, ref, watch, watchEffect } from 'vue'
import { useRoute } from 'vue-router'
import { BookOpenText, Box, ChevronRight, Languages, Menu, PanelLeftClose, PanelLeftOpen, Search, TriangleAlert, X } from 'lucide-vue-next'
import { lastIncident } from './browser-log'
import { currentTopic, guideContext, openHelp, type GuideTopic } from './guide'
import { locale, t, toggleLocale } from './i18n'
import { pages, pageLabel } from './navigation'
import HelpOverlay from './HelpOverlay.vue'

defineProps<{project?:string, live:boolean}>()
const route=useRoute()
const page=computed(() => pages.find(item=>item.path===route.path) ?? pages[0])
const isProduce=computed(()=>route.path==='/data/produce')
const isCompose=computed(()=>route.path==='/research/compose'||route.path==='/books/compose')
const composeParent=computed(()=>route.path==='/books/compose'
  ?{path:'/books',label:t('模拟盘','Simulation')}
  :{path:'/research',label:t('RSI 研究','RSI research')})
const pageTitle=computed(()=>isProduce.value
  ?(route.query.mode==='edit'?t('AI 修改','AI edit'):t('新建行情数据','New market data'))
  :isCompose.value
    ?(route.path==='/books/compose'
      ?(route.query.source?t('AI 修改模拟盘','AI edit simulation'):t('AI 新建模拟盘','AI new simulation'))
      :(route.query.source?t('AI 修改研究','AI edit research'):t('AI 新建研究','AI new research')))
    :pageLabel(page.value))
const side=ref(false)
const mobile=ref(false)
function navActive(path:string){
  return route.path===path || (path!=='/' && route.path.startsWith(path+'/'))
}
const shortNames=computed(()=>[t('工作台','Home'),t('数据','Data'),t('研究','RSI'),t('模拟盘','Sim'),t('模型','Models'),t('记录','Log')])
const menu=ref<HTMLButtonElement>()
const content=ref<HTMLElement>()
const quickTopic=ref<GuideTopic|null>(null)
provide(guideContext,quickTopic)
const activeTopic=computed(() => quickTopic.value ?? currentTopic(route.path,route.query))
watch(() => route.fullPath,() => {mobile.value=false})
watchEffect(() => {
  document.documentElement.lang=locale.value
  document.title='FactorLab · '+pageTitle.value
})
function dismiss() {
  mobile.value=false
  menu.value?.focus()
}
</script>

<template>
  <div class="frame" :class="{'rail-small':side, 'menu-open':mobile, 'produce-frame':isProduce || isCompose}" @keydown.esc="mobile && dismiss()">
    <a class="studio-skip" href="#studio-main" @click.prevent="content?.focus()">{{ t('跳转到正文','Skip to content') }}</a>
    <header class="workspace-bar">
      <div class="bar-context">
        <button ref="menu" class="icon-btn nav-mobile" type="button" aria-controls="studio-navigation"
          :aria-expanded="mobile" :aria-label="t('切换导航','Toggle navigation')" @click="mobile=!mobile">
          <X v-if="mobile" :size="20"/><Menu v-else :size="20"/>
        </button>
        <button class="icon-btn nav-desktop" type="button" :aria-expanded="!side" aria-controls="studio-navigation"
          :aria-label="side?t('展开侧栏','Expand navigation'):t('收起侧栏','Collapse navigation')" @click="side=!side">
          <PanelLeftOpen v-if="side" :size="18"/><PanelLeftClose v-else :size="18"/>
        </button>
        <RouterLink class="project-link" :title="project" to="/data"><Box :size="17"/><span>{{ project }}</span></RouterLink>
        <ChevronRight class="crumb-divider" :size="14" aria-hidden="true"/>
        <template v-if="isProduce || isCompose">
          <RouterLink v-if="isCompose" class="crumb crumb-link" :to="composeParent.path">{{ composeParent.label }}</RouterLink>
          <RouterLink v-else class="crumb crumb-link" to="/data">{{ t('数据中心','Data center') }}</RouterLink>
          <ChevronRight class="crumb-divider" :size="14" aria-hidden="true"/>
        </template>
        <strong class="crumb">{{ pageTitle }}</strong>
        <RouterLink class="mini-brand" to="/">FactorLab</RouterLink>
      </div>
      <div class="bar-tools">
        <RouterLink v-if="lastIncident" class="incident-link" data-incident
          :to="{path:'/records',query:{trace_id:lastIncident.traceId}}"
          :aria-label="t('查看错误追踪','View error trace')+' · '+lastIncident.code"
          :title="lastIncident.code+' · '+lastIncident.traceId">
          <TriangleAlert :size="16" aria-hidden="true" />
          <span>{{ t('查看错误','Trace error') }}</span>
          <code>{{ lastIncident.code }}</code>
        </RouterLink>
        <button class="studio-search" type="button" @click="openHelp('search')" aria-haspopup="dialog"
          :aria-label="t('搜索页面与帮助','Search workspace')" aria-keyshortcuts="Control+k Meta+k">
          <Search :size="16" aria-hidden="true"/><span>{{ t('搜索页面与帮助','Search workspace') }}</span><kbd>⌘ K</kbd>
        </button>
        <button type="button" class="icon-btn page-help" aria-haspopup="dialog"
          :aria-label="t('当前页面帮助','Page help')" :title="t('当前页面帮助','Page help')" @click="openHelp('guide',activeTopic)">
          <BookOpenText :size="18" aria-hidden="true"/>
        </button>
        <button type="button" data-locale class="lang-switch" :aria-label="t('Switch to English','切换到中文')"
          :title="t('Switch to English','切换到中文')" @click="toggleLocale">
          <Languages :size="17" aria-hidden="true"/>{{ t('EN','中文') }}
        </button>
      </div>
    </header>
    <button v-if="mobile" class="menu-shade" type="button" :aria-label="t('关闭导航','Close navigation')" @click="dismiss"/>
    <aside class="studio-nav" id="studio-navigation">
      <RouterLink to="/" class="brand" aria-label="FactorLab Studio" @click="mobile=false">
        <svg width="33" height="33" viewBox="0 0 36 36" fill="none" aria-hidden="true">
          <path d="m4 10 12-7h17L21 10Z" fill="#7bf7e5"/>
          <path d="M4 13h17l-12 7H4z" fill="#3ee5d0"/>
          <path d="M4 23h8v6l-8 5z" fill="#27b8b2"/>
          <path d="m14 20 12-7h7l-12 7z" fill="#6596fb"/>
        </svg><span>FactorLab</span>
      </RouterLink>
      <nav :aria-label="t('工作区','Workspace')">
        <template v-for="(item,index) in pages" :key="item.path">
          <div v-if="index===0 || index===4" class="nav-title">{{ index===0?t('工作空间','Workspace'):t('管理','Management') }}</div>
          <button v-if="item.path==='/help'" data-help-center type="button" class="nav-item help-entry"
            :title="pageLabel(item)" :aria-label="pageLabel(item)" aria-haspopup="dialog"
            @click="openHelp('library',activeTopic); mobile=false">
            <component :is="item.icon" :size="18" aria-hidden="true"/><span>{{ pageLabel(item) }}</span>
          </button>
          <RouterLink v-else class="nav-item" :class="{'router-link-active':navActive(item.path)}"
            :aria-current="navActive(item.path)?'page':undefined" :to="item.path" :title="pageLabel(item)" :aria-label="pageLabel(item)" @click="mobile=false">
            <component :is="item.icon" :size="18" aria-hidden="true"/><span class="nav-full">{{ pageLabel(item) }}</span>
            <span class="nav-short" aria-hidden="true">{{shortNames[index]}}</span>
          </RouterLink>
        </template>
      </nav>
      <div class="studio-foot" :title="project">
        <span :class="['dot',{live}]"></span><div><b>{{ live?t('本地服务在线','Local service online'):t('正在连接本地服务','Connecting…') }}</b>
        <small>{{ project }}</small></div>
      </div>
    </aside>
    <main ref="content" id="studio-main" tabindex="-1"><slot/></main>
    <HelpOverlay/>
  </div>
</template>
