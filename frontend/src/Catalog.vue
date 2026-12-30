<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useQuery } from '@tanstack/vue-query'
import { ArrowLeft, ArrowRight, GitBranch, Plus, Search, Sparkles } from 'lucide-vue-next'
import { get } from './api'
import type { Options } from './overview'
import { readReleases, layerMeta, version, type Release } from './studio/releases'
import GuideButton from './studio/GuideButton.vue'
import SourceLibrary from './production/SourceLibrary.vue'
import CollectorPanel from './production/CollectorPanel.vue'
import { t } from './studio/i18n'
import {
  addedReleaseParent,
  catalogBarsRepresentative,
  catalogTableUrl,
  isBarsRelease,
  mergeCatalogReleases,
  parseProductionMeta,
  selectCatalogRelease,
  shortSha,
  type CatalogRelease,
} from './production/logic'

type Table = {columns:string[],items:Record<string,unknown>[],total:number}
const route=useRoute()
const router=useRouter()
const table=ref(''), page=ref(1), filter=ref('')
const grid=ref<HTMLElement|null>(null)
const size=15
const catalog=useQuery({queryKey:['artifacts'],queryFn:readReleases})
const production=useQuery({queryKey:['production'],queryFn:async()=>parseProductionMeta(await get('/api/studio/production'))})
const sources=useQuery({queryKey:['options'],queryFn:()=>get<Options>('/api/studio/options')})
const list=computed<CatalogRelease[]>(()=>mergeCatalogReleases(
  catalog.data.value ?? [],
  production.isError.value ? null : production.data.value ?? null,
))
const queryRelease=computed(()=>typeof route.query.release==='string'?route.query.release:'')
const selection=computed(()=>selectCatalogRelease(
  list.value,
  queryRelease.value,
  production.isError.value ? null : production.data.value ?? null,
  production.isError.value,
))
const sha=computed(()=>selection.value.sha)
const invalid=computed(()=>selection.value.invalid)
const current=computed(()=>sha.value?list.value.find(release=>release.release_sha256===sha.value):undefined)
const added=computed(()=>current.value?.added===true)
const cards=computed<CatalogRelease[]>(()=>{
  const result:CatalogRelease[]=[]
  const representative=catalogBarsRepresentative(list.value, sha.value)
  let shown=false
  for(const release of list.value){
    if(isBarsRelease(release)){
      if(!shown&&representative){result.push(representative);shown=true}
      continue
    }
    result.push(release)
  }
  return result
})
function revealSelectedCard(){
  void nextTick(()=>{
    const el=grid.value?.querySelector<HTMLElement>('.release-card.on')
    if(el&&typeof el.scrollIntoView==='function')el.scrollIntoView({block:'nearest',inline:'nearest'})
  })
}
watch(()=>[sha.value,cards.value.length],revealSelectedCard,{immediate:true})
watch(()=>current.value?.release_sha256,()=>{page.value=1;table.value=current.value?.tables[0]??'';filter.value=''},{immediate:true})
watch(table,()=>{page.value=1;filter.value=''})
watch(page,()=>{filter.value=''})
const rows=useQuery({
  queryKey:['dataset',sha,table,page,added], enabled:computed(()=>!!sha.value&&!!table.value&&!!current.value),
  queryFn:()=>get<Table>(current.value?.added
    ?catalogTableUrl(current.value,table.value,page.value,size)
    :'/api/artifacts/table?release_sha256='+sha.value+'&table='+encodeURIComponent(table.value)+'&page_size='+size+'&page='+page.value)
})
const detail=useQuery({
  queryKey:['manifest',sha,added], enabled:computed(()=>!!sha.value&&!!current.value&&!added.value),
  queryFn:()=>get<{artifact:{inputs:Release[]}}>('/api/artifacts/detail?release_sha256='+sha.value)
})
const pages=computed(()=>Math.max(1,Math.ceil((rows.data.value?.total??0)/size)))
const display=computed(()=>{
  const term=filter.value.toLowerCase().trim()
  return (rows.data.value?.items??[]).filter(r=>!term||Object.values(r).some(v=>String(v??'').toLowerCase().includes(term)))
})
const canProduce=computed(()=>!!current.value&&isBarsRelease(current.value))
const parentSha=computed(()=>current.value?addedReleaseParent(current.value):'')
const parentRelease=computed(()=>parentSha.value?list.value.find(release=>release.release_sha256===parentSha.value)??null:null)
function choose(id:string,ev?:Event){
  const pointer=ev!==undefined&&!(ev instanceof KeyboardEvent)
  if(pointer){
    const active=document.activeElement
    if(active instanceof HTMLElement&&active.classList.contains('release-card')&&active.getAttribute('data-release')!==id)active.blur()
  }
  page.value=1;filter.value=''
  void router.replace({ path:'/data',query:{release:id} })
  if(pointer)queueMicrotask(()=>{
    const active=document.activeElement
    if(active instanceof HTMLElement&&active.classList.contains('release-card'))active.blur()
  })
}
function openProduce(mode:'new'|'edit'){
  if(!current.value||!canProduce.value)return
  void router.push({path:'/data/produce',query:{mode,release:current.value.release_sha256}})
}
</script>

