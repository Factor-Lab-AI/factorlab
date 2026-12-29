<script setup lang="ts">
import { computed } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import {
  ArrowRight, ArrowUpRight, ChartNoAxesCombined, ChevronRight, FlaskConical,
  Hourglass, Layers, Plus, Settings2,
} from 'lucide-vue-next'
import {get} from './api'
import {summary,type Options} from './overview'
import type {JobSummary} from './research/types'
import type {BookSummary} from './books/types'
import {stateLabel,trialLimit} from './research/logic'
import {t} from './studio/i18n'
import {layerMeta,readReleases,version} from './studio/releases'
import ReplayChart from './studio/ReplayChart.vue'
import GuideButton from './studio/GuideButton.vue'

const jobs=useQuery({queryKey:['jobs'],queryFn:()=>get<JobSummary[]>('/api/studio/jobs')})
const accounts=useQuery({queryKey:['books'],queryFn:()=>get<BookSummary[]>('/api/studio/books')})
const options=useQuery({queryKey:['options'],queryFn:()=>get<Options>('/api/studio/options')})
const publications=useQuery({queryKey:['artifacts'],queryFn:readReleases})
const recent=computed(()=>[...(jobs.data.value ?? [])]
  .sort((a,b)=>Number(b.state==='waiting')-Number(a.state==='waiting')).slice(0,5))
const stats=computed(()=>summary(jobs.data.value??[],accounts.data.value??[]))
const pin=computed(()=>Object.entries(options.data.value?.releases ?? {}).find(([key])=>key.startsWith('simulation/'))?.[1])
const error=computed(()=>[jobs,accounts,options,publications].find(q=>q.isError.value))
const counts=computed(()=>[
  {label:t('进行中的研究','Active research'),value:jobs.data.value&&stats.value.running,
   path:'/research?state=running',color:'mint',icon:FlaskConical},
  {label:t('等待交接','Awaiting handoff'),value:jobs.data.value&&stats.value.waiting,
   path:'/research?state=waiting',color:'amber',icon:Hourglass},
  {label:t('运行中的模拟盘','Active simulations'),value:accounts.data.value&&stats.value.books,
   path:'/books',color:'violet',icon:ChartNoAxesCombined},
  {label:t('已发布版本','Published releases'),value:options.data.value&&Object.keys(options.data.value.releases??{}).length,
   path:'/data',color:'blue',icon:Layers}
])
function jobStatus(job:JobSummary){
  return job.state==='waiting'?t('待交接','Awaiting handoff'):stateLabel(job.state)
}
function jobKind(job:JobSummary){
  const layer=job.layer??job.config?.layer
  return layerMeta(({L2:'factor',L3:'model',L4:'strategy'})[layer]??'')
}
function padded(n:number|undefined){return n===undefined?'—':String(n).padStart(2,'0')}
</script>

