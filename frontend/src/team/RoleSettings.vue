<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { command, get } from '../api'
import {
  ROLE_DEFINITIONS,
  ROLE_KEYS,
  defaultRoles,
  errorMessage,
  normalizeRoles,
  profileChoiceLabels,
  savedId,
  shortId,
  type RoleKey,
  type Roles,
  type TeamProfile,
} from './team'
import {
  applyEffort,
  applyModel,
  channelModelOptions,
  channelProvider,
  channelValue,
  defaultRoleLimits,
  defaultRowSelections,
  isChannelValue,
  missingChannelRoles,
  normalizeChannels,
  normalizeTeams,
  parseRoleLimits,
  planBindings,
  roleLimitsInputs,
  roleWayOptions,
  sanitizeLinkage,
  type BindingPlan,
  type Channel,
  type RowSelections,
  type TeamTemplate,
} from './settings-logic'
import {
  isAgentDefaultModel,
  modelOptionLabel,
  profileModelLabel,
} from './agent-display'
import {
  agentChannelIssue,
  profileAgentIssue,
  selectAgentChannel,
} from './agent-logic'
import {
  agentIssueEn,
  bi,
  errorPair,
  modelDetailLabelEn,
  modelOptionLabelEn,
  profileChoiceLabelsEn,
  profileLabelEn,
  roleDutyEn,
  roleLabelEn,
  roleOptionLabelEn,
  templateSummaryPartEn,
  translateErrorEn,
  type BiText,
} from './i18n-text'
import { t } from '../studio/i18n'
import ResponsiveModelSelect from './ResponsiveModelSelect.vue'
import type { ModelPickerOption } from './ModelPicker.vue'

const props = defineProps<{ profiles: TeamProfile[] }>()
const emit = defineEmits<{ 'scroll-model-center': [] }>()
const cache = useQueryClient()
const roles = reactive<Roles>(defaultRoles())
const limits = reactive(defaultRoleLimits())
const selections = reactive<RowSelections>(defaultRowSelections())
const notice = ref<BiText | null>(null)
const error = ref<BiText | null>(null)
const saving = ref(false)
const created = ref<TeamProfile[]>([])
const allProfiles = computed(() => {
  const known = new Set(props.profiles.map((profile) => profile.id))
  return [
    ...props.profiles,
    ...created.value.filter((profile) => !known.has(profile.id)),
  ]
})
const profileLabels = computed(() => profileChoiceLabels(allProfiles.value))
const profileLabelsEn = computed(() => profileChoiceLabelsEn(allProfiles.value))
const teamQuery = useQuery({
  queryKey: ['team'],
  queryFn: async () => normalizeRoles(await get<Roles>('/api/studio/team')),
})
const channelsQuery = useQuery({
  queryKey: ['channels'],
  queryFn: async () => normalizeChannels(await get<Channel[]>('/api/studio/channels')),
})
const teamsQuery = useQuery({
  queryKey: ['teams'],
  queryFn: async () => normalizeTeams(await get<TeamTemplate[]>('/api/studio/teams')),
})
const channels = computed(() => channelsQuery.data.value ?? [])
const teams = computed(() => teamsQuery.data.value ?? [])
const missingRoles = computed(() =>
  channelsQuery.data.value === undefined
    ? []
    : missingChannelRoles(roles, channels.value),
)
const channelErrors = computed(() => {
  const errors: BiText[] = missingRoles.value.map((key) => {
    const role = ROLE_DEFINITIONS.find((item) => item.key === key)
    const value = roles[key]
    const provider = channelProvider(value)
    const channel = channels.value.find((item) => item.provider === provider)
    const issue = channel?.agent && agentChannelIssue(channel) !== ''
      ? agentChannelIssue(channel)
      : ''
    return bi(
      `「${role?.label ?? key}」的模型通道不可用，请重新选择${issue ? `（${issue}）` : ''}`,
      `Model channel for "${role ? roleLabelEn(role.key) : key}" is unavailable. Select another one${issue ? ` (${agentIssueEn(issue)})` : ''}`,
    )
  })
  for (const key of ROLE_KEYS) {
    const value = roles[key]
    if (value === '' || value === 'manual' || isChannelValue(value)) continue
    const profile = allProfiles.value.find((item) => item.id === value)
    const issue = profile ? profileAgentIssue(profile, channels.value) : ''
    if (profile && issue !== '') {
      const role = ROLE_DEFINITIONS.find((item) => item.key === key)
      errors.push(bi(
        `「${role?.label ?? key}」的模型配置不可用，请重新选择（${issue}）`,
        `Profile for "${role ? roleLabelEn(role.key) : key}" is unavailable. Select another one (${agentIssueEn(issue)})`,
      ))
    }
  }
  return errors
})
const limitCheck = computed(() => parseRoleLimits(limits))
function limitErrorZh(key: RoleKey): string {
  return limitCheck.value.errors[key] ?? ''
}
function limitErrorEn(key: RoleKey): string {
  return translateErrorEn(limitCheck.value.errors[key] ?? '')
}
const templateName = ref('')
const templateNotice = ref<BiText | null>(null)
const templateError = ref<BiText | null>(null)
const savingTemplate = ref(false)
const copyingId = ref('')
const copyName = ref('')
const copying = ref(false)
const busy = computed(() => saving.value || savingTemplate.value || copying.value)
const waitingForDefaults = computed(() => teamQuery.data.value === undefined)
const dirty = new Set<RoleKey>()
let revision = 0

