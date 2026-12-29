<script setup lang="ts">
import { channelIssueLabel, handoffNotices } from '../../studio/profile-text'
import { computed, ref, watch } from 'vue'
import { registrationIssue, resultTone } from '../../team/team'
import { t } from '../../studio/i18n'
import { profileAgentIssue } from '../../team/agent-logic'
import { parseRoleLimit } from '../../team/settings-logic'
import type { Profile, ProfileCheckState } from '../types'
import { ROLE_KEYS, effectiveLimit, normalizeRoles, roleDuty, roleTitle, type DesignRoles, type RoleKey } from './design'
import {
  explainReason,
  isAutoProfile,
  profileDisplay,
  reasonExplanation,
  shortId,
  versionNames,
  type ChannelInfo,
  type RoleLimitInputs,
  type TeamTemplateInfo,
} from './studio21'

const props = defineProps<{
  mode: string
  roles: DesignRoles
  maxCalls: number | string
  profiles: Profile[] | null
  teamLoading: boolean
  teamError: string | null
  teamLoaded: boolean
  busy?: boolean
  roleLimits?: RoleLimitInputs
  channels?: ChannelInfo[] | null
  channelsError?: string | null
  channelsLoading?: boolean
  teamTemplates?: TeamTemplateInfo[] | null
  teamTemplatesLoading?: boolean
  teamTemplatesError?: string | null
  selectedTeamTemplateId?: string
  appliedTeamTemplateId?: string
  profileChecks?: Record<string, ProfileCheckState>
  confirmationEpoch?: number
}>()

const emit = defineEmits<{
  (e: 'update:roles', roles: DesignRoles): void
  (e: 'update:maxCalls', value: number | string): void
  (e: 'update:roleLimits', value: RoleLimitInputs): void
  (e: 'reset-team'): void
  (e: 'reset-role', role: RoleKey): void
  (e: 'retry-team'): void
  (e: 'select-team-template', id: string): void
  (e: 'copy-team-template'): void
  (e: 'refresh-team-templates'): void
  (e: 'retry-channels'): void
  (e: 'check-profile', payload: { role: RoleKey; profile_id: string; kind: 'check' | 'probe' | 'test' }): void
}>()

function kindLabel(kind: ProfileCheckState['kind']): string {
  if (kind === 'check') return t('静态检查', 'Static check')
  if (kind === 'probe') return t('连接检查', 'Connection check')
  return t('真实试调', 'Live test')
}

interface TestConfirmTarget {
  role: RoleKey
  profile_id: string
  epoch: number
}

const testConfirm = ref<TestConfirmTarget | null>(null)
const editable = computed(() => props.mode === 'explore')
const profileOptions = computed<Profile[]>(() => (Array.isArray(props.profiles) ? props.profiles : []))
const templates = computed<TeamTemplateInfo[]>(() =>
  Array.isArray(props.teamTemplates) ? props.teamTemplates : [],
)
const templateNames = computed(() => versionNames(templates.value))
const choiceNames = computed(() => new Map(profileOptions.value.map(profile => {
  const display = profileDisplay(profile)
  return [
    profile.id,
    `${display.name || shortId(profile.id)} · ${display.summary}`,
  ]
})))
const trialNotices = (profile: unknown): string[] =>
  handoffNotices(profile ? [profile] : [], props.channels ?? null)
const selectedTemplate = computed<TeamTemplateInfo | null>(() => {
  const id = props.selectedTeamTemplateId ?? ''
  if (id === '') return null
  return templates.value.find((item) => item.id === id) ?? null
})
const appliedTemplate = computed<TeamTemplateInfo | null>(() => {
  const id = props.appliedTeamTemplateId ?? ''
  if (id === '') return null
  return templates.value.find((item) => item.id === id) ?? null
})

function profileSourceLabel(value: string): string {
  if (value === '') return t('脚本', 'Script')
  if (value === 'manual') return t('人工', 'Manual')
  return choiceNames.value.get(value) ?? t(`未知配置 ${shortId(value)}`, `Unknown profile ${shortId(value)}`)
}

