<script setup lang="ts">
import {onMounted,onUnmounted,provide,ref} from 'vue'
import {defineStore} from 'pinia'
import {useQuery, useQueryClient} from '@tanstack/vue-query'
import WorkspaceShell from './studio/WorkspaceShell.vue'
import {bootstrap, get} from './api'
import {streamState} from './studio/browser-log'
import type {Options} from './overview'
const project = useQuery({queryKey:['options'],queryFn:()=>get<Options>('/api/studio/options')})
const connection=defineStore('connection',{state:()=>({live:false})})()
const query=useQueryClient()
const agentRevision=ref(0)
provide('agentRevision',agentRevision)
let connected=false
let stream:EventSource|undefined,timer:number,closed=false
async function connect(){
  try{
    await bootstrap()
    if(closed)return
    stream=new EventSource('/api/studio/events')
    stream.onopen=()=>{
      streamState(true)
      if(connected)agentRevision.value++
      connected=true
      connection.live=true
      void query.invalidateQueries()
    }
    stream.onmessage=e=>{
      if(e.data==='agents'||e.data==='team'){
        void query.invalidateQueries({queryKey:['preferences']})
      }
      if(e.data==='agents'){
        agentRevision.value++
        void query.invalidateQueries({queryKey:['channels']})
        void query.invalidateQueries({queryKey:['jobs']})
      }else{
        void query.invalidateQueries({queryKey:[e.data === 'models' ? 'jobs' : e.data]})
      }
      void query.invalidateQueries({queryKey:['records']})
    }
    stream.onerror=()=>{
      streamState(false)
      connection.live=false
      if(stream?.readyState===EventSource.CLOSED){
        stream.close()
        timer=window.setTimeout(()=>location.reload(),4000)
      }
    }
  }catch{timer=window.setTimeout(connect,4000)}
}
onMounted(connect)
onUnmounted(()=>{closed=true;stream?.close();clearTimeout(timer)})
</script>
<template>
  <WorkspaceShell :project="project.data.value?.project" :live="connection.live">
    <RouterView/>
  </WorkspaceShell>
</template>
