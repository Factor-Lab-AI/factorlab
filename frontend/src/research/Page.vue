<script setup lang="ts">
import { computed, inject, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { ArrowLeft, Copy, Plus, Sparkles } from 'lucide-vue-next'
import { command, get } from '../api'
import { t } from '../studio/i18n'
import GuideButton from '../studio/GuideButton.vue'
import { savedId, shortId } from '../team/team'
import type { JobConfig, JobDetail, JobStartPayload, JobSummary, Profile, StudioOptions, Template } from './types'
import { defaultConfig, newCommandId, normalizeConfig } from './logic'
import { defaultExploreDesign } from './wizard/design'
import { designError, type PluginDraft } from './hypothesis'
import { parseChannels } from './wizard/studio21'
import { researchComposeRoute } from '../layers/route'
import JobList from './JobList.vue'
import JobForm from './JobForm.vue'
import JobDetailView from './JobDetail.vue'

const route = useRoute()
const router = useRouter()
const queryClient = useQueryClient()

function q(value: unknown): string {
  const raw = Array.isArray(value) ? value[0] : value
  return raw === null || raw === undefined ? '' : String(raw).trim()
}

function errorText(error: unknown): string {
  if (!error) return ''
  if (error instanceof Error) return error.message || t('请求失败', 'Request failed')
  return String(error)
}

const runId = computed(() => q(route.query.id))
const cloneId = computed(() => q(route.query.clone))
const templateId = computed(() => q(route.query.template))
const newFlag = computed(() => {
  const value = q(route.query.new)
  return value !== '' && value !== '0' && value !== 'false'
})
const legacyFlag = computed(() => q(route.query.legacy) === '1')
const view = computed<'detail' | 'form' | 'list'>(() => {
  if (runId.value) return 'detail'
  if (newFlag.value || templateId.value) return 'form'
  return 'list'
})
const basePath = computed(() => route.path || '/research')
const stateFilter = computed(() => q(route.query.state))

const jobsQuery = useQuery({
  queryKey: ['jobs'],
  queryFn: () => get<JobSummary[]>('/api/studio/jobs'),
})
const templatesQuery = useQuery({
  queryKey: ['templates'],
  queryFn: () => get<Template[]>('/api/studio/templates'),
})
const profilesQuery = useQuery({
  queryKey: ['profiles'],
  queryFn: () => get<Profile[]>('/api/studio/profiles'),
})
const optionsQuery = useQuery({
  queryKey: ['options'],
  queryFn: () => get<StudioOptions>('/api/studio/options'),
})
const jobQuery = useQuery({
  queryKey: ['jobs', runId],
  queryFn: () => get<JobDetail>(`/api/studio/jobs/${encodeURIComponent(runId.value)}`),
  enabled: () => view.value === 'detail',
})
const cloneQuery = useQuery({
  queryKey: ['jobs', cloneId],
  queryFn: () => get<JobDetail>(`/api/studio/jobs/${encodeURIComponent(cloneId.value)}`),
  enabled: () => view.value === 'form' && !!cloneId.value && !templateId.value,
})

const jobs = computed<JobSummary[]>(() => jobsQuery.data.value ?? [])
const jobsLoading = computed(() => jobsQuery.isPending.value)
const jobsError = computed(() => (jobsQuery.isError.value ? errorText(jobsQuery.error.value) : ''))
const templates = computed<Template[]>(() => templatesQuery.data.value ?? [])
const templatesLoading = computed(() => templatesQuery.isPending.value)
const templatesError = computed(() =>
  templatesQuery.isError.value ? errorText(templatesQuery.error.value) : '',
)
const profilesOrNull = computed<Profile[] | null>(() =>
  profilesQuery.isError.value ? null : profilesQuery.data.value ?? null,
)
const profilesError = computed(() =>
  profilesQuery.isError.value ? errorText(profilesQuery.error.value) : '',
)
const options = computed<StudioOptions | null>(() => optionsQuery.data.value ?? null)
const optionsError = computed(() =>
  optionsQuery.isError.value ? errorText(optionsQuery.error.value) : '',
)

const job = computed<JobDetail | null>(() => jobQuery.data.value ?? null)
const agentRevision = inject('agentRevision', ref(0))
const retryChannels = useQuery({
  queryKey: ['channels', 'retry', runId, agentRevision],
  enabled: () => view.value === 'detail' && job.value?.state === 'waiting' &&
    !!job.value?.model_calls?.length,
  queryFn: async () => parseChannels(await get('/api/studio/channels')),
})
const jobLoading = computed(() => jobQuery.isPending.value)
const jobError = computed(() => (jobQuery.isError.value ? errorText(jobQuery.error.value) : ''))

const templateFound = computed<Template | null>(() =>
  templateId.value ? templates.value.find((item) => item.id === templateId.value) ?? null : null,
)
const templateMissing = computed(
  () => !!templateId.value && templatesQuery.data.value !== undefined && !templateFound.value,
)
const formKey = computed(() =>
  templateId.value
    ? `template:${templateId.value}`
    : cloneId.value
      ? `clone:${cloneId.value}`
      : legacyFlag.value
        ? 'legacy'
        : 'new',
)
const formLoadError = computed(() => {
  if (templateId.value) {
    return templatesQuery.data.value === undefined && templatesQuery.isError.value
      ? errorText(templatesQuery.error.value)
      : ''
  }
  if (cloneId.value) {
    return cloneQuery.data.value === undefined && cloneQuery.isError.value
      ? errorText(cloneQuery.error.value)
      : ''
  }
  return ''
})
const cloneJob = computed<JobDetail | null>(() => cloneQuery.data.value ?? null)
const formLoading = computed(() => {
  if (templateId.value) return templatesQuery.data.value === undefined && !formLoadError.value
  if (cloneId.value) return cloneQuery.data.value === undefined && !formLoadError.value
  return false
})
const formSource = computed<'new' | 'template' | 'clone'>(() =>
  templateId.value ? 'template' : cloneId.value ? 'clone' : 'new',
)
const formInitial = computed<JobConfig | null>(() => {
  if (templateId.value) {
    if (templateFound.value) return normalizeConfig(templateFound.value.config, templateFound.value.name)
    return null
  }
  if (cloneId.value) {
    const source = cloneJob.value
    return source ? normalizeConfig({...source.config, name: `${source.name || source.run_id}${t(' 副本', ' copy')}`}) : null
  }
  if (legacyFlag.value) return defaultConfig()
  return { ...defaultConfig(), design: defaultExploreDesign() }
})

const pageTitle = computed(() => {
  if (view.value === 'detail') return job.value?.name || t('研究详情', 'Research detail')
  if (view.value === 'form') {
    return templateId.value
      ? t('套用模板', 'Apply template')
      : cloneId.value
        ? t('克隆研究', 'Clone research')
        : t('新建 RSI 研究', 'New RSI research')
  }
  return t('RSI 研究', 'RSI Research')
})
const pageSubtitle = computed(() => {
  if (view.value === 'detail') return t('进度、试验指标与手动交接；状态随事件自动刷新。', 'Review progress, trial metrics and handoffs as the study runs.')
  if (view.value === 'form') {
    if (formSource.value === 'new' && !legacyFlag.value && options.value?.hypothesis_generation) {
      return t('从研究假设生成插件，或用已有插件配置研究。启动后配置固定。', 'Design a plugin from a hypothesis or use an existing plugin. Starting a study locks its settings.')
    }
    return t('启动后配置固定。可把当前配置存为模板复用。', 'Starting a study locks its settings. Save a template to reuse them.')
  }
  return t('管理 L2 / L3 / L4 的 RSI 研究任务：查看进度与指标、处理手动交接、套用模板。', 'Track L2–L4 studies, review handoffs and reuse templates.')
})

const pendingKey = ref<string | null>(null)
const pageError = ref<unknown>('')
const formError = ref<unknown>('')
const savedTemplate = ref<{ name: string; id: string } | null>(null)
const formNotice = computed(() =>
  savedTemplate.value
    ? t(
        `模板「${savedTemplate.value.name}」已保存（版本 ${shortId(savedTemplate.value.id)}）`,
        `Template "${savedTemplate.value.name}" saved (version ${shortId(savedTemplate.value.id)})`,
      )
    : '',
)

// A late command may refresh the shared list, never another form (even at the same URL).
let pageVersion = 0
onUnmounted(() => { pageVersion++ })
watch([runId, templateId, cloneId, newFlag, legacyFlag], () => {
  pageVersion++
  pageError.value = ''
  formError.value = ''
  savedTemplate.value = null
})

function navigate(query: Record<string, string>) {
  void router.push({ path: basePath.value, query })
}
function goList() {
  navigate({})
}
function clearStateFilter() {
  navigate({})
}
function goNew() {
  navigate({ new: '1' })
}
function goDetail(id: string) {
  navigate({ id })
}
function goClone(id: string) {
  if (!id) return
  navigate({ new: '1', clone: id })
}
function goComposeNew() {
  void router.push(researchComposeRoute())
}
function goComposeEdit(id: string, layer: string) {
  if (layer !== 'L2' && layer !== 'L3' && layer !== 'L4') return
  void router.push(researchComposeRoute(id, layer))
}
function applyTemplate(id: string) {
  navigate({ new: '1', template: id })
}

async function run(key: string, work: () => Promise<void>) {
  if (pendingKey.value) return
  const origin = pageVersion
  pendingKey.value = key
  pageError.value = ''
  try {
    await work()
  } catch (error) {
    if (origin === pageVersion) pageError.value = error
  } finally {
    pendingKey.value = null
  }
}

function onJobAction(payload: {
  run_id: string
  action: 'pause' | 'resume' | 'stop'
  expected_revision: number
}) {
  void run(`job:${payload.run_id}`, async () => {
    await command(
      'jobs',
      payload.action,
      { run_id: payload.run_id, expected_revision: payload.expected_revision },
      newCommandId(`jobs-${payload.action}`),
    )
    await queryClient.invalidateQueries({ queryKey: ['jobs'] })
  })
}

function onReply(payload: { run_id: string; handoff_id: string; proposal: Record<string, unknown> }) {
  void run(`reply:${payload.run_id}`, async () => {
    await command('jobs', 'reply', payload, newCommandId('jobs-reply'))
    await queryClient.invalidateQueries({ queryKey: ['jobs'] })
  })
}

function onModelRetry(payload: {
  run_id: string
  handoff_id: string
  expected_revision: number
  profile_id: string
  previous_id: string
}) {
  void run(`models:${payload.run_id}`, async () => {
    const receipt = await command<Record<string, unknown>>(
      'models',
      'retry',
      payload,
      newCommandId('models-retry'),
    )
    if (receipt && receipt.ok !== false) {
      await queryClient.invalidateQueries({ queryKey: ['jobs'] })
    }
  })
}

async function onStart(payload: JobStartPayload, draft?: PluginDraft) {
  if (pendingKey.value) return
  const origin = pageVersion
  pendingKey.value = 'start'
  formError.value = ''
  savedTemplate.value = null
  try {
    const result = draft
      ? await command('hypotheses','start',{
          run_id:options.value?.run_id, draft_id:draft.draft_id, digest:draft.digest,
          confirm:true, config:payload,
        },newCommandId('plugin-start'))
      : await command('jobs','start',payload,newCommandId('jobs-start'))
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['jobs'] }),
      ...(draft ? [queryClient.invalidateQueries({queryKey:['options']})] : []),
    ])
    if (origin !== pageVersion) return
    const created = result && typeof result === 'object' ? result.run_id : undefined
    if (typeof created === 'string' && created.trim() !== '') navigate({ id: created })
    else goList()
  } catch (error) {
    if (origin === pageVersion) formError.value = draft ? designError(error) : error
  } finally {
    pendingKey.value = null
  }
}

