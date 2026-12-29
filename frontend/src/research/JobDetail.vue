<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { Pause, Play, RefreshCw, Send, Square } from 'lucide-vue-next'
import { get } from '../api'
import { t } from '../studio/i18n'
import { channelIssueLabel, handoffNotices, modelLabel, effortLabel, profileLabel as profileDisplayName } from '../studio/profile-text'
import { profileAgentIssue } from '../team/agent-logic'
import { isAgentDefaultModel } from '../team/agent-display'
import { registrationIssue } from '../team/team'
import type { ChannelInfo } from './wizard/studio21'
import type { JobDetail, Profile } from './types'
import {
  canPause,
  canResume,
  canStop,
  configSummary,
  formatDateTime,
  formatScore,
  needsHandoff,
  parseJsonObject,
  progressPercent,
  trialLimit,
  trialOrder,
  stateLabel,
  stateTone,
} from './logic'
import {
  callStateLabel,
  explainReason,
  formatCostUsd,
  formatElapsedMs,
  isAutoProfile,
  lastRetryableCall,
  parseModelCalls,
  profileDisplay,
  shortId,
} from './wizard/studio21'
import { buildManualProposal, effectiveLimit, MAX_NOTE_CHARS, proposalFields, unicodeLength } from './wizard/design'
import {
  ROLE_ORDER,
  designOf,
  modeLabel,
  roleLabel,
  rolesSummary,
  stageRows,
} from './outcome/model'
import ScoreChart from './ScoreChart.vue'
import StagesPanel from './outcome/StagesPanel.vue'

const props = defineProps<{
  job: JobDetail | null
  channels?: ChannelInfo[] | null
  profiles?: Profile[] | null
  loading: boolean
  error: string | null
  actionError: string | null
  pendingKey: string | null
}>()

const emit = defineEmits<{
  (e: 'action', payload: { run_id: string; action: 'pause' | 'resume' | 'stop'; expected_revision: number }): void
  (e: 'reply', payload: { run_id: string; handoff_id: string; proposal: Record<string, unknown> }): void
  (e: 'retry'): void
  (e: 'retry-model', payload: {
    run_id: string
    handoff_id: string
    expected_revision: number
    profile_id: string
    previous_id: string
  }): void
}>()

const confirmStop = ref<{ run_id: string; revision: number } | null>(null)
const confirmingStop = computed(() => {
  const target = confirmStop.value
  const job = props.job
  return !!job && !!target && target.run_id === job.run_id && target.revision === job.revision
})
const proposalText = ref('{}')
const replyError = ref('')
const proposalValues = reactive<Record<string, string>>({})

const design = computed(() => designOf(props.job))
const v2 = computed(() => design.value !== null)

function resetProposalValues() {
  for (const key of Object.keys(proposalValues)) delete proposalValues[key]
  const fields = proposalFields(props.job?.handoff?.context)
  for (const field of fields ?? []) proposalValues[field.key] = ''
}

watch(
  () => props.job?.run_id,
  () => {
    confirmStop.value = null
    proposalText.value = '{}'
    replyError.value = ''
    resetProposalValues()
  },
)
watch(
  () => props.job?.revision,
  () => {
    confirmStop.value = null
  },
)
watch(
  () => props.job?.handoff?.handoff_id,
  () => {
    proposalText.value = '{}'
    replyError.value = ''
    resetProposalValues()
  },
  { immediate: true },
)

const ranked = ref(false)
const selected = ref<number | null>(null)
const trialRows = computed(() => trialOrder(props.job?.trials ?? [], ranked.value))
watch(() => props.job?.run_id, () => { selected.value = null })
const failedCount = computed(() => (props.job?.trials ?? []).filter((trial) => !!trial.error).length)
const planned = computed(() => trialLimit(props.job?.config))
const percent = computed(() => progressPercent(props.job?.completed ?? 0, planned.value))
const waiting = computed(() => props.job?.state === 'waiting')
const manualRequired = computed(() => props.job?.bridge_status === 'manual_required')
const modelRequested = computed(() => props.job?.bridge_status === 'requested')
const handoffReady = computed(() =>
  !!props.job && needsHandoff(props.job.state, props.job.handoff) && !modelRequested.value && !retryPending.value,
)
const handoffRole = computed(() => {
  const raw = props.job?.handoff?.context?.role
  return typeof raw === 'string' && raw.trim() !== '' ? roleLabel(raw) : ''
})
const handoffRoleKey = computed(() => {
  const raw = props.job?.handoff?.context?.role
  return typeof raw === 'string' ? raw.trim().toLowerCase() : ''
})
const notePrivacyHint = computed(
  () => handoffRoleKey.value === 'lead' || handoffRoleKey.value === 'analyst',
)
const profileLabel = computed(() => {
  if (design.value) {
    return `v2 · ${modeLabel(design.value.mode)} · ${rolesSummary(design.value.roles)}`
  }
  const id = props.job?.config?.profile_id
  return id
    ? t(`分析配置 ${shortId(id)}`, `Analysis profile ${shortId(id)}`)
    : t('按项目参数搜索', 'Search project parameters')
})
const statusHint = computed(() => {
  if (props.job?.state === 'waiting') {
    if (modelRequested.value) return t(`${handoffRole.value}正在调用模型`, `${handoffRole.value} is calling the model`)
    return handoffRole.value
      ? t(`等待${handoffRole.value}人工交接`, `Waiting for ${handoffRole.value} manual handoff`)
      : t('等待手工交接回复', 'Waiting for a manual handoff reply')
  }
  return t('进度随事件自动刷新', 'Progress refreshes with events')
})
const configJson = computed(() => pretty(props.job?.config ?? {}))
const handoffJson = computed(() => pretty(props.job?.handoff?.context ?? {}))
const stages = computed(() => props.job?.stages)
const stageList = computed(() => stageRows(stages.value))
const showStages = computed(() => v2.value || stageList.value.length > 0)
const modelCalls = computed(() => parseModelCalls(props.job?.model_calls))
const modelProfiles = computed<Profile[]>(() => {
  const raw = props.job?.model_profiles
  if (!Array.isArray(raw)) return []
  return raw.filter(
    (item): item is Profile =>
      !!item && typeof (item as Profile).id === 'string' && (item as Profile).id.trim() !== '',
  )
})
const fetchedProfiles = ref<Profile[]>([])
const profilesLoaded = ref(false)
const profilesFetchError = ref('')
const hasProfilesProp = computed(() => props.profiles !== undefined)
const effectiveProfiles = computed<Profile[]>(() => {
  const merged: Profile[] = []
  const seen = new Set<string>()
  const candidates = [
    ...(Array.isArray(props.profiles) ? props.profiles : []),
    ...fetchedProfiles.value,
    ...modelProfiles.value,
  ]
  for (const item of candidates) {
    const id = item && typeof item.id === 'string' ? item.id.trim() : ''
    if (id === '' || seen.has(id)) continue
    seen.add(id)
    merged.push(item)
  }
  return merged
})
const showModelPanel = computed(
  () => v2.value || modelProfiles.value.length > 0 || modelCalls.value.length > 0,
)
const unknownCosts = computed(() => modelCalls.value.filter(call => call.cost_usd === null).length)
const totalCost = computed<number | null>(() => {
  let found = false
  let total = 0
  for (const call of modelCalls.value) {
    if (typeof call.cost_usd === 'number' && Number.isFinite(call.cost_usd) && call.cost_usd >= 0) {
      total += call.cost_usd
      found = true
    }
  }
  return found ? total : null
})
const snapshotRoles = computed(() => {
  const current = design.value
  if (!current) return []
  return ROLE_ORDER.map((key) => {
    const label = roleLabel(key)
    const value = typeof current.roles?.[key] === 'string' ? current.roles[key].trim() : ''
    if (value === '') return { key, label, source: t('脚本（不调用模型）', 'Script (no model call)') }
    if (value === 'manual') return { key, label, source: t('人工交接', 'Manual handoff') }
    const profile = effectiveProfiles.value.find((item) => item.id === value)
    if (!profile) {
      return {
        key,
        label,
        source: t(`配置 ${shortId(value)}（启动快照缺失）`, `Profile ${shortId(value)} (missing from start snapshot)`),
      }
    }
    return { key, label, source: profileDisplay(profile, null).summary }
  })
})
const roleLimitsText = computed(() => {
  const limits = design.value?.role_limits ?? {}
  return ROLE_ORDER.filter((key) => typeof limits[key] === 'number')
    .map((key) => `${roleLabel(key)} ${effectiveLimit(design.value?.max_calls, limits[key])} ${t('次', 'calls')}`)
    .join(t('，', ', '))
})
const structuredFields = computed(() => proposalFields(props.job?.handoff?.context))
const isStructured = computed(() => structuredFields.value !== null)