<template>
  <div class="stack dashboard">
    <header class="headline page-title">
      <div>
        <h1>{{ t('研究工作台','Research workspace') }}</h1>
        <small class="home-project">{{options.data.value?.project}}</small>
      </div>
      <div class="row">
        <RouterLink class="btn" to="/books?new=1"><ChartNoAxesCombined :size="16"/>{{t('新建模拟盘','New simulation')}}</RouterLink>
        <RouterLink class="btn primary" to="/research?new=1"><Plus :size="16"/>{{t('新建 RSI 研究','New RSI research')}}</RouterLink>
      </div>
    </header>
    <div v-if="error" class="panel negative" role="alert">
      {{t('数据暂时不可用','Data temporarily unavailable')}}
      <button class="btn" type="button" @click="error.refetch()">{{t('重试','Retry')}}</button>
    </div>
    <div class="stats">
      <RouterLink v-for="item in counts" :key="item.path" :to="item.path" class="stat" :class="item.color">
        <div class="stat-name"><component :is="item.icon" :size="16"/>{{item.label}}<ArrowUpRight :size="15"/></div>
        <div class="stat-body"><strong>{{padded(item.value)}}</strong></div>
      </RouterLink>
    </div>
    <div class="dash-mid">
      <ReplayChart :pin="pin" :fills="options.data.value?.fills"/>
      <section class="panel pipeline">
        <div class="headline"><h2>{{t('项目链路','Project lineage')}}</h2><GuideButton topic="data" compact/></div>
        <div v-if="publications.data.value?.length" class="nodes">
          <RouterLink v-for="release in publications.data.value" :key="release.release_sha256"
            class="node" :to="{path:'/data',query:{release:release.release_sha256}}" :title="release.name+' · '+release.version">
            <span class="well" :class="layerMeta(release.kind).color"><component :is="layerMeta(release.kind).icon" :size="18"/></span>
            <span class="node-title">
              <span><b class="mono">{{layerMeta(release.kind).tag}}</b>{{layerMeta(release.kind).label}}</span>
              <small>{{release.name}}</small>
            </span>
            <span class="version">{{version(release)}}</span><ChevronRight :size="15"/>
          </RouterLink>
        </div>
        <p v-else class="empty">{{publications.isPending.value?t('读取中…','Loading…'):t('暂无发布版本','No published releases')}}</p>
        <RouterLink class="textlink" to="/data">{{t('查看版本与血缘','Explore lineage')}} <ArrowRight :size="15"/></RouterLink>
      </section>
    </div>
    <section class="panel recent-studies">
      <div class="headline"><h2>{{t('最近研究','Recent research')}}</h2>
        <RouterLink to="/research" class="textlink">{{t('全部研究','All research')}} <ArrowRight :size="15"/></RouterLink></div>
      <div v-if="recent.length" class="study-table">
        <div class="study-line labels">
          <span>{{t('任务名称','Research')}}</span><span>{{t('研究层级','Layer')}}</span>
          <span>{{t('状态','Status')}}</span><span>{{t('试验进度','Trials')}}</span><span>{{t('创建日期','Created')}}</span>
        </div>
        <RouterLink v-for="j in recent" :key="j.run_id" class="study-line" :to="{path:'/research',query:{id:j.run_id}}">
          <span class="study-name"><span class="well" :class="jobKind(j).color"><component :is="jobKind(j).icon" :size="15"/></span>{{j.name||j.run_id}}</span>
          <span class="study-layer">{{jobKind(j).tag}} {{jobKind(j).label}}</span>
          <span class="studio-tag" :class="'state-'+j.state">{{ jobStatus(j) }}</span>
          <span class="study-progress"><progress :value="j.completed??0" :max="trialLimit(j.config)||1"/>{{j.completed??0}} / {{trialLimit(j.config)}}</span>
          <time>{{j.created_at?.slice(0,10)}}</time><ChevronRight :size="15"/>
        </RouterLink>
      </div>
      <div v-else class="home-empty">
        <span class="well mint"><FlaskConical :size="19"/></span>
        <span>{{jobs.isPending.value?t('正在读取研究…','Loading studies…'):t('还没有研究任务。先选择研究层级和项目插件。','No research yet. Choose a layer and a project plugin to begin.')}}</span>
        <GuideButton topic="start"/>
      </div>
    </section>
    <div class="columns equal">
      <section class="panel">
        <div class="headline"><h2>{{t('项目插件','Project plugins')}}</h2></div>
        <div v-for="(plugins,layer) in options.data.value?.catalog" :key="layer" class="entry">
          <b>{{layer}}</b><div class="row"><code v-for="p in plugins" :key="p.id">{{p.id}} · {{p.version}}</code></div>
        </div>
        <RouterLink to="/settings" class="entry"><Settings2 :size="16"/>{{t('模型与角色','Models & roles')}}
          <small>{{t('连接、分工与模板','Connections, roles and templates')}}</small><ChevronRight :size="16"/></RouterLink>
      </section>
      <section class="panel">
        <div class="headline"><h2>{{t('模拟账户','Simulation accounts')}}</h2>
          <RouterLink class="textlink" to="/books">{{t('全部账户','All accounts')}} <ArrowRight :size="15"/></RouterLink></div>
        <RouterLink v-for="b in accounts.data.value?.slice(0,5)" :key="b.account_id" class="entry" :to="{path:'/books',query:{id:b.account_id}}">
          <span>{{b.name}}</span><span class="studio-tag" :class="'state-'+b.state">{{stateLabel(b.state)}}</span>
        </RouterLink>
        <div v-if="!accounts.data.value?.length" class="home-empty">
          <span>{{accounts.isPending.value?t('读取账户中…','Loading accounts…'):t('暂无模拟账户，可用同一策略比较不同成本。','No accounts yet. Compare different costs for a strategy.')}}</span>
          <GuideButton topic="books"/>
        </div>
      </section>
    </div>
  </div>
</template>
