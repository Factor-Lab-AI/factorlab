<script setup lang="ts">
import {computed,ref,reactive,watch,nextTick,onMounted,onUnmounted} from 'vue'
import {useQuery,useQueryClient} from '@tanstack/vue-query'
import {Plus,ArrowUpRight,Cpu,UsersRound,Bot,Layers,Inbox,LayoutGrid,Clock3} from 'lucide-vue-next'
import {command,get} from './api'
import type {Template} from './research/types'
import PreferenceHistory from './team/PreferenceHistory.vue'
import AgentSettings from './team/AgentSettings.vue'
import ModelCenter from './team/ModelCenter.vue'
import RoleSettings from './team/RoleSettings.vue'
import {errorMessage,savedId,shortId} from './team/team'
import {profileSavePayload} from './team/settings-logic'
import type {TeamProfile} from './team/team'
import type {AgentSelection} from './team/agent-logic'
import {bi,errorPair,type BiText} from './team/i18n-text'
import {t} from './studio/i18n'
import type {GuideTopic} from './studio/guide'
import GuideButton from './studio/GuideButton.vue'
import QuickGuide from './studio/QuickGuide.vue'

const cache=useQueryClient()
const modelCenter=ref<{ $el?: Element; useAgent?: (provider: string, draft?: AgentSelection) => boolean } | null>(null)
const form=reactive({name:'',mode:'manual',provider:'LOCAL',model:'custom'})
const notice=ref<BiText|null>(null),error=ref<BiText|null>(null),saving=ref(false)
const profiles=useQuery({queryKey:['profiles'],queryFn:()=>get<TeamProfile[]>('/api/studio/profiles')})
const templates=useQuery({queryKey:['templates'],queryFn:()=>get<Template[]>('/api/studio/templates')})