<template>
  <div class="stack catalog">
    <header class="headline"><h1>{{t('数据中心','Data center')}}</h1>
      <div class="row">
        <button v-if="!canProduce && production.data.value && !production.isError.value" type="button" class="btn primary"
          @click="router.push({path:'/data/produce',query:{mode:'new'}})">
          <Plus :size="16" aria-hidden="true" />{{ t('新建数据源', 'New source') }}
        </button>
        <GuideButton topic="data"/>
      </div>
    </header>
    <SourceLibrary v-if="production.data.value?.sources?.length && !production.isError.value"
      :run-id="production.data.value.run_id" :revision="production.data.value.revision" :sources="production.data.value.sources" />
    <CollectorPanel v-if="production.data.value && !production.isError.value" />
    <section class="panel stack">
      <div class="headline">
        <h2>{{t('版本与血缘','Versions & lineage')}}</h2>
        <span class="pill">{{sources.data.value?.project}} · FactorLab {{sources.data.value?.framework}}</span>
      </div>
      <p v-if="sources.isError.value" class="negative" role="alert">{{t('项目读取失败','Project unavailable')}}
        <button type="button" class="btn" @click="sources.refetch()">{{t('重试','Retry')}}</button></p>
      <p v-if="catalog.isError.value" class="negative" role="alert">{{t('版本列表读取失败','Unable to load releases')}}
        <button type="button" class="btn" @click="catalog.refetch()">{{t('重试','Retry')}}</button></p>
      <p v-else-if="catalog.isPending.value" role="status">{{t('正在加载…','Loading…')}}</p>
      <p v-else-if="!list.length" class="muted">{{t('暂无发布版本','No published releases')}}</p>
      <div v-else ref="grid" class="release-grid" data-guide-target="data">
        <button v-for="a in cards" :key="a.release_sha256" class="release-card" type="button"
          :class="{on:a.release_sha256===sha}"
          :data-release="a.release_sha256" :aria-pressed="a.release_sha256===sha" @click="choose(a.release_sha256,$event)">
          <span class="headline">
            <span class="well" :class="layerMeta(a.kind).color"><component :is="layerMeta(a.kind).icon" :size="18"/></span>
            <span class="mono">{{layerMeta(a.kind).tag}}</span>
          </span>
          <b>{{layerMeta(a.kind).label}}</b><code>{{a.name}}</code>
        </button>
      </div>
      <p v-if="list.length && invalid" role="alert" class="negative">
        {{t('该版本不在当前运行中，请选择可用版本。','This release is unavailable in this run. Choose a listed version.')}}
      </p>
      <div v-if="list.length" class="headline">
        <div class="row">
          <span class="muted">{{t('直接依赖','Direct inputs')}}</span>
          <template v-if="current?.added">
            <button v-if="parentRelease" class="textlink" type="button" @click="choose(parentRelease.release_sha256)"><GitBranch :size="15"/>{{parentRelease.name}} · {{version(parentRelease)}}</button>
            <code v-else-if="parentSha" :title="parentSha">{{shortSha(parentSha)}}</code>
            <span v-else>—</span>
          </template>
          <template v-else-if="current">
            <button v-for="dep in detail.data.value?.artifact.inputs" :key="dep.release_sha256"
              class="textlink" type="button" @click="choose(dep.release_sha256)"><GitBranch :size="15"/>{{dep.name}} · {{version(dep)}}</button>
            <span v-if="detail.data.value&&!detail.data.value.artifact.inputs.length">—</span>
            <button v-if="detail.isError.value" type="button" class="textlink" @click="detail.refetch()">{{t('重新读取依赖','Retry inputs')}}</button>
          </template>
          <span v-else>—</span>
        </div>
        <select :aria-label="t('版本','Release')" :value="sha" @change="choose(($event.target as HTMLSelectElement).value)">
          <option v-for="a in list" :value="a.release_sha256" :key="a.release_sha256">
            {{layerMeta(a.kind).label}} / {{a.name}} · {{version(a)}}
          </option>
        </select>
      </div>
      <div class="row plugin-chips">
        <strong>{{t('项目插件','Project plugins')}}</strong>
        <template v-for="(plugins, layer) in sources.data.value?.catalog" :key="layer">
          <span v-for="plugin in plugins" :key="plugin.id" class="pill">{{layer}} · {{plugin.id}} · {{plugin.version}}</span>
        </template>
      </div>
      <details class="release-meta">
        <summary>{{t('运行编号与发布摘要','Run and release digest')}}</summary>
        <div>{{t('运行编号','Run')}} <code>{{sources.data.value?.run_id}}</code></div>
        <div v-if="current">{{current.name}} · {{current.version}} <code>{{sha}}</code></div>
      </details>
    </section>
    <section v-if="current" class="panel stack">
      <div class="headline preview-top">
        <div class="row table-choose"><h2>{{t('数据预览','Table preview')}}</h2>
          <select v-model="table" :aria-label="t('数据表','Table')"><option v-for="name in current.tables" :key="name">{{name}}</option></select>
        </div>
        <label class="field-search"><Search :size="16"/><input type="search" data-row-filter v-model="filter"
          :aria-label="t('筛选当前页','Filter current page')" :placeholder="t('筛选当前页','Filter current page')"/></label>
        <div v-if="canProduce" class="row preview-actions">
          <button type="button" class="btn edit-action" :aria-label="t('AI 修改','AI edit')" :title="t('AI 修改','AI edit')" @click="openProduce('edit')">
            <Sparkles :size="16" aria-hidden="true"/>{{t('AI 修改','AI edit')}}
          </button>
          <button type="button" class="btn primary create-action" :aria-label="t('新建行情数据','New market data')" :title="t('新建行情数据','New market data')" @click="openProduce('new')">
            <Plus :size="20" aria-hidden="true"/>
          </button>
        </div>
      </div>
      <p v-if="!table" class="muted">{{t('没有可预览的公开表。','No public tables to preview.')}}</p>
      <p v-else-if="rows.isError.value" class="negative" role="alert">{{t('读取失败','Unable to load rows')}}
        <button type="button" class="textlink" @click="rows.refetch()">{{t('重试','Retry')}}</button></p>
      <p v-else-if="rows.isPending.value">{{t('正在加载…','Loading…')}}</p>
      <template v-else-if="rows.data.value">
        <div v-if="display.length" class="scroll table-box" tabindex="0">
          <table><thead><tr><th v-for="c in rows.data.value.columns" :key="c">{{c}}</th></tr></thead>
            <tbody><tr v-for="(r,i) in display" :key="sha+':'+table+':'+page+':'+i">
              <td v-for="c in rows.data.value.columns" :key="c">
                <details v-if="String(r[c]).length>100"><summary>{{t('展开字段','Expand field')}}</summary><pre>{{r[c]}}</pre></details>
                <span v-else>{{r[c]??'—'}}</span>
              </td>
            </tr></tbody>
          </table>
        </div>
        <div v-else class="empty">{{t('当前页没有匹配的行。','No matching rows on this page.')}}
          <button v-if="filter" type="button" class="textlink" @click="filter=''">{{t('清除筛选','Clear filter')}}</button></div>
        <div class="headline">
          <small>{{t('共 '+rows.data.value.total+' 条',rows.data.value.total+' rows in total')}}</small>
          <div v-if="pages>1" class="row pagination">
            <button type="button" class="btn" :disabled="page===1" :aria-label="t('上一页','Previous page')" @click="page--"><ArrowLeft :size="16"/></button>
            <span>{{page}} / {{pages}}</span>
            <button type="button" class="btn" :disabled="page===pages" :aria-label="t('下一页','Next page')" @click="page++"><ArrowRight :size="16"/></button>
          </div>
        </div>
      </template>
    </section>
  </div>