async function onSaveTemplate(payload: { name: string; config: JobConfig }) {
  if (pendingKey.value) return
  const origin = pageVersion
  pendingKey.value = 'template'
  formError.value = ''
  savedTemplate.value = null
  try {
    const id = savedId(await command('templates', 'save', payload, newCommandId('templates-save')))
    await queryClient.invalidateQueries({ queryKey: ['templates'] })
    if (origin === pageVersion) {
      savedTemplate.value = { name: payload.name, id }
    }
  } catch (error) {
    if (origin === pageVersion) formError.value = error
  } finally {
    pendingKey.value = null
  }
}

function retryJobs() {
  void jobsQuery.refetch()
}
function retryTemplates() {
  void templatesQuery.refetch()
}
function retryJob() {
  void jobQuery.refetch()
}
function retryFormSource() {
  if (templateId.value) void templatesQuery.refetch()
  else if (cloneId.value) void cloneQuery.refetch()
}
</script>

<template>
  <div class="research-page stack">
    <header class="page-head">
      <div class="head-copy">
        <div class="eyebrow">FactorLab Studio · {{ t('研究', 'Research') }}</div>
        <h1>{{ pageTitle }}</h1>
        <p class="muted page-sub">{{ pageSubtitle }}</p>
      </div>
      <div class="row head-actions">
        <GuideButton v-if="view === 'list'" topic="research" />
        <GuideButton v-else-if="view === 'detail'" topic="handoff" />
        <template v-if="view === 'detail'">
          <button type="button" class="btn" @click="goList">
            <ArrowLeft :size="15" /> {{ t('返回列表', 'Back to list') }}
          </button>
          <button type="button" class="btn" :disabled="!job" @click="goComposeEdit(runId, job?.layer ?? '')">
            <Sparkles :size="14" /> {{ t('AI 修改', 'AI edit') }}
          </button>
          <button type="button" class="btn" :disabled="!job" @click="goClone(runId)">
            <Copy :size="14" /> {{ t('克隆', 'Clone') }}
          </button>
        </template>
        <button v-else-if="view === 'form'" type="button" class="btn" @click="goList">
          <ArrowLeft :size="15" /> {{ t('返回列表', 'Back to list') }}
        </button>
        <template v-else>
          <button type="button" class="btn" @click="goComposeNew">
            <Sparkles :size="15" /> {{ t('AI 新建研究', 'AI new research') }}
          </button>
          <button type="button" class="btn primary" @click="goNew">
            <Plus :size="16" /> {{ t('新建 RSI 研究', 'New RSI research') }}
          </button>
        </template>
      </div>
    </header>

    <div v-if="view === 'list' && pageError" class="banner error page-error" role="alert">
      <span>{{ errorText(pageError) }}</span>
      <button type="button" class="btn btn-sm" @click="pageError = ''">{{ t('关闭', 'Close') }}</button>
    </div>

    <JobList
      v-if="view === 'list'"
      :jobs="jobs"
      :jobs-loading="jobsLoading"
      :jobs-error="jobsError"
      :templates="templates"
      :templates-loading="templatesLoading"
      :templates-error="templatesError"
      :pending-key="pendingKey"
      :state-filter="stateFilter"
      @open="goDetail"
      @clear-state="clearStateFilter"
      @clone="goClone"
      @create="goNew"
      @action="onJobAction"
      @apply-template="applyTemplate"
      @retry-jobs="retryJobs"
      @retry-templates="retryTemplates"
    />

    <template v-else-if="view === 'form'">
      <div v-if="formLoadError" class="banner error" role="alert">
        <span>{{ formLoadError }}</span>
        <span class="row">
          <button type="button" class="btn btn-sm" @click="retryFormSource">{{ t('重试', 'Retry') }}</button>
          <button type="button" class="btn btn-sm" @click="goList">{{ t('返回列表', 'Back to list') }}</button>
        </span>
      </div>
      <div v-else-if="templateMissing && !templatesQuery.isFetching.value" class="panel" role="alert">{{ t('找不到这个模板版本，请返回列表重新选择。', 'This template version was not found. Return to the list and choose again.') }}<button class="btn" @click="goList">{{ t('返回列表', 'Back to list') }}</button></div>
      <div v-else-if="formLoading || !formInitial" class="panel empty">{{ t('正在加载配置…', 'Loading configuration…') }}</div>
      <template v-else>

        <p v-if="profilesError" class="banner notice" role="status">
          {{ t('模型配置加载失败：', 'Failed to load model profiles: ') }}{{ profilesError }}{{ t('。可使用脚本或人工交接。', '. Scripts or manual handoff remain available.') }}
          <button type="button" class="textlink" @click="profilesQuery.refetch()">{{ t('重试', 'Retry') }}</button>
        </p>
        <JobForm
          :key="formKey"
          :initial="formInitial"
          :profiles="profilesOrNull"
          :options="options"
          :options-error="optionsError"
          :start-busy="pendingKey === 'start'"
          :template-busy="pendingKey === 'template'"
          :error="errorText(formError)"
          :notice="formNotice"
          :source="formSource"
          @submit="onStart"
          @submit-design="onStart"
          @save-template="onSaveTemplate"
          @refresh-profiles="profilesQuery.refetch()"
          @cancel="goList"
        />
      </template>
    </template>

    <JobDetailView
      v-else
      :job="job"
      :channels="retryChannels.isFetching.value || retryChannels.isError.value ? null : retryChannels.data.value"
      :profiles="profilesOrNull"
      :loading="jobLoading"
      :error="jobError"
      :action-error="errorText(pageError)"
      :pending-key="pendingKey"
      @action="onJobAction"
      @reply="onReply"
      @retry-model="onModelRetry"
      @retry="retryJob"
    />
  </div>
