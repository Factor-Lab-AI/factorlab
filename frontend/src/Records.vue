<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { RefreshCw, Search } from 'lucide-vue-next'
import { useRoute } from 'vue-router'
import { get } from './api'
import { locale, t } from './studio/i18n'
import GuideButton from './studio/GuideButton.vue'
import DiagnosticsPanel from './diagnostics/DiagnosticsPanel.vue'
import { isValidTraceId } from './diagnostics/format'

type Receipt = {
  seq:number, actor:string, action:string, resource:string, at:string,
  object_id:string, command_id:string, request_sha:string
}
const log = useQuery({queryKey:['records'],queryFn:()=>get<Receipt[]>('/api/studio/records')})
const names:Record<string,[string,string]>={
  jobs:['研究','Research'],books:['模拟盘','Simulation'],profiles:['模型','Model'],
  templates:['研究模板','Study template'],teams:['团队模板','Team template'],
  team:['角色配置','Role settings'],models:['模型交接','Model handoff'],agents:['智能体','Agent'],
  assistant:['对话助手','Chat assistant'],
  start:['启动','Start'],pause:['暂停','Pause'],resume:['恢复','Resume'],stop:['停止','Stop'],
  generate:['生成草稿','Generate draft'],cancel:['停止生成','Stop generation'],confirm:['确认启动','Confirm start'],
  reply:['交接回复','Reply'],save:['保存','Save'],retry:['重试','Retry'],
  enable:['启停','Enable or disable'],default:['默认智能体','Default agent'],defaults:['模型偏好','Preferences'],
  check:['静态检查','Check setup'],probe:['测试连接','Connection test'],test:['试调','Trial call'],
  production:['数据生产','Data production'],save_source:['保存数据源','Save data source'],
  hypotheses:['假设生成','Hypothesis generation'],preferences:['项目偏好','Project preferences'],
  chat:['保存对话选择','Save chat choices'],restore:['恢复偏好','Restore preferences']
}
function describe(key:string){
  return Object.hasOwn(names,key)? t(...names[key]) : key
}
function area(key:string) {
  if (key==='jobs'||key==='models')return 'research'
  if (key==='books')return 'books'
  if (['agents','templates','profiles','teams','team'].includes(key))return 'settings'
  return ''
}
function destination(r:Receipt){
  const target=area(r.resource)
  if (target==='settings')return '/settings'
  return { path:'/'+target, query:{id:r.object_id} }
}
const route=useRoute()
const diagnosticsTraceId=computed(()=>{
  const raw=route?.query?.trace_id
  return isValidTraceId(raw)?raw:''
})
const input=ref(''),kind=ref('all')
const kinds=computed(()=>[
  ['all',t('全部','All')],['research',t('研究','Research')],
  ['books',t('模拟盘','Simulation')],['settings',t('模型与角色','Models & roles')]
])
const filtered=computed(()=>{
  const term=input.value.toLowerCase().trim()
  return (log.data.value??[]).filter(r=>
    (kind.value==='all'||kind.value===area(r.resource)) &&
    [r.command_id,r.object_id,r.actor,r.seq,r.resource,r.action,describe(r.resource),describe(r.action)]
      .some(value=>String(value).toLowerCase().includes(term)))
})
</script>

<template>
  <div class="stack records">
    <header class="headline">
      <h1>{{ t('操作记录','Activity log') }}</h1>
      <div class="row">
        <button type="button" class="btn" @click="log.refetch()"><RefreshCw :size="16"/>{{t('刷新','Refresh')}}</button>
        <GuideButton topic="records"/>
      </div>
    </header>
    <section class="panel stack">
      <div class="headline">
        <h2>{{t('最近 200 条操作回执','Latest 200 receipts')}}</h2>
        <label class="field-search"><Search :size="16"/>
          <input data-log-filter type="search" v-model="input" :aria-label="t('检索回执','Search receipts')"
            :placeholder="t('对象、操作或命令 ID','Object, action or command ID')"/>
        </label>
      </div>
      <div class="record-kinds" role="group" :aria-label="t('按类型筛选','Filter by category')">
        <button v-for="[key,name] in kinds" :key="key" type="button" :data-log-kind="key"
          :aria-pressed="kind===key" @click="kind=key">{{name}}</button>
      </div>
      <p class="negative" v-if="log.isError.value" role="alert">{{t('读取失败，请刷新。','Could not load receipts. Refresh to retry.')}}</p>
      <p v-else-if="log.isPending.value" class="muted">{{ t('正在读取回执…','Loading receipts…') }}</p>
      <p v-else-if="!log.data.value?.length" class="muted">{{t('暂无回执。启动研究、开盘或保存配置后，操作会记录在这里。','No receipts yet. Start a study or simulation, or save settings to see a receipt.')}}</p>
      <div v-else-if="!filtered.length" class="empty">{{t('没有匹配的操作。','No matching actions.')}}
        <button type="button" class="textlink" @click="input='';kind='all'">{{t('清除筛选','Clear filters')}}</button></div>
      <div class="scroll table-box" tabindex="0" v-else>
        <table>
          <thead><tr>
            <th>{{t('序号','No.')}}</th><th>{{t('本地时间','Local time')}}</th>
            <th>{{t('操作人','Actor')}}</th><th>{{t('操作','Action')}}</th>
            <th>{{t('对象','Object')}}</th><th>{{t('命令 ID','Command ID')}}</th><th>{{t('请求 SHA','Request SHA')}}</th>
          </tr></thead>
          <tbody>
            <tr v-for="r in filtered" :key="r.seq">
              <td>{{r.seq}}</td><td>{{new Date(r.at).toLocaleString(locale)}}</td><td>{{r.actor}}</td>
              <td>{{describe(r.resource)}} · {{describe(r.action)}}</td>
              <td>
                <RouterLink v-if="area(r.resource)" class="textlink" :title="r.object_id" :to="destination(r)">
                  {{r.object_id?.slice(0,14)}}
                </RouterLink><span v-else>{{r.object_id}}</span>
              </td>
              <td>
                <details v-if="r.command_id.length>20">
                  <summary class="mono" :title="r.command_id">{{r.command_id.slice(0,14)}}…</summary>
                  <code>{{r.command_id}}</code>
                </details>
                <code v-else>{{r.command_id}}</code>
              </td>
              <td><details><summary>{{r.request_sha.slice(0,12)}}</summary><code>{{r.request_sha}}</code></details></td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
    <DiagnosticsPanel :trace-id="diagnosticsTraceId"/>
  </div>
</template>

<style scoped>
.record-kinds{display:flex;align-items:center;flex-wrap:wrap;gap:6px}
.record-kinds button{padding:7px 12px;border-radius:7px;color:var(--soft);font-size:13px}
.record-kinds button:hover{background:var(--surface-alt)}
.record-kinds button[aria-pressed=true]{color:var(--accent);background:#143437}
summary{cursor:pointer;color:var(--accent)}
details>code{display:block;max-width:25ch}
summary.mono{white-space:nowrap}
.records .field-search{width:min(290px,100%)}
.records .field-search input{flex:1}
</style>