</template>

<style scoped>
select{min-width:0;max-width:100%}
.release-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(144px,100%),1fr));gap:12px}
.release-card{display:grid;gap:6px;border:1px solid var(--line);background:var(--control);border-radius:10px;text-align:left;padding:14px;min-width:0;overflow-wrap:anywhere}
.release-card.on,.release-card[aria-pressed=true]{background:#102d33;border-color:#42bfae;box-shadow:inset 0 0 0 .5px #42bfae}
.release-card:focus:not(:focus-visible){outline:0}
.release-card:hover{border-color:var(--accent)}
.release-card .mono,.release-card code{color:var(--muted);font-size:12px}
.plugin-chips{font-size:13px;gap:8px}
.release-meta{font-size:13px;overflow-wrap:anywhere}
.release-meta>div{margin-top:10px}
.preview-top{gap:12px;display:grid;grid-template-columns:minmax(0,1fr) auto auto;align-items:center}
.table-choose{margin-right:auto}
.preview-top .field-search{width:202px}
.preview-top .field-search input{width:100%}
.preview-actions{gap:9px;flex-wrap:nowrap}
.preview-actions .btn{min-height:39px;white-space:nowrap}
.create-action{width:40px;height:39px;padding:0;border-radius:9px}
.create-action svg{stroke-width:2.25}
.edit-action{background:#12272f;border-color:#2b5556;color:#6cebd7}
.edit-action:hover{background:#1c3b42;border-color:#448f8e}
td pre{max-width:540px;max-height:220px;overflow:auto}
summary{cursor:pointer;color:var(--accent)}
.table-box{max-height:490px}
@media (max-width:650px){
  .preview-top{grid-template-columns:minmax(0,1fr) auto;gap:11px}
  .preview-top .field-search{grid-column:1/-1;grid-row:2;width:100%}
  .preview-actions{grid-column:2;grid-row:1}
  .preview-top select{font-size:13px;max-width:120px}
}
@media (max-width:520px){
  .preview-actions{gap:7px}
  .preview-actions .btn{min-height:35px;height:35px;padding:0 10px;font-size:12px}
  .preview-actions .create-action{padding:0;width:36px}
  .preview-actions .create-action svg{width:20px}
  .preview-top select{max-width:min(98px,calc(100% - 73px));padding:7px 6px;min-height:35px}
}
@container workspace (max-width:650px){
  .release-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
  .release-card{padding:11px}
}
@media (max-width:520px){
  .catalog .panel{gap:13px}
  .release-grid{display:flex;overflow-x:auto;padding:6px 6px 8px;scroll-snap-type:x proximity;scrollbar-width:none;scroll-padding-inline:6px}
  .release-grid::-webkit-scrollbar{display:none}
  .release-card{scroll-snap-align:start;scroll-margin-inline:4px;flex:1;min-width:86px;padding:9px;gap:6px}
  .release-card .well{width:26px;height:26px;border-radius:6px}
  .release-card .well svg{width:15px;height:15px}
  .release-card b{font-size:13px}
  .release-card code{font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .plugin-chips{flex-wrap:nowrap;overflow-x:auto;white-space:nowrap;gap:5px;padding-bottom:2px;scrollbar-width:none}
  .plugin-chips::-webkit-scrollbar{display:none}
  .plugin-chips>*{flex:none}
  .plugin-chips .pill{font-size:11px;padding:3px 8px}
}
</style>