const sections=[
  {key:'agents',zh:'智能体',en:'Agents',icon:Bot},
  {key:'roles',zh:'角色分工',en:'Roles',icon:UsersRound},
  {key:'models',zh:'模型版本',en:'Model versions',icon:Cpu},
  {key:'templates',zh:'模板',en:'Templates',icon:Layers},
  {key:'handoff',zh:'交接配置',en:'Handoff',icon:Inbox},
  {key:'history',zh:'历史版本',en:'History',icon:Clock3},
] as const
type SectionKey = (typeof sections)[number]['key']
type ViewMode='all'|'single'
const activeSection=ref<SectionKey>('agents')
const viewMode=ref<ViewMode>('all')
const navEl=ref<HTMLElement|null>(null)
const navHeight=ref(64)
let navObserver: ResizeObserver | undefined
function measureNav(){
  const height=navEl.value?.offsetHeight ?? 0
  if (height>0) navHeight.value=height
}
onMounted(()=>{
  measureNav()
  if (typeof ResizeObserver!=='undefined' && navEl.value){
    navObserver=new ResizeObserver(measureNav)
    navObserver.observe(navEl.value)
  }
  window.addEventListener('resize',measureNav)
})
onUnmounted(()=>{
  navObserver?.disconnect()
  window.removeEventListener('resize',measureNav)
})
function sectionVisible(key:SectionKey):boolean{
  return viewMode.value==='all' || activeSection.value===key
}
function revealSection(key:SectionKey){
  const hidden=!sectionVisible(key)
  if (hidden) viewMode.value='single'
  activeSection.value=key
}
function scrollToId(id:string){
  const target=document.getElementById(id)
  target?.scrollIntoView?.({behavior:'smooth',block:'start'})
}
function selectSection(key:SectionKey){
  viewMode.value='single'
  activeSection.value=key
  void nextTick(()=>scrollToId('settings-'+key))
}
function showAll(){
  viewMode.value='all'
  void nextTick(()=>{
    const page=document.querySelector<HTMLElement>('.settings-page')
    page?.scrollIntoView?.({block:'start'})
  })
}
function scrollToModelCenter(){
  const run=()=>{
    const target=(document.getElementById('model-center') ?? modelCenter.value?.$el) as HTMLElement | undefined
    target?.scrollIntoView?.({behavior:'smooth',block:'start'})
  }
  const hidden=!sectionVisible('models')
  activeSection.value='models'
  if (hidden){
    viewMode.value='single'
    void nextTick(run)
  }else{
    run()
  }
}
function useAgentFromCard(provider: string, draft?: AgentSelection) {
  modelCenter.value?.useAgent?.(provider, draft)
  scrollToModelCenter()
}
watch(
  ()=>[form.mode,form.provider,form.model],
  ()=>{error.value=null;notice.value=null},
)
function formTargetKey(){
  const payload=profileSavePayload(form)
  return JSON.stringify([payload.mode,payload.provider,payload.model])
}
function clearFormMessage(){
  notice.value=null
  error.value=null
}
const summary=computed(()=>{
  const payload=profileSavePayload(form)
  const compatible=payload.mode==='compatible'
  return {
    name:payload.name || t('未命名','Unnamed'),
    method:compatible
      ? t('自动调用兼容模型','Call a compatible model')
      : t('人工或外部脚本回复','Manual or external script reply'),
    compatible,
    model:compatible ? (payload.model || '—') : '',
    provider:compatible ? (payload.provider || '—') : '',
    profiles:profiles.data.value?.length ?? 0,
    templates:templates.data.value?.length ?? 0,
  }
})
async function save(){
  if (saving.value) return
  const name = form.name
  const target = formTargetKey()
  error.value=null;notice.value=null;saving.value=true
  try{
    const id=savedId(await command('profiles','save',profileSavePayload(form)))
    await cache.invalidateQueries({queryKey:['profiles']})
    if (formTargetKey() !== target) return
    if (form.name !== name) {
      notice.value=bi(
        `已保存新版本（${shortId(id)}）「${name}」。当前名称尚未保存。`,
        `New version saved (${shortId(id)}) for "${name}". The current name has not been saved.`,
      )
    } else {
      notice.value=bi(
        `已保存新版本（${shortId(id)}），可在研究配置中选择。`,
        `New version saved (${shortId(id)}). It is available in Research configuration.`,
      )
      form.name=''
    }
  }catch(e){
    if (formTargetKey() === target) error.value=errorPair(e)
  }finally{saving.value=false}
}
</script>
<template>
<div class="stack settings-page" :style="{'--settings-nav-h':navHeight+'px'}">
<header class="headline settings-head">
  <div class="headline-title">
    <div class="eyebrow">{{ t('研究团队','RESEARCH TEAM') }}</div>
    <h1>{{ t('模型与角色','Models & roles') }}</h1>
    <p class="muted lead">{{ t('设置按项目保存，重启后可从历史版本恢复。对话发送即授权本轮。试调和自动研究另外确认。','Settings stay with this project across restarts. Sending authorizes a single turn. Trials and automated studies have separate confirmation.') }}</p>
  </div>
  <div class="row head-actions">
    <GuideButton :topic="activeSection" />
    <RouterLink class="btn primary" to="/research?new=1">{{ t('新建研究','New research') }} <ArrowUpRight :size="16"/></RouterLink>
  </div>
</header>

<nav ref="navEl" class="settings-nav" :aria-label="t('配置分区','Configuration sections')" data-settings-nav>
  <button v-for="item in sections" :key="item.key" type="button"
    :class="['settings-nav-item',{active:activeSection===item.key}]"
    :data-section="item.key" :aria-current="viewMode==='single'&&activeSection===item.key?'true':undefined"
    @click="selectSection(item.key)">
    <component :is="item.icon" :size="15" aria-hidden="true"/>
    <span>{{ t(item.zh,item.en) }}</span>
  </button>
  <button type="button" class="settings-nav-item settings-nav-all" data-all-sections
    :class="{active:viewMode==='all'}" :aria-pressed="viewMode==='all'" @click="showAll">
    <LayoutGrid :size="15" aria-hidden="true"/>
    <span>{{ t('显示全部','Show all') }}</span>
  </button>
</nav>