function edit(key?: RoleKey) {
  revision++
  if (key) dirty.add(key)
  notice.value = null
  templateNotice.value = null
}

watch(
  () => teamQuery.data.value,
  (data) => {
    if (!data) return
    for (const key of ROLE_KEYS) {
      if (!dirty.has(key)) roles[key] = data[key]
    }
  },
  { immediate: true },
)
watch(
  () => channelsQuery.data.value,
  (list) => {
    if (!list) return
    const result = sanitizeLinkage(list, roles, selections)
    Object.assign(roles, result.roles)
    for (const key of ROLE_KEYS) {
      selections[key].model = result.selections[key].model
      selections[key].effort = result.selections[key].effort
    }
  },
  { immediate: true, deep: true },
)

function scrollToModelCenter() {
  emit('scroll-model-center')
}

function wayOptions(key: RoleKey) {
  return roleWayOptions(allProfiles.value, channels.value, roles[key])
}

function activeChannel(key: RoleKey): Channel | undefined {
  const value = roles[key]
  if (!isChannelValue(value)) return undefined
  const channel = channels.value.find((item) => item.provider === channelProvider(value))
  return channel && agentChannelIssue(channel) === '' ? channel : undefined
}

function effortOptions(key: RoleKey): string[] {
  const channel = activeChannel(key)
  const model = channelModelOptions(channel).find((item) => item.id === selections[key].model)
  return model?.efforts ?? []
}

function inactiveModelHint(key: RoleKey): string {
  const value = roles[key]
  if (value === '') return '固定脚本执行'
  if (value === 'manual') return '人工回复'
  if (isChannelValue(value)) return '模型通道不可用，请重新选择'
  const profile = allProfiles.value.find((item) => item.id === value)
  if (!profile) return '已存配置'
  if (profile.mode === 'manual') return '人工交接'
  return profile.model ? profileModelLabel(profile.model) : '已存配置'
}

function inactiveModelHintEn(key: RoleKey): string {
  const value = roles[key]
  if (value === '') return 'Fixed script'
  if (value === 'manual') return 'Manual reply'
  if (isChannelValue(value)) return 'Model channel unavailable. Select another one.'
  const profile = allProfiles.value.find((item) => item.id === value)
  if (!profile) return 'Saved profile'
  if (profile.mode === 'manual') return 'Manual handoff'
  return profile.model ? modelDetailLabelEn(profile.model) : 'Saved profile'
}

function inactiveEffortHint(key: RoleKey): string {
  const value = roles[key]
  if (value === '' || value === 'manual') return '—'
  const profile = allProfiles.value.find((item) => item.id === value)
  if (!profile || profile.mode === 'manual') return '—'
  if (isAgentDefaultModel(profile.model)) return '智能体自身决定'
  return profile.effort || (profile.model ? '默认（服务决定）' : '—')
}

function inactiveEffortHintEn(key: RoleKey): string {
  const value = roles[key]
  if (value === '' || value === 'manual') return '—'
  const profile = allProfiles.value.find((item) => item.id === value)
  if (!profile || profile.mode === 'manual') return '—'
  if (isAgentDefaultModel(profile.model)) return 'Agent decides'
  return profile.effort || (profile.model ? 'Default (service decides)' : '—')
}