const currentHandoffId = computed(() => {
  const raw = props.job?.handoff?.handoff_id
  return typeof raw === 'string' ? raw.trim() : ''
})
const lastFailedCall = computed(() =>
  lastRetryableCall(props.job?.model_calls, currentHandoffId.value),
)
const retryRequested = computed(() => modelRequested.value && !!lastFailedCall.value)
const retryPending = computed(
  () => !!props.job && props.pendingKey === 'models:' + props.job.run_id,
)
const canRetry = computed(
  () =>
    waiting.value && manualRequired.value &&
    !!currentHandoffId.value &&
    !!lastFailedCall.value &&
    modelCalls.value.filter(call => call.handoff_id === currentHandoffId.value).at(-1)?.id === lastFailedCall.value.id &&
    (!props.job?.bridge_reason || props.job.bridge_reason === 'AGENT_DISABLED'),
)
const availableProfiles = computed<Profile[]>(() => {
  if (Array.isArray(props.profiles)) return props.profiles
  if (fetchedProfiles.value.length) return fetchedProfiles.value
  return modelProfiles.value
})
function channelForProfile(profile: Profile): ChannelInfo | undefined {
  if (!Array.isArray(props.channels)) return undefined
  return props.channels.find(
    (item) => item && item.provider === profile.provider && item.mode === 'cli' && item.agent,
  )
}

function unavailable(profile: Profile): string {
  if (profile.mode !== 'cli') return ''
  if (profile.revision && props.channels === null) return t('暂时无法核对智能体，请刷新后重试', 'Cannot verify the agent right now; refresh and try again')
  if (Array.isArray(props.channels) && !channelForProfile(profile)) return t('通道未登记', 'Channel not registered')
  return channelIssueLabel(profileAgentIssue(profile, props.channels) || registrationIssue(profile, props.channels))
}

function callIssue(call: { mode?: string; provider?: string; model?: string; effort?: string } | null): string {
  if (!call || String(call.mode ?? '').trim() !== 'cli') return ''
  if (Array.isArray(props.channels)) {
    const provider = String(call.provider ?? '').trim()
    const found = props.channels.find(
      (item) => item && item.provider === provider && item.mode === 'cli' && item.agent,
    )
    if (!found) return t('通道未登记', 'Channel not registered')
  }
  return channelIssueLabel(profileAgentIssue(call, props.channels) || registrationIssue(call as never, props.channels))
}
const autoProfiles = computed(() =>
  availableProfiles.value.filter((item) => isAutoProfile(item) && !unavailable(item)),
)
const originalProfileId = computed(() => lastFailedCall.value?.profile_id ?? '')
const originalIssue = computed(() => {
  const profile = effectiveProfiles.value.find(item => item.id === originalProfileId.value)
  return profile ? unavailable(profile) : callIssue(lastFailedCall.value)
})
const originalDisplay = computed(() => {
  const call = lastFailedCall.value
  return call ? profileDisplay({ ...call, id: call.profile_id }) : null
})
const otherCandidates = computed(() =>
  autoProfiles.value.filter((item) => item.id !== originalProfileId.value),
)
const retryChoice = ref<'original' | 'other' | 'manual' | null>(null)
const otherProfileId = ref('')
const manualHint = ref(false)
const chosenProfileId = computed(() =>
  retryChoice.value === 'original'
    ? originalProfileId.value
    : retryChoice.value === 'other'
      ? otherProfileId.value
      : '',
)
const chosenProfile = computed(
  () => effectiveProfiles.value.find((item) => item.id === chosenProfileId.value) ?? null,
)
const chosenDisplay = computed(() =>
  chosenProfile.value ? profileDisplay(chosenProfile.value, null) : null,
)
const retryTargetIssue = computed(() => {
  if (retryChoice.value === 'original') return originalIssue.value
  if (retryChoice.value === 'other') {
    const profile = chosenProfile.value
    return profile ? unavailable(profile) : t('未找到重试配置', 'Retry profile not found')
  }
  return ''
})
const retryNotices = computed(() => {
  if (retryChoice.value !== 'original' && retryChoice.value !== 'other') return []
  const target = chosenProfile.value ?? (retryChoice.value === 'original' ? lastFailedCall.value : null)
  if (!target) return []
  return handoffNotices([target], props.channels ?? null)
})

async function loadFallbackProfiles() {
  if (hasProfilesProp.value || profilesLoaded.value || !canRetry.value) return
  profilesLoaded.value = true
  try {
    const raw = await get<unknown>('/api/studio/profiles')
    if (Array.isArray(raw)) {
      fetchedProfiles.value = raw.filter(
        (item): item is Profile =>
          !!item &&
          typeof (item as Profile).id === 'string' &&
          (item as Profile).id.trim() !== '',
      )
    }
  } catch (error) {
    profilesFetchError.value =
      t('读取模型配置失败：', 'Failed to load model profiles: ') + (error instanceof Error ? error.message : String(error))
  }
}