<div class="config-layout">
  <div class="stack config-main">
    <section v-show="sectionVisible('agents')" @studio-reveal="revealSection('agents')" class="config-section" id="settings-agents" data-guide-target="agents">
      <div class="section-bar">
        <span class="overline">{{ t('01 · 智能体与通道','01 · AGENTS & CHANNELS') }}</span>
        <GuideButton topic="agents" compact />
      </div>
      <AgentSettings @use-agent="useAgentFromCard" />
    </section>

    <section v-show="sectionVisible('roles')" @studio-reveal="revealSection('roles')" class="config-section" id="settings-roles" data-guide-target="roles">
      <div class="section-bar">
        <span class="overline">{{ t('02 · 角色与团队','02 · ROLES & TEAM') }}</span>
        <GuideButton topic="roles" compact />
      </div>
      <RoleSettings :profiles="profiles.data.value ?? []" @scroll-model-center="scrollToModelCenter" />
    </section>

    <div v-show="sectionVisible('models')" class="guide">
      <b>{{ t('第一次使用？','First time here?') }}</b> {{ t('保留脚本就能开始。想自己把关，可将审查设为人工。要让模型参与，在角色行选择通道、模型和强度，或到','Keep scripts to get started. To keep control, set Reviewer to manual. To involve a model, pick a channel, model and effort in a role row, or open') }}
      <button type="button" class="textlink inline-link" @click="scrollToModelCenter">{{ t('模型中心','Model center') }}</button>
      {{ t('快速创建模型版本，不占用角色。','to create a model version quickly without assigning a role.') }}
      <p>{{ t('配置按项目保存，可在其他运行中继续使用。普通项目默认允许本机模型调用；宿主可显式禁用，内置演示始终关闭。静态检查不会连接模型；连接测试点击后即发起探测；试调会发送合成请求并可能产生费用，确认后才会发起。','Settings are saved per project and available in later runs. Ordinary projects allow local model calls by default; the host can disable them explicitly, and the built-in demo always keeps them off. Static checks never connect to a model; a connection test probes as soon as you click it; a trial call sends a synthetic request and may incur fees, and starts only after you confirm.') }}</p>
    </div>

    <section v-show="sectionVisible('models')" @studio-reveal="revealSection('models')" class="config-section" id="settings-models" data-guide-target="models">
      <div class="section-bar">
        <span class="overline">{{ t('03 · 模型版本','03 · MODEL VERSIONS') }}</span>
        <GuideButton topic="models" compact />
      </div>
      <ModelCenter ref="modelCenter" :profiles="profiles.data.value ?? []" :loading="profiles.isPending.value" :error="profiles.isError.value ? errorMessage(profiles.error.value) : ''" @retry="profiles.refetch()" />
    </section>

    <section v-show="sectionVisible('templates')" @studio-reveal="revealSection('templates')" class="config-section" id="settings-templates" data-guide-target="templates">
      <div class="section-bar">
        <span class="overline">{{ t('04 · 模板','04 · TEMPLATES') }}</span>
        <GuideButton topic="templates" compact />
      </div>
      <section class="panel stack template-list">
        <div class="headline"><h2>{{ t('研究模板','Research templates') }}</h2><RouterLink to="/research?new=1" class="textlink">{{ t('新建','New') }} <ArrowUpRight :size="16"/></RouterLink></div>
        <p v-if="templates.isError.value" class="negative">{{ t('读取失败：','Failed to load: ') }}{{ errorMessage(templates.error.value) }} <button type="button" class="textlink" @click="templates.refetch()">{{ t('重试','Retry') }}</button></p>
        <p v-if="!templates.data.value?.length" class="muted">{{ t('在新建研究时保存参数，后续可直接套用。选择「已有插件」即可保存模板。模板可保留层级、参数和预算。复现具体结果请从研究详情进入。','Save a template for an existing plugin to reuse these settings in future studies. Templates keep the layer, parameters and budget. To reproduce a result, open it from Research details.') }}</p>
        <div v-for="item in templates.data.value" :key="item.id" class="entry">
          <div><strong>{{item.name}}</strong><p class="muted">{{ t(`${item.config.layer} · ${item.config.generations} 代 · 预算 ${item.config.budget} · 版本 ${shortId(item.id) || '未知'}`,`${item.config.layer} · ${item.config.generations} gen · Budget ${item.config.budget} · Version ${shortId(item.id) || 'unknown'}`) }}</p></div>
          <RouterLink class="btn" :to="'/research?template='+item.id">{{ t('套用','Use') }}</RouterLink>
        </div>
      </section>
    </section>

    <section v-show="sectionVisible('handoff')" @studio-reveal="revealSection('handoff')" class="config-section" id="settings-handoff" data-guide-target="handoff">
      <div class="section-bar">
        <span class="overline">{{ t('05 · 交接配置','05 · HANDOFF') }}</span>
        <GuideButton topic="handoff" compact />
      </div>
        <form class="panel stack handoff-form" @submit.prevent="save">
          <h2>{{ t('新建交接配置','New handoff configuration') }}</h2>
          <label>{{ t('配置名称','Configuration name') }}<input required v-model.trim="form.name" @input="clearFormMessage" :placeholder="t('例 · 本地研究助手','e.g. Local research assistant')" maxlength="100"/></label>
          <label>{{ t('交接方式','Handoff method') }}<select v-model="form.mode"><option value="manual">{{ t('人工或外部脚本回复','Manual or external script reply') }}</option><option value="compatible">{{ t('自动调用兼容模型','Call a compatible model automatically') }}</option></select></label>
          <label v-if="form.mode==='compatible'">{{ t('模型标识','Model ID') }}<input required v-model.trim="form.model" pattern="[a-zA-Z0-9][a-zA-Z0-9._:\/\-]{0,127}"/></label>
          <label v-if="form.mode==='compatible'">{{ t('服务别名','Service alias') }}<input required v-model.trim="form.provider" pattern="[A-Za-z][A-Za-z0-9_]{0,31}"/></label>
          <div v-if="form.mode==='compatible'" class="muted">
            <p>{{ t('服务进程从以下环境变量读取地址和密钥。地址需以 /v1 结尾，仅允许 HTTPS 或本机 HTTP。','The service process reads the URL and key from these environment variables. The URL must end with /v1 and use HTTPS or local HTTP.') }}</p>
            <pre>FACTORLAB_{{form.provider.toUpperCase()}}_BASE_URL
