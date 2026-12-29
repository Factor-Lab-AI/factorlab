<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { Check, CircleAlert, FlaskConical, History, LoaderCircle, Sparkles, Square } from 'lucide-vue-next'
import { command, get, putPreference } from '../api'
import { buildModelOptions, defaultModelChoice, shortSha } from '../production/logic'
import type { LocalChannel, ModelChoice } from '../production/types'
import ChatModelPicker from '../studio/ChatModelPicker.vue'
import ChatSendScope from '../studio/ChatSendScope.vue'
import { t } from '../studio/i18n'
import { createChatPreferenceController, readLayerPreferences } from '../studio/preference-chat'
import { sameModelChoice } from '../studio/preference-model'
import { candidateCount, newCommandId } from './logic'
import { MAX_HYPOTHESIS_CHARS, unicodeLength } from './wizard/design'
import { description, designError, examples, metricLabel, title, validContext, validPreview,
  type DesignContext, type PluginDraft } from './hypothesis'
import type { Layer } from './types'

const props=defineProps<{
  layer: Layer, runId: string, hypothesis: string, channels: unknown,
  loadingChannels: boolean, disabled: boolean
}>()
const emit=defineEmits<{
  'update:hypothesis':[value:string]
  preview:[draft:PluginDraft|null]
  working:[busy:boolean]
  manual:[]
}>()
const selection=ref<ModelChoice|null>(null)
const context=shallowRef<DesignContext|null>(null)
const draft=shallowRef<PluginDraft|null>(null)
const previous=shallowRef<PluginDraft|null>(null)
const versions=shallowRef<PluginDraft[]>([])
const query=ref('')
let commandId=''
const loading=ref(true)
const problem=shallowRef<unknown>(null)
const message=ref('')
const open=ref(false)
const stopped=ref(false)
const busy=computed(()=>!!query.value)
const length=computed(()=>unicodeLength(props.hypothesis))
const invalid=computed(()=> length.value>MAX_HYPOTHESIS_CHARS || /[\r\n\u2028\u2029]/.test(props.hypothesis))
const prompt=computed(()=>props.hypothesis.trim())
const pickerOnly:LocalChannel={provider:'LOCAL_RECIPE',name:'',mode:'local',installed:false,auth:'',models:[],revision:'',description:''}
const options=computed(()=>buildModelOptions({local:pickerOnly,calls_enabled:context.value?.calls_enabled===true},props.channels))
const canPick=computed(()=>options.value.some(row=>row.available))
const selected=computed(()=>options.value.find(o=>o.available&&o.provider===selection.value?.provider&&o.model===selection.value.model
    &&o.revision===selection.value.revision&&o.mode===selection.value.mode
    &&(!selection.value.effort||o.efforts.includes(selection.value.effort))))
const canGenerate=computed(()=>!!context.value&&!!prompt.value&&!invalid.value&&!busy.value&&!loading.value&&!props.disabled
    &&!props.loadingChannels&&!!selected.value&&!!selection.value&&!selection.value.local)
const preference=createChatPreferenceController(props.layer,{
  load:()=>get('/api/studio/preferences'),
  put:(action,payload,id)=>putPreference(action,payload,id),
})
const {notice,saveError}=preference
const ready=ref(false)
let pendingPreferences:unknown
let disposed=false
const composing=ref(false)
function initializeChoice() {
  if (!context.value || ready.value || props.loadingChannels) return
  const saved=preference.apply(pendingPreferences,options.value,defaultModelChoice)
  selection.value=saved.choice
  ready.value=true
}
async function load() {
  loading.value=true
  problem.value=null
  try {
    const [info,prefs]=await Promise.all([
      get<unknown>('/api/studio/hypotheses?layer='+props.layer),
      readLayerPreferences(props.layer).catch(()=>null),
    ])
    if(disposed) return
    if(!validContext(info,props.layer,props.runId)) throw {code:'INVALID_RESPONSE'}
    context.value=info
    pendingPreferences=prefs
    initializeChoice()
  } catch(e) {
    problem.value=e
  } finally {
    loading.value=false
  }
}
void load()
watch([options,()=>props.loadingChannels],()=>{
  if(props.loadingChannels||!context.value) return
  if(!ready.value) initializeChoice()
  else if(selection.value&&!selected.value) {
    selection.value=null
    preference.markStale()
    invalidate(true)
  }
})
onBeforeUnmount(()=>{ disposed=true; preference.dispose() })