watch(
  [
    () => props.job?.run_id,
    () => props.job?.revision,
    () => props.job?.handoff?.handoff_id,
    () => props.job?.bridge_status,
    () => props.channels,
    () => lastFailedCall.value?.id,
    canRetry,
  ],
  () => {
    retryChoice.value = null
    manualHint.value = false
    void loadFallbackProfiles()
  },
  { immediate: true },
)

watch(
  otherCandidates,
  (list) => {
    if (retryChoice.value === 'other' && !list.some((item) => item.id === otherProfileId.value)) {
      cancelRetry()
    }
  },
  { immediate: true },
)

watch(retryTargetIssue, (issue) => {
  if (issue && (retryChoice.value === 'original' || retryChoice.value === 'other')) {
    cancelRetry()
  }
})

function startOriginalRetry() {
  if (!canRetry.value || retryPending.value || !originalProfileId.value || originalIssue.value) return
  retryChoice.value = 'original'
  manualHint.value = false
}

function startOtherRetry() {
  if (!canRetry.value || retryPending.value) return
  const candidates = otherCandidates.value
  if (!candidates.length) return
  if (!candidates.some((item) => item.id === otherProfileId.value)) {
    otherProfileId.value = candidates[0].id
  }
  retryChoice.value = 'other'
  manualHint.value = false
}

function cancelRetry() {
  retryChoice.value = null
}

function confirmRetry() {
  const job = props.job
  const failed = lastFailedCall.value
  if (!job || !failed || !canRetry.value || props.pendingKey) return
  const profileId =
    retryChoice.value === 'original'
      ? failed.profile_id
      : retryChoice.value === 'other'
        ? otherProfileId.value
        : ''
  if (!profileId) return
  if (retryChoice.value === 'original' && originalIssue.value) return
  if (retryChoice.value === 'other' && !otherCandidates.value.some(p => p.id === profileId)) return
  if (retryTargetIssue.value) return
  retryChoice.value = null
  emit('retry-model', {
    run_id: job.run_id,
    handoff_id: currentHandoffId.value,
    expected_revision: job.revision,
    profile_id: profileId,
    previous_id: failed.id,
  })
}

function startManual() {
  retryChoice.value = 'manual'
  manualHint.value = true
  if (typeof document === 'undefined') return
  const target = document.querySelector('.handoff textarea, .handoff input, .handoff select') as HTMLElement | null
  target?.scrollIntoView?.()
  target?.focus?.()
}

function callTone(state: string): string {
  if (state === 'success') return 'ok'
  if (state === 'failed') return 'bad'
  if (state === 'interrupted') return 'wait'
  if (state === 'running') return 'info'
  return 'neutral'
}

function profileNameOf(profileId: string): string {
  const profile = effectiveProfiles.value.find((item) => item.id === profileId)
  return profileDisplayName(profile ? profile.name || profile.id : profileId) || profileId
}

function displayModel(model: unknown, fallback = '—'): string {
  const text = typeof model === 'string' ? model.trim() : ''
  return text === '' ? fallback : modelLabel(text)
}

function displayEffort(model: unknown, effort: unknown): string {
  if (isAgentDefaultModel(model)) return effortLabel(model, effort)
  const text = typeof effort === 'string' ? effort.trim() : ''
  return text === '' ? t('默认', 'Default') : text
}

function displayProfileName(profile: Profile): string {
  return profileDisplayName(profile.name || profile.id) || profile.id
}

function pretty(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return String(value)
  }
}

function act(action: 'pause' | 'resume' | 'stop') {
  const job = props.job
  if (!job || props.pendingKey) return
  if (action === 'stop') {
    if (!confirmingStop.value) {
      if (!canStop(job.state)) return
      confirmStop.value = { run_id: job.run_id, revision: job.revision }
      return
    }
    const target = confirmStop.value
    if (!target || target.run_id !== job.run_id || target.revision !== job.revision) return
    confirmStop.value = null
    emit('action', { run_id: job.run_id, action: 'stop', expected_revision: target.revision })
    return
  }
  confirmStop.value = null
  emit('action', { run_id: job.run_id, action, expected_revision: job.revision })
}

function submitReply() {
  const job = props.job
  if (!job || !job.handoff || !handoffReady.value || props.pendingKey) return
  if (isStructured.value) {
    const result = buildManualProposal(job.handoff.context, proposalValues)
    if (!result.ok) {
      replyError.value = result.errors.join(t('；', '; '))
      return
    }
    replyError.value = ''
    emit('reply', {
      run_id: job.run_id,
      handoff_id: job.handoff.handoff_id,
      proposal: result.proposal,
    })
    return
  }
  const parsed = parseJsonObject(proposalText.value, t('提案 JSON', 'Proposal JSON'))
  if (!parsed.ok) {
    replyError.value = parsed.error
    return
  }
  replyError.value = ''
  emit('reply', { run_id: job.run_id, handoff_id: job.handoff.handoff_id, proposal: parsed.value })
}
</script>