</template>

<style scoped>
.research-page {
  max-width: 1120px;
  margin: 0 auto;
  padding: 4px 0 28px;
  gap: 14px;
  color: var(--ink);
}
.page-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px 18px;
  flex-wrap: wrap;
  padding: 4px 0 2px;
}
.head-copy {
  min-width: 0;
}
.page-head h1 {
  font-size: 24px;
  font-weight: 700;
  letter-spacing: -0.025em;
  line-height: 1.25;
  margin: 2px 0 3px;
  color: var(--ink);
  overflow-wrap: anywhere;
}
.eyebrow {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--accent);
}
.page-sub {
  margin: 0;
  font-size: 13px;
  max-width: 62ch;
  color: var(--muted);
}
.head-actions {
  gap: 8px;
}
.head-actions .btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: var(--surface-alt);
  font-size: 13px;
  line-height: 1.5;
  margin: 0;
}
.banner.error {
  border-color: color-mix(in srgb, var(--red) 35%, var(--line));
  background: color-mix(in srgb, var(--red) 8%, var(--surface));
  color: var(--red);
}
.banner.notice {
  background: var(--surface-alt);
  color: var(--muted);
}
.empty {
  padding: 26px 12px;
  text-align: center;
  color: var(--muted);
  font-size: 13px;
}
@media (max-width: 620px) {
  .research-page {
    padding-bottom: 20px;
    gap: 10px;
  }
  .page-head h1 {
    font-size: 21px;
  }
  .page-head {
    align-items: flex-start;
  }
}
</style>