function invalidate(reset=false) {
  if(draft.value) {
    draft.value=null
    emit('preview',null)
  }
  if(reset) {
    previous.value=null
    versions.value=[]
  }
  if(context.value) problem.value=null
  message.value=''
  stopped.value=false
}
function edit(value:string) {
  if(props.disabled||busy.value) return
  invalidate()
  emit('update:hypothesis',value)
}
function choose(next:ModelChoice) {
  if(busy.value||props.disabled||sameModelChoice(selection.value,next))return
  invalidate(true)
  selection.value=next
  preference.pick(next)
}
function press(e:KeyboardEvent) {
  if(e.key!=='Enter'||e.isComposing||e.keyCode===229||composing.value||e.shiftKey) return
  e.preventDefault()
  if(!e.repeat) void generate()
}
async function generate() {
  if (!canGenerate.value || !selection.value || !context.value) return
  const {provider,revision,model,effort,mode}=selection.value
  const choice=selection.value
  const payload={
    run_id:props.runId,layer:props.layer,hypothesis:prompt.value, prior:previous.value?.draft_id??'',
    model:{provider,revision,model,effort,mode},max_calls:1,confirm_calls:true,
  }
  invalidate()
  const token=newCommandId('plugin-design')
  query.value=token
  commandId=token
  emit('working',true)
  open.value=false
  try {
    const result=await command('hypotheses','generate',payload,token,id=>{
      if(query.value===token) commandId=id
    })
    if(disposed||query.value!==token||!sameModelChoice(choice,selection.value))return
    if(result?.ok===true&&result.status==='clarify'&&typeof result.answer==='string'&&result.answer.trim()) {
      message.value=result.answer
    } else if(result?.ok===true&&result.status==='ready'&&validPreview(result.preview,context.value)) {
      const current=result.preview
      draft.value=current
      previous.value=current
      versions.value=[current,...versions.value.filter(v=>v.plugin.id!==current.plugin.id)].slice(0,12)
      emit('preview',current)
    } else if(result?.status==='cancelled') stopped.value=true
    else throw {code:'INVALID_RESPONSE'}
  } catch(e) {
    if(query.value===token&&!disposed) {
      problem.value=e
      if((e as {code?:string})?.code==='HYPOTHESIS_INVALID_DRAFT') previous.value=null
    }
  } finally {
    if(query.value===token&&!disposed){
      query.value=''
      emit('working',false)
    }
  }
}
async function stop() {
  if(!query.value)return
  const target=commandId
  query.value=''
  stopped.value=true
  emit('working',false)
  try {
    await command('hypotheses','cancel',{run_id:props.runId,target},newCommandId('plugin-stop'))
  } catch(e) {
    if(stopped.value&&!disposed)problem.value=e
  }
}
</script>

<template>
  <section class="designer" data-hypothesis-designer>
    <div class="hypothesis-heading">
      <label for="design-hypothesis">{{t('研究假设','Research hypothesis')}}</label>
      <span>{{length}} / {{MAX_HYPOTHESIS_CHARS}}</span>
    </div>
    <div class="design-editor">
      <textarea id="design-hypothesis" :value="hypothesis" rows="3"
        :aria-label="t('研究假设','Research hypothesis')" :readonly="disabled||busy" :placeholder="t(...examples[layer])"
        @input="edit(($event.target as HTMLTextAreaElement).value)" @compositionstart="composing=true"
        @compositionend="composing=false" @keydown="press"/>
      <div class="design-toolbar">
        <ChatModelPicker :model-value="selection" :options="options" :open="open" :disabled="disabled||busy||loading||loadingChannels"
          @update:open="open=$event" @update:model-value="choose"/>
        <button v-if="busy" type="button" class="btn" data-design-stop @click="stop"><Square :size="14"/>{{t('停止','Stop')}}</button>
        <button v-else type="button" class="btn primary" data-design-generate :disabled="!canGenerate" @click="generate">
          <Sparkles :size="15"/>{{previous?t('修订插件','Revise plugin'):t('生成插件','Generate plugin')}}
        </button>
      </div>
    </div>
    <div class="design-note">
      <button type="button" class="textlink" :disabled="busy||disabled" @click="edit(t(...examples[layer]))">{{t('填入示例','Use example')}}</button>
      <span>{{t('每次设计调用模型 1 次，可能计费。确认启动后才登记和迭代。','One potentially billable call per design. Registration and trials require confirmation.')}}</span>
    </div>
    <ChatSendScope v-if="context&&selection&&selected" :choice="selection" :channel-name="selected.channelName"
        :message="prompt" :skill="context.skill" :layer="layer">
      <p>{{t('仅发送本轮假设、层级、可用字段或特征、所选模型与内置规则。修订时附上上一版受控设计。不会发送原始数据、源码或其他聊天。','This turn shares the hypothesis, layer, available fields or features, chosen model and built-in rules. Revisions include the preceding design. Raw data, code and other chats stay local.')}}</p>
      <pre v-if="previous">{{JSON.stringify(previous.spec,null,2)}}</pre>
    </ChatSendScope>
    <p v-if="loading||busy" role="status" class="design-note"><LoaderCircle class="spin" :size="15"/>{{busy?t('正在生成并校验插件…','Generating and validating…'):t('正在检查模型…','Checking available models…')}}</p>
    <p v-else-if="!context"><button class="textlink" type="button" @click="load">{{ t('重新加载','Reload') }}</button></p>
    <p v-else-if="!canPick" class="design-note" role="status">
      {{t('当前没有可用的设计模型。','No design model is available.')}}
      <button class="textlink" type="button" @click="emit('manual')">{{t('使用已有插件','Use an existing plugin')}}</button>
    </p>
    <p v-if="notice" class="negative" role="status">{{t(...notice)}}</p>
    <p v-if="saveError" class="negative" role="status">{{t(...saveError)}}</p>
    <p v-if="invalid" class="negative">{{t('请将假设写成单行，最多 500 个字符。','Use one line of up to 500 characters.')}}</p>
    <p v-if="problem" data-design-error class="negative" role="alert">{{designError(problem)}}</p>
    <p v-else-if="stopped" role="status">{{t('已停止并保留输入。已发出的调用仍可能计费。','Stopped. Your text is kept. A submitted request may still incur a charge.')}}</p>
    <p v-else-if="message" role="status" class="question"><CircleAlert :size="16"/>{{message}}</p>
    <div v-if="draft" data-design-preview class="design-preview">
      <header><strong><FlaskConical :size="17"/> {{title(draft)}}</strong><span><Check :size="14"/>{{t('已校验 · 待启动','Validated · draft')}}</span></header>
      <p>{{description(draft)}}</p>
      <div class="design-meta">
        <span>{{layer}} · {{metricLabel(draft.metric)}}</span>
        <span>{{candidateCount(draft.plugin,{})}} {{t('种组合','combinations')}}</span>
        <span v-for="(v,k) in draft.plugin.params" :key="k">{{ k }} = {{ v }}</span>
      </div>
      <details>
        <summary><code>{{draft.plugin.id}} · {{draft.plugin.version}}</code></summary>
        <p>{{t('输入摘要','Input digest')}} <code>{{draft.input_sha256}}</code></p>
        <p>Skill <code>{{draft.skill_sha256}}</code></p>
        <pre>{{JSON.stringify(draft.spec,null,2)}}</pre>
      </details>
    </div>
    <div v-else-if="previous" class="design-note">
      <History :size="15"/>{{ t('修订基于','Revising') }} <code>{{previous.plugin.id}}</code>
      <button type="button" class="textlink" :disabled="busy||disabled" @click="invalidate(true)">{{t('重新设计','Start over')}}</button>
    </div>
    <details v-if="versions.length>1" class="history">
      <summary>{{t('本次预览历史','Preview history')}} · {{versions.length}}</summary>
      <details v-for="v in versions" :key="v.plugin.id" :data-design-history="v.plugin.id">
        <summary>{{title(v)}} · {{metricLabel(v.metric)}} · <code>{{v.plugin.id}} · {{v.plugin.version}}</code></summary>
        <pre>{{JSON.stringify(v.spec,null,2)}}</pre>
      </details>
    </details>
  </section>