FACTORLAB_{{form.provider.toUpperCase()}}_API_KEY</pre>
            <p>{{ t('每个自动角色在对应交接时会请求一次模型，服务商可能计费；普通项目默认允许真实外部调用，宿主可显式禁用，内置演示始终关闭。仅发送当前项目允许的交接上下文，请勿填写敏感信息；模型与角色配置按项目保存，可在其他运行中继续使用。','Each automatic role calls the model once during its handoff, which may incur provider fees. Ordinary projects allow real external calls by default; the host can disable them explicitly, and the built-in demo always keeps them off. Only handoff context allowed by the current project is sent; never enter sensitive information. Model and role settings are saved per project. New studies require fresh permission.') }}</p>
          </div>
          <p v-else class="muted">{{ t('需要接管任务时，可在详情页直接填表回复；人工交接也可以在上方角色矩阵里直接选择，无需创建兼容配置。配置按项目保存，可在其他运行中继续使用。','When a task needs review, reply from the details page; manual handoff can also be picked in the role matrix above without creating a compatible profile. Settings are saved per project and available in later runs.') }}</p>
          <button class="btn primary" :disabled="saving"><Plus :size="16"/>{{ t('保存配置','Save configuration') }}</button>
          <p role="status" class="positive">{{ notice ? t(notice.zh,notice.en) : '' }}</p>
          <p v-if="error" role="alert" class="negative">{{ t(error.zh,error.en) }}</p>
        </form>
    </section>
    <section id="settings-history" class="config-section" data-guide-target="history"
      v-show="sectionVisible('history')" @studio-reveal="revealSection('history')">
      <div class="section-bar">
        <span class="overline">{{ t('06 · 历史版本', '06 · HISTORY') }}</span>
      </div>
      <PreferenceHistory :profiles="profiles.data.value" />
    </section>
  </div>

  <aside class="stack config-context" :aria-label="t('配置上下文','Configuration context')">
    <QuickGuide :topic="activeSection" />
    <section class="panel settings-summary" data-settings-summary>
      <div class="headline">
        <h2>{{ t('草稿摘要','Draft summary') }}</h2>
        <span class="pill">{{ t('实时','Live') }}</span>
      </div>
      <dl class="summary-list">
        <div><dt>{{ t('交接名称','Handoff name') }}</dt><dd>{{ summary.name }}</dd></div>
        <div><dt>{{ t('交接方式','Handoff method') }}</dt><dd>{{ summary.method }}</dd></div>
        <template v-if="summary.compatible">
          <div><dt>{{ t('模型标识','Model ID') }}</dt><dd>{{ summary.model }}</dd></div>
          <div><dt>{{ t('服务别名','Service alias') }}</dt><dd>{{ summary.provider }}</dd></div>
        </template>
        <div><dt>{{ t('模型版本','Model versions') }}</dt><dd>{{ summary.profiles }}</dd></div>
        <div><dt>{{ t('研究模板','Research templates') }}</dt><dd>{{ summary.templates }}</dd></div>
      </dl>
      <p class="muted summary-note">{{ t('摘要随当前表单实时更新，保存前可先核对。','The summary follows the current form so you can check it before saving.') }}</p>
    </section>
  </aside>