const templatePreview = computed(() => {
  const template = selectedTemplate.value
  if (!template) return ''
  const rolesText = ROLE_KEYS.map(
    (key) => `${roleTitle(key)} ${profileSourceLabel(template.roles[key] ?? '')}`,
  ).join(' · ')
  const limits = template.role_limits ?? {}
  const limitKeys = ROLE_KEYS.filter((key) => typeof limits[key] === 'number')
  const limitsText = limitKeys.length
    ? limitKeys.map((key) => `${roleTitle(key)} ${limits[key]}${t(' 次', ' calls')}`).join(t('，', ', '))
    : t('无角色上限', 'No role limits')
  return t(`分工：${rolesText}；角色上限：${limitsText}`, `Assignment: ${rolesText}; Role limits: ${limitsText}`)
})

const rows = computed(() =>
  ROLE_KEYS.map((key) => {
    const value = editable.value && typeof props.roles?.[key] === 'string' ? props.roles[key] : ''
    const profile =
      value !== '' && value !== 'manual'
        ? profileOptions.value.find((item) => item.id === value) ?? null
        : null
    const display = profile ? profileDisplay(profile, props.channels ?? null) : null
    const issue = props.channelsError || props.channelsLoading ? '' :
      profileAgentIssue(profile, props.channels) || registrationIssue(profile, props.channels)
    const unknown = value !== '' && value !== 'manual' && !profile
    const stateKey = value !== '' && value !== 'manual' ? `${key}:${value}` : ''
    const state = stateKey ? props.profileChecks?.[stateKey] ?? null : null
    const testBusy =
      value !== '' && value !== 'manual'
        ? ROLE_KEYS.some((roleKey) => {
            const busyState = props.profileChecks?.[`${roleKey}:${value}`]
            return busyState?.kind === 'test' && busyState.busy === true
          })
        : false
    return {
      key,
      label: roleTitle(key),
      duty: roleDuty(key),
      value,
      profile,
      display,
      registrationIssue: issue,
      statuses: state ? [...(state.previous ?? []), state] : [],
      unknown,
      state,
      testBusy,
      auto: !!profile && isAutoProfile(profile),
    }
  }),
)
const confirmRow = computed(() => {
  const target = testConfirm.value
  if (!target) return null
  const row = rows.value.find((item) => item.key === target.role)
  if (!row || row.value !== target.profile_id || !row.auto || !row.profile) return null
  return row
})

watch(
  [
    () => props.confirmationEpoch,
    () => props.roles,
    () => props.profiles,
    () => props.channels,
    () => props.channelsLoading,
    () => props.channelsError,
    () => props.teamTemplates,
    () => props.teamLoaded,
    () => props.appliedTeamTemplateId,
  ],
  () => {
    testConfirm.value = null
  },
)
const shownMaxCalls = computed(() => (editable.value ? props.maxCalls : 0))
const resetDisabled = computed(
  () => !editable.value || props.teamLoading || !props.teamLoaded || !!props.busy,
)
const roleResetDisabled = computed(
  () =>
    !editable.value ||
    props.teamLoading ||
    (!props.teamLoaded && !appliedTemplate.value) ||
    !!props.busy,
)
const copyDisabled = computed(
  () =>
    !editable.value ||
    !!props.busy ||
    !!props.teamTemplatesLoading ||
    !props.selectedTeamTemplateId ||
    !selectedTemplate.value,
)

function isUnknown(value: string): boolean {
  if (value === '' || value === 'manual') return false
  return !profileOptions.value.some((profile) => profile.id === value)
}

function limitValue(key: RoleKey): number | string {
  const value = props.roleLimits?.[key]
  return value === undefined ? '' : value
}

function followsShared(key: RoleKey): boolean {
  const value = props.roleLimits?.[key]
  return value === undefined || value === ''
}

function effectiveLimitText(key: RoleKey): string {
  return String(effectiveLimit(shownMaxCalls.value, limitValue(key)) ?? t('待填写', 'Required'))
}

function onRoleChange(key: RoleKey, event: Event) {
  const target = event.target as HTMLSelectElement | null
  const next = normalizeRoles(props.roles)
  next[key] = target ? target.value : ''
  testConfirm.value = null
  emit('update:roles', next)
}

function limitInput(event: Event): number | string {
  const raw = (event.target as HTMLInputElement).value.trim()
  return parseRoleLimit(raw).value ?? raw
}

function onRoleLimitInput(key: RoleKey, event: Event) {
  emit('update:roleLimits', { ...props.roleLimits, [key]:limitInput(event) })
}

function onTemplateSelect(event: Event) {
  const target = event.target as HTMLSelectElement | null
  emit('select-team-template', target ? target.value : '')
}