</template>

<style scoped>
.designer { display: grid; gap: 10px; grid-template-columns: minmax(0,1fr); min-width: 0; color: var(--soft); }
.hypothesis-heading, .design-toolbar, .design-preview header, .design-preview header strong, .design-preview header span,
.design-note, .question, .design-meta { display: flex; gap: 8px; align-items: center; flex-wrap: wrap }
.hypothesis-heading, .design-toolbar, .design-preview header { justify-content: space-between }
.hypothesis-heading label { font-size: 14px; color: var(--ink); font-weight: 560 }
.hypothesis-heading span, .design-note, .history { font-size: 12px; color: var(--muted); line-height: 1.65 }
.design-editor { border-radius: 12px; background: var(--surface); border: 1px solid var(--line); padding: 12px; }
.design-editor:focus-within { border-color: var(--accent) }
.design-editor textarea { display: block; color: var(--ink); margin: 0; padding: 2px 4px; width: 100%; min-height: 90px; line-height: 1.7; resize: vertical; font: inherit; box-shadow: none; outline: 0; background: transparent; border: none }
.design-toolbar { margin-top: 8px }
.design-toolbar .btn { margin-left:auto }
.design-toolbar :deep(.chat-model-picker) { max-width: min(100%, 340px) }
.designer .textlink { font-size: 12px }
.designer .negative { font-size: 13px; overflow-wrap: anywhere }
.design-preview, .question { padding: 14px; border-radius: 10px; border: 1px solid #235754; background: #0e242c; overflow-wrap: anywhere; font-size: 13px; line-height: 1.65 }
.design-preview { display: grid; gap: 8px; grid-template-columns: minmax(0,1fr) }
.design-preview strong { color: var(--ink); font-size: 15px }
.design-preview header span { color: var(--accent); font-size: 12px }
.design-meta span { border-radius: 5px; padding: 2px 7px; color: #bae5eb; background: #193641; font-size: 12px }
details summary { cursor: pointer; color: var(--muted); overflow-wrap: anywhere }
details p { margin-top: 6px; overflow-wrap: anywhere }
.history details { margin-top: 8px; padding: 8px; border-left: 2px solid var(--line); overflow-wrap: anywhere }
pre { max-height: 200px; overflow: auto; white-space: pre-wrap; margin-block: 6px }
</style>