<template>
  <div class="stack">
    <div v-if="error" class="banner error" role="alert">
      <span>{{ error }}</span>
      <button type="button" class="btn btn-sm" @click="emit('retry')">
        <RefreshCw :size="13" /> {{ t('重试', 'Retry') }}
      </button>
    </div>

    <div v-if="loading && !job" class="panel empty">{{ t('正在加载任务详情…', 'Loading research details…') }}</div>
    <div v-else-if="!job && !error" class="panel empty">{{ t('未找到该研究任务。', 'Research not found.') }}</div>

    <template v-if="job">
      <div class="row detail-top">
        <div class="row detail-meta">
          <span class="pill st" :class="'st--' + stateTone(job.state)">{{ stateLabel(job.state) }}</span>
          <code class="run-id">{{ job.run_id }}</code>
          <span class="muted">· {{ job.layer }} · {{ t('创建于', 'Created') }} {{ formatDateTime(job.created_at) }}</span>
        </div>
        <div class="row detail-actions">
          <button
            v-if="canPause(job.state)"
            type="button"
            class="btn btn-sm"
            :disabled="pendingKey === 'job:' + job.run_id"
            @click="act('pause')"
          >
            <Pause :size="14" /> {{ t('暂停', 'Pause') }}
          </button>
          <button
            v-if="canResume(job.state)"
            type="button"
            class="btn btn-sm"
            :disabled="pendingKey === 'job:' + job.run_id"
            @click="act('resume')"
          >
            <Play :size="14" /> {{ t('继续', 'Resume') }}
          </button>
          <button
            v-if="canStop(job.state)"
            type="button"
            class="btn btn-sm btn-danger"
            :disabled="pendingKey === 'job:' + job.run_id"
            @click="act('stop')"
          >
            <Square :size="13" /> {{ t('停止', 'Stop') }}
          </button>
        </div>
      </div>

      <div v-if="actionError" class="banner error" role="alert">
        <span>{{ explainReason(actionError) }}</span>
      </div>

      <div v-if="confirmingStop" class="banner confirm" role="alertdialog" :aria-label="t('确认停止任务', 'Confirm stop')">
        <span>{{ t('停止后保留已有试验记录，任务不可恢复。确认停止？', 'Stopped runs keep existing trial records and cannot resume. Confirm stop?') }}</span>
        <span class="row">
          <button type="button" class="btn btn-sm" @click="confirmStop = null">{{ t('取消', 'Cancel') }}</button>
          <button
            type="button"
            class="btn btn-sm btn-danger"
            :disabled="pendingKey === 'job:' + job.run_id"
            @click="act('stop')"
          >
            {{ t('确认停止', 'Confirm stop') }}
          </button>
        </span>
      </div>

      <p class="muted meta-line">
        {{ configSummary(job.config) }} · {{ profileLabel }} · {{ t('修订', 'Revision') }} r{{ job.revision }}
      </p>
      <p v-if="job.reason" class="reason-note">{{ job.reason }}</p>

      <div class="cards">
        <div class="card">
          <span class="muted card-label">{{ t('已尝试 / 计划上限', 'Attempted / limit') }}</span>
          <b class="big">{{ job.completed }}<small class="big-sub"> / {{ planned }}</small></b>
          <div class="rail" role="progressbar" :aria-valuenow="Math.round(percent)" aria-valuemin="0" aria-valuemax="100">
            <i :style="{ width: percent + '%' }"></i>
          </div>
          <span class="muted hint">{{ t(`试验预算 ${job.config.budget} 次`, `Trial budget: ${job.config.budget}`) }}</span>
        </div>
        <div class="card">
          <span class="muted card-label">{{ t('最佳分数', 'Best score') }}</span>
          <b class="big">{{ formatScore(job.best_score) }}</b>
          <span class="muted hint">{{ t('越高越好', 'Higher is better') }}</span>
        </div>
        <div class="card">
          <span class="muted card-label">{{ t('试验记录', 'Trial records') }}</span>
          <b class="big">{{ job.trials.length }}</b>
          <span class="muted hint">{{ failedCount ? t(`${failedCount} 次失败`, `${failedCount} failed`) : t('暂无失败', 'No failures yet') }}</span>
        </div>
        <div class="card">
          <span class="muted card-label">{{ t('当前状态', 'Current state') }}</span>
          <b class="big big-state">{{ stateLabel(job.state) }}</b>
          <span class="muted hint">{{ statusHint }}</span>
        </div>
      </div>

      <section v-if="showModelPanel" class="panel model-panel">
        <div class="row section-head">
          <div>
            <div class="eyebrow">{{ t('模型', 'Model') }}</div>
            <h2>{{ t('模型快照与调用审计', 'Model snapshot & call audit') }}</h2>
          </div>
          <span class="muted">{{ t(`共 ${modelCalls.length} 次调用`, `${modelCalls.length} calls`) }}<template v-if="totalCost !== null"> · {{ t('已记录费用', 'recorded cost') }} {{ formatCostUsd(totalCost) }}</template><template v-if="unknownCosts"> · {{ t(`${unknownCosts} 次费用未知`, `${unknownCosts} unknown costs`) }}</template></span>
        </div>

        <p v-if="design" class="muted model-limits">
          {{ t(`调用总上限 ${design.max_calls} 次`, `Max total calls: ${design.max_calls}`) }}<template v-if="roleLimitsText"> · {{ t('角色上限：', 'Role limits: ') }}{{ roleLimitsText }}</template>
        </p>

        <div v-if="modelProfiles.length" class="snapshot-block">
          <h3 class="sub-title">{{ t('启动模型快照', 'Start model snapshot') }}</h3>
          <ul class="model-snapshot">
            <li v-for="profile in modelProfiles" :key="profile.id" class="snapshot-row">
              <strong>{{ displayProfileName(profile) }}</strong>
              <span class="snapshot-field">{{ t('渠道：', 'Channel: ') }}{{ profile.provider || '—' }}</span>
              <span class="snapshot-field">{{ t('模型：', 'Model: ') }}{{ displayModel(profile.model) }}</span>
              <span class="snapshot-field">{{ t('强度：', 'Effort: ') }}{{ displayEffort(profile.model, profile.effort) }}</span>
              <span class="snapshot-field snapshot-version" :title="profile.id">
                {{ t('版本：', 'Version: ') }}{{ shortId(profile.id) }}
              </span>
              <span class="snapshot-field">{{ t('方式：', 'Mode: ') }}{{ profile.mode || '—' }}</span>
              <span
                v-if="profile.revision"
                class="snapshot-field snapshot-revision"
                :title="profile.revision"
              >
                {{ t('通道版本：', 'Channel revision: ') }}{{ shortId(profile.revision) }}
              </span>
            </li>
          </ul>
        </div>

        <div v-if="snapshotRoles.length" class="snapshot-roles">
          <h3 class="sub-title">{{ t('当前角色与启动分工', 'Current roles and start assignment') }}</h3>
          <ul>
            <li v-for="row in snapshotRoles" :key="row.key" class="snapshot-role-row">
              <b>{{ row.label }}</b>
              <span>{{ row.source }}</span>
            </li>
          </ul>
        </div>

        <div class="calls-block">
          <h3 class="sub-title">{{ t('调用记录', 'Call history') }}</h3>
          <p v-if="!modelCalls.length" class="muted hint">{{ t('尚无模型调用记录。', 'No model calls recorded yet.') }}</p>
          <div v-else class="table-wrap">
            <table class="model-calls">
              <thead>
                <tr>
                  <th scope="col">{{ t('角色与配置', 'Role & profile') }}</th>
                  <th scope="col">{{ t('状态', 'State') }}</th>
                  <th scope="col">{{ t('渠道 / 模型 / 强度 / 方式', 'Channel / Model / Effort / Mode') }}</th>
                  <th scope="col">{{ t('开始时间', 'Started') }}</th>
                  <th scope="col">{{ t('耗时', 'Elapsed') }}</th>
                  <th scope="col">{{ t('调用费用', 'Cost') }}</th>
                  <th scope="col">{{ t('失败信息', 'Failure') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="call in modelCalls" :key="call.id" class="call-row">
                  <td :data-label="t('角色与配置', 'Role & profile')">
                    <div class="call-role">{{ roleLabel(call.role) }}</div>
                    <code v-if="call.profile_id" class="call-profile" :title="call.profile_id">
                      {{ profileNameOf(call.profile_id) }} · {{ shortId(call.profile_id) }}
                    </code>
                  </td>
                  <td :data-label="t('状态', 'State')">
                    <span class="pill st" :class="'st--' + callTone(call.state)">
                      {{ callStateLabel(call.state) }}
                    </span>
                    <code class="call-state-raw">{{ call.state }}</code>
                  </td>
                  <td :data-label="t('模型信息', 'Model details')" class="call-model-cell">
                    <span>{{ t('渠道：', 'Channel: ') }}{{ call.provider || '—' }}</span>
                    <span>{{ t('模型：', 'Model: ') }}{{ displayModel(call.model) }}</span>
                    <span>{{ t('强度：', 'Effort: ') }}{{ displayEffort(call.model, call.effort) }}</span>
                    <span>{{ t('方式：', 'Mode: ') }}{{ call.mode || '—' }}</span>
                  </td>
                  <td :data-label="t('开始时间', 'Started')">
                    <time :datetime="call.started_at">
                      {{ formatDateTime(call.started_at) || call.started_at || '—' }}
                    </time>
                  </td>
                  <td :data-label="t('耗时', 'Elapsed')" class="num">{{ formatElapsedMs(call.elapsed_ms) }}</td>
                  <td :data-label="t('调用费用', 'Cost')" class="num call-cost">{{ formatCostUsd(call.cost_usd) }}</td>
                  <td :data-label="t('失败信息', 'Failure')">
                    <span v-if="call.error" class="negative call-error">
                      {{ explainReason(call.error) }}
                    </span>
                    <span
                      v-else-if="call.state === 'failed' || call.state === 'interrupted'"
                      class="muted"
                    >
                      {{ t('未提供错误详情', 'No error details provided') }}
                    </span>
                    <span v-else class="muted">—</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div v-if="job.handoff && (retryRequested || canRetry)" class="model-retry">
          <h3 class="sub-title">{{ t('模型重试与人工处理', 'Model retry & manual handling') }}</h3>
          <div v-if="retryRequested" class="retry-requested" role="status">
            {{ t('重试已排队，正在重试…详情会在状态更新后自动刷新。', 'Retry queued and in progress… details refresh automatically as state updates.') }}
          </div>
          <template v-else-if="canRetry">
            <p v-if="lastFailedCall?.error" class="retry-last-error">
              {{ t('上次失败：', 'Last failure: ') }}{{ explainReason(lastFailedCall.error) }}
            </p>
            <p v-else-if="lastFailedCall" class="retry-last-error">
              {{ t(`上次调用${callStateLabel(lastFailedCall.state)}。`, `Last call ${callStateLabel(lastFailedCall.state)}.`) }}
            </p>
            <p v-if="originalIssue" class="negative hint">{{ t(`${originalIssue}，可换模型或转人工。`, `${originalIssue}; switch models or use manual handling.`) }}</p>
            <div class="row retry-actions">
              <button
                type="button"
                class="btn btn-sm"
                :disabled="retryPending || !!originalIssue"
                @click="startOriginalRetry"
              >
                {{ t('原配置重试', 'Retry original') }}
              </button>
              <button
                type="button"
                class="btn btn-sm"
                :disabled="retryPending || !otherCandidates.length"
                @click="startOtherRetry"
              >
                {{ t('换模型', 'Switch model') }}
              </button>
              <button type="button" class="btn btn-sm" :disabled="retryPending" @click="startManual">
                {{ t('转人工', 'Use manual') }}
              </button>
            </div>
            <p v-if="!otherCandidates.length && !originalIssue" class="muted hint">
              {{ t('没有其他可用自动模型配置，可原配置重试或转人工。', 'No other automatic model profile is available; retry the original or switch to manual handling.') }}
            </p>
            <p v-if="profilesFetchError" class="muted hint">{{ profilesFetchError }}</p>

            <div
              v-if="retryChoice === 'original' || retryChoice === 'other'"
              class="retry-confirm"
              role="alertdialog"
              :aria-label="t('确认重试', 'Confirm retry')"
            >
              <p class="retry-target">
                <template v-if="retryChoice === 'original'">
                  {{ t('将按原配置重试：', 'Retry with the original profile: ') }}
                  <span>{{ originalDisplay ? originalDisplay.summary : originalProfileId }}</span>
                </template>
                <template v-else>
                  <label class="field-label" for="retry-profile">{{ t('选择本次重试模型', 'Choose model for this retry') }}</label>
                  <select
                    id="retry-profile"
                    v-model="otherProfileId"
                    :disabled="retryPending || !otherCandidates.length"
                  >
                    <option v-for="item in otherCandidates" :key="item.id" :value="item.id">
                      {{ t(
                        `${profileDisplayName(item.name) || shortId(item.id)} · 渠道 ${item.provider || '未知'} · 模型 ${displayModel(item.model, '未知')} · 强度 ${displayEffort(item.model, item.effort)} · 版本 ${shortId(item.id)}`,
                        `${profileDisplayName(item.name) || shortId(item.id)} · Channel ${item.provider || 'Unknown'} · Model ${displayModel(item.model, 'Unknown')} · Effort ${displayEffort(item.model, item.effort)} · Version ${shortId(item.id)}`,
                      ) }}
                    </option>
                  </select>
                  <span v-if="chosenDisplay" class="retry-profile-summary">
                    {{ chosenDisplay.summary }}
                  </span>
                </template>
              </p>
              <p v-if="retryChoice === 'other'" class="retry-scope-note">
                {{ t('仅本次交接生效，不改变后续分工。', 'Applies to this handoff only; later assignments stay unchanged.') }}
              </p>
              <p v-for="notice in retryNotices" :key="notice" class="retry-adapter-notice">
                {{ notice }}
              </p>
              <p class="retry-cost-warning">
                {{ t(`上次调用费用：${formatCostUsd(lastFailedCall?.cost_usd ?? null)}。重试会再次实际调用模型，可能产生费用；请确认后再提交。`, `Last call cost: ${formatCostUsd(lastFailedCall?.cost_usd ?? null)}. Retrying calls the real model again and may incur charges; confirm before submitting.`) }}
              </p>
              <div class="row retry-confirm-actions">
                <button
                  type="button"
                  class="btn btn-sm primary"
                  :disabled="retryPending || !chosenProfileId || !!retryTargetIssue"
                  @click="confirmRetry"
                >
                  {{ t('确认重试', 'Confirm retry') }}
                </button>
                <button type="button" class="btn btn-sm" :disabled="retryPending" @click="cancelRetry">
                  {{ t('取消', 'Cancel') }}
                </button>
              </div>
            </div>

            <p v-if="manualHint || retryChoice === 'manual'" class="manual-hint" role="status">
              {{ t('已转为人工处理：请直接在下方人工交接区填写并提交提案。', 'Switched to manual handling: fill in and submit a proposal in the handoff section below.') }}
            </p>
          </template>
        </div>
      </section>

      <section v-if="job.handoff || waiting" class="panel handoff">
        <div class="row section-head">
          <div>
            <div class="eyebrow">{{ modelRequested || retryPending ? t('模型交接', 'Model handoff') : t('手动交接', 'Manual handoff') }}</div>
            <h2>{{ modelRequested ? t('正在调用模型', 'Calling model') : retryPending ? t('正在提交重试', 'Submitting retry') : t('等待下一轮提案', 'Awaiting next proposal') }}</h2>
          </div>
          <span v-if="handoffReady" class="pill st st--wait">{{ t('待回复', 'Awaiting reply') }}</span>
        </div>

        <template v-if="job.handoff">
          <p class="muted handoff-id">
            {{ t('交接 ID', 'Handoff ID') }} <code>{{ job.handoff.handoff_id }}</code>
          </p>
          <p v-if="manualRequired" class="manual-note" role="status">
            <template v-if="job.bridge_reason === 'MODEL_CONFIRMATION_REQUIRED'">{{ t('缺少本次任务的模型调用授权。', 'Model call authorization is missing for this run.') }}</template>
            <template v-else-if="job.bridge_reason">{{ explainReason(job.bridge_reason) }}{{ t('。', '.') }}</template>
            <template v-else>{{ t('自动模型不可用。', 'Automatic model unavailable.') }}</template>
            {{ t('可按当前角色填写并提交提案，原调用记录会保留。', 'You can fill in and submit a proposal for the current role; the original call record is kept.') }}
          </p>
          <div class="field-label">{{ t('交接上下文', 'Handoff context') }}</div>
          <pre class="code-block">{{ handoffJson }}</pre>

          <template v-if="handoffReady">
            <form
              v-if="isStructured && structuredFields"
              class="proposal-form"
              @submit.prevent="submitReply"
            >
              <div v-for="field in structuredFields" :key="field.key" class="proposal-field">
                <label class="field-label" :for="'proposal-' + field.key">{{ field.label }}</label>
                <textarea
                  v-if="field.kind === 'note'"
                  :id="'proposal-' + field.key"
                  v-model="proposalValues[field.key]"
                  class="code-input"
                  :aria-label="field.label"
                  rows="3"
                  :placeholder="t('填写交接说明', 'Fill in the handoff note')"
                ></textarea>
                <select
                  v-else-if="field.kind === 'approve'"
                  :id="'proposal-' + field.key"
                  v-model="proposalValues[field.key]"
                  :aria-label="field.label"
                >
                  <option value="">{{ t('请选择', 'Please choose') }}</option>
                  <option value="true">{{ t('同意', 'Approve') }}</option>
                  <option value="false">{{ t('退回', 'Reject') }}</option>
                </select>
                <select
                  v-else
                  :id="'proposal-' + field.key"
                  v-model="proposalValues[field.key]"
                  :aria-label="field.label"
                >
                  <option value="">{{ t(`请选择 ${field.key}`, `Choose ${field.key}`) }}</option>
                  <option
                    v-for="option in field.options ?? []"
                    :key="option.value"
                    :value="String(option.value)"
                  >
                    {{ option.label }}
                  </option>
                </select>
                <small v-if="field.kind === 'note'" class="muted">
                  {{ unicodeLength((proposalValues[field.key] || '').trim()) }} / {{ MAX_NOTE_CHARS }}
                </small>
                <p
                  v-if="field.kind === 'note' && notePrivacyHint"
                  class="muted hint note-privacy"
                >
                  {{ t('研究假设和方向说明会提供给后续模型，请勿填写敏感信息。', 'The hypothesis and direction notes are shared with later models. Do not include sensitive details.') }}
                </p>
              </div>
              <p class="muted hint">{{ t('按上方可选范围填写，提交后由服务端校验；固定参数不可修改。', 'Fill in values from the allowed choices above; the server validates on submit and fixed parameters cannot change.') }}</p>
              <p v-if="replyError" class="negative form-error" role="alert">{{ replyError }}</p>
              <div class="row">
                <button
                  type="submit"
                  class="btn primary"
                  :disabled="pendingKey === 'reply:' + job.run_id"
                >
                  <Send :size="14" /> {{ pendingKey === 'reply:' + job.run_id ? t('提交中…', 'Submitting…') : t('提交提案', 'Submit proposal') }}
                </button>
              </div>
            </form>
            <div v-else class="proposal-form legacy-proposal">
              <label class="field-label" for="handoff-proposal">{{ t('回复提案（JSON 对象）', 'Reply proposal (JSON object)') }}</label>
              <textarea
                id="handoff-proposal"
                v-model="proposalText"
                class="code-input"
                rows="6"
                spellcheck="false"
                placeholder="{ }"
              ></textarea>
              <p class="muted hint">
                {{ t('请按上方 allowed 里的范围填写参数。使用 {} 可沿用当前配置。', 'Fill in parameters within the allowed range above. Use {} to keep the current configuration.') }}
              </p>
              <p v-if="replyError" class="negative form-error" role="alert">{{ replyError }}</p>
              <div class="row">
                <button
                  type="button"
                  class="btn primary"
                  :disabled="pendingKey === 'reply:' + job.run_id"
                  @click="submitReply"
                >
                  <Send :size="14" /> {{ pendingKey === 'reply:' + job.run_id ? t('提交中…', 'Submitting…') : t('提交提案', 'Submit proposal') }}
                </button>
              </div>
            </div>
          </template>
          <p v-else-if="modelRequested || retryPending" class="muted hint">{{ t('请等待本次调用的结果。需要人工接管时可在这里回复。', 'Wait for this call to finish. You can reply here if manual takeover is needed.') }}</p>
          <p v-else class="muted hint">{{ t(`当前状态为「${stateLabel(job.state)}」，仅在等待交接时可回复。`, `Current state is "${stateLabel(job.state)}"; replies are available only while awaiting handoff.`) }}</p>
        </template>
        <p v-else class="muted">{{ t('任务正在等待交接，尚未收到交接内容。', 'The run is waiting for a handoff but no handoff content has arrived yet.') }}</p>
      </section>

      <StagesPanel v-if="showStages" :stages="stages" />

      <details class="panel config-panel">
        <summary>{{ t('冻结配置', 'Frozen config') }}</summary>
        <pre class="code-block">{{ configJson }}</pre>
      </details>

      <section class="panel">
        <div class="row section-head">
          <div>
            <div class="eyebrow">{{ t('试验', 'Trials') }}</div>
            <h2>{{ t('试验记录', 'Trial records') }}</h2>
          </div>
          <div class="row"><span class="muted">{{ t(`共 ${job.trials.length} 条`, `${job.trials.length} rows`) }}</span>
            <button class="btn btn-sm" :aria-pressed="ranked" @click="ranked=!ranked">{{ ranked ? t('按试验时间排列', 'Sort by trial order') : t('按分数从高到低', 'Sort by score, high to low') }}</button>
          </div>
        </div>

        <template v-if="job.trials.length">
          <p class="muted">{{ t('分数来自搜索窗口。展开指标可查看使用的参数和输入版本。', 'Scores come from the search window. Expand metrics to inspect parameters and input versions.') }}</p>
          <ScoreChart :trials="job.trials" />
          <div class="table-wrap">
            <table class="trials">
              <thead>
                <tr>
                  <th scope="col">#</th>
                  <th scope="col">{{ t('代', 'Gen') }}</th>
                  <th scope="col">{{ t('轮', 'Round') }}</th>
                  <th scope="col">{{ t('候选', 'Candidate') }}</th>
                  <th scope="col">{{ t('分数', 'Score') }}</th>
                  <th scope="col">{{ t('标签', 'Label') }}</th>
                  <th scope="col">{{ t('指标', 'Metrics') }}</th>
                  <th scope="col">{{ t('产物', 'Artifact') }}</th>
                  <th scope="col">{{ t('错误', 'Error') }}</th>
                </tr>
              </thead>
              <tbody>
                <template v-for="row in trialRows" :key="row.index">
                <tr
                  :class="{ 'is-best': job.best_score !== null && row.trial.score === job.best_score, 'is-error': !!row.trial.error }"
                >
                  <td class="mono">{{ row.index + 1 }}</td>
                  <td class="num">{{ row.trial.generation }}</td>
                  <td class="num">{{ row.trial.iteration }}</td>
                  <td class="num">{{ row.trial.candidate }}</td>
                  <td class="num score">{{ formatScore(row.trial.score) }}</td>
                  <td>{{ row.trial.label || '—' }}</td>
                  <td>
                    <button v-if="row.trial.metrics" type="button" class="btn btn-sm" :aria-expanded="selected===row.index"
                      @click="selected=selected===row.index ? null : row.index">
                      {{ selected===row.index ? t('收起', 'Hide metrics') : t('查看指标', 'View metrics') }}
                    </button>
                    <span v-else class="muted">—</span>
                  </td>
                  <td>
                    <details v-if="row.trial.artifact"><summary>{{ t('路径', 'Path') }}</summary><code class="artifact">{{ row.trial.artifact }}</code></details>
                    <span v-else class="muted">—</span>
                  </td>
                  <td>
                    <span v-if="row.trial.error" class="negative err-code">{{ row.trial.error }}</span>
                    <span v-else class="muted">—</span>
                  </td>
                </tr>
                <tr v-if="selected===row.index"><td colspan="9">
                  <pre class="code-block">{{ pretty(row.trial.metrics) }}</pre>
                </td></tr>
                </template>
              </tbody>
            </table>
          </div>
        </template>
        <div v-else class="empty">{{ t('尚无试验记录。任务开始产出后会自动刷新。', 'No trials recorded yet. Trials refresh automatically as the run produces results.') }}</div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.detail-top {
  justify-content: space-between;
  gap: 10px;
}
.detail-meta {
  gap: 8px;
}
.run-id,
.artifact,
.code {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  color: var(--muted);
  overflow-wrap: anywhere;
}
.meta-line {
  margin: 0;
  font-size: 13px;
  overflow-wrap: anywhere;
}
.reason-note {
  margin: 0;
  padding: 8px 12px;
  border-left: 3px solid var(--accent);
  background: color-mix(in srgb, var(--accent) 6%, var(--surface));
  border-radius: 0 8px 8px 0;
  font-size: 13px;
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
  font-size: 13px;
}
.banner.error {
  border-color: color-mix(in srgb, var(--red) 35%, var(--line));
  background: color-mix(in srgb, var(--red) 6%, var(--surface));
  color: var(--red);
}
.banner.confirm {
  background: color-mix(in srgb, var(--amber) 8%, var(--surface));
  border-color: color-mix(in srgb, var(--amber) 38%, var(--line));
  color: var(--soft);
}
.cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 12px;
}
.card {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 16px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--surface);
  min-width: 0;
}
.card-label {
  font-size: 12px;
}
.big {
  font-size: 26px;
  font-weight: 650;
  letter-spacing: -0.02em;
  line-height: 1.15;
  color: var(--ink);
}
.big-sub {
  font-size: 14px;
  font-weight: 500;
  color: var(--muted);
}
.big-state {
  font-size: 20px;
}
.rail {
  height: 6px;
  border-radius: 999px;
  background: var(--control);
  overflow: hidden;
  margin: 4px 0 2px;
}
.rail i {
  display: block;
  height: 100%;
  background: var(--accent);
  border-radius: inherit;
  transition: width 0.25s ease;
}
.hint {
  font-size: 12px;
  margin: 0;
}
.pill.st {
  display: inline-flex;
  align-items: center;
  font-size: 11px;
  font-weight: 560;
  border-radius: 5px;
  padding: 2px 7px;
  white-space: nowrap;
  line-height: 1.5;
}
.st--ok {
  background: color-mix(in srgb, var(--accent) 14%, transparent);
  color: var(--accent);
}
.st--wait {
  background: color-mix(in srgb, var(--amber) 14%, transparent);
  color: var(--amber);
}
.st--bad {
  background: color-mix(in srgb, var(--red) 14%, transparent);
  color: var(--red);
}
.st--info {
  background: color-mix(in srgb, var(--blue) 14%, transparent);
  color: var(--blue);
}
.st--neutral {
  background: var(--surface-alt);
  color: var(--muted);
}
.btn-sm {
  padding: 5px 9px;
  font-size: 12px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.btn-sm :deep(svg) {
  flex: none;
}
.btn-danger {
  color: var(--red);
  border-color: color-mix(in srgb, var(--red) 35%, var(--line));
}
.section-head {
  justify-content: space-between;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 10px;
}
.section-head h2 {
  font-size: 16px;
  font-weight: 650;
  margin: 0;
  color: var(--ink);
}
.handoff {
  border-color: color-mix(in srgb, var(--amber) 30%, var(--line));
}
.handoff-id {
  margin: 0 0 8px;
  font-size: 12px;
}
.manual-note {
  margin: 0 0 8px;
  padding: 8px 10px;
  border-radius: 8px;
  border: 1px solid color-mix(in srgb, var(--amber) 38%, var(--line));
  background: color-mix(in srgb, var(--amber) 8%, var(--surface));
  color: var(--soft);
  font-size: 13px;
  line-height: 1.5;
}
.field-label {
  display: block;
  font-size: 12px;
  color: var(--muted);
  margin: 10px 0 4px;
}
.code-block {
  margin: 0;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--control);
  border: 1px solid var(--line);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-height: 260px;
  overflow: auto;
  color: var(--ink);
}
.code-input {
  width: 100%;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 13px;
  line-height: 1.5;
  resize: vertical;
}
.form-error {
  margin: 6px 0 0;
  font-size: 13px;
}
.proposal-form {
  display: grid;
  gap: 8px;
  margin-top: 8px;
}
.proposal-field {
  display: grid;
  gap: 4px;
  min-width: 0;
}
.proposal-field .field-label {
  margin: 0;
}
.proposal-field textarea,
.proposal-field select {
  width: 100%;
  min-width: 0;
}
.config-panel summary {
  cursor: pointer;
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
}
.config-panel[open] summary {
  margin-bottom: 8px;
}
.table-wrap {
  overflow-x: auto;
  margin: 0 -4px;
  padding: 0 4px;
}
table.trials {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
  min-width: 760px;
}
table.trials th {
  text-align: left;
  font-weight: 600;
  color: var(--muted);
  font-size: 11.5px;
  padding: 6px 8px;
  border-bottom: 1px solid var(--line);
  white-space: nowrap;
}
table.trials td {
  padding: 8px;
  border-bottom: 1px solid var(--line);
  vertical-align: top;
  overflow-wrap: anywhere;
}
table.trials tr:last-child td {
  border-bottom: 0;
}
table.trials tr.is-best td {
  background: color-mix(in srgb, var(--accent) 5%, transparent);
}
table.trials tr.is-error td {
  background: color-mix(in srgb, var(--red) 4%, transparent);
}
.mono,
.num {
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.score {
  font-weight: 620;
}
summary {cursor:pointer; color:var(--accent)}
table.trials .code-block {width:min(64vw,960px); max-height:280px; overflow:auto}
.err-code {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  font-weight: 560;
}
.empty {
  padding: 18px 4px;
  color: var(--muted);
  font-size: 13px;
  text-align: center;
}
.model-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.model-panel .section-head {
  margin-bottom: 0;
}
.model-limits {
  margin: 0;
  font-size: 12px;
}
.sub-title {
  font-size: 13px;
  font-weight: 650;
  margin: 0 0 6px;
  color: var(--ink);
}
.model-snapshot {
  list-style: none;
  padding: 0;
  margin: 0;
  display: grid;
  gap: 6px;
}
.snapshot-row {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  align-items: baseline;
  padding: 8px 10px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--surface-alt);
  font-size: 12px;
  line-height: 1.5;
}
.snapshot-field {
  color: var(--muted);
  overflow-wrap: anywhere;
}
.snapshot-roles ul {
  list-style: none;
  padding: 0;
  margin: 0;
  display: grid;
  gap: 4px;
}
.snapshot-role-row {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
  font-size: 12px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}