function checkStatusText(state: ProfileCheckState | null): string {
  if (!state) return ''
  const label = kindLabel(state.kind)
  if (state.busy) return t(`${label}中…`, `${label} in progress…`)
  if (state.notice) return `${label} · ${state.notice}`
  if (state.error) return t(`${label}失败：${explainReason(state.error)}`, `${label} failed: ${explainReason(state.error)}`)
  const reason = state.reason ?? ''
  const explanation = reasonExplanation(reason)
  if (reason === 'PROBE_UNVERIFIED') {
    return t(
      `${label}未验证：${explanation || '尚未实际调用验证'}（PROBE_UNVERIFIED）`,
      `${label} not verified: ${explanation || 'Not yet verified by a live call'} (PROBE_UNVERIFIED)`,
    )
  }
  if (state.ready === true) return t(`${label}通过：${explainReason(reason) || 'OK'}`, `${label} passed: ${explainReason(reason) || 'OK'}`)
  if (state.ready === false) {
    if (reason === 'CHANNEL_ADAPTER_REQUIRED' || reason === 'CHANNEL_CATALOG_INVALID') {
      return t(`${label}未通过：${explainReason(reason)}`, `${label} not passed: ${explainReason(reason)}`)
    }
    const suffix = explanation ? t(`（${explanation}）`, ` (${explanation})`) : ''
    return t(
      `${label}未通过：${reason || '原因未说明'}${suffix}`,
      `${label} not passed: ${reason || 'No reason provided'}${suffix}`,
    )
  }
  return ''
}

function openTestConfirm(row: typeof rows.value[number]) {
  if (!editable.value || props.busy || !row.auto || !row.value || row.value === 'manual') return
  if (props.channelsError || props.channelsLoading || row.registrationIssue) return
  if (row.state?.busy || row.testBusy) return
  testConfirm.value = {
    role: row.key,
    profile_id: row.value,
    epoch: props.confirmationEpoch ?? 0,
  }
}

function confirmTest() {
  const target = testConfirm.value
  if (!target) return
  testConfirm.value = null
  if ((props.confirmationEpoch ?? 0) !== target.epoch) return
  const row = rows.value.find((item) => item.key === target.role)
  if (!row || row.value !== target.profile_id || !row.auto || !row.profile) return
  if (!editable.value || props.busy || row.state?.busy || row.testBusy) return
  if (props.channelsError || props.channelsLoading || row.registrationIssue) return
  emit('check-profile', { role: target.role, profile_id: target.profile_id, kind: 'test' })
}
</script>