function onWay(key: RoleKey, event: Event) {
  edit(key)
  const value = (event.target as HTMLSelectElement).value
  notice.value = null
  error.value = null
  const channel = channels.value.find((item) => item.provider === channelProvider(value))
  if (isChannelValue(value) && channel) {
    if (agentChannelIssue(channel) !== '') {
      roles[key] = value
      selections[key].model = ''
      selections[key].effort = ''
      error.value = bi(
        '该模型通道当前不可用，请重新选择。',
        'This model channel is currently unavailable. Select another one.',
      )
      return
    }
    roles[key] = channelValue(channel.provider)
    const next = selectAgentChannel(channel, selections[key])
    selections[key].model = next.model
    selections[key].effort = next.effort
  } else {
    roles[key] = value
    selections[key].model = ''
    selections[key].effort = ''
  }
}

function modelPickerOptions(key: RoleKey): ModelPickerOption[] {
  return [
    { value: '', label: t('请选择模型', 'Select a model') },
    ...channelModelOptions(activeChannel(key)).map((model) => ({
      value: model.id,
      label: t(modelOptionLabel(model.id), modelOptionLabelEn(model.id)),
    })),
  ]
}

function effortPickerOptions(key: RoleKey): ModelPickerOption[] {
  return [
    {
      value: '',
      label: isAgentDefaultModel(selections[key].model)
        ? t('智能体自身决定', 'Agent decides')
        : t('默认（服务决定）', 'Default (service decides)'),
    },
    ...effortOptions(key).map((effort) => ({ value: effort, label: effort })),
  ]
}

function setModel(key: RoleKey, value: string) {
  edit(key)
  const next = applyModel(activeChannel(key), selections[key], value)
  selections[key].model = next.model
  selections[key].effort = next.effort
}

function onModel(key: RoleKey, event: Event) {
  setModel(key, (event.target as HTMLSelectElement).value)
}

function setEffort(key: RoleKey, value: string) {
  edit(key)
  const next = applyEffort(activeChannel(key), selections[key], value)
  selections[key].model = next.model
  selections[key].effort = next.effort
}

function onEffort(key: RoleKey, event: Event) {
  setEffort(key, (event.target as HTMLSelectElement).value)
}

function onLimit(key: RoleKey, event: Event) {
  edit()
  limits[key] = (event.target as HTMLInputElement).value
}

async function executePlan(plan: BindingPlan): Promise<Roles> {
  const started = revision
  const next: Roles = { ...plan.resolved }
  for (const pending of plan.pending) {
    const answer = await command<{ ok?: boolean; id?: string }>(
      'profiles',
      'save',
      pending.payload,
    )
    const id = savedId(answer)
    for (const role of pending.roles) next[role] = id
    created.value = [
      ...created.value.filter((profile) => profile.id !== id),
      { id, ...pending.payload },
    ]
  }
  if (plan.pending.length) {
    await cache.invalidateQueries({ queryKey: ['profiles'] })
  }
  if (started !== revision) return next
  Object.assign(roles, next)
  for (const key of ROLE_KEYS) {
    selections[key].model = ''
    selections[key].effort = ''
  }
  return next
}

async function resolveRoles(): Promise<Roles> {
  const plan = planBindings(
    roles,
    selections,
    channels.value,
    allProfiles.value,
  )
  if (!plan.ok) throw new Error(plan.errors.join('；'))
  return executePlan(plan)
}

function roleValueLabel(value: string): string {
  if (value === '') return '脚本'
  if (value === 'manual') return '人工'
  return profileLabels.value.get(value) ?? `配置 ${shortId(value)}`
}

function roleValueLabelEn(value: string): string {
  if (value === '') return 'Script'
  if (value === 'manual') return 'Manual'
  return profileLabelEn(value, allProfiles.value, profileLabelsEn.value)
}

function templateSummary(team: TeamTemplate): string {
  return ROLE_DEFINITIONS.map((role) => {
    const limit = team.role_limits[role.key]
    const suffix = limit !== undefined ? ` ≤${limit}` : ''
    return `${role.label}:${roleValueLabel(team.roles[role.key])}${suffix}`
  }).join(' · ')
}

