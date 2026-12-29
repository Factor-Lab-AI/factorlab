<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { Bot } from 'lucide-vue-next'
import { command } from '../api'
import {
  errorMessage,
  invalidatesProfile,
  profileModeLabel,
  profileName,
  profileTargetKey,
  profileTargetLabel,
  registrationIssue,
  resultDescription,
  resultTone,
  shortId,
  type TeamProfile,
} from './team'
import {
  agentIssueEn,
  errorPair,
  type BiText,
  confirmNoticeEn,
  modelDetailLabelEn,
  profileEffortLabelEn,
  profileModeLabelEn,
  profileNameEn,
  profileTargetLabelEn,
  resultDescriptionEn,
} from './i18n-text'
import {
  isAgentDefaultModel,
  modelDetailLabel,
  profileEffortLabel,
} from './agent-display'
import { profileConfirmNotices, type AgentChannelLike } from './agent-logic'
import { t } from '../studio/i18n'

interface CheckAnswer {
  ok?: boolean
  ready?: boolean
  reason?: string
}

interface ActionOutcome {
  ready: boolean
  reason: string
  error?: string
  messages?: BiText
}

type Action = 'check' | 'probe' | 'test'

const props = defineProps<{
  profiles: TeamProfile[]
  loading?: boolean
  error?: string
  confirmationEpoch?: number
  channels?: readonly AgentChannelLike[] | null
  registryUnavailable?: boolean
}>()
const emit = defineEmits<{ retry: []; adjust: [profile: TeamProfile] }>()
const outcomes = reactive<Record<Action, Record<string, ActionOutcome>>>({
  check: {},
  probe: {},
  test: {},
})
const busy = reactive<Record<Action, string>>({
  check: '',
  probe: '',
  test: '',
})
const confirmingTrial = ref('')
const actions = ['check', 'probe', 'test'] as const
const invalidated = new Set<Action>()

function canCheck(profile: TeamProfile): boolean {
  return (
    profile.mode === 'compatible' ||
    profile.mode === 'cli' ||
    profile.mode === 'command'
  )
}

function versionKey(profile: TeamProfile): string {
  return `${profileTargetKey(profile)}\u0000${props.confirmationEpoch ?? 0}`
}

const rows = computed(() =>
  props.profiles.map((profile) => {
    const version = versionKey(profile)
    return {
      profile,
      version,
      auto: canCheck(profile),
      issue: props.registryUnavailable ? '' : registrationIssue(profile, props.channels),
      check: outcomes.check[version],
      probe: outcomes.probe[version],
      trial: outcomes.test[version],
      checking: busy.check === version,
      testing: busy.probe === version,
      trialing: busy.test === version,
      confirming: confirmingTrial.value === version,
    }
  }),
)

const currentVersions = computed(() => new Set(props.profiles.map(versionKey)))

function trialNotices(profile: TeamProfile): string[] {
  if (props.registryUnavailable) return []
  return profileConfirmNotices([profile], props.channels ?? null)
}

function outcome(answer: CheckAnswer): ActionOutcome {
  return {
    ready: answer.ok !== false && answer.ready === true,
    reason: typeof answer.reason === 'string' ? answer.reason : '',
  }
}

async function runAction(action: Action, profile: TeamProfile) {
  if (props.error || busy[action] !== '') return
  const version = versionKey(profile)
  if (!currentVersions.value.has(version)) return
  busy[action] = version
  delete outcomes[action][version]
  let result: ActionOutcome
  try {
    const answer = await command<CheckAnswer>('team', action, {
      profile_id: profile.id,
    })
    result = outcome(answer)
  } catch (e) {
    result = {ready:false, reason:'', error:errorMessage(e), messages:errorPair(e)}
  } finally {
    busy[action] = ''
  }
  if (invalidated.delete(action) || props.error || !currentVersions.value.has(version)) return
  if (invalidatesProfile(action, result)) discard(key => key === version)
  outcomes[action][version] = result
}

function check(profile: TeamProfile) {
  return runAction('check', profile)
}

function probe(profile: TeamProfile) {
  return runAction('probe', profile)
}

function canTrial(profile: TeamProfile): boolean {
  return !props.error && !props.registryUnavailable && canCheck(profile) &&
    !registrationIssue(profile, props.channels) && !busy.test
}