<template>
  <section class="panel wizard-panel team-panel">
    <div class="row section-head-sm">
      <h2 class="form-title">{{ t('研究团队与模型调用', 'Research team & model calls') }}</h2>
      <button
        type="button"
        class="btn btn-sm"
        :disabled="resetDisabled"
        @click="emit('reset-team')"
      >
        {{ t('恢复团队默认', 'Use team defaults') }}
      </button>
    </div>

    <p class="muted hint">
      {{ t('每个角色可以单独指定模型，也可以选人工交接。选脚本就自动跳过该角色，评估器固定脚本计算分数。', 'Assign a model to each role, or choose a manual handoff. Script roles are skipped automatically; the evaluator always scores by script.') }}
    </p>

    <div v-if="!editable" class="script-note">
      {{ t('当前模式仅由脚本执行，角色固定为脚本，不调用模型，模型调用上限固定为 0。', 'This mode runs by script only; roles stay on script, no models are called, and the model call limit is fixed at 0.') }}
    </div>

    <div v-if="channelsError" class="channel-error" role="status">
      <span>{{ t('渠道目录加载失败：', 'Channel catalog failed to load: ') }}{{ channelsError }}</span>
      <button type="button" class="btn btn-sm" @click="emit('retry-channels')">{{ t('重试读取渠道', 'Retry channels') }}</button>
    </div>

    <div v-if="editable" class="team-template-box">
      <div class="template-controls">
        <div class="field template-select-field">
          <label class="field-label" for="team-template">{{ t('团队模板', 'Team templates') }}</label>
          <select
            id="team-template"
            :value="selectedTeamTemplateId || ''"
            :disabled="!!busy"
            @change="onTemplateSelect"
          >
            <option value="">{{ t('自定义（不套用模板）', 'Custom (no template)') }}</option>
            <option v-for="item in templates" :key="item.id" :value="item.id">
              {{ templateNames.get(item.id) }}
            </option>
          </select>
        </div>
        <div class="row template-actions">
          <button
            type="button"
            class="btn btn-sm"
            :disabled="copyDisabled"
            @click="emit('copy-team-template')"
          >
            {{ t('复制到本次运行', 'Copy to this run') }}
          </button>
          <button
            type="button"
            class="btn btn-sm"
            :disabled="!!busy || !!teamTemplatesLoading"
            @click="emit('refresh-team-templates')"
          >
            {{ t('刷新团队模板', 'Refresh team templates') }}
          </button>
        </div>
      </div>
      <p v-if="teamTemplatesLoading" class="muted hint team-template-status">{{ t('正在加载团队模板…', 'Loading team templates…') }}</p>
      <div v-else-if="teamTemplatesError" class="team-template-error" role="status">
        <span>{{ t('团队模板加载失败：', 'Team templates failed to load: ') }}{{ teamTemplatesError }}</span>
        <button type="button" class="btn btn-sm" @click="emit('refresh-team-templates')">
          {{ t('重试读取团队模板', 'Retry team templates') }}
        </button>
      </div>
      <p v-else-if="!templates.length" class="muted hint team-template-empty">
        {{ t('暂无团队模板，可在「模型与角色」保存模板后在这里选择复制。', 'No team templates yet. Save one under Models & roles, then select it here to copy.') }}
      </p>
      <p v-else-if="selectedTemplate" class="muted hint team-template-preview">
        {{ t('模板内容：', 'Template: ') }}{{ templatePreview }}
      </p>
      <p v-if="appliedTemplate" class="muted hint team-template-applied" role="status">
        {{ t(`已复制团队模板「${templateNames.get(appliedTemplate.id)}」到本次运行`, `Copied team template "${templateNames.get(appliedTemplate.id)}" to this run`) }}
      </p>
    </div>

    <div v-if="teamLoading" class="muted hint team-status">{{ t('正在加载团队默认角色…', 'Loading default team roles…') }}</div>
    <div v-else-if="teamError" class="banner notice team-error" role="status">
      <span>{{ t('团队默认加载失败：', 'Default team loading failed: ') }}{{ teamError }}{{ t('。可手动选择角色或重试。', '. Choose roles manually or retry.') }}</span>
      <button type="button" class="btn btn-sm" @click="emit('retry-team')">{{ t('重新加载团队', 'Reload team') }}</button>
    </div>

    <div class="role-grid">
      <div v-for="row in rows" :key="row.key" class="field role-field">
        <div class="role-head">
          <label class="field-label" :for="'role-' + row.key">{{ row.label }}</label>
          <button
            v-if="editable"
            type="button"
            class="btn btn-sm role-reset"
            :disabled="roleResetDisabled"
            :aria-label="appliedTemplate ? t('按模板恢复', 'Restore from template: ') + row.label : t('恢复', 'Restore default: ') + row.label + t('默认', '')"
            @click="emit('reset-role', row.key)"
          >
            {{ appliedTemplate ? t('恢复模板', 'Restore template') : t('恢复默认', 'Restore default') }}
          </button>
        </div>
        <select
          :id="'role-' + row.key"
          :value="row.value"
          :disabled="!editable || !!busy"
          @change="onRoleChange(row.key, $event)"
        >
          <option value="">{{ t('脚本（不调用模型）', 'Script (no model call)') }}</option>
          <option value="manual">{{ t('人工交接', 'Manual handoff') }}</option>
          <option
            v-for="profile in profileOptions"
            :key="profile.id"
            :value="profile.id"
            :disabled="!!profileAgentIssue(profile, channels)"
            :title="profile.id"
          >
            {{ choiceNames.get(profile.id) }}
            {{ channelIssueLabel(profileAgentIssue(profile, channels)) }}
          </option>
          <option v-if="isUnknown(row.value)" :value="row.value" :title="row.value">
            {{ shortId(row.value) }}{{ t('（未知配置）', ' (unknown profile)') }}
          </option>
        </select>
        <p class="muted hint role-duty">{{ row.duty }}</p>
        <p v-if="row.display" class="profile-display" :title="row.profile?.id">
          {{ row.display.summary }}
        </p>
        <p
          v-else-if="row.unknown"
          class="profile-display profile-unknown"
          :title="row.value"
        >
          {{ t(`未知配置：${shortId(row.value)}（渠道/模型/强度/版本未知）`, `Unknown profile: ${shortId(row.value)} (channel/model/effort/version unknown)`) }}
        </p>
        <p v-else-if="row.value === 'manual'" class="profile-display">{{ t('人工交接', 'Manual handoff') }}</p>
        <p v-if="row.registrationIssue && !busy" class="negative hint">
          {{ channelIssueLabel(row.registrationIssue) }}{{ t('，请核对登记后重新选择模型版本。当前分工已保留。', '. Verify the channel and choose another model version. Your current assignment is preserved.') }}
        </p>

        <div v-if="editable && row.auto" class="profile-actions">
          <button
            type="button"
            class="btn btn-sm"
            :disabled="!!busy || !!channelsLoading || !!row.state?.busy"
            @click="emit('check-profile', { role: row.key, profile_id: row.value, kind: 'check' })"
          >
            {{ t('静态检查', 'Static check') }}
          </button>
          <button
            type="button"
            class="btn btn-sm"
            :disabled="!!busy || !!channelsLoading || !!row.state?.busy"
            @click="emit('check-profile', { role: row.key, profile_id: row.value, kind: 'probe' })"
          >
            {{ t('连接检查', 'Connection check') }}
          </button>
          <button
            type="button"
            class="btn btn-sm"
            :disabled="!!busy || !!channelsLoading || !!channelsError || !!row.registrationIssue || !!row.state?.busy || row.testBusy"
            @click="openTestConfirm(row)"
          >
            {{ t('真实试调', 'Live test') }}
          </button>
        </div>
        <div
          v-if="confirmRow && confirmRow.key === row.key"
          class="test-confirm"
          role="alertdialog"
          :aria-label="t('确认真实试调', 'Confirm live test')"
        >
          <p>{{ t('真实试调会实际调用模型，可能产生费用。确认试调？', 'A live test calls the real model and may incur charges. Confirm live test?') }}</p>
          <p class="test-target">
            {{ t('目标角色：', 'Target role: ') }}{{ confirmRow.label }} · {{ confirmRow.display?.summary }}
          </p>
          <p
            v-for="notice in confirmRow.profile ? trialNotices(confirmRow.profile) : []"
            :key="notice"
            class="confirm-handoff-note"
          >
            {{ notice }}
          </p>
          <div class="row">
            <button type="button" class="btn btn-sm" @click="testConfirm = null">{{ t('取消', 'Cancel') }}</button>
            <button
              type="button"
              class="btn btn-sm primary"
              :disabled="!!busy || !!confirmRow.state?.busy || confirmRow.testBusy"
              @click="confirmTest"
            >
              {{ t('确认试调', 'Confirm live test') }}
            </button>
          </div>
        </div>
        <p
          v-for="result in row.statuses"
          :key="result.kind"
          class="profile-status"
          :class="resultTone(result)"
          role="status"
        >
          {{ checkStatusText(result) }}
        </p>

        <template v-if="editable">
          <label class="field-label role-limit-label" :for="'role-limit-' + row.key">
            {{ t('角色调用上限', 'Role call limit') }}
          </label>
          <input
            :id="'role-limit-' + row.key"
            class="role-limit-input"
            :aria-label="row.label + t('调用上限', ' call limit')"
            type="text"
            inputmode="numeric"
            :placeholder="t('跟随共享（' + shownMaxCalls + '）', 'Shared (' + shownMaxCalls + ')')"
            :value="limitValue(row.key)"
            :disabled="!!busy"
            @input="onRoleLimitInput(row.key, $event)"
          />
          <p class="muted hint limit-hint">{{ t('留空跟随共享上限，0–10000 的整数。', 'Leave blank to follow the shared limit; integer from 0 to 10000.') }}</p>
          <p v-if="row.auto" class="muted hint effective-limit">
            {{ t('实际模型调用上限：', 'Effective model call limit: ') }}{{ effectiveLimitText(row.key) }}{{ t(' 次', ' calls') }}{{
              followsShared(row.key) ? t('（跟随共享）', ' (shared)') : ''
            }}
          </p>
        </template>
      </div>
    </div>

    <div class="field calls-field">
      <label class="field-label" for="design-max-calls">{{ t('模型最大调用次数', 'Max model calls') }}</label>
      <input
        id="design-max-calls"
        :value="shownMaxCalls"
        type="text"
        inputmode="numeric"
        :disabled="!editable || !!busy"
        @input="emit('update:maxCalls', limitInput($event))"
      />
      <p class="muted hint">
        <template v-if="editable">{{ t('整个任务共享调用上限，人工和脚本不计入；角色单独上限留空时跟随此值。', 'Shared call limit for the whole run; manual and script roles do not count. Blank role limits inherit this value.') }}</template>
        <template v-else>{{ t('批测与复现仅由脚本执行，不调用模型，max_calls 固定为 0。', 'Batch and replay runs use scripts only, call no models, and fix max_calls at 0.') }}</template>
      </p>
    </div>
  </section>