</div>
</div>
</template>
<style scoped>
.settings-head{align-items:flex-start;gap:14px}
.headline-title{min-width:0;display:grid;gap:4px}
.headline-title .lead{max-width:76ch;font-size:13px;line-height:1.65}
.head-actions{gap:8px;align-items:center}
.settings-nav{position:sticky;top:calc(var(--bar, 64px));z-index:8;display:flex;flex-wrap:wrap;gap:6px;padding:6px;border:1px solid var(--line);border-radius:12px;background:var(--surface, #101925);min-width:0;box-shadow:0 10px 20px -16px rgba(0,0,0,.65)}
.settings-nav-item{display:inline-flex;align-items:center;gap:6px;padding:8px 12px;border-radius:8px;color:var(--muted);font-size:13px;font-weight:550;line-height:1.4;border:1px solid transparent;min-height:36px}
.settings-nav-item:hover{color:var(--ink);background:var(--surface-alt, #152131)}
.settings-nav-item.active{color:var(--accent);background:color-mix(in srgb,var(--accent) 12%,var(--surface-alt, #152131));border-color:color-mix(in srgb,var(--accent) 30%,var(--line))}
.settings-nav-all{margin-left:auto}
.settings-page{scroll-margin-top:calc(var(--bar, 64px) + var(--settings-nav-h, 64px) + 12px)}
.config-layout{display:grid;grid-template-columns:minmax(0,1fr) 300px;gap:20px;align-items:start;min-width:0}
.config-main{gap:28px}
.config-section{display:flex;flex-direction:column;gap:12px;min-width:0;scroll-margin-top:calc(var(--bar, 64px) + var(--settings-nav-h, 64px) + 16px)}
.section-bar{display:flex;align-items:center;justify-content:space-between;gap:10px;min-width:0}
.overline{font-size:11px;letter-spacing:.11em;font-weight:600;color:var(--muted);line-height:1.6}
.config-context{display:flex;flex-direction:column;gap:14px;min-width:0}
.settings-summary{gap:12px;padding:18px}
.settings-summary h2{font-size:14px}
.summary-list{display:grid;gap:9px;margin:0}
.summary-list>div{display:flex;justify-content:space-between;align-items:baseline;gap:12px;border-bottom:1px solid color-mix(in srgb,var(--line) 65%,transparent);padding-bottom:8px}
.summary-list>div:last-child{border-bottom:0;padding-bottom:0}
.summary-list dt{color:var(--muted);font-size:12px;flex:none}
.summary-list dd{margin:0;font-size:13px;font-weight:550;text-align:right;overflow-wrap:anywhere;min-width:0}
.summary-note{font-size:12px;line-height:1.65;margin-top:0}
.handoff-form label{display:grid;gap:6px;font-weight:550}
.handoff-form label *{font-weight:400}
.handoff-form pre{font-size:12px;line-height:1.6;margin:8px 0}
.guide{background:color-mix(in srgb,var(--accent) 7%,var(--surface, #101925));border:1px solid color-mix(in srgb,var(--accent) 26%,var(--line));border-radius:12px;padding:15px 18px;color:var(--soft, #bbcadb);line-height:1.7;overflow-wrap:anywhere;font-size:13px;scroll-margin-top:calc(var(--bar, 64px) + var(--settings-nav-h, 64px) + 16px)}
.guide p{margin-top:6px}
.guide b{color:var(--accent)}
.guide code{background:var(--control, #0b131f);border:1px solid var(--line);padding:1px 5px;border-radius:4px;font-family:var(--mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace);font-size:12px}
.guide .inline-link{display:inline;color:var(--accent);text-decoration:underline;font-weight:600;padding:0;border:0;background:none}
@media(max-width:1100px){
.config-layout{grid-template-columns:minmax(0,1fr)}
}
@media(max-width:760px){
.settings-page{gap:14px}
.settings-nav{gap:4px}
.settings-nav-item{flex:1 1 auto;justify-content:center;padding:7px 9px;font-size:12px}
.settings-nav-all{margin-left:0}
.config-main{gap:22px}
.head-actions{width:100%}
.head-actions .btn{flex:1 1 auto}
.summary-list>div{flex-wrap:wrap}
.summary-list dd{text-align:left}
}
</style>
