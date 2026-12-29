<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { t } from './i18n'
import { percent, type WindowData } from './replay'

const props = defineProps<{data:WindowData, compare:boolean, mark:string}>()
const index = ref<number|null>(null)
const last = computed(()=>props.data.points.length-1)
const active = computed(()=>index.value ?? last.value)
watch(() => props.data,() => index.value=null)
const x = (i:number) => last.value===0 ? 50 : 100*i/last.value
const y = (n:number) => 100*(props.data.ceiling-n)/(props.data.ceiling-props.data.floor)
const line = (series:number[]) => series.map((n,i)=>
  (i===0?'M':'L')+(x(i)*8).toFixed(2)+','+(y(n)*2).toFixed(2)).join(' ')
const path = computed(()=>line(props.data.values))
const peerPath = computed(()=>line(props.data.peer))
const labels = computed(()=>{
  const n=Math.min(5,last.value)
  return Array.from({length:n+1},(_,i)=>Math.round(i*last.value/(n||1)))
})
const reading = computed(()=>[
  props.data.points[active.value].at.slice(0,10),percent(props.data.values[active.value]),
  ...(props.compare ? [percent(props.data.peer[active.value])] : []),
].join(' · '))
function tick(n:number) {
  return Number(n.toFixed(Math.max(0, Math.min(9, 1-Math.floor(Math.log10(props.data.step))))))+'%'
}
function move(event:PointerEvent){
  const rect=(event.currentTarget as HTMLElement).getBoundingClientRect()
  index.value=Math.min(last.value, Math.max(0, Math.round((event.clientX-rect.left)/Math.max(1,rect.width)*last.value)))
}
function inspect(event:KeyboardEvent) {
  const positions:Record<string,number> = {Home:0, End:last.value, ArrowLeft:active.value-1,
    ArrowDown:active.value-1, ArrowRight:active.value+1, ArrowUp:active.value+1}
  if(event.key==='Escape'){index.value=null;return}
  if(!Object.hasOwn(positions,event.key))return
  event.preventDefault()
  index.value=Math.min(last.value,Math.max(0,positions[event.key]))
}
</script>

<template>
  <div class="plot-space">
    <div data-replay-plot class="plot" role="slider" tabindex="0"
      :aria-label="t('当前策略归一化净值曲线，方向键逐点读数','Normalized returns. Use arrow keys to inspect points')"
      :aria-valuemin="1" :aria-valuemax="last+1" :aria-valuenow="active+1" :aria-valuetext="reading"
      @pointermove="move" @pointerdown="move" @pointerleave="$event.pointerType!=='touch' && (index=null)"
      @focus="index=active" @blur="index=null" @keydown="inspect">
      <div v-for="(level,k) in data.ticks" :key="k" class="gridline" :class="{zero:Math.abs(level)<1e-10}"
        :style="{top:y(level)+'%'}"><span>{{ tick(level) }}</span></div>
      <div v-for="(n,i) in labels" :key="'d'+n" class="xtick" :class="['tick-'+i,{final:i===labels.length-1}]"
        :style="{left:x(n)+'%'}"><span>{{ data.points[n].at.slice(5,10).replace('-','/') }}</span></div>
      <svg viewBox="0 0 800 200" preserveAspectRatio="none" aria-hidden="true">
        <defs><linearGradient :id="mark" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stop-color="currentColor" stop-opacity=".28"/>
          <stop offset=".62" stop-color="currentColor" stop-opacity=".08"/>
          <stop offset="1" stop-color="currentColor" stop-opacity="0"/>
        </linearGradient></defs>
        <path v-if="last>0" :d="path+' L800,200 L0,200 Z'" :fill="'url(#'+mark+')'"/>
        <path v-if="compare" data-peer-line :d="peerPath" class="peer-line" vector-effect="non-scaling-stroke"/>
        <path :d="path" class="main-line" vector-effect="non-scaling-stroke"/>
      </svg>
      <i class="end-dot" :style="{left:x(last)+'%',top:y(data.values[last])+'%'}"/>
      <template v-if="index!==null">
        <div class="cross" :style="{left:x(active)+'%'}">
          <i :style="{top:y(data.values[active])+'%'}"/>
          <i v-if="compare" class="secondary-point" :style="{top:y(data.peer[active])+'%'}"/>
        </div>
        <div class="readout" :class="x(active)<=50?'on-right':'on-left'">
          <span>{{ data.points[active].at.slice(0,10) }}</span>
          <div>{{ t('策略','Strategy') }} <strong class="mint">{{ percent(data.values[active]) }}</strong></div>
          <div v-if="compare">{{ t('基准','Benchmark') }} <strong class="purple">{{ percent(data.peer[active]) }}</strong></div>
        </div>
      </template>
    </div>
  </div>
</template>