.snapshot-role-row b {
  min-width: 4em;
}
table.model-calls {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
  min-width: 720px;
}
table.model-calls th {
  text-align: left;
  font-weight: 600;
  color: var(--muted);
  font-size: 11px;
  padding: 6px 8px;
  border-bottom: 1px solid var(--line);
  white-space: nowrap;
}
table.model-calls td {
  padding: 8px;
  border-bottom: 1px solid var(--line);
  vertical-align: top;
  overflow-wrap: anywhere;
}
table.model-calls tr:last-child td {
  border-bottom: 0;
}
.call-model-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 150px;
}
.call-role {
  font-weight: 600;
}
.call-profile,
.call-state-raw {
  display: block;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11px;
  color: var(--muted);
  overflow-wrap: anywhere;
}
.call-error {
  display: block;
  font-size: 12px;
}
.model-retry {
  border-top: 1px solid var(--line);
  padding-top: 12px;
  display: grid;
  gap: 8px;
}
.retry-last-error {
  margin: 0;
  font-size: 13px;
  color: var(--soft);
}
.retry-actions {
  gap: 6px;
  flex-wrap: wrap;
}
.retry-requested {
  padding: 8px 10px;
  border-radius: 8px;
  background: color-mix(in srgb, var(--blue) 12%, var(--surface));
  color: var(--blue);
  font-size: 13px;
}
.retry-confirm {
  border: 1px solid color-mix(in srgb, var(--amber) 38%, var(--line));
  background: color-mix(in srgb, var(--amber) 8%, var(--surface));
  border-radius: 9px;
  padding: 10px 12px;
  display: grid;
  gap: 8px;
  font-size: 13px;
}
.retry-confirm p {
  margin: 0;
}
.retry-target {
  display: grid;
  gap: 4px;
}
.retry-target .field-label {
  margin: 0;
}
.retry-target select {
  width: 100%;
  min-width: 0;
}
.retry-profile-summary {
  color: var(--muted);
  font-size: 12px;
  overflow-wrap: anywhere;
}
.retry-scope-note {
  color: var(--amber);
}
.retry-cost-warning {
  color: var(--soft);
  line-height: 1.5;
}
.retry-confirm-actions {
  gap: 6px;
  flex-wrap: wrap;
}
.manual-hint {
  margin: 0;
  padding: 8px 10px;
  border-radius: 8px;
  border: 1px solid color-mix(in srgb, var(--amber) 38%, var(--line));
  background: color-mix(in srgb, var(--amber) 8%, var(--surface));
  color: var(--amber);
  font-size: 13px;
}
@media (max-width: 800px) {
  table.model-calls, table.model-calls tbody, table.model-calls .call-row {
    display: block;
    min-width: 0;
    width: 100%;
  }
  table.model-calls thead {
    position: absolute;
    clip-path: inset(50%);
    width: 1px;
    height: 1px;
    overflow: hidden;
  }
  table.model-calls .call-row {
    padding: 8px 0;
    border-top: 1px solid var(--line);
  }
  table.model-calls .call-row td {
    display: block;
    position: relative;
    text-align: left;
    white-space: normal;
    padding: 4px 0 4px 6.5em;
    min-width: 0;
    border: 0;
  }
  table.model-calls .call-row td::before {
    content: attr(data-label);
    position: absolute;
    left: 0;
    color: var(--muted);
  }
  table.model-calls .call-model-cell span {
    display: block;
  }
  .call-state-raw {
    display: inline;
    margin-left: 5px;
  }
}
@media (max-width: 620px) {
  .cards {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }
  .card {
    padding: 13px 11px;
  }
  .big {
    font-size: 21px;
  }
  .detail-top {
    align-items: flex-start;
  }
  .panel {
    padding: 14px;
  }
  .retry-actions .btn,
  .retry-confirm-actions .btn {
    flex: 1 1 auto;
  }
}
</style>