</template>

<style scoped>
.wizard-panel {
  min-width: 0;
}
.section-head-sm {
  justify-content: space-between;
  align-items: baseline;
  gap: 6px 12px;
  margin-bottom: 10px;
}
.section-head-sm .form-title {
  margin: 0;
}
.form-title {
  font-size: 15px;
  font-weight: 650;
  margin: 0 0 12px;
  color: var(--ink);
}
.hint {
  font-size: 12px;
  margin: 4px 0 0;
  line-height: 1.5;
}
.script-note {
  margin-top: 8px;
  padding: 8px 10px;
  border-left: 3px solid var(--accent);
  background: color-mix(in srgb, var(--accent) 7%, var(--surface));
  border-radius: 0 8px 8px 0;
  font-size: 12.5px;
  color: var(--soft);
}
.team-template-box {
  margin-top: 10px;
  padding: 10px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: var(--surface-alt);
  min-width: 0;
}
.template-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 8px 12px;
}
.template-select-field {
  flex: 1 1 200px;
  min-width: 0;
}
.template-actions {
  gap: 6px;
  flex-wrap: wrap;
}
.channel-error,
.team-template-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 8px;
  padding: 7px 9px;
  border-radius: 8px;
  border: 1px solid var(--line);
  background: var(--control);
  font-size: 12px;
  color: var(--muted);
}
.team-template-preview {
  overflow-wrap: anywhere;
}
.team-template-applied {
  color: var(--accent);
}
.team-status {
  margin-top: 8px;
}
.team-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 8px;
  padding: 8px 10px;
  border-radius: 9px;
  border: 1px solid var(--line);
  background: var(--surface-alt);
  font-size: 12.5px;
  color: var(--soft);
}
.role-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 12px 14px;
  margin-top: 10px;
}
.field {
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.role-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  margin-bottom: 4px;
}
.role-head .field-label {
  margin: 0;
}
.field-label {
  display: block;
  font-size: 12px;
  color: var(--muted);
  margin-bottom: 4px;
}
.field select,
.field input:not([type='checkbox']) {
  width: 100%;
}
.role-reset {
  padding: 2px 7px;
  font-size: 11px;
  flex: none;
}
.role-duty {
  margin-top: 3px;
  font-size: 11.5px;
}
.profile-display {
  margin: 4px 0 0;
  padding: 5px 7px;
  border-radius: 7px;
  background: var(--control);
  border: 1px solid var(--line);
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--soft);
  overflow-wrap: anywhere;
}
.profile-unknown {
  background: color-mix(in srgb, var(--amber) 10%, var(--surface));
  color: var(--amber);
}
.profile-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 5px;
}
.profile-actions .btn {
  padding: 3px 7px;
  font-size: 11.5px;
}
.test-confirm {
  margin-top: 6px;
  padding: 7px 8px;
  border: 1px solid color-mix(in srgb, var(--amber) 40%, var(--line));
  border-radius: 8px;
  background: color-mix(in srgb, var(--amber) 8%, var(--surface));
  color: var(--soft);
  font-size: 12px;
  line-height: 1.5;
}
.test-confirm p {
  margin: 0 0 6px;
}
.test-confirm .test-target {
  margin: 0 0 6px;
  overflow-wrap: anywhere;
}
.test-confirm .btn {
  padding: 3px 8px;
  font-size: 11.5px;
}
.profile-status {
  margin: 5px 0 0;
  font-size: 12px;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.role-limit-label {
  margin-top: 7px;
  margin-bottom: 2px;
}
.limit-hint {
  margin-top: 2px;
  font-size: 11px;
}
.calls-field {
  margin-top: 12px;
  max-width: 280px;
}
@media (max-width: 620px) {
  .template-controls {
    align-items: stretch;
  }
  .template-actions .btn {
    flex: 1 1 auto;
  }
  .role-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