function templateSummaryEn(team: TeamTemplate): string {
  return ROLE_DEFINITIONS.map((role) =>
    templateSummaryPartEn(
      role,
      team.roles[role.key],
      team.role_limits[role.key],
      allProfiles.value,
      profileLabelsEn.value,
    ),
  ).join(' · ')
}

function applyTemplate(team: TeamTemplate) {
  edit()
  for (const key of ROLE_KEYS) dirty.add(key)
  templateError.value = null
  templateNotice.value = null
  Object.assign(roles, normalizeRoles(team.roles))
  const inputs = roleLimitsInputs(team.role_limits)
  for (const key of ROLE_KEYS) {
    limits[key] = inputs[key]
    selections[key].model = ''
    selections[key].effort = ''
  }
  copyingId.value = ''
  copyName.value = ''
  templateNotice.value = bi(
    `已切换到团队模板「${team.name}」，可继续调整后保存默认或另存模板。`,
    `Switched to team template "${team.name}". Keep adjusting, then save defaults or save another template.`,
  )
}

function startCopy(team: TeamTemplate) {
  templateError.value = null
  templateNotice.value = null
  copyingId.value = team.id
  copyName.value = t(`${team.name} 副本`, `${team.name} copy`)
}

function cancelCopy() {
  copyingId.value = ''
  copyName.value = ''
  templateError.value = null
}

async function saveCopy(team: TeamTemplate) {
  if (busy.value) return
  templateError.value = null
  templateNotice.value = null
  const name = copyName.value.trim()
  if (!name) {
    templateError.value = bi('请填写副本名称', 'Enter a duplicate name')
    return
  }
  copying.value = true
  try {
    const answer = await command<{ ok?: boolean; id?: string }>('teams', 'save', {
      name,
      roles: normalizeRoles(team.roles),
      role_limits: team.role_limits,
    })
    savedId(answer)
    await cache.invalidateQueries({ queryKey: ['teams'] })
    copyingId.value = ''
    copyName.value = ''
    templateNotice.value = bi(
      `已复制为「${name}」，可在模板列表切换或继续调整。`,
      `Duplicated as "${name}". Switch to it in the template list or keep adjusting.`,
    )
  } catch (e) {
    templateError.value = errorPair(e)
  } finally {
    copying.value = false
  }
}

async function saveTemplate() {
  if (busy.value || waitingForDefaults.value) return
  const started = revision
  templateError.value = null
  templateNotice.value = null
  const name = templateName.value.trim()
  if (!name) {
    templateError.value = bi('请填写团队模板名称', 'Enter a team template name')
    return
  }
  const parsed = parseRoleLimits(limits)
  if (!parsed.ok) {
    const messages = ROLE_KEYS.map((key) => parsed.errors[key]).filter(
      (value): value is string => typeof value === 'string',
    )
    const unique = [...new Set(messages)]
    templateError.value = bi(
      `角色上限无效：${unique.join('；')}`,
      `Invalid role limits: ${unique.map((message) => translateErrorEn(message)).join('; ')}`,
    )
    return
  }
  savingTemplate.value = true
  try {
    const resolved = await resolveRoles()
    const answer = await command<{ ok?: boolean; id?: string }>('teams', 'save', {
      name,
      roles: { ...resolved },
      role_limits: parsed.limits,
    })
    const id = savedId(answer)
    await cache.invalidateQueries({ queryKey: ['teams'] })
    if (templateName.value === name) templateName.value = ''
    templateNotice.value = bi(
      `已保存团队模板（${shortId(id)}），可切换或复制换名。`,
      `Team template saved (${shortId(id)}). Switch to it or duplicate it with a new name.`,
    )
    if (revision !== started) {
      templateNotice.value = bi(
        `${templateNotice.value.zh}仍有未保存的修改。`,
        `${templateNotice.value.en} Unsaved changes remain.`,
      )
    }
  } catch (e) {
    templateError.value = errorPair(e)
  } finally {
    savingTemplate.value = false
  }
}

