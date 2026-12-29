<script setup lang="ts">
import { channelIssueLabel, handoffNotices } from '../studio/profile-text'
import { CommandNotice } from '../command-notice'
import { computed, inject, nextTick, reactive, ref, shallowRef, watch } from 'vue'
import { routeLocationKey, routerKey } from 'vue-router'
import { Play, Save } from 'lucide-vue-next'
import { command, get } from '../api'
import { t } from '../studio/i18n'
import GuideButton from '../studio/GuideButton.vue'
import QuickGuide from '../studio/QuickGuide.vue'
import { invalidatesProfile, registrationIssue } from '../team/team'
import { profileAgentIssue } from '../team/agent-logic'
import type {
  DesignRoles,
  JobConfig,
  JobStartPayload,
  Profile,
  ProfileCheckResult,
  ProfileCheckState,
  StudioOptions,
} from './types'
import { candidateCount, normalizeConfig, trialLimit, validateConfig } from './logic'
import {
  explainReason,
  isAutoProfile,
  normalizeRoleLimitInputs,
  parseChannels,
  parseTeamTemplates,
  profileDisplay,
  shortId,
  versionNames,
  type ChannelInfo,
  type RoleLimitInputs,
  type TeamTemplateInfo,
} from './wizard/studio21'
import {
  DEFAULT_MAX_CALLS,
  MAX_HYPOTHESIS_CHARS,
  ROLE_KEYS,
  buildDesignPayload,
  effectiveLimit,
  emptyRoles,
  normalizeDesignConfig,
  normalizeRoles,
  parseTeamResponse,
  roleTitle,
  rolesHaveAutomaticCall,
  unicodeLength,
  validateDesign,
  type RoleKey,
} from './wizard/design'
import TeamSection from './wizard/TeamSection.vue'
import HypothesisDesigner from './HypothesisDesigner.vue'
import { title as designTitle, type PluginDraft } from './hypothesis'

const props = defineProps<{
  initial: JobConfig
  profiles: Profile[] | null
  options: StudioOptions | null
  optionsError: string | null
  startBusy: boolean
  templateBusy: boolean
  error: string | null
  notice: string | null
  source?: 'new' | 'template' | 'clone'
}>()
const emit = defineEmits<{
  submit: [payload: JobStartPayload]
  'submit-design': [config: JobStartPayload, draft: PluginDraft]
  'save-template': [payload: {name: string; config: JobConfig}]
  'refresh-profiles': []
  cancel: []
}>()

