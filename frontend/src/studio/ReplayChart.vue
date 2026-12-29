<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { Maximize2, X } from 'lucide-vue-next'
import { useQuery } from '@tanstack/vue-query'
import { t } from './i18n'
import { percent, readBenchmark, readNav, replayWindow } from './replay'
import ReturnPlot from './ReturnPlot.vue'

const props=defineProps<{pin?:string, fills?:number}>()
const range=ref(0)
const visible=ref(true)
const expanded=ref(false)
const dialog=ref<HTMLDialogElement>()
const trigger=ref<HTMLButtonElement>()
const pin=computed(()=>props.pin)
const enabled=computed(()=>!!pin.value)
const series=useQuery({
  queryKey:['archive',pin], enabled,
  queryFn:({queryKey})=>readNav(String(queryKey[1])),
})
const benchmark=useQuery({
  queryKey:['benchmark',pin], enabled, retry:false,
  queryFn:({queryKey})=>readBenchmark(String(queryKey[1])),
})
const data=computed(()=>replayWindow(series.data.value??[],benchmark.data.value??null,range.value))
const compare=computed(()=>visible.value && !!data.value?.peer.length)
const change=computed(()=>data.value?.values.at(-1)??0)
async function expand(){
  if(!dialog.value)return
  expanded.value=true
  if(dialog.value.showModal)dialog.value.showModal()
  else dialog.value.setAttribute('open','')
  await nextTick()
  dialog.value?.querySelector<HTMLElement>('[data-replay-plot]')?.focus()
}
function collapse(){
  if (dialog.value?.close)dialog.value.close()
  else dialog.value?.removeAttribute('open')
  expanded.value=false
  trigger.value?.focus()
}
</script>

<template>
  <section class="panel graph" aria-labelledby="replay-title">
    <div class="headline chart-head">
      <h2 id="replay-title">{{t('策略回放','Strategy replay')}}</h2>
      <div class="row" v-if="data">
        <div class="segmented" role="group" :aria-label="t('最近观测点','Latest observations')">
          <button v-for="n in [10,20,0]" type="button" :key="n" :data-range="n"
            :disabled="n>0 && n>(series.data.value?.length??0)"
            :title="n>0 && n>(series.data.value?.length??0) ? t('归档观测点不足','Insufficient observations') : undefined"
            :aria-pressed="range===n" :class="{active:range===n}" @click="range=n">
            {{n?t(n+' 点',n+' pts'):t('全部','All')}}</button>
        </div>
        <button class="icon-btn" type="button" data-expand-chart ref="trigger"
          :aria-label="t('放大图表','Expand chart')" @click="expand"><Maximize2 :size="16"/></button>
      </div>
    </div>
    <div v-if="series.isError.value" role="alert" class="negative">
      {{t('回放数据暂时不可用','Unable to load the replay')}}
      <button type="button" class="textlink" @click="series.refetch()">{{t('重试','Retry')}}</button>
    </div>
    <p v-else-if="enabled && series.isPending.value" class="empty">{{t('正在读取归档净值…','Loading archived values…')}}</p>
    <p v-else-if="!data" class="empty">{{t('暂无有效净值记录','No valid equity observations.')}}</p>
    <template v-else>
      <div class="chart-stats">
        <div class="return"><strong :class="change>=0?'positive':'negative'">{{percent(change)}}</strong>
          <small>{{t('区间收益','Period return')}}</small></div>
        <div v-if="compare"><strong>{{ percent(data.peer.at(-1)!) }}</strong><small>{{t('基准收益','Benchmark')}}</small></div>
        <div><strong>{{percent(data.drawdown)}}</strong><small>{{t('最大回撤','Max drawdown')}}</small></div>
      </div>
      <div class="legend">
        <span><i></i>{{t('策略','Strategy')}}</span>
        <button v-if="data.peer.length" type="button" data-benchmark class="legend-peer" :class="{off:!visible}"
          :aria-pressed="visible" @click="visible=!visible"><i></i>{{ t('基准','Benchmark') }} {{benchmark.data.value?.name}}</button>
        <small v-else>{{benchmark.isPending.value?t('正在读取基准…','Loading benchmark…'):t('本区间无完整基准','No complete benchmark')}}</small>
        <small class="range-date">{{ data.points[0].at.slice(0,10) }} → {{ data.points.at(-1)?.at.slice(0,10) }}</small>
      </div>
      <ReturnPlot :data="data" :compare="compare" mark="nav-area"/>
      <div class="headline chart-foot">
        <small>{{ t('共 '+data.points.length+' 个观测点',data.points.length+' observations') }}</small>
        <small v-if="fills!==undefined">{{t('完整回放 · '+fills+' 笔成交','Full replay · '+fills+' fills')}}</small>
      </div>
      <dialog class="studio-modal full-chart" ref="dialog" aria-labelledby="full-chart-title" @cancel.prevent="collapse" @click.self="collapse">
        <div class="headline"><h2 id="full-chart-title">{{t('区间表现','Period performance')}}</h2>
          <button data-close-chart class="icon-btn" type="button" :aria-label="t('关闭','Close')" @click="collapse"><X :size="17"/></button></div>
        <div class="legend">
          <span><i></i>{{t('策略','Strategy')}} {{percent(change)}}</span>
          <span v-if="compare" class="legend-peer"><i></i>{{t('基准','Benchmark')}} {{benchmark.data.value?.name}} {{percent(data.peer.at(-1)!)}}</span>
          <small class="range-date">{{data.points[0].at.slice(0,10)}} → {{ data.points.at(-1)?.at.slice(0,10) }}</small>
        </div>
        <ReturnPlot v-if="expanded" :data="data" :compare="compare" mark="nav-expanded"/>
        <small>{{ t('以所选区间首点为基准。触摸、悬停或用方向键逐点查看。','Rebased to the first visible point. Touch, hover or use the arrow keys to inspect.') }}</small>
      </dialog>
    </template>
  </section>
</template>