async function save() {
  if (busy.value || waitingForDefaults.value) return
  const started = revision
  error.value = null
  notice.value = null
  saving.value = true
  try {
    const resolved = await resolveRoles()
    await command('team', 'save', { roles: { ...resolved } })
    for (const key of ROLE_KEYS) {
      if (roles[key] === resolved[key]) dirty.delete(key)
      else dirty.add(key)
    }
    await cache.invalidateQueries({ queryKey: ['team'] })
    await cache.invalidateQueries({ queryKey: ['preferences'] })
    notice.value = started === revision
      ? bi(
          '已保存角色默认，新任务与模板会复制当前分工。',
          'Role defaults saved. New jobs and templates will copy these assignments.',
        )
      : bi(
          '已保存提交时的分工，仍有未保存的修改。',
          'Saved the assignments from submission time. Unsaved changes remain.',
        )
  } catch (e) {
    error.value = errorPair(e)
  } finally {
    saving.value = false
  }
}
</script>
<template>
<section class="panel stack role-settings">
<div class="headline">
<div>
<div class="eyebrow">{{ t('团队编排','TEAM ORCHESTRATION') }}</div>
<h2>{{ t('研究角色默认', 'Research role defaults') }}</h2>
<p class="muted">{{ t('默认分工按项目保存，重启或切换运行后继续复用。变更只影响新任务。脚本为固定默认执行方式，人工表示在待交接时手动回复。', 'Default roles are saved per project across restarts. Only new studies use your changes. Script is the fixed default execution mode and Manual means replying manually when a handoff is waiting.') }}</p>
</div>
<button type="button" class="textlink inline-link" @click="scrollToModelCenter">{{ t('前往模型中心 ↓', 'Go to Model center ↓') }}</button>
</div>
<p v-if="teamQuery.isPending.value" class="muted">{{ t('正在读取默认分工…', 'Loading default assignments…') }}</p>
<p v-if="teamQuery.isError.value" class="negative">{{ t('读取失败：', 'Failed to load: ') }}{{ errorMessage(teamQuery.error.value) }} <button type="button" class="textlink" @click="teamQuery.refetch()">{{ t('重试', 'Retry') }}</button></p>
<p v-if="channelsQuery.isError.value" class="negative channel-warning">{{ t('模型通道读取失败，仍可选择脚本、人工或已存配置；请在下方模型中心重试刷新。', 'Failed to load model channels. Scripts, manual handoff or saved profiles are still available; retry from the Model center below.') }}</p>
<div class="role-matrix" role="group" :aria-label="t('角色矩阵', 'Role matrix')">
<div class="matrix-head" aria-hidden="true"><span>{{ t('角色', 'Role') }}</span><span>{{ t('方式', 'Handler') }}</span><span>{{ t('模型', 'Model') }}</span><span>{{ t('强度', 'Effort') }}</span><span>{{ t('角色上限', 'Role limit') }}</span></div>
<div v-for="role in ROLE_DEFINITIONS" :key="role.key" class="matrix-row">
<div class="role-cell"><strong>{{ t(role.label, roleLabelEn(role.key)) }}</strong><small>{{ t(role.duty, roleDutyEn(role.key)) }}</small></div>
<label class="matrix-field"><span class="field-tag">{{ t('方式', 'Handler') }}</span>
<select :aria-label="t(`角色 ${role.label}`, `Role ${roleLabelEn(role.key)}`)" :value="roles[role.key]" @change="onWay(role.key, $event)">
<option v-for="option in wayOptions(role.key)" :key="option.value" :value="option.value">{{ t(option.label, roleOptionLabelEn(option, allProfiles, channels)) }}</option>
</select>
</label>
<template v-if="activeChannel(role.key)">
<label class="matrix-field"><span class="field-tag">{{ t('模型', 'Model') }}</span>
<ResponsiveModelSelect
  :ariaLabel="t(`${role.label} 模型`, `${roleLabelEn(role.key)} model`)"
  :model-value="selections[role.key].model"
  :options="modelPickerOptions(role.key)"
  @update:model-value="setModel(role.key, $event)"
/>
</label>
<label class="matrix-field"><span class="field-tag">{{ t('强度', 'Effort') }}</span>
<ResponsiveModelSelect
  :ariaLabel="t(`${role.label} 强度`, `${roleLabelEn(role.key)} effort`)"
  :model-value="selections[role.key].effort"
  :options="effortPickerOptions(role.key)"
  :disabled="!selections[role.key].model || isAgentDefaultModel(selections[role.key].model)"
  @update:model-value="setEffort(role.key, $event)"