function askTrial(profile: TeamProfile) {
  if (!canTrial(profile)) return
  const version = versionKey(profile)
  if (!currentVersions.value.has(version)) return
  confirmingTrial.value = version
}

function cancelTrial() {
  confirmingTrial.value = ''
}

function adjustProfile(profile: TeamProfile) {
  confirmingTrial.value = ''
  emit('adjust', profile)
}

function discard(expired: (key:string) => boolean) {
  if (expired(confirmingTrial.value)) cancelTrial()
  for (const action of actions) {
    for (const key of Object.keys(outcomes[action])) {
      if (expired(key)) delete outcomes[action][key]
    }
    // Keep the in-flight lock until the actual command settles, even on refresh.
    if (busy[action] && expired(busy[action])) invalidated.add(action)
  }
}

async function runTrial(profile: TeamProfile) {
  const version = versionKey(profile)
  if (confirmingTrial.value !== version || !canTrial(profile)) return
  confirmingTrial.value = ''
  await runAction('test', profile)
}

watch(
  [currentVersions, () => props.error, () => props.registryUnavailable],
  () => {
    cancelTrial()
    discard(key => !!props.error || !!props.registryUnavailable || !currentVersions.value.has(key))
  },
)
</script>
<template>
<section class="panel stack profile-list">
<div class="headline">
<h2>{{ t('已配置模型', 'Configured models') }}</h2>
<span class="muted">{{ t(`共 ${profiles.length} 个版本`, `${profiles.length} saved versions`) }}</span>
</div>
<p class="muted profile-scope">{{ t('模型版本按项目保存。已启动的研究始终引用原版本。普通项目默认允许真实外部调用，宿主可显式禁用，内置演示始终关闭。静态检查只检查配置，不会连接模型；连接测试点击后即探测；试调可能产生费用，确认后才会发起。', 'Model profiles are saved per project. Existing studies keep their original versions. Ordinary projects allow real external calls by default; the host can disable them explicitly, and the built-in demo always keeps them off. A static check only validates the configuration and never connects to a model; a connection test probes as soon as you click it; a trial call may incur fees and starts only after you confirm.') }}</p>
<p v-if="error" class="negative">{{ t('读取失败：', 'Failed to load: ') }}{{ error }} <button type="button" class="textlink" @click="emit('retry')">{{ t('重试', 'Retry') }}</button></p>
<div v-for="row in rows" :key="row.version" class="entry profile-entry">
<div class="profile-info">
<strong>{{ t(profileName(row.profile), profileNameEn(row.profile)) }}</strong>
<p v-if="row.issue" class="negative">{{ t(row.issue, agentIssueEn(row.issue)) }}{{ t('，请核对登记后创建新版本。旧任务保留原配置。', '. Check the registry and create a new version. Existing jobs keep their original profile.') }}</p>
<p class="muted"><template v-if="row.profile.model">{{ isAgentDefaultModel(row.profile.model) ? t(modelDetailLabel(row.profile.model), modelDetailLabelEn(row.profile.model)) : row.profile.model }} · </template>{{ t(profileModeLabel(row.profile), profileModeLabelEn(row.profile)) }}<template v-if="isAgentDefaultModel(row.profile.model)"> · {{ t('强度', 'Effort') }} {{ t(profileEffortLabel(row.profile.model, row.profile.effort), profileEffortLabelEn(row.profile.model, row.profile.effort)) }}</template><template v-else-if="row.profile.effort"> · {{ t('强度', 'Effort') }} {{ row.profile.effort }}</template> · {{ t('版本', 'Version') }} <code>{{ shortId(row.profile.id) }}</code></p>
<p v-if="row.check?.error" role="alert" class="negative">{{ t('静态检查', 'Static check') }} · {{ row.check.messages ? t(row.check.messages.zh, row.check.messages.en) : row.check.error }}</p>
<p v-else-if="row.check" :class="row.check.ready ? 'positive' : 'negative'" class="probe-result" role="status">{{ t(`静态检查${row.check.ready ? '通过' : '未通过'}：${resultDescription(row.check.reason)}`, `Static check ${row.check.ready ? 'passed' : 'failed'}: ${resultDescriptionEn(row.check.reason)}`) }}</p>
<p v-if="row.probe?.error" role="alert" class="negative">{{ t('实际探测', 'Live probe') }} · {{ row.probe.messages ? t(row.probe.messages.zh, row.probe.messages.en) : row.probe.error }}</p>
<p v-else-if="row.probe" :class="resultTone(row.probe)" class="probe-result" role="status">{{ t(`实际探测${row.probe.reason === 'PROBE_UNVERIFIED' ? '未验证' : row.probe.ready ? '通过' : '未通过'}：${resultDescription(row.probe.reason)}`, `Live probe ${row.probe.reason === 'PROBE_UNVERIFIED' ? 'unverified' : row.probe.ready ? 'passed' : 'failed'}: ${resultDescriptionEn(row.probe.reason)}`) }}</p>
<p v-if="row.trial?.error" role="alert" class="negative">{{ t('实际试调', 'Live trial') }} · {{ row.trial.messages ? t(row.trial.messages.zh, row.trial.messages.en) : row.trial.error }}</p>
<p v-else-if="row.trial" :class="row.trial.ready ? 'positive' : 'negative'" class="probe-result" role="status">{{ t(`实际试调${row.trial.ready ? '通过' : '未通过'}：${resultDescription(row.trial.reason)}`, `Live trial ${row.trial.ready ? 'passed' : 'failed'}: ${resultDescriptionEn(row.trial.reason)}`) }}</p>
<div v-if="row.confirming" class="trial-confirm" role="group" :aria-label="t('确认试调', 'Confirm trial')">
<p class="muted">{{ t('试调会真实调用模型并可能产生费用；确认后才会发起调用。宿主显式禁用或内置演示模式下不会发起。', 'A trial call really invokes the model and may incur fees. Nothing is sent until you confirm. It will not start when the host disabled model calls explicitly or in the built-in demo.') }}</p>
<p class="test-target">{{ t('目标：', 'Target: ') }}{{ t(profileName(row.profile), profileNameEn(row.profile)) }} · {{ t(profileTargetLabel(row.profile), profileTargetLabelEn(row.profile)) }}</p>
<p v-for="notice in trialNotices(row.profile)" :key="notice" class="muted orca-handoff-notice">{{ t(notice, confirmNoticeEn(notice)) }}</p>
<div class="row">
<button type="button" class="btn primary" :disabled="busy.test !== ''" @click="runTrial(row.profile)">{{ t('确认试调', 'Confirm trial') }}</button>
<button type="button" class="btn" @click="cancelTrial">{{ t('取消', 'Cancel') }}</button>
</div>
</div>
</div>
<div class="row profile-actions">
<template v-if="row.auto">
<button type="button" class="btn" @click="adjustProfile(row.profile)">{{ t('调整', 'Adjust') }}</button>
<button type="button" class="btn" :disabled="busy.check !== ''" @click="check(row.profile)">{{ row.checking ? t('检查中…', 'Checking…') : t('静态检查', 'Static check') }}</button>
<button type="button" class="btn" :disabled="busy.probe !== ''" @click="probe(row.profile)">{{ row.testing ? t('测试中…', 'Testing…') : t('测试连接', 'Test connection') }}</button>
<button type="button" class="btn" :disabled="!canTrial(row.profile)" @click="askTrial(row.profile)">{{ row.trialing ? t('试调中…', 'Trialing…') : t('试调', 'Trial') }}</button>
</template>
<span v-else class="pill">{{ t('人工交接', 'Manual handoff') }}</span>
</div>
</div>
<p v-if="!loading && !error && !profiles.length" class="muted row"><Bot :size="17"/>{{ t('默认使用内置脚本', 'Uses built-in scripts by default') }}</p>
</section>
</template>
<style scoped>
.profile-entry{align-items:flex-start;gap:14px;flex-wrap:wrap;padding:14px 0}
.profile-info{flex:1 1 240px;min-width:0;display:grid;gap:4px}
.probe-result{font-size:13px}
.profile-actions{flex:0 1 auto;flex-wrap:wrap;gap:6px}
.profile-scope{font-size:12px;line-height:1.65}
.profile-scope code{background:var(--control, #0b131f);border:1px solid var(--line);padding:1px 5px;border-radius:4px;font-family:var(--mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace)}
.trial-confirm{background:color-mix(in srgb,var(--amber, #ffc16c) 9%,var(--surface, #101925));border:1px solid color-mix(in srgb,var(--amber, #ffc16c) 32%,var(--line));border-radius:10px;padding:11px 13px;display:grid;gap:8px;font-size:13px}
.test-target{font-size:13px;overflow-wrap:anywhere}
</style>