const route = inject(routeLocationKey, null) as { query?: Record<string, unknown> } | null
const router = inject(routerKey, null) as { push?: (to: string) => unknown } | null
function queryValue(key: string): string {
  const raw = route?.query?.[key]
  const value = Array.isArray(raw) ? raw[0] : raw
  return value === null || value === undefined ? '' : String(value).trim()
}
function onModeLink(event: MouseEvent, href: string) {
  if (!router || typeof router.push !== 'function') return
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
  event.preventDefault()
  void router.push(href.replace(/^#/, ''))
}
const routeSource =
  queryValue('template') !== ''
    ? 'template'
    : queryValue('clone') !== ''
      ? 'clone'
      : queryValue('legacy') === '1'
        ? 'legacy'
        : ''
const origin = props.source ?? routeSource

const normalizedInitial = normalizeConfig(props.initial)
const initialDesign = normalizeDesignConfig(props.initial.design)
const designActive = ref(initialDesign !== null)
const initialFields = { ...normalizedInitial }
delete initialFields.design
const form = reactive(initialFields)
const designRoles = ref<DesignRoles>(initialDesign ? { ...initialDesign.roles } : emptyRoles())
const designMaxCalls = ref<number | string>(
  initialDesign ? initialDesign.max_calls : DEFAULT_MAX_CALLS,
)
const designHypothesis = ref(initialDesign ? initialDesign.hypothesis : '')
const designHypothesisLength = computed(() => unicodeLength(designHypothesis.value))
// Match the line breaks recognized by Python, including Unicode separators.
const multilineHypothesis = computed(() =>
  /[\r\n\v\f\x1c-\x1e\u0085\u2028\u2029]/.test(designHypothesis.value),
)
const roleLimits = ref<RoleLimitInputs>(
  initialDesign ? normalizeRoleLimitInputs(initialDesign.role_limits) : {},
)
const rolesExplicit = ref(
  !!initialDesign &&
    (origin === 'template' ||
      origin === 'clone' ||
      ROLE_KEYS.some((key) => initialDesign.roles[key] !== '')),
)
const editedRoles = new Set<RoleKey>()

const teamRoles = ref<DesignRoles | null>(null)
const teamLoading = ref(false)
const teamLoaded = ref(false)
const teamError = ref('')
const channels = ref<ChannelInfo[]>([])
const rawChannels = shallowRef<unknown>([])
const channelsError = ref('')
const channelsLoading = ref(false)
const teamTemplates = ref<TeamTemplateInfo[]>([])
const teamTemplatesLoading = ref(false)
const teamTemplatesError = ref('')
const selectedTeamTemplateId = ref('')
const appliedTeamTemplateId = ref('')
const profileChecks = ref<Record<string, ProfileCheckState>>({})
const confirmationEpoch = ref(0)

type StepTopic = 'research' | 'roles' | 'budget'
type IssueTarget = 'name' | 'plugin' | 'roles' | 'budget'
type StepMode = 'continuous' | 'single'

const rootEl = ref<HTMLElement | null>(null)
const confirmBox = ref<HTMLElement | null>(null)
const activeStep = ref(0)
const stepMode = ref<StepMode>('continuous')
const stepDefs = computed<Array<{ topic: StepTopic; label: string }>>(() =>
  designActive.value
    ? [
        { topic: 'research' as const, label: t('研究设置', 'Setup') },
        { topic: 'roles' as const, label: t('团队分工', 'Team') },
        { topic: 'budget' as const, label: t('搜索计划', 'Search plan') },
      ]
    : [
        { topic: 'research' as const, label: t('研究设置', 'Setup') },
        { topic: 'budget' as const, label: t('搜索计划', 'Search plan') },
      ],
)
const stepLabels = computed(() => stepDefs.value.map((step) => step.label))
const activeGuideTopic = computed<StepTopic>(
  () => stepDefs.value[activeStep.value]?.topic ?? 'research',
)

function stepShown(topic: StepTopic): boolean {
  return stepMode.value === 'continuous' || activeGuideTopic.value === topic
}

function revealTopic(topic: StepTopic) {
  const index = stepDefs.value.findIndex(item => item.topic === topic)
  if (index >= 0) activeStep.value = index
}

function scrollToStepBar() {
  const bar = rootEl.value?.querySelector('.step-bar') as HTMLElement | null
  bar?.scrollIntoView?.({ block: 'start' })
}

function scrollToTopic(topic: StepTopic) {
  const target = rootEl.value?.querySelector(
    `[data-guide-target="${topic}"]`,
  ) as HTMLElement | null
  target?.scrollIntoView?.({ block: 'start' })
}

function openStep(index: number) {
  const max = Math.max(0, stepDefs.value.length - 1)
  activeStep.value = Math.max(0, Math.min(max, index))
  stepMode.value = 'single'
  scrollToStepBar()
}

function expandAllSteps() {
  stepMode.value = 'continuous'
  scrollToTopic(activeGuideTopic.value)
}

function moveStep(delta: number) {
  const max = Math.max(0, stepDefs.value.length - 1)
  const next = Math.max(0, Math.min(max, activeStep.value + delta))
  if (next === activeStep.value) return
  activeStep.value = next
  scrollToStepBar()
}

function jumpToIssue(target: IssueTarget) {
  openStep(stepIndexForTarget(target))
}

function bumpConfirmationEpoch() {
  confirmationEpoch.value += 1
}

function invalidateChecks(profileId?: string) {
  bumpConfirmationEpoch()
  cancelStartConfirm()
  // Keep active requests locked until they settle. Their old replies are discarded.
  for (const [key, state] of Object.entries(profileChecks.value)) {
    if (profileId && !key.endsWith(':' + profileId)) continue
    if (state.busy) profileChecks.value[key] = { kind: state.kind, busy: true }
    else delete profileChecks.value[key]
  }
}

watch(() => props.profiles, () => invalidateChecks())

const attempted = ref(false)
const confirmOpen = ref(false)
const pendingStart = ref<JobConfig | null>(null)
const designing = ref(false)
const draft = shallowRef<PluginDraft | null>(null)
const modeChoice = ref<'generate'|'manual'|null>(null)
const showMode = computed(() => origin === 'new' && designActive.value &&
  typeof props.options?.hypothesis_generation === 'boolean')
const generated = computed(() => showMode.value && props.options?.hypothesis_generation === true
  && modeChoice.value !== 'manual')
const busy = computed(() => props.startBusy || props.templateBusy || designing.value)
const activeOptions = computed(() => {
  const options=props.options
  if (!options || !generated.value) return options
  return { ...options, catalog: { ...options.catalog, [form.layer]: draft.value ? [draft.value.plugin] : [] } }
})
const plugins = computed(() => activeOptions.value?.catalog[form.layer] ?? [])
const selected = computed(() => plugins.value.find(p => p.id === form.params.plugin))
const count = computed(() => selected.value ? candidateCount(selected.value, form.params) : 0)
const manualProfiles = computed<Profile[]>(() =>
  (Array.isArray(props.profiles) ? props.profiles : []).filter((profile) => profile.mode === 'manual'),
)
const manualNames = computed(() => versionNames(manualProfiles.value))
const validationConfig = computed<JobConfig>(() => ({
  ...form,
  name: generated.value && !draft.value && !form.name.trim() ? form.layer : form.name,
  params: form.params,
  profile_id: designActive.value ? '' : form.profile_id,
}))
const errors = computed(() => {
  const messages = validateConfig(validationConfig.value, {
    options: activeOptions.value,
    profiles: props.profiles,
  })
  if (designActive.value) {
    if (!props.profiles && ROLE_KEYS.some(key => !['', 'manual'].includes(designRoles.value[key]))) {
      messages.push(t('暂时无法核对已保存的版本，请刷新模型配置或改选脚本、人工交接。', 'Saved versions cannot be verified right now. Refresh model profiles or choose script or manual handoff.'))
    }
    messages.push(
      ...validateDesign({
        roles: designRoles.value,
        maxCalls: designMaxCalls.value,
        roleLimits: roleLimits.value,
        hypothesis: designHypothesis.value,
        profiles: props.profiles,
      }),
    )
  }
  if (generated.value && !draft.value) {
    const invalidPlugin=messages.findIndex(m=>/已注册的插件|registered in this project/.test(m))
    if(invalidPlugin>=0) messages.splice(invalidPlugin,1,t('请先根据研究假设生成插件','Generate a plugin from your hypothesis first'))
  }
  return messages
})

function issueTarget(message: string): IssueTarget {
  if (/任务名称|Research name/.test(message)) return 'name'
  if (/组合|预算|试验|代数|迭代|轮数|候选|耐心|种子|改善量|计划|combination|budget|trial|generation|round|candidate|patience|seed|improvement|plan/i.test(message)) {
    return 'budget'
  }
  if (/插件|参数|plugin|parameter/i.test(message)) return 'plugin'
  return 'roles'
}

function targetLabel(target: IssueTarget): string {
  if (target === 'name') return t('任务名称', 'Research name')
  if (target === 'plugin') return t('研究插件', 'Research plugin')
  if (target === 'roles') return t('团队分工', 'Team')
  return t('搜索计划', 'Search plan')
}

function stepIndexForTarget(target: IssueTarget): number {
  const topic: StepTopic =
    target === 'budget' ? 'budget' : target === 'roles' && designActive.value ? 'roles' : 'research'
  const index = stepDefs.value.findIndex((step) => step.topic === topic)
  return index >= 0 ? index : 0
}

const missingItems = computed(() => {
  const byTarget = new Map<IssueTarget, string[]>()
  for (const message of errors.value) {
    const target = issueTarget(message)
    const list = byTarget.get(target) ?? []
    if (!list.includes(message)) list.push(message)
    byTarget.set(target, list)
  }
  const order: IssueTarget[] = ['name', 'plugin', 'roles', 'budget']
  return order
    .filter((target) => byTarget.has(target))
    .map((target) => ({
      target,
      label: targetLabel(target),
      details: byTarget.get(target) ?? [],
    }))
})

const summaryName = computed(() => form.name.trim() || t('未命名', 'Unnamed'))
const summaryPlugin = computed(() =>
  selected.value
    ? `${form.params.plugin} · ${selected.value.version}`
    : generated.value ? t('待生成','Pending design') : t('未选择', 'Not selected'),
)
const summaryLayer = computed(() => `${form.layer} · ${layers.value[form.layer] ?? ''}`)
const summaryCalls = computed(() => (designActive.value ? String(Number(designMaxCalls.value) || 0) : '—'))
const roleCounts = computed(() => {
  if (!designActive.value) {
    return form.profile_id
      ? t('手动交接 1', 'Manual handoff 1')
      : t('自动搜索', 'Auto search')
  }
  let script = 0
  let manual = 0
  let auto = 0
  for (const key of ROLE_KEYS) {
    const value = typeof designRoles.value[key] === 'string' ? designRoles.value[key].trim() : ''
    if (value === '') script += 1
    else if (value === 'manual') manual += 1
    else auto += 1
  }
  return `${t('脚本', 'Script')} ${script} · ${t('人工', 'Manual')} ${manual} · ${t('模型', 'Model')} ${auto}`
})

const needsCallConfirm = computed(
  () => designActive.value && rolesHaveAutomaticCall(designRoles.value, props.profiles),
)
const startIssue = computed(() => {
  if (!needsCallConfirm.value) return ''
  if (channelsLoading.value) return t('正在核对通道登记，请稍后启动。', 'Checking channel registration; start again in a moment.')
  if (channelsError.value) return t('暂时无法核对通道登记，请刷新模型配置或改用脚本、人工。', 'Channel registration cannot be checked right now. Refresh model profiles or use script or manual roles.')
  for (const profile of props.profiles ?? []) {
    if (!Object.values(designRoles.value).includes(profile.id)) continue
    const issue = profileAgentIssue(profile, channels.value) || registrationIssue(profile, channels.value)
    if (issue) return t(`${issue}，请重新选择模型版本后启动。`, `${channelIssueLabel(issue)}. Choose another model version before starting.`)
  }
  return ''
})
const autoRoleSummaries = computed(() => {
  const list = Array.isArray(props.profiles) ? props.profiles : []
  const out: Array<{ key: RoleKey; label: string; summary: string }> = []
  for (const key of ROLE_KEYS) {
    const value = typeof designRoles.value[key] === 'string' ? designRoles.value[key].trim() : ''
    if (value === '' || value === 'manual') continue
    const profile = list.find((item) => item.id === value)
    if (profile && !isAutoProfile(profile)) continue
    const label = roleTitle(key)
    const display = profile ? profileDisplay(profile, channels.value) : null
    const summary = display
      ? `${display.name || shortId(value)} · ${display.summary}`
      : t(`配置 ${shortId(value)}`, `Profile ${shortId(value)}`)
    out.push({key, label, summary})
  }
  return out
})
const confirmLimitLines = computed(() =>
  autoRoleSummaries.value.map((item) => {
    const raw = roleLimits.value[item.key]
    const limit = effectiveLimit(designMaxCalls.value, raw)
    const source = raw === undefined || raw === ''
      ? t('跟随总上限', 'follows shared limit')
      : Number(raw) > Number(designMaxCalls.value)
        ? t('受总上限限制', 'capped by shared limit')
        : t('角色上限', 'role limit')
    return t(
      `${item.label} 实际调用上限 ${limit} 次（${source}）`,
      `${item.label} effective call limit ${limit} (${source})`,
    )
  }),
)
const autoRoleProfiles = computed(() => {
  const list = Array.isArray(props.profiles) ? props.profiles : []
  const out: unknown[] = []
  for (const key of ROLE_KEYS) {
    const value = typeof designRoles.value[key] === 'string' ? designRoles.value[key].trim() : ''
    if (value === '' || value === 'manual') continue
    const found = list.find((item) => item.id === value)
    if (found) out.push(found)
  }
  return out
})
const confirmNotices = computed(() => handoffNotices(autoRoleProfiles.value, channels.value))
const plannedCalls = computed(() => {
  const candidates = trialLimit(form)
  const stages = autoRoleSummaries.value.reduce((total, {key}) => {
    // Only the second and later candidates have an analyst handoff.
    const turns = key === 'analyst' ? candidates - 1 : candidates
    const cap = effectiveLimit(designMaxCalls.value, roleLimits.value[key]) ?? 0
    return total + Math.min(turns, cap)
  }, 0)
  return Math.min(Number(designMaxCalls.value), stages)
})
const checkingAgent = computed(() => needsCallConfirm.value && channelsLoading.value)
const startBlocked = computed(
  () => busy.value || !props.options || (designActive.value && teamLoading.value) || checkingAgent.value
    || (generated.value && (!draft.value || channelsLoading.value)),
)
const templateBlocked = computed(
  () => busy.value || !props.options || generated.value || (designActive.value && teamLoading.value),
)
const layers = computed<Record<string, string>>(() => ({
  L2: t('因子发掘', 'Factor discovery'),
  L3: t('模型训练', 'Model training'),
  L4: t('策略研究', 'Strategy research'),
}))
type ControlKey = 'generations' | 'iterations' | 'candidates' | 'budget' | 'patience' | 'min_delta' | 'seed'
const trialLimitText = computed(() => {
  const count = trialLimit(form)
  return t(`最多 ${count} 次试验`, count === 1 ? 'Up to 1 trial' : `Up to ${count} trials`)
})
const controls = computed<Array<readonly [ControlKey, string, number | undefined]>>(() => [
  ['generations', t('最大代数', 'Generations'), 1],
  ['iterations', t('每代轮数', 'Rounds per generation'), 1],
  ['candidates', t('每轮候选', 'Candidates per round'), 1],
  ['budget', t('总试验预算', 'Trial budget'), 1],
  ['patience', t('耐心代数', 'Patience'), 0],
  ['min_delta', t('最小改善量', 'Min. improvement'), 0],
  ['seed', t('随机种子', 'Random seed'), undefined],
])

function settleError(error: unknown): string {
  if (!error) return t('请求失败', 'Request failed')
  if (error instanceof Error) return error.message || t('请求失败', 'Request failed')
  return String(error)
}

async function loadTeam() {
  if (!designActive.value) return
  teamLoading.value = true
  teamError.value = ''
  try {
    const raw = await get<unknown>('/api/studio/team')
    const parsed = parseTeamResponse(raw)
    if (!parsed) throw new Error(t('团队默认响应格式异常', 'Invalid default team response'))
    teamRoles.value = parsed
    teamLoaded.value = true
    if (!rolesExplicit.value) {
      const defaults = normalizeRoles(parsed)
      for (const key of editedRoles) defaults[key] = designRoles.value[key]
      designRoles.value = defaults
    }
    bumpConfirmationEpoch()
  } catch (error) {
    teamLoaded.value = false
    teamError.value = settleError(error)
  } finally {
    teamLoading.value = false
  }
}

let catalogRequest = 0
watch(inject('agentRevision', ref(0)), () => void loadChannels(true))
async function loadChannels(supersede = false) {
  if (!designActive.value || (channelsLoading.value && !supersede)) return
  const request = ++catalogRequest
  invalidateChecks()
  channelsLoading.value = true
  channelsError.value = ''
  try {
    const raw = await get<unknown>('/api/studio/channels')
    if (request !== catalogRequest) return
    if (!Array.isArray(raw)) throw new Error(t('渠道目录响应格式异常', 'Invalid channel catalog response'))
    rawChannels.value = raw
    channels.value = parseChannels(raw)
  } catch (error) {
    if (request !== catalogRequest) return
    rawChannels.value = []
    channels.value = []
    channelsError.value = settleError(error)
  } finally {
    if (request === catalogRequest) channelsLoading.value = false
  }
}

function refreshProfiles() {
  emit('refresh-profiles')
  void loadChannels()
}

async function loadTeamTemplates() {
  if (!designActive.value) return
  teamTemplatesLoading.value = true
  teamTemplatesError.value = ''
  try {
    const raw = await get<unknown>('/api/studio/teams')
    if (!Array.isArray(raw)) throw new Error(t('团队模板响应格式异常', 'Invalid team template response'))
    const parsed = parseTeamTemplates(raw)
    teamTemplates.value = parsed
    bumpConfirmationEpoch()
    if (selectedTeamTemplateId.value !== '' && !parsed.some((item) => item.id === selectedTeamTemplateId.value)) {
      selectedTeamTemplateId.value = ''
    }
    if (appliedTeamTemplateId.value !== '' && !parsed.some((item) => item.id === appliedTeamTemplateId.value)) {
      appliedTeamTemplateId.value = ''
    }
  } catch (error) {
    teamTemplatesError.value = settleError(error)
  } finally {
    teamTemplatesLoading.value = false
  }
}

if (designActive.value) {
  void loadTeam()
  void loadChannels()
  void loadTeamTemplates()
}

watch(plugins, list => {
  if (!generated.value && !form.params.plugin && list.length) form.params = {plugin: list[0].id}
}, {immediate: true})

const planEdited=ref(false)
let suggestedName=''
let suggestedPlan=false
function suggestPlan() {
  if (!draft.value || planEdited.value) return
  suggestedPlan=true
  const trials=Math.min(6,count.value)
  form.generations=1
  form.iterations=trials
  form.candidates=1
  form.budget=trials
}
function acceptDesign(value:PluginDraft|null) {
  cancelStartConfirm()
  draft.value=value
  form.params=value ? {plugin:value.plugin.id} : {}
  if (!value) return
  if (!form.name.trim() || form.name===suggestedName) {
    suggestedName=value.layer+' · '+designTitle(value)
    form.name=suggestedName
  }
  suggestPlan()
}
function changeMode(mode:'generate'|'manual') {
  if(busy.value || (mode==='generate')===generated.value) return
  modeChoice.value=mode
  switchLayer()
}
function switchLayer() {
  cancelStartConfirm()
  draft.value=null
  form.params = generated.value ? {} : {plugin: plugins.value[0]?.id}
  if (form.name===suggestedName) form.name=''
  if (suggestedPlan && !planEdited.value) {
    form.generations=normalizedInitial.generations
    form.iterations=normalizedInitial.iterations
    form.candidates=normalizedInitial.candidates
    form.budget=normalizedInitial.budget
  }
  suggestedPlan=false
  suggestedName=''
  attempted.value=false
}
function changePlugin(event: Event) {
  form.params = {plugin: (event.target as HTMLSelectElement).value}
}
function choose(key: string, event: Event) {
  const value = (event.target as HTMLSelectElement).value
  const next = {...form.params}
  if (!value) delete next[key]
  else next[key] = selected.value?.choices[key].find(v => String(v) === value)
  form.params=next
  suggestPlan()
}

function onRolesChange(next: DesignRoles) {
  for (const key of ROLE_KEYS) {
    if (next[key] !== designRoles.value[key]) editedRoles.add(key)
  }
  designRoles.value = normalizeRoles(next)
  bumpConfirmationEpoch()
}
function onRoleLimitsChange(value: RoleLimitInputs) {
  roleLimits.value = normalizeRoleLimitInputs(value)
}
function onMaxCallsChange(value: number | string) {
  designMaxCalls.value = value
}
function onSelectTeamTemplate(id: string) {
  selectedTeamTemplateId.value = typeof id === 'string' ? id.trim() : ''
}
function copyTeamTemplate() {
  if (!designActive.value) return
  const template = teamTemplates.value.find((item) => item.id === selectedTeamTemplateId.value)
  if (!template) return
  designRoles.value = normalizeRoles(template.roles)
  roleLimits.value = normalizeRoleLimitInputs(template.role_limits)
  rolesExplicit.value = true
  appliedTeamTemplateId.value = template.id
  bumpConfirmationEpoch()
}
async function resetTeam() {
  if (!designActive.value) return
  refreshProfiles()
  rolesExplicit.value = true
  const roles = designRoles.value
  const limits = roleLimits.value
  const selection = selectedTeamTemplateId.value
  await loadTeam()
  // A template, a role or a limit may have changed while the request was in flight.
  if (!teamLoaded.value || designRoles.value !== roles || roleLimits.value !== limits) return
  designRoles.value = normalizeRoles(teamRoles.value ?? emptyRoles())
  roleLimits.value = {}
  appliedTeamTemplateId.value = ''
  if (selectedTeamTemplateId.value === selection) selectedTeamTemplateId.value = ''
}
async function resetRole(role: RoleKey) {
  if (!designActive.value) return
  bumpConfirmationEpoch()
  const applied = appliedTeamTemplateId.value
    ? teamTemplates.value.find((item) => item.id === appliedTeamTemplateId.value) ?? null
    : null
  if (!applied) {
    if (!teamLoaded.value) await loadTeam()
    if (!teamLoaded.value) return
  }
  const nextRoles = normalizeRoles(designRoles.value)
  const nextLimits = normalizeRoleLimitInputs(roleLimits.value)
  if (applied) {
    nextRoles[role] = typeof applied.roles?.[role] === 'string' ? applied.roles[role] : ''
    const limit = applied.role_limits?.[role]
    if (typeof limit === 'number') nextLimits[role] = limit
    else delete nextLimits[role]
  } else {
    nextRoles[role] = typeof teamRoles.value?.[role] === 'string' ? teamRoles.value[role] : ''
    delete nextLimits[role]
  }
  designRoles.value = nextRoles
  roleLimits.value = nextLimits
  rolesExplicit.value = true
}
async function runProfileCheck(payload: { role: RoleKey; profile_id: string; kind: 'check' | 'probe' | 'test' }) {
  if (!payload.profile_id || channelsLoading.value) return
  if (payload.kind === 'test' && channelsError.value) return
  const key = `${payload.role}:${payload.profile_id}`
  if (profileChecks.value[key]?.busy) return
  if (
    payload.kind === 'test' &&
    ROLE_KEYS.some((roleKey) => {
      const state = profileChecks.value[`${roleKey}:${payload.profile_id}`]
      return state?.kind === 'test' && state.busy === true
    })
  ) {
    return
  }
  const previous: ProfileCheckResult[] = []
  const prior = profileChecks.value[key]
  if (prior) {
    const { previous: earlier = [], ...latest } = prior
    previous.push(...[...earlier, latest].filter(item => item.kind !== payload.kind))
  }
  const {kind} = payload
  const pending = reactive({kind, busy: true, previous})
  profileChecks.value[key] = pending
  let result: ProfileCheckResult
  try {
    const raw = await command<Record<string, unknown>>('team', payload.kind, {
      profile_id: payload.profile_id,
    })
    const source = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {}
    const reason = typeof source.reason === 'string' ? source.reason : ''
    result = source.ok === false
      ? { kind, busy: false, error: reason || t('检查未通过', 'Check did not pass') }
      : { kind, busy: false, ready: source.ready === true, reason }
  } catch (error) {
    result = error instanceof CommandNotice
      ? { kind, busy: false, notice: error.message }
      : { kind, busy: false, error: settleError(error) }
  }
  if (pending !== profileChecks.value[key]) {
    delete profileChecks.value[key]
    return
  }
  const invalid = invalidatesProfile(kind, result)
  if (invalid) invalidateChecks(payload.profile_id)
  profileChecks.value[key] = { ...result, previous: invalid ? [] : previous }
}

function buildPayload(): JobConfig {
  const sourceConfig: Record<string, unknown> = {
    ...form,
    profile_id: designActive.value ? '' : form.profile_id,
  }
  if (designActive.value) {
    sourceConfig.design = buildDesignPayload({
      roles: designRoles.value,
      maxCalls: designMaxCalls.value,
      roleLimits: roleLimits.value,
      hypothesis: generated.value ? designHypothesis.value.trim() : designHypothesis.value,
    })
  } else {
    delete sourceConfig.design
  }
  return normalizeConfig(sourceConfig)
}

const formSignature = computed(() =>
  JSON.stringify({
    form,
    design: designActive.value
      ? {
          roles: designRoles.value,
          role_limits: roleLimits.value,
          maxCalls: designMaxCalls.value,
          hypothesis: designHypothesis.value,
        }
      : null,
  }),
)
watch(formSignature, () => {
  if (confirmOpen.value) {
    confirmOpen.value = false
    pendingStart.value = null
  }
})
watch(confirmOpen, async (open) => {
  if (!open) return
  await nextTick()
  confirmBox.value?.scrollIntoView?.({ block: 'center' })
})

function cancelStartConfirm() {
  confirmOpen.value = false
  pendingStart.value = null
}

function submit(template: boolean) {
  if ((template && generated.value) || (generated.value && !draft.value)) return
  attempted.value = true
  if (busy.value || errors.value.length) {
    if (errors.value.length) {
      activeStep.value = stepIndexForTarget(issueTarget(errors.value[0]))
    }
    return
  }
  if (designActive.value && teamLoading.value) return
  const config = buildPayload()
  if (template) {
    cancelStartConfirm()
    emit('save-template', {name: config.name, config})
    return
  }
  if (confirmOpen.value) {
    pendingStart.value = config
    void nextTick(() => confirmBox.value?.scrollIntoView?.({ block: 'center' }))
    return
  }
  if (needsCallConfirm.value || generated.value) {
    if (startIssue.value) return
    pendingStart.value = config
    confirmOpen.value = true
    return
  }
  emit('submit', config)
}

function confirmStart() {
  if (startBlocked.value || !pendingStart.value || errors.value.length || startIssue.value) return
  if (!needsCallConfirm.value && !generated.value) return
  const payload: JobStartPayload = { ...pendingStart.value, ...(needsCallConfirm.value ? {confirm_calls:true as const} : {}) }
  pendingStart.value = null
  confirmOpen.value = false
  if (generated.value && draft.value) emit('submit-design',payload,draft.value)
  else if (!generated.value) emit('submit', payload)
}
</script>

<template>
<form ref="rootEl" class="panel stack study-form" :data-step-mode="stepMode" @submit.prevent="submit(false)" novalidate>
  <header class="headline">
    <div><div class="eyebrow">{{ t('项目', 'PROJECT') }}</div><h2>{{ options?.project ?? t('正在读取项目…', 'Loading project…') }}</h2></div>
    <span v-if="options" class="pill" :title="options.run_id">{{ t('运行', 'Run') }} {{ options.run_id.slice(0, 12) }}</span>
  </header>
  <p v-if="optionsError" role="alert" class="negative">{{ optionsError }}</p>

  <div class="config-layout">
    <div class="config-main stack">
      <div class="step-bar">
        <nav class="steps" :aria-label="t('配置步骤', 'Configuration steps')">
          <button
            v-for="(step, index) in stepDefs"
            :key="step.topic"
            type="button"
            class="step"
            :class="{ on: activeStep === index }"
            :aria-current="activeStep === index ? 'step' : undefined"
            @click="openStep(index)"
          >
            <b>{{ String(index + 1).padStart(2, '0') }}</b>
            <span>{{ step.label }}</span>
          </button>
        </nav>
        <div class="step-tools">
          <button
            v-if="stepMode === 'single'"
            type="button"
            class="btn btn-sm expand-all"
            @click="expandAllSteps"
          >
            {{ t('展开全部', 'Expand all') }}
          </button>
          <GuideButton :topic="activeGuideTopic" />
        </div>
      </div>

      <section v-show="stepShown('research')" class="stack step-section" data-guide-target="research" @studio-reveal="revealTopic('research')">
        <div class="headline step-heading">
          <h3>{{ stepLabels[0] }}</h3>
          <div v-if="showMode" class="plugin-mode" role="group" :aria-label="t('插件来源','Plugin source')">
            <button type="button" data-plugin-mode="generate" :aria-pressed="generated"
              :disabled="busy||!options?.hypothesis_generation" @click="changeMode('generate')">{{ t('从假设生成','From hypothesis') }}</button>
            <button type="button" data-plugin-mode="manual" :aria-pressed="!generated"
              :disabled="busy" @click="changeMode('manual')">{{ t('已有插件','Existing plugins') }}</button>
          </div>
        </div>
        <p v-if="showMode && !options?.hypothesis_generation" class="muted hint">
          {{t('本次服务已禁用外部调用，可用已有插件搜索。', 'Model calls are disabled. You can search with existing plugins.')}}
        </p>
        <div class="fields" :class="{'design-fields':generated}">
          <label>{{ t('任务名称', 'Research name') }}<input v-model="form.name" :aria-label="t('任务名称', 'Research name')" maxlength="80" :placeholder="generated?t('可选，生成后自动命名','Optional, named after generation'):t('为这次研究命名', 'Name this research')" required /></label>
          <label>{{ t('研究层级', 'Research layer') }}<select v-model="form.layer" :disabled="busy" :aria-label="t('研究层级', 'Research layer')" @change="switchLayer">
            <option v-for="(label, layer) in layers" :key="layer" :value="layer">{{ layer }} · {{ label }}</option>
          </select></label>
          <label v-if="!generated">{{ t('研究插件', 'Research plugin') }}<select :aria-label="t('研究插件', 'Research plugin')" :value="form.params.plugin" @change="changePlugin">
            <option v-for="plugin in plugins" :key="plugin.id" :value="plugin.id">{{ plugin.id }} · {{ plugin.version }}</option>
          </select></label>
        </div>
        <HypothesisDesigner v-if="generated&&options" :key="options.run_id+form.layer" :layer="form.layer"
          v-model:hypothesis="designHypothesis" :run-id="options.run_id" :channels="rawChannels"
          :loading-channels="channelsLoading" :disabled="startBusy||templateBusy"
          @working="designing=$event" @preview="acceptDesign" @manual="changeMode('manual')" />
        <section v-if="selected" class="stack space">
          <div class="headline"><h3>{{ t('插件参数', 'Plugin parameters') }}</h3><span class="muted">{{ count }} {{ t('种组合', count === 1 ? 'combination' : 'combinations') }}</span></div>
          <div class="fields">
            <label v-for="(values, key) in selected.choices" :key="key">{{ key }}
              <select :aria-label="key" :value="String(form.params[key] ?? '')" @change="choose(key, $event)">
                <option value="">{{ t(`自动搜索 · 默认 ${selected.params[key]}`, `Auto search · default ${selected.params[key]}`) }}</option>
                <option v-for="value in values" :key="String(value)" :value="String(value)">{{ t(`固定为 ${value}`, `Fix at ${value}`) }}</option>
              </select>
            </label>
            <label v-if="!designActive">{{ t('交接配置', 'Handoff profile') }}<select v-model="form.profile_id" :aria-label="t('交接配置', 'Handoff profile')">
              <option value="">{{ t('自动搜索', 'Auto search') }}</option>
              <option v-for="profile in manualProfiles" :key="profile.id" :value="profile.id">{{ t(`手动 · ${manualNames.get(profile.id)}`, `Manual · ${manualNames.get(profile.id)}`) }}</option>
            </select></label>
          </div>
          <p v-if="!designActive" class="muted">{{ form.profile_id ? t('每次试验前等待手动回复，可提交项目允许的参数。', 'Each trial waits for a manual reply and may submit project-allowed parameters.') : t('先试默认值，再按种子遍历未固定的参数。', 'Try the default first, then traverse unfixed parameters by seed.') }}
            {{ t('试验只使用搜索窗口，结果保存在当前项目。', 'Trials use only the search window; results stay in the current project.') }}
            <a class="textlink" href="#/research?new=1" @click="onModeLink($event, '#/research?new=1')">{{ t('改用五角色协作', 'Switch to five-role research') }}</a></p>
          <p v-else class="muted">{{ t('五角色协作使用下方团队与模型调用配置；单一交接配置仅保留给未启用团队的研究。评估由固定脚本完成，结果保存在当前项目。', 'Five-role research uses the team and model call configuration below; a single handoff profile remains only for studies without a team. Evaluation always uses scripts and results stay in the current project.') }}</p>
        </section>
      </section>

      <div v-if="designActive" v-show="stepShown('roles')" class="stack step-section" data-guide-target="roles" @studio-reveal="revealTopic('roles')">
        <div class="model-link-row">
          <span class="muted">{{ t('模型配置', 'Model profiles') }}</span>
          <a class="btn" href="#/settings" target="_blank" rel="noopener">{{ t('管理模型与角色 ↗', 'Manage models & roles ↗') }}</a>
          <button type="button" class="btn" :disabled="busy || channelsLoading" @click="refreshProfiles">{{ t('刷新模型配置', 'Refresh model profiles') }}</button>
          <span class="muted">{{ t('在新标签页保存后，按需选择「恢复团队默认」或「刷新团队模板」。刷新模型配置会保留本次分工。', 'Save in the new tab, then choose Use team defaults or Refresh team templates as needed. Refreshing model profiles keeps this assignment.') }}</span>
          <a class="textlink" href="#/research?new=1&legacy=1" @click="onModeLink($event, '#/research?new=1&legacy=1')">{{ t('使用脚本或单一人工交接', 'Use script or single manual handoff') }}</a>
        </div>
        <TeamSection
          mode="explore"
          :roles="designRoles"
          :max-calls="designMaxCalls"
          :profiles="profiles"
          :team-loading="teamLoading"
          :team-error="teamError || null"
          :team-loaded="teamLoaded"
          :busy="busy"
          :channels-loading="channelsLoading"
          :role-limits="roleLimits"
          :channels="channels"
          :channels-error="channelsError || null"
          :team-templates="teamTemplates"
          :team-templates-loading="teamTemplatesLoading"
          :team-templates-error="teamTemplatesError || null"
          :selected-team-template-id="selectedTeamTemplateId"
          :applied-team-template-id="appliedTeamTemplateId"
          :profile-checks="profileChecks"
          :confirmation-epoch="confirmationEpoch"
          @update:roles="onRolesChange"
          @update:max-calls="onMaxCallsChange"
          @update:role-limits="onRoleLimitsChange"
          @reset-team="resetTeam"
          @reset-role="resetRole"
          @retry-team="loadTeam"
          @select-team-template="onSelectTeamTemplate"
          @copy-team-template="copyTeamTemplate"
          @refresh-team-templates="loadTeamTemplates"
          @retry-channels="loadChannels"
          @check-profile="runProfileCheck"
        />
        <section v-if="!generated" class="stack hypothesis-panel">
          <div class="headline">
            <h3><label for="design-hypothesis">{{ t('研究假设', 'Research hypothesis') }}</label></h3>
            <small class="muted hypothesis-count">{{ designHypothesisLength }} / {{ MAX_HYPOTHESIS_CHARS }}</small>
          </div>
          <textarea
            id="design-hypothesis"
            v-model="designHypothesis"
            class="code-input hypothesis-input"
            :aria-label="t('研究假设', 'Research hypothesis')"
            rows="3"
            :placeholder="t('可选，最多 500 字符', 'Optional, up to 500 characters')"
          ></textarea>
          <p class="muted hint">
            {{ t('从模板或旧任务带入的假设可以修改或清空。给自动模型的假设请写成单行，避免填写敏感信息。', 'Hypotheses from templates or earlier runs can be edited or cleared. Write a single line for automated models and avoid sensitive details.') }}
          </p>
        </section>
      </div>

      <section v-show="stepShown('budget')" class="stack step-section" data-guide-target="budget" @studio-reveal="revealTopic('budget')">
        <div class="headline"><h3>{{ t('搜索计划', 'Search plan') }}</h3>
          <small>{{ trialLimitText }}</small>
        </div>
        <div class="fields">
          <label v-for="[key, label, min] in controls" :key="key">{{ label }}
            <input type="number" :min="min" :step="key === 'min_delta' ? 'any' : 1" v-model.number="form[key]" :aria-label="label" @input="planEdited=true" />
          </label>
        </div>
      </section>

      <div v-if="stepMode === 'single'" class="step-pager">
        <button
          type="button"
          class="btn btn-sm"
          :disabled="activeStep === 0"
          @click="moveStep(-1)"
        >
          {{ t('上一步', 'Previous') }}
        </button>
        <span class="muted step-progress">{{ activeStep + 1 }} / {{ stepDefs.length }}</span>
        <button
          type="button"
          class="btn btn-sm"
          :disabled="activeStep >= stepDefs.length - 1"
          @click="moveStep(1)"
        >
          {{ t('下一步', 'Next') }}
        </button>
      </div>

      <div v-if="attempted && errors.length" role="alert" class="banner error negative errors">
        <p v-for="message in errors" :key="message">{{ message }}</p>
      </div>
      <p v-if="error" role="alert" class="banner error negative">{{ explainReason(error) }}</p>
      <p v-if="attempted && startIssue" role="alert" class="banner error negative">{{ startIssue }}</p>
      <p v-if="notice" role="status" class="positive">{{ notice }}</p>
      <div v-if="confirmOpen" ref="confirmBox" class="start-confirm" role="alertdialog" :aria-label="generated?t('确认登记并启动','Confirm registration and start'):t('确认模型调用', 'Confirm model calls')">
        <template v-if="generated&&draft">
          <strong>{{t('确认登记插件并启动研究','Register plugin and start research')}}</strong>
          <p>{{designTitle(draft)}} · <code>{{draft.plugin.id}} · {{draft.plugin.version}}</code></p>
          <p>{{t('本次最多评估','Evaluate up to')}} {{trialLimit(form)}} {{t('个候选，仅在搜索区间比较。不会替换项目原插件。','candidates in the search window only. Original plugins stay unchanged.')}}</p>
          <p v-if="!needsCallConfirm">{{t('本次启动不会调用外部模型。','Starting this study makes no external model call.')}}</p>
          <p>{{t('此前的插件设计调用可能产生费用，独立于团队调用上限。','Earlier design calls may incur charges separately from the team call limit.')}}</p>
        </template>
        <template v-if="needsCallConfirm">
        <p>{{ t('本次研究包含自动模型角色。模型调用可能产生费用，达到上限时转人工。确认仅对本次启动有效，授权不会保存到模板、团队模板或默认分工。', 'This research includes automated model roles. Model calls may incur charges and switch to manual handling at the limit. This confirmation applies to this start only; permission is not saved to templates, team templates or defaults.') }}</p>
        <p>{{ t(`不含重试，按计划最多调用 ${plannedCalls} 次。提前停止或人工接管会减少调用。`, `Excluding retries, at most ${plannedCalls} calls are planned. Stopping early or manual takeover reduces calls.`) }}</p>
        <p class="confirm-privacy">{{ t('研究假设、负责人和复盘的方向说明会提供给后续模型，请勿填写敏感信息。', 'The hypothesis and direction notes from the lead and analyst are shared with later models. Do not include sensitive details.') }}</p>
        </template>
        <div class="confirm-hypothesis">
          <div class="field-label">{{ t('本次研究假设', 'Hypothesis for this run') }}</div>
          <p v-if="designHypothesis !== ''" class="confirm-hypothesis-text">{{ designHypothesis }}</p>
          <p v-else class="muted confirm-hypothesis-empty">{{ t('未填写研究假设', 'No hypothesis provided') }}</p>
          <p v-if="multilineHypothesis">{{ t('含换行的假设只保存在本地，不会发送给模型。', 'Multi-line hypotheses stay local and are not sent to models.') }}</p>
        </div>
        <ul class="confirm-roles">
          <li v-for="item in autoRoleSummaries" :key="item.key"><b>{{ item.label }}</b>{{ t('：', ': ') }}{{ item.summary }}</li>
        </ul>
        <ul class="confirm-limits">
          <li v-for="line in confirmLimitLines" :key="line">{{ line }}</li>
        </ul>
        <p v-for="notice in confirmNotices" :key="notice" class="confirm-handoff-note">{{ notice }}</p>
        <div class="row confirm-actions">
          <button type="button" class="btn" :disabled="busy" @click="cancelStartConfirm">{{ t('取消', 'Cancel') }}</button>
          <button type="button" class="btn primary" :disabled="busy" @click="confirmStart">{{ t('确认启动', 'Confirm start') }}</button>
        </div>
        <p v-if="needsCallConfirm" class="muted">{{ t(`团队调用上限 ${designMaxCalls || 0} 次，失败与重试同样计入上限。插件设计单独计次。`, `Team limit of ${designMaxCalls || 0} calls, including failures and retries. Plugin design is counted separately.`) }}</p>
      </div>
      <footer class="headline form-footer" :class="stepMode === 'single' ? 'is-single' : 'is-continuous'">
        <button type="button" :aria-label="t('取消', 'Cancel')" class="btn" :disabled="busy" @click="emit('cancel')">{{ t('取消', 'Cancel') }}</button>
        <div class="row">
          <button v-if="!generated" class="btn" type="button" :aria-label="t('保存模板', 'Save template')" :disabled="templateBlocked" @click="submit(true)">
            <Save :size="16" />{{ templateBusy ? t('保存中…', 'Saving…') : t('保存模板', 'Save template') }}
          </button>
          <span v-if="checkingAgent" role="status" class="muted">{{ t('正在核对模型通道…', 'Checking model channels…') }}</span>
          <button class="btn primary" type="submit" :disabled="startBlocked">
            <Play :size="16" />{{ startBusy ? t('正在创建…', 'Creating…') : t('启动研究', 'Start research') }}
          </button>
        </div>
      </footer>
    </div>

    <aside class="config-context stack">
      <QuickGuide :topic="activeGuideTopic" />
      <section class="panel summary-box" :aria-label="t('配置摘要', 'Configuration summary')">
        <div class="headline">
          <h3>{{ t('配置摘要', 'Configuration summary') }}</h3>
        </div>
        <dl class="summary-list">
          <div><dt>{{ t('任务名称', 'Research name') }}</dt><dd data-summary="name">{{ summaryName }}</dd></div>
          <div><dt>{{ t('研究层级', 'Research layer') }}</dt><dd data-summary="layer">{{ summaryLayer }}</dd></div>
          <div><dt>{{ t('研究插件', 'Research plugin') }}</dt><dd data-summary="plugin">{{ summaryPlugin }}</dd></div>
          <div><dt>{{ t('试验上限', 'Trial limit') }}</dt><dd data-summary="plan">{{ trialLimit(form) }}</dd></div>
          <div><dt>{{ t('模型调用上限', 'Max model calls') }}</dt><dd data-summary="calls">{{ summaryCalls }}</dd></div>
          <div v-if="designActive"><dt>{{ t('团队分工', 'Team') }}</dt><dd data-summary="roles">{{ roleCounts }}</dd></div>
        </dl>
        <div v-if="missingItems.length" class="summary-missing-list" role="status">
          <strong>{{ t('待完成', 'To finish') }}</strong>
          <button
            v-for="item in missingItems"
            :key="item.target"
            type="button"
            class="summary-missing"
            :data-missing="item.target"
            @click="jumpToIssue(item.target)"
          >
            <span class="summary-missing-label">{{ item.label }}</span>
            <small v-for="detail in item.details" :key="detail" class="summary-missing-detail">{{ detail }}</small>
          </button>
        </div>
      </section>
    </aside>
  </div>

</form>
</template>

<style scoped>
.fields{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:1rem}
label{display:grid;gap:.5rem;min-width:0;font-weight:550}
label>*{font-weight:400;width:100%}
.space{padding:1.1rem 0;border-block:1px solid var(--line)}
.study-form section{gap:1rem}
.study-form .headline h2{overflow-wrap:anywhere}
.config-layout{display:grid;grid-template-columns:minmax(0,1fr) 300px;gap:var(--gap,16px);align-items:start;min-width:0}
.config-main,.config-context{min-width:0}
.config-context{position:sticky;top:calc(var(--bar,64px) + 15px);max-height:calc(100dvh - var(--bar,64px) - 30px);overflow-y:auto;overscroll-behavior:contain;padding-right:2px}
.step-bar{position:sticky;top:calc(var(--bar,64px) + 8px);z-index:5;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;background:var(--surface);padding:8px 0;margin:-8px 0 0;border-radius:10px;box-shadow:0 1px 0 var(--line)}
.step-tools{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.steps{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;flex:1;min-width:0}
.step{display:flex;align-items:center;justify-content:center;gap:8px;min-height:40px;padding:6px 8px;border-radius:9px;border:1px solid var(--line);background:var(--control);color:var(--muted);font-size:13px;line-height:1.4}
.step b{display:inline-grid;place-items:center;width:24px;height:24px;background:var(--surface-alt);border:1px solid var(--line);color:var(--soft);font:500 11px var(--mono);border-radius:7px}
.step:hover{color:var(--ink);border-color:color-mix(in srgb,var(--accent) 35%,var(--line))}
.step.on{color:var(--accent);border-color:color-mix(in srgb,var(--accent) 55%,var(--line));background:color-mix(in srgb,var(--accent) 8%,var(--surface));font-weight:580}
.step.on b{background:color-mix(in srgb,var(--accent) 16%,var(--surface));border-color:color-mix(in srgb,var(--accent) 45%,var(--line));color:var(--accent)}
.step-section{scroll-margin-top:calc(var(--bar,64px) + 76px);min-width:0}
.step-pager{display:flex;align-items:center;justify-content:space-between;gap:10px;padding-top:4px;border-top:1px solid var(--line)}
.step-progress{font-size:12px;font-variant-numeric:tabular-nums}
.step-heading{margin-bottom:-4px}
.step-heading h3{font-size:14px;font-weight:650;color:var(--soft);margin:0}
.model-link-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:13px}
.study-form .banner.error{border:1px solid color-mix(in srgb,var(--red) 35%,var(--line));background:color-mix(in srgb,var(--red) 8%,var(--surface));border-radius:10px;padding:10px 12px;color:var(--red)}
.errors p{margin:0}
.start-confirm{border:1px solid color-mix(in srgb,var(--amber) 40%,var(--line));background:color-mix(in srgb,var(--amber) 8%,var(--surface));border-radius:10px;padding:12px 14px;display:grid;gap:8px;font-size:13px;line-height:1.6;color:var(--soft)}
.start-confirm p{margin:0}
.confirm-hypothesis-text{white-space:pre-wrap;overflow-wrap:anywhere}
.confirm-roles{margin:0;padding-left:18px;display:grid;gap:2px}
.confirm-limits{margin:0;padding-left:18px;display:grid;gap:2px;font-size:12px;color:var(--muted)}
.confirm-actions{justify-content:flex-end}
.summary-box{display:grid;gap:10px}
.summary-box h3{font-size:14px;font-weight:650;margin:0}
.summary-list{margin:0;display:grid;gap:0}
.summary-list>div{display:flex;align-items:flex-start;justify-content:space-between;gap:10px;padding:8px 0;border-bottom:1px solid var(--line);font-size:12.5px}
.summary-list>div:last-child{border-bottom:0}
.summary-list dt{color:var(--muted);flex:none;max-width:52%}
.summary-list dd{margin:0;text-align:right;color:var(--ink);overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.summary-missing-list{display:flex;flex-direction:column;align-items:flex-start;gap:6px;padding-top:8px;border-top:1px solid var(--line)}
.summary-missing-list strong{font-size:12px;color:var(--amber)}
.summary-missing{display:grid;gap:2px;text-align:left;border:1px solid color-mix(in srgb,var(--amber) 40%,var(--line));background:color-mix(in srgb,var(--amber) 10%,var(--surface));color:var(--amber);border-radius:10px;padding:5px 10px;font-size:12px;width:100%}
.summary-missing-label{font-weight:600}
.summary-missing-detail{color:var(--soft);font-size:11.5px;line-height:1.45}
.summary-missing:hover{border-color:var(--amber)}
.form-footer{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;border:1px solid var(--line);border-radius:10px;background:var(--surface);padding:10px 12px}
.form-footer.is-continuous{position:sticky;bottom:12px;z-index:4;box-shadow:0 6px 18px color-mix(in srgb,var(--paper) 55%,transparent)}
.form-footer.is-single{position:static}
.plugin-mode{display:inline-flex;align-items:center;border:1px solid var(--line);background:var(--paper);border-radius:9px;padding:3px;gap:3px;flex-wrap:wrap}
.plugin-mode button{min-height:32px;padding:5px 12px;color:var(--muted);border-radius:6px;font-size:13px}
.plugin-mode button:hover:not(:disabled){color:var(--ink)}
.plugin-mode button[aria-pressed=true]{background:#173b40;color:#83f0df;font-weight:600;box-shadow:inset 0 0 0 1px #2b585e}
@media(min-width:761px){.design-fields{grid-template-columns: minmax(0,1fr) minmax(180px,36%)}}
@media(max-width:1100px){
  .config-layout{grid-template-columns:minmax(0,1fr)}
  .config-context{position:static;max-height:none;overflow:visible;grid-row:auto}
}
@media(max-width:760px){
  .fields{grid-template-columns:repeat(2,minmax(0,1fr))}
  .step-bar{flex-direction:column;align-items:stretch;gap:8px}
  .steps{width:100%;flex:none}
  .step{min-width:0}
  .step span{min-width:0;overflow-wrap:normal;word-break:keep-all;white-space:normal}
  .step-tools{width:100%;justify-content:flex-end}
  .step-section{scroll-margin-top:calc(var(--bar,64px) + 130px)}
}
@media(max-width:490px){
  .fields{grid-template-columns:minmax(0,1fr)}
  .steps{gap:5px}
  .step{flex-direction:column;gap:4px;font-size:11.5px;padding:6px 4px;text-align:center}
  .step span{overflow-wrap:normal;word-break:keep-all}
  .form-footer .row{width:100%}
  .form-footer .btn{flex:1}
}
</style>