/>
</label>
</template>
<template v-else>
<div class="matrix-static"><span class="field-tag">{{ t('模型', 'Model') }}</span><span class="muted">{{ t(inactiveModelHint(role.key), inactiveModelHintEn(role.key)) }}</span></div>
<div class="matrix-static"><span class="field-tag">{{ t('强度', 'Effort') }}</span><span class="muted">{{ t(inactiveEffortHint(role.key), inactiveEffortHintEn(role.key)) }}</span></div>
</template>
<label class="matrix-field limit-field"><span class="field-tag">{{ t('角色上限', 'Role limit') }}</span>
<span class="limit-wrap"><input :aria-label="t(`角色上限 ${role.label}`, `Role limit ${roleLabelEn(role.key)}`)" :value="limits[role.key]" :placeholder="t('默认', 'Default')" inputmode="numeric" @input="onLimit(role.key, $event)" /><small>{{ t('次', '×') }}</small></span>
<small class="limit-hint">{{ t('留空跟随共享上限', 'Blank follows the shared limit') }}</small>
<small v-if="limitCheck.errors[role.key]" class="limit-error negative">{{ t(limitErrorZh(role.key), limitErrorEn(role.key)) }}</small>
</label>
</div>
</div>
<p class="muted matrix-note">{{ t('角色上限可填 0–10000 的整数，留空跟随共享调用上限；「保存默认分工」沿用旧接口只写入角色分工，角色上限随团队模板保存。', 'Role limits accept integers from 0 to 10000; leave blank to follow the shared call limit. "Save role defaults" uses the original endpoint and writes role assignments only; role limits are saved with team templates.') }}</p>
<p v-if="channelErrors.length" role="alert" class="negative">{{ channelErrors.map((item) => t(item.zh, item.en)).join(t('；', '; ')) }}</p>
<p v-if="error" role="alert" class="negative">{{ t(error.zh, error.en) }}</p>
<div class="row matrix-actions">
<button type="button" class="btn primary" :disabled="busy || waitingForDefaults" @click="save">{{ t('保存默认分工', 'Save role defaults') }}</button>
<span class="muted">{{ t('负责人、研究员、算法、审查、复盘分别对应不同阶段的交接角色。', 'Lead, Researcher, Engineer, Reviewer and Analyst correspond to handoff roles at different stages.') }}</span>
</div>
<p role="status" class="positive">{{ notice ? t(notice.zh, notice.en) : '' }}</p>
<section class="team-templates stack" :aria-label="t('团队模板', 'Team templates')">
<div class="headline">
<div><h3>{{ t('团队模板', 'Team templates') }}</h3><p class="muted">{{ t('保存当前角色分工与角色上限，之后可切换回编辑或复制换名。团队模板按项目保存，更新时仍可选择旧版本。', 'Save the current role assignments and role limits to switch back later or duplicate under a new name. Team templates are saved per project. Previous versions remain available.') }}</p></div>
</div>
<div class="template-save-row">
<input :aria-label="t('团队模板名称', 'Team template name')" v-model.trim="templateName" :placeholder="t('例 · 稳健研究组', 'e.g. Stable research team')" maxlength="100" />
<button type="button" class="btn" :disabled="busy || waitingForDefaults" @click="saveTemplate">{{ t('存为团队模板', 'Save as team template') }}</button>
</div>
<p v-if="templateError" role="alert" class="negative">{{ t(templateError.zh, templateError.en) }}</p>
<p v-if="templateNotice" role="status" class="positive">{{ t(templateNotice.zh, templateNotice.en) }}</p>
<p v-if="teamsQuery.isError.value" class="negative">{{ t('读取失败：', 'Failed to load: ') }}{{ errorMessage(teamsQuery.error.value) }} <button type="button" class="textlink" @click="teamsQuery.refetch()">{{ t('重试', 'Retry') }}</button></p>
<p v-else-if="!teamsQuery.isPending.value && !teams.length" class="muted">{{ t('还没有团队模板。调整上方矩阵后可存为模板，便于之后切换或复制。', 'No team templates yet. Adjust the matrix above and save it as a template to switch or duplicate later.') }}</p>
<div v-for="team in teams" :key="team.id" class="team-template-entry">
<div class="template-info"><div class="template-heading"><strong>{{ team.name }}</strong><small class="muted template-version">{{ t(`版本 ${shortId(team.id) || '未知'}`, `Version ${shortId(team.id) || 'unknown'}`) }}</small></div><p class="muted">{{ t(templateSummary(team), templateSummaryEn(team)) }}</p></div>
<div class="template-actions">
<button type="button" class="btn" @click="applyTemplate(team)">{{ t('切换', 'Switch') }}</button>
<button type="button" class="btn" :disabled="copying" @click="startCopy(team)">{{ t('复制', 'Duplicate') }}</button>
</div>
<div v-if="copyingId === team.id" class="copy-box">
<input :aria-label="t(`副本名称 ${team.name}`, `Duplicate name ${team.name}`)" :disabled="copying" v-model.trim="copyName" maxlength="100" :placeholder="t('输入新名称', 'Enter a new name')" />
<button type="button" class="btn primary" :disabled="busy" @click="saveCopy(team)">{{ t('保存副本', 'Save duplicate') }}</button>
<button type="button" class="btn" :disabled="copying" @click="cancelCopy">{{ t('取消', 'Cancel') }}</button>
</div>
</div>
</section>
</section>
</template>
<style scoped>
.role-settings{gap:16px;container-type:inline-size}
.inline-link{padding:0;border:0;background:none;text-decoration:underline;white-space:nowrap}
.channel-warning{font-size:13px}
.role-matrix{display:grid;gap:8px}
.matrix-head,.matrix-row{display:grid;grid-template-columns:minmax(150px,1.15fr) minmax(150px,1.25fr) minmax(120px,1fr) minmax(105px,.85fr) minmax(140px,1fr);gap:12px;align-items:center}
.matrix-head{padding:0 12px;font-size:12px;color:var(--muted);font-weight:600}
.matrix-row{border:1px solid var(--line);border-radius:12px;padding:12px;background:var(--surface-alt, #152131)}
.matrix-row:hover{border-color:color-mix(in srgb,var(--accent) 32%,var(--line))}
.role-cell{display:grid;gap:3px;min-width:0}
.role-cell small{line-height:1.45}
.matrix-field{display:grid;gap:5px;min-width:0;font-weight:550}
.matrix-field select,.matrix-field input{width:100%;font-weight:400}
.field-tag{display:none;font-size:11px;letter-spacing:.5px;color:var(--muted);font-weight:600}
.matrix-static{display:grid;gap:5px;min-width:0;font-size:13px}
.limit-wrap{display:flex;align-items:center;gap:6px}
.limit-wrap input{text-align:right}
.limit-wrap small{flex:0 0 auto}
.limit-hint{font-size:11px;line-height:1.3}
.matrix-note{font-size:12px;line-height:1.7}
.matrix-actions{gap:12px}
.team-templates{border-top:1px solid var(--line);padding-top:16px;gap:10px}
.template-save-row{display:flex;gap:10px;flex-wrap:wrap}
.template-save-row input{flex:1 1 220px}
.team-template-entry{display:flex;justify-content:space-between;gap:12px;align-items:flex-start;border-top:1px solid var(--line);padding-top:10px;flex-wrap:wrap}
.template-actions{flex:0 0 auto;display:flex;gap:8px}
.copy-box{flex:1 1 100%;display:flex;gap:8px;flex-wrap:wrap;background:var(--control, #0b131f);border:1px solid var(--line);border-radius:10px;padding:10px}
.copy-box input{flex:1 1 200px}
.template-info{min-width:0;display:grid;gap:4px}
.template-heading{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}
.template-version{font-size:12px;font-family:var(--mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace)}
.template-info p{font-size:12px;line-height:1.6;overflow-wrap:anywhere}
@container (max-width: 780px){
.matrix-head{display:none}
.matrix-row{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 14px;padding:14px}
.role-cell{grid-column:1/-1}
.field-tag{display:block}
.matrix-static{gap:4px}
}
@media(max-width:1000px){
.matrix-head{display:none}
.matrix-row{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 14px;padding:14px}
.role-cell{grid-column:1/-1}
.field-tag{display:block}
.matrix-static{gap:4px}
}
@media(max-width:560px){
.matrix-row{grid-template-columns:1fr}
.matrix-actions .btn{width:100%}
}
</style>
