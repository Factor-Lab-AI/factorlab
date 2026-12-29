<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { RefreshCw } from 'lucide-vue-next'
import { command, get } from '../api'
import AgentLocation from './AgentLocation.vue'
import {
  applyEffort,
  applyModel,
  channelAuthLabel,
  channelModelOptions,
  normalizeChannels,
  reconcileRow,
  type Channel,
} from './settings-logic'
import {
  agentAdapterLabel,
  isAgentDefaultModel,
  modelCandidateSummary,
  modelChipEffortLabel,
  modelDetailLabel,
  modelDisplayName,
  modelOptionLabel,
  smallCatalogLimit,
} from './agent-display'
import { errorMessage, shortId } from './team'
import {
  agentCatalogLabel,
  agentChannelUsable,
  agentChannels,
  agentCommand,
  agentDefaultTargetKey,
  agentDefaultsDraft,
  agentDefaultsEditable,
  agentDefaultsResetAllowed,
  agentDefaultsTargetKey,
  agentEnableTargetKey,
  agentEnabled,
  agentErrorMessage,
  agentReceiptId,
  agentSourceLabel,
  agentSupported,
  defaultAgentView,
  filterAgentChannels,
  groupAgentChannels,
  hasAgentData,
  planDefaultAction,
  planDefaultsAction,
  planEnableAction,
  type AgentPlan,
  type AgentSelection,
} from './agent-logic'
import {
  agentAdapterLabelEn,
  agentBriefEn,
  agentCatalogLabelEn,
  agentDefaultIssueEn,
  agentDefaultOptionLabelEn,
  agentErrorEn,
  agentPlanErrorEn,
  agentSourceLabelEn,
  bi,
  channelAuthLabelEn,
  channelDescriptionEn,
  modelCandidateSummaryEn,
  modelChipEffortLabelEn,
  modelDisplayNameEn,
  modelOptionLabelEn,
  type BiText,
} from './i18n-text'
import { t } from '../studio/i18n'
import { StudioError } from '../command-notice'

const emit = defineEmits<{ 'use-agent': [provider: string, draft?: AgentSelection] }>()
const cache = useQueryClient()
const channelsQuery = useQuery({
  queryKey: ['channels'],
  queryFn: async () => normalizeChannels(await get<Channel[]>('/api/studio/channels')),
})
const channels = computed(() => channelsQuery.data.value ?? [])

const query = ref('')
const expanded = reactive<Record<string, boolean>>({})
const undetectedOpen = ref(false)
const notice = ref<BiText | null>(null)
const opError = ref<BiText | null>(null)
const busy = ref(false)
const refreshEpoch = ref(0)
const selfRefreshing = ref(false)
const everHadAgent = ref(false)
const drafts = reactive<Record<string, AgentSelection>>({})
const dirty = reactive<Record<string, boolean>>({})
const editSeq = reactive<Record<string, number>>({})
const acked = reactive<Record<string, string>>({})
const ackedRev = reactive<Record<string, string>>({})

const visible = computed(
  () =>
    channelsQuery.isPending.value ||
    hasAgentData(channels.value) ||
    (channelsQuery.isError.value &&
      (channelsQuery.data.value === undefined || everHadAgent.value)),
)
const filtered = computed(() => filterAgentChannels(channels.value, query.value))
const grouped = computed(() => groupAgentChannels(filtered.value))
const detectedShown = computed(() => grouped.value.detected)
const undetectedShown = computed(() => grouped.value.undetected)
const defaultView = computed(() => defaultAgentView(channels.value))
const resolvedDefault = computed<BiText>(() => {
  const selected = defaultView.value.selected
  if (selected) {
    const name = selected.name || selected.provider
    return bi(name, name)
  }
  return defaultView.value.issue
    ? bi('需重新选择', 'Needs reselection')
    : bi('暂无可用默认', 'No available default')
})
const undetectedVisible = computed(() => undetectedOpen.value || query.value.trim() !== '')
const agentList = computed(() => agentChannels(channels.value))
const preview = computed(() => agentList.value.some(channel => channel.agent?.preview))
const showCallsNote = computed(
  () =>
    agentList.value.length > 0 &&
    agentList.value.every((channel) => channel.agent?.calls_enabled === false),
)
const modelPreview = 2
const catalogOpen = reactive<Record<string, boolean>>({})
const undetectedCandidatesOpen = reactive<Record<string, boolean>>({})
const modelQuery = reactive<Record<string, string>>({})

function toggleCatalog(provider: string) {
  catalogOpen[provider] = !catalogOpen[provider]
}

function toggleUndetectedCandidates(provider: string) {
  undetectedCandidatesOpen[provider] = !undetectedCandidatesOpen[provider]
}

function modelOptions(channel: Channel) {
  return channelModelOptions(channel)
}

function modelFilter(channel: Channel): string {
  return (modelQuery[channel.provider] ?? '').trim().toLowerCase()
}

function filteredModels(channel: Channel) {
  const list = modelOptions(channel)
  const query = modelFilter(channel)
  if (query === '') return list
  return list.filter((model) => {
    const text = `${model.id} ${modelDisplayName(model.id)} ${modelOptionLabel(model.id)}`.toLowerCase()
    return text.includes(query)
  })
}

function selectableModels(channel: Channel) {
  const matching = filteredModels(channel)
  const selected = draftFor(channel).model
  if (!selected || matching.some(item => item.id === selected)) return matching
  // Filtering must not hide the target of Save or Apply, or change the draft.
  const current = modelOptions(channel).find(item => item.id === selected)
  return current ? [current, ...matching] : matching
}

function visibleModels(channel: Channel) {
  const all = modelOptions(channel)
  if (modelFilter(channel) !== '') return filteredModels(channel)
  if (all.length <= smallCatalogLimit) return all
  return catalogOpen[channel.provider] === true ? all : all.slice(0, modelPreview)
}

function showCatalogToggle(channel: Channel): boolean {
  return modelFilter(channel) === '' && modelOptions(channel).length > smallCatalogLimit
}

function modelsExpanded(channel: Channel): boolean {
  if (modelFilter(channel) !== '') return filteredModels(channel).length > smallCatalogLimit
  return catalogOpen[channel.provider] === true
}

function isDefaultOnly(channel: Channel): boolean {
  const list = modelOptions(channel)
  return channel.agent?.catalog === 'default' || (list.length === 1 && isAgentDefaultModel(list[0].id))
}

function agentBrief(channel: Channel): string {
  const agent = channel.agent
  if (!agent) return ''
  if (agent.stale) return '已保存的偏好已过期，请展开重新选择'
  if (agent.catalog === 'invalid') {
    return '宿主同步目录无效（CHANNEL_CATALOG_INVALID）'
  }
  const saved = agentDefaultsDraft(channel)
  if (saved.model !== '') {
    return `默认模型 ${modelDetailLabel(saved.model)}${
      saved.effort === '' || isAgentDefaultModel(saved.model) ? '' : ` · ${saved.effort}`
    }`
  }
  if (!agentSupported(channel)) return `命令 · ${agentCommand(channel)}`
  if (!agentEnabled(channel)) return '已停用，保留已保存的偏好'
  return '默认模型未设置'
}

watch(
  () => channels.value,
  (list) => {
    notice.value = null
    opError.value = null
    if (hasAgentData(list)) everHadAgent.value = true
    const known = new Set<string>()
    for (const channel of list) {
      if (!channel.agent) continue
      const provider = channel.provider
      known.add(provider)
      if (
        acked[provider] !== undefined &&
        ackedRev[provider] !== channel.agent.config_revision
      ) {
        delete acked[provider]
        delete ackedRev[provider]
      }
      if (!dirty[provider]) {
        const kept =
          acked[provider] !== undefined &&
          acked[provider] ===
            agentDefaultsTargetKey(channel, drafts[provider] ?? { model: '', effort: '' })
        if (!kept) drafts[provider] = agentDefaultsDraft(channel)
      } else {
        drafts[provider] = reconcileRow(
          channel,
          drafts[provider] ?? { model: '', effort: '' },
        )
      }
    }
    for (const provider of Object.keys(drafts)) {
      if (!known.has(provider)) {
        delete drafts[provider]
        delete dirty[provider]
        delete editSeq[provider]
        delete acked[provider]
        delete ackedRev[provider]
        delete expanded[provider]
        delete catalogOpen[provider]
        delete undetectedCandidatesOpen[provider]
        delete modelQuery[provider]
      }
    }
  },
  { immediate: true },
)

watch(
  () => channelsQuery.isFetching.value,
  (fetching) => {
    if (fetching && !selfRefreshing.value) {
      refreshEpoch.value += 1
      notice.value = null
      opError.value = null
    }
  },
  { flush: 'sync' },
)

function channelByProvider(provider: string): Channel | undefined {
  return channels.value.find((channel) => channel.provider === provider && channel.agent)
}

function toggleExpanded(provider: string) {
  expanded[provider] = !expanded[provider]
}

function draftFor(channel: Channel): AgentSelection {
  return drafts[channel.provider] ?? agentDefaultsDraft(channel)
}

function draftEfforts(channel: Channel): readonly string[] {
  const draft = draftFor(channel)
  return modelOptions(channel).find((model) => model.id === draft.model)?.efforts ?? []
}

function defaultDraftEffortLabel(channel: Channel): string {
  return isAgentDefaultModel(draftFor(channel).model) ? '智能体自身决定' : '默认（服务决定）'
}

function defaultDraftEffortLabelEn(channel: Channel): string {
  return isAgentDefaultModel(draftFor(channel).model) ? 'Agent decides' : 'Default (service decides)'
}

function bumpEdit(provider: string) {
  editSeq[provider] = (editSeq[provider] ?? 0) + 1
  dirty[provider] = true
  delete acked[provider]
  delete ackedRev[provider]
  notice.value = null
  opError.value = null
}

function onDraftModel(channel: Channel, event: Event) {
  if (!agentDefaultsEditable(channel)) return
  const value = (event.target as HTMLSelectElement).value
  drafts[channel.provider] = applyModel(channel, draftFor(channel), value)
  bumpEdit(channel.provider)
}

function onDraftEffort(channel: Channel, event: Event) {
  if (!agentDefaultsEditable(channel)) return
  const value = (event.target as HTMLSelectElement).value
  drafts[channel.provider] = applyEffort(channel, draftFor(channel), value)
  bumpEdit(channel.provider)
}

function canSaveDefaults(channel: Channel): boolean {
  if (!agentDefaultsEditable(channel)) return false
  const draft = draftFor(channel)
  if (draft.model === '') return false
  const plan = planDefaultsAction(channel, draft.model, draft.effort)
  if (!plan.ok) return false
  const target = agentDefaultsTargetKey(channel, draft)
  if (
    acked[channel.provider] === target &&
    ackedRev[channel.provider] === channel.agent?.config_revision
  ) {
    return false
  }
  const initial = agentDefaultsDraft(channel)
  return draft.model !== initial.model || draft.effort !== initial.effort
}

async function refreshAgents() {
  refreshEpoch.value += 1
  notice.value = null
  opError.value = null
  try {
    await channelsQuery.refetch()
  } catch {
    /* query state exposes the failure */
  }
}

interface ExecuteOptions {
  targetCurrent: () => boolean
  onSuccess?: (id: string) => void
}

async function executeAction(
  action: 'default' | 'enable' | 'defaults',
  plan: AgentPlan,
  successMessage: BiText,
  options: ExecuteOptions,
) {
  if (busy.value || channelsQuery.isFetching.value) return
  notice.value = null
  opError.value = null
  if (!plan.ok || !plan.payload) {
    const fallback = plan.error || '设置无效，请刷新后重试。'
    opError.value = bi(fallback, plan.error ? agentPlanErrorEn(plan.error) : 'Invalid settings. Refresh and retry.')
    return
  }
  const started = refreshEpoch.value
  busy.value = true
  try {
    let id: string
    try {
      const receipt = await command<{ ok?: boolean; id?: string }>(
        'agents',
        action,
        plan.payload,
      )
      id = agentReceiptId(receipt)
    } catch (error) {
      if (refreshEpoch.value === started && options.targetCurrent()) {
        opError.value = error instanceof StudioError ? bi(error.zh,error.en) : bi(agentErrorMessage(error), agentErrorEn(error))
      }
      return
    }
    selfRefreshing.value = true
    try {
      await cache.invalidateQueries({ queryKey: ['channels'] })
      await cache.invalidateQueries({ queryKey: ['preferences'] })
    } catch {
      /* the saved acknowledgement remains valid if refresh fails */
    } finally {
      selfRefreshing.value = false
    }
    if (refreshEpoch.value !== started) return
    if (!options.targetCurrent()) return
    options.onSuccess?.(id)
    notice.value = bi(
      `${successMessage.zh}（${shortId(id)}）`,
      `${successMessage.en} (${shortId(id)})`,
    )
  } finally {
    busy.value = false
  }
}

async function onDefaultChange(event: Event) {
  const select = event.target as HTMLSelectElement
  const value = select.value
  if (busy.value || channelsQuery.isFetching.value || value.startsWith('preferred:')) {
    select.value = defaultView.value.value
    return
  }
  const targetChannel = value === '' ? undefined : channelByProvider(value)
  if (value !== '' && !targetChannel) {
    select.value = defaultView.value.value
    notice.value = null
    opError.value = bi(
      '未找到对应的智能体，请刷新后重试。',
      'Agent not found. Refresh and retry.',
    )
    return
  }
  const plan = planDefaultAction(channels.value, value)
  const targetKey = agentDefaultTargetKey(targetChannel, value)
  const label = targetChannel ? targetChannel.name || targetChannel.provider : ''
  await executeAction(
    'default',
    plan,
    value === ''
      ? bi('已恢复自动选择默认智能体', 'Automatic default agent restored')
      : bi(`已保存默认智能体：${label}`, `Default agent saved: ${label}`),
    {
      targetCurrent: () => {
        if (value === '') return agentDefaultTargetKey(undefined, '') === targetKey
        const current = channelByProvider(value)
        return !!current && agentDefaultTargetKey(current, value) === targetKey
      },
    },
  )
  select.value = defaultView.value.value
}

async function onToggleEnabled(channel: Channel, event: Event) {
  const input = event.target as HTMLInputElement
  const next = input.checked
  if (busy.value || channelsQuery.isFetching.value) {
    input.checked = agentEnabled(channel)
    return
  }
  if (next === agentEnabled(channel)) return
  const plan = planEnableAction(channel, next)
  const targetKey = agentEnableTargetKey(channel, next)
  const label = channel.name || channel.provider
  await executeAction(
    'enable',
    plan,
    next
      ? bi(`已启用智能体：${label}`, `Agent enabled: ${label}`)
      : bi(`已停用智能体：${label}`, `Agent disabled: ${label}`),
    {
      targetCurrent: () => {
        const current = channelByProvider(channel.provider)
        return !!current && agentEnableTargetKey(current, next) === targetKey
      },
    },
  )
  const current = channelByProvider(channel.provider)
  input.checked = current ? agentEnabled(current) : agentEnabled(channel)
}

async function saveDefaults(channel: Channel) {
  if (busy.value || channelsQuery.isFetching.value) return
  const draft: AgentSelection = { ...draftFor(channel) }
  const plan = planDefaultsAction(channel, draft.model, draft.effort)
  if (!plan.ok) {
    notice.value = null
    opError.value = bi(plan.error, agentPlanErrorEn(plan.error))
    return
  }
  const targetKey = agentDefaultsTargetKey(channel, draft)
  const startedEdit = editSeq[channel.provider] ?? 0
  await executeAction('defaults', plan, bi('已保存默认模型', 'Default model saved'), {
    targetCurrent: () => {
      const current = channelByProvider(channel.provider)
      if (!current || current.revision !== channel.revision) return false
      if ((editSeq[channel.provider] ?? 0) !== startedEdit) return false
      const currentDraft = drafts[channel.provider] ?? draft
      return agentDefaultsTargetKey(current, currentDraft) === targetKey
    },
    onSuccess: (id) => {
      dirty[channel.provider] = false
      acked[channel.provider] = targetKey
      ackedRev[channel.provider] =
        channelByProvider(channel.provider)?.agent?.config_revision || id
    },
  })
}

async function resetDefaults(channel: Channel) {
  if (busy.value || channelsQuery.isFetching.value) return
  const plan = planDefaultsAction(channel, '', '')
  if (!plan.ok) {
    notice.value = null
    opError.value = bi(plan.error, agentPlanErrorEn(plan.error))
    return
  }
  const startedEdit = editSeq[channel.provider] ?? 0
  await executeAction('defaults', plan, bi('已恢复默认模型', 'Default model reset'), {
    targetCurrent: () => {
      const current = channelByProvider(channel.provider)
      if (!current || current.revision !== channel.revision) return false
      return (editSeq[channel.provider] ?? 0) === startedEdit
    },
    onSuccess: () => {
      drafts[channel.provider] = { model: '', effort: '' }
      dirty[channel.provider] = false
      delete acked[channel.provider]
      delete ackedRev[channel.provider]
    },
  })
}

function useForCreator(channel: Channel) {
  if (!agentChannelUsable(channel)) return
  const draft = dirty[channel.provider] ? { ...draftFor(channel) } : undefined
  emit('use-agent', channel.provider, draft)
}
</script>
<template>
<section v-if="visible" class="panel stack agent-settings" :aria-label="t('智能体', 'Agents')">
<div class="headline agent-head">
<div>
<div class="eyebrow">{{ t('本机智能体','AGENTS') }}</div>
<h2>{{ t('智能体', 'Agents') }}</h2>
<p class="muted">{{ t('本机安装情况自动检测。默认智能体、启停和模型偏好等设置按项目保存。', 'Installed agents are detected automatically. Default agents, availability and preferred models are saved per project.') }}</p>
<p class="muted agent-sync-hint">{{ t('刷新只重读目录，不执行真实 CLI；Orca 同步目录由宿主显式导入后重新同步，不代表已登录或已实测可用。', 'Refresh only re-reads catalogs and never executes a real CLI; the Orca synced catalog is re-synced only after the host imports it explicitly and does not mean signed in or verified available.') }}</p>
</div>
<button type="button" class="btn" :aria-label="t('重新检测智能体', 'Re-check agents')" :disabled="channelsQuery.isFetching.value" @click="refreshAgents">
<RefreshCw :size="15"/>{{ channelsQuery.isFetching.value ? t('检测中…', 'Detecting…') : t('重新检测', 'Re-check') }}
</button>
</div>
<p v-if="channelsQuery.isPending.value && !channelsQuery.data.value" role="status" class="muted agent-checking">{{ t('正在检测本机智能体…', 'Checking local agents…') }}</p>
<p v-else-if="channelsQuery.isFetching.value" role="status" class="muted agent-checking">{{ t('正在重新检测本机智能体…', 'Re-checking local agents…') }}</p>
<p v-if="channelsQuery.isError.value" role="alert" class="negative agent-error">
{{ t('检测失败：', 'Check failed: ') }}{{ errorMessage(channelsQuery.error.value) }}
<button type="button" class="textlink" @click="refreshAgents">{{ t('重试', 'Retry') }}</button>
</p>
<template v-if="hasAgentData(channels)">
<p v-if="opError" role="alert" class="negative agent-op-error">{{ t(opError.zh, opError.en) }}</p>
<p v-if="notice" role="status" class="positive agent-notice">{{ t(notice.zh, notice.en) }}</p>
<div class="agent-controls">
<div class="agent-default" role="group" :aria-label="t('默认智能体设置', 'Default agent settings')">
<label class="field default-select"><span>{{ t('默认智能体', 'Default agent') }}</span>
<select :aria-label="t('默认智能体', 'Default agent')" :value="defaultView.value" :disabled="busy || channelsQuery.isFetching.value" @change="onDefaultChange">
<option v-for="option in defaultView.options" :key="option.value" :value="option.value">{{ t(option.label, agentDefaultOptionLabelEn(option.label)) }}</option>
</select>
</label>
<div class="default-summary">
<span class="pill">{{ defaultView.mode === 'auto' ? t('自动', 'Auto') : t('已指定', 'Explicit') }}</span>
<span>{{ t('当前使用', 'Currently using') }} <strong>{{ t(resolvedDefault.zh, resolvedDefault.en) }}</strong></span>
<span class="muted default-hint">{{ t('用于快速创建，不改变已有分工', 'Used for quick creation; existing assignments stay unchanged') }}</span>
</div>
<p v-if="defaultView.issue" role="alert" class="negative agent-default-issue">{{ t(defaultView.issue, agentDefaultIssueEn(defaultView.issue)) }}</p>
</div>
<label class="field agent-search"><span>{{ t('搜索智能体', 'Search agents') }}</span>
<input type="search" :aria-label="t('搜索智能体', 'Search agents')" :placeholder="t('搜索名称、标识或命令', 'Search name, ID or command')" v-model.trim="query" maxlength="100"/>
</label>
</div>
<p v-if="preview" class="agent-calls-note muted"><span class="pill">{{ t('演示模式', 'Preview mode') }}</span> {{ t('仅展示配置与候选，真实调用始终关闭；未绑定只限制实际调用，配置仍可保存。', 'Shows configuration and candidates only; real calls always stay disabled. Missing bindings only restrict real calls; settings can still be saved.') }}</p>
<p v-else-if="showCallsNote" class="agent-calls-note muted">{{ t('本机模型调用已由宿主显式禁用；重新启用并重启 Studio 前不会发起调用。', 'Local model calls are explicitly disabled by the host; no call starts until they are re-enabled and Studio restarts.') }}</p>
<section class="agent-group agent-detected" :aria-label="t('已检测的智能体', 'Detected agents')">
<div class="agent-group-head">
<h3>{{ t(`已检测 ${detectedShown.length} 个`, `Detected ${detectedShown.length}`) }}</h3>
</div>
<p v-if="!detectedShown.length && !query" class="muted">{{ t('未检测到已安装的智能体。', 'No installed agents detected.') }}</p>
<p v-else-if="!detectedShown.length" class="muted">{{ t('没有匹配的已检测智能体。', 'No matching detected agents.') }}</p>
<article v-for="channel in detectedShown" :key="channel.provider" class="agent-item" :data-provider="channel.provider">
<div class="agent-row">
<div class="agent-main">
<div class="agent-title">
<strong>{{ channel.name }}</strong>
<span v-if="channel.agent?.is_default" class="chip ok">{{ t('当前默认', 'Current default') }}</span>
<span v-else-if="channel.agent?.preferred" class="chip warn">{{ t('已指定', 'Preferred') }}</span>
<span v-if="!agentSupported(channel)" class="chip warn">{{ t('仅识别，不支持安全调用', 'Recognize only; no safe calls') }}</span>
<span v-if="channel.agent?.catalog === 'invalid'" class="chip warn">{{ t('宿主同步目录无效', 'Host-synced catalog invalid') }}</span>
<span v-if="agentSupported(channel) && channel.agent?.adapter === 'unbound'" class="chip info">{{ t('需宿主绑定', 'Host binding required') }}</span>
<span v-if="!agentEnabled(channel)" class="chip neutral">{{ t('已停用', 'Disabled') }}</span>
<span v-if="channel.agent?.stale" class="chip warn">{{ t('设置已过期', 'Settings stale') }}</span>
</div>
<p class="muted agent-brief">{{ t(agentBrief(channel), agentBriefEn(channel, draftFor(channel))) }}</p>
</div>
<div class="row agent-actions">
<label class="switch">
<input type="checkbox" role="switch" :aria-label="t(`启用 ${channel.name}`, `Enable ${channel.name}`)" :checked="agentEnabled(channel)" :disabled="busy || channelsQuery.isFetching.value" @change="onToggleEnabled(channel, $event)"/>
<span>{{ agentEnabled(channel) ? t('已启用', 'Enabled') : t('已停用', 'Disabled') }}</span>
</label>
<button type="button" class="btn small agent-toggle" :aria-expanded="expanded[channel.provider] === true" :aria-controls="`agent-detail-${channel.provider}`" :aria-label="t(`${expanded[channel.provider] ? '收起' : '展开'} ${channel.name}`, `${expanded[channel.provider] ? 'Collapse' : 'Expand'} ${channel.name}`)" @click="toggleExpanded(channel.provider)">
{{ expanded[channel.provider] ? t('收起', 'Collapse') : t('展开', 'Expand') }}
</button>
</div>
</div>
<div v-if="expanded[channel.provider]" :id="`agent-detail-${channel.provider}`" class="agent-detail stack">
<dl class="agent-meta">
<div><dt>{{ t('命令', 'Command') }}</dt><dd><code class="agent-command">{{ agentCommand(channel) }}</code></dd></div>
<div><dt>{{ t('标识', 'ID') }}</dt><dd><code>{{ channel.agent?.orca_id || '—' }}</code></dd></div>
<div><dt>{{ t('执行适配', 'Adapter') }}</dt><dd>{{ t(agentAdapterLabel(channel.agent?.adapter), agentAdapterLabelEn(channel.agent?.adapter)) }}</dd></div>
<div><dt>{{ t('来源', 'Source') }}</dt><dd>{{ t(agentSourceLabel(channel.agent?.source), agentSourceLabelEn(channel.agent?.source)) }}</dd></div>
<div><dt>{{ t('模型目录', 'Model catalog') }}</dt><dd>{{ t(agentCatalogLabel(channel.agent?.catalog), agentCatalogLabelEn(channel.agent?.catalog)) }}</dd></div>
<div><dt>{{ t('授权', 'Authorization') }}</dt><dd>{{ t(channelAuthLabel(channel.auth), channelAuthLabelEn(channel.auth)) }}</dd></div>
<div><dt>{{ t('本机调用', 'Local calls') }}</dt><dd>{{ channel.agent?.calls_enabled ? t('已开启', 'On') : t('未开启', 'Off') }}</dd></div>
<div><dt>{{ t('配置版本', 'Config revision') }}</dt><dd><code>{{ shortId(channel.agent?.config_revision) }}</code></dd></div>
</dl>
<p v-if="channel.description" class="muted">{{ t(channel.description, channelDescriptionEn(channel.description)) }}</p>
<AgentLocation :channel="channel" />
<p v-if="!agentSupported(channel)" class="agent-note warn">{{ t('已检测到本机安装，但没有受支持的安全非交互适配：仅用于识别，不能设为默认或交给模型执行。', 'Installed locally, but no supported safe non-interactive adapter was found: recognize only, it cannot be the default or executed by a model.') }}</p>
<p v-else class="muted">{{ t('安装与登记不代表可调用；真实调用仍受宿主开关与确认约束。', 'Installation and registration do not mean callable; real calls still require the host switch and confirmation.') }}</p>
<p v-if="channel.agent?.catalog === 'invalid'" class="agent-note warn">{{ t('宿主同步目录无效（CHANNEL_CATALOG_INVALID），请宿主重新同步。', 'Host-synced catalog invalid (CHANNEL_CATALOG_INVALID); resync on the host.') }}</p>
<p v-if="channel.agent?.catalog === 'default'" class="agent-note muted">{{ t('只提供智能体自身默认；实际模型未知，强度由智能体自身决定。', 'Only the agent’s own default is available; the actual model is unknown and the agent decides the effort.') }}</p>
<p v-if="agentSupported(channel) && channel.agent?.adapter === 'unbound'" class="agent-note">{{ t('未绑定受控执行入口（CHANNEL_ADAPTER_REQUIRED）：仅影响实际调用，配置仍可保存。', 'No controlled execution adapter bound (CHANNEL_ADAPTER_REQUIRED): only real calls are affected; settings can still be saved.') }}</p>
<div class="agent-models" :class="{'default-only': isDefaultOnly(channel)}">
<div class="agent-models-head">
<span class="agent-models-label">{{ t(modelCandidateSummary(channel.models, channel.agent?.catalog), modelCandidateSummaryEn(channel.models, channel.agent?.catalog)) }}</span>
<span v-if="modelFilter(channel) !== ''" class="muted model-match-count">{{ t(`匹配 ${filteredModels(channel).length} 个`, `${filteredModels(channel).length} matched`) }}</span>
</div>
<template v-if="modelOptions(channel).length">
<label v-if="modelOptions(channel).length > 1" class="field model-search-field">
<span>{{ t('查找模型', 'Find model') }}</span>
<input type="search" :aria-label="t(`查找 ${channel.name} 模型`, `Find ${channel.name} model`)" :placeholder="t('按模型 ID 查找', 'Search by model ID')" v-model.trim="modelQuery[channel.provider]" maxlength="100"/>
</label>
<div class="agent-model-chips" :class="{expanded: modelsExpanded(channel)}">
<span v-for="model in visibleModels(channel)" :key="model.id" class="model-chip"><b>{{ t(modelDisplayName(model.id), modelDisplayNameEn(model.id)) }}</b><small> · {{ t(modelChipEffortLabel(model.id, model.efforts), modelChipEffortLabelEn(model.id, model.efforts)) }}</small></span>
<span v-if="!visibleModels(channel).length" class="muted">{{ t('没有匹配的模型', 'No matching models') }}</span>
</div>
<button v-if="showCatalogToggle(channel)" type="button" class="textlink more-models" :aria-expanded="catalogOpen[channel.provider] === true" :aria-label="t(`${catalogOpen[channel.provider] ? '收起' : '展开'} ${channel.name} 模型列表`, `${catalogOpen[channel.provider] ? 'Collapse' : 'Expand'} ${channel.name} model list`)" @click="toggleCatalog(channel.provider)">
{{ catalogOpen[channel.provider] ? t('收起模型', 'Collapse models') : t(`展开全部 ${modelOptions(channel).length} 个模型`, `Show all ${modelOptions(channel).length} models`) }}
</button>
</template>
<span v-else>{{ t('暂无模型候选', 'No model candidates') }}</span>
</div>
<template v-if="agentSupported(channel)">
<div class="agent-defaults stack" role="group" :aria-label="t(`${channel.name} 模型偏好`, `${channel.name} model preferences`)">
<div class="defaults-grid">
<label class="field"><span>{{ t('默认模型', 'Default model') }}</span>
<select :aria-label="t(`${channel.name} 默认模型`, `${channel.name} default model`)" :value="draftFor(channel).model" :disabled="!agentDefaultsEditable(channel) || channelsQuery.isFetching.value" @change="onDraftModel(channel, $event)">
<option value="">{{ t('未设置', 'Not set') }}</option>
<option v-for="model in selectableModels(channel)" :key="model.id" :value="model.id">{{ t(modelOptionLabel(model.id), modelOptionLabelEn(model.id)) }}</option>
</select>
</label>
<label class="field"><span>{{ t('推理强度', 'Reasoning effort') }}</span>
<select :aria-label="t(`${channel.name} 默认强度`, `${channel.name} default effort`)" :value="draftFor(channel).effort" :disabled="!agentDefaultsEditable(channel) || channelsQuery.isFetching.value || draftFor(channel).model === '' || isAgentDefaultModel(draftFor(channel).model)" @change="onDraftEffort(channel, $event)">
<option value="">{{ t(defaultDraftEffortLabel(channel), defaultDraftEffortLabelEn(channel)) }}</option>
<option v-for="effort in draftEfforts(channel)" :key="effort" :value="effort">{{ effort }}</option>
</select>
</label>
</div>
<p v-if="channel.agent?.stale" class="agent-note warn">{{ t('已保存的默认或模型偏好指向失效版本，未套用旧偏好；请重新选择，或恢复默认清除。', 'Saved defaults or model preferences point to a stale version and were not applied. Choose again or reset defaults.') }}</p>
<p v-if="!agentEnabled(channel)" class="agent-note muted">{{ t('该智能体已停用，启用后可修改模型偏好；已保存的偏好保留。', 'This agent is disabled. Enable it to edit model preferences; saved preferences are kept.') }}</p>
<div class="row">
<button type="button" class="btn" :aria-label="t(`保存 ${channel.name} 默认模型`, `Save ${channel.name} default model`)" :disabled="!canSaveDefaults(channel) || busy || channelsQuery.isFetching.value" @click="saveDefaults(channel)">{{ t('保存默认', 'Save defaults') }}</button>
<button type="button" class="btn" :aria-label="t(`恢复 ${channel.name} 默认`, `Reset ${channel.name} defaults`)" :disabled="!agentDefaultsResetAllowed(channel) || busy || channelsQuery.isFetching.value" @click="resetDefaults(channel)">{{ t('恢复默认', 'Reset defaults') }}</button>
<button type="button" class="btn" :aria-label="t(`带入快速创建 ${channel.name}`, `Use ${channel.name} in quick create`)" :disabled="!agentChannelUsable(channel) || busy || channelsQuery.isFetching.value" @click="useForCreator(channel)">{{ t('带入快速创建', 'Use in quick create') }}</button>
</div>
</div>
</template>
<div v-else-if="agentDefaultsResetAllowed(channel)" class="agent-defaults stack">
<div class="row">
<button type="button" class="btn" :aria-label="t(`恢复 ${channel.name} 默认`, `Reset ${channel.name} defaults`)" :disabled="busy || channelsQuery.isFetching.value" @click="resetDefaults(channel)">{{ t('恢复默认', 'Reset defaults') }}</button>
</div>
</div>
</div>
</article>
</section>
<section class="agent-group agent-undetected" :aria-label="t('未检测到的智能体', 'Undetected agents')">
<button type="button" class="textlink undetected-toggle" :aria-label="t('切换未检测到的智能体', 'Toggle undetected agents')" :aria-expanded="undetectedVisible ? 'true' : 'false'" aria-controls="agents-undetected-list" @click="undetectedOpen = !undetectedOpen">
{{ undetectedVisible ? t('收起', 'Collapse') : t('展开', 'Expand') }} {{ t(`未检测到（${undetectedShown.length}）`, `undetected (${undetectedShown.length})`) }}
</button>
<div v-if="undetectedVisible" id="agents-undetected-list" class="undetected-list stack">
<p v-if="!undetectedShown.length && !query" class="muted">{{ t('没有其他可安装的智能体。', 'No other agents available to install.') }}</p>
<p v-else-if="!undetectedShown.length" class="muted">{{ t('没有匹配的未检测智能体。', 'No matching undetected agents.') }}</p>
<article v-for="channel in undetectedShown" :key="channel.provider" class="agent-item undetected-item" :data-provider="channel.provider">
<div class="agent-row">
<div class="agent-main">
<div class="agent-title">
<strong>{{ channel.name }}</strong>
<span v-if="!agentEnabled(channel)" class="chip neutral">{{ t('已停用', 'Disabled') }}</span>
<span v-if="!agentSupported(channel)" class="chip warn">{{ t('仅识别', 'Recognize only') }}</span>
<span v-if="channel.agent?.catalog === 'invalid'" class="chip warn">{{ t('宿主同步目录无效', 'Host-synced catalog invalid') }}</span>
</div>
<p class="muted agent-undetected-meta">{{ t('来源：', 'Source: ') }}{{ t(agentSourceLabel(channel.agent?.source), agentSourceLabelEn(channel.agent?.source)) }} · {{ t('目录：', 'Catalog: ') }}{{ t(agentCatalogLabel(channel.agent?.catalog), agentCatalogLabelEn(channel.agent?.catalog)) }} · {{ t('适配：', 'Adapter: ') }}{{ t(agentAdapterLabel(channel.agent?.adapter), agentAdapterLabelEn(channel.agent?.adapter)) }}</p>
<p class="muted agent-undetected-install">{{ t('未安装：仅可查看候选，不能设为默认或保存模型偏好。', 'Not installed: candidates are read-only; it cannot be the default or save model preferences.') }}</p>
</div>
<div class="row agent-actions">
<label class="switch">
<input type="checkbox" role="switch" :aria-label="t(`启用 ${channel.name}`, `Enable ${channel.name}`)" :checked="agentEnabled(channel)" :disabled="busy || channelsQuery.isFetching.value" @change="onToggleEnabled(channel, $event)"/>
<span>{{ agentEnabled(channel) ? t('已启用', 'Enabled') : t('已停用', 'Disabled') }}</span>
</label>
<button type="button" class="btn small" :aria-expanded="undetectedCandidatesOpen[channel.provider] === true" :aria-label="t(`${undetectedCandidatesOpen[channel.provider] ? '收起' : '展开'} ${channel.name} 候选`, `${undetectedCandidatesOpen[channel.provider] ? 'Collapse' : 'Expand'} ${channel.name} candidates`)" @click="toggleUndetectedCandidates(channel.provider)">{{ undetectedCandidatesOpen[channel.provider] ? t('收起候选', 'Collapse candidates') : t('查看候选', 'View candidates') }}</button>
<button v-if="agentDefaultsResetAllowed(channel)" type="button" class="btn small" :aria-label="t(`恢复 ${channel.name} 默认`, `Reset ${channel.name} defaults`)" :disabled="busy || channelsQuery.isFetching.value" @click="resetDefaults(channel)">{{ t('恢复默认', 'Reset defaults') }}</button>
</div>
</div>
<div v-if="undetectedCandidatesOpen[channel.provider]" class="undetected-candidates stack">
<template v-if="modelOptions(channel).length === 1 && isAgentDefaultModel(modelOptions(channel)[0].id)">
<p class="undetected-default-line">{{ t('跟随智能体默认，实际模型未知', 'Follows agent default; actual model unknown') }}</p>
</template>
<template v-else-if="modelOptions(channel).length">
<span class="muted undetected-candidates-count">{{ t(modelCandidateSummary(channel.models, channel.agent?.catalog), modelCandidateSummaryEn(channel.models, channel.agent?.catalog)) }}</span>
<div class="agent-model-chips readonly-models">
<span v-for="model in modelOptions(channel)" :key="model.id" class="model-chip"><b>{{ t(modelDisplayName(model.id), modelDisplayNameEn(model.id)) }}</b><small> · {{ t(modelChipEffortLabel(model.id, model.efforts), modelChipEffortLabelEn(model.id, model.efforts)) }}</small></span>
</div>
</template>
<p v-else class="muted">{{ t('暂无模型候选', 'No model candidates') }}</p>
</div>
<AgentLocation :channel="channel" />
</article>
</div>
</section>
<p class="muted agent-scope">{{ t('停用后不再发起新调用，原分工与历史记录保留。选择智能体时会带入模型和推理强度，预填不代表授权调用。', 'Once disabled, no new calls start; existing assignments and history remain. Selecting an agent loads its model and effort, but prefill never grants call authorization.') }}</p>
</template>
</section>
</template>
<style scoped>
.agent-settings{gap:14px}
.agent-head{align-items:flex-start;gap:10px}
.agent-head p{font-size:12px;line-height:1.65;max-width:780px;margin-top:3px}
.agent-controls{display:flex;flex-wrap:wrap;gap:10px 12px;align-items:flex-end}
.agent-default{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;border:1px solid var(--line);border-radius:10px;padding:9px 11px;background:var(--surface-alt, #152131);flex:1 1 420px;min-width:0}
.default-select{display:flex;align-items:center;gap:8px;flex:0 1 auto;min-width:0}
.default-select>span{white-space:nowrap}
.default-select select{width:auto;min-width:200px;max-width:280px;padding:6px 9px;min-height:36px}
.default-summary{display:flex;flex-wrap:wrap;gap:6px 8px;align-items:center;font-size:12px;min-width:0}
.default-hint{font-size:12px}
.agent-default-issue{flex:1 1 100%;margin:0}
.agent-search{flex:0 1 220px;min-width:160px;display:flex;align-items:center;gap:8px}
.agent-search>span{white-space:nowrap}
.agent-search input{width:100%;min-width:0;padding:6px 9px;min-height:36px}
.agent-calls-note{font-size:12px;line-height:1.6;margin:-2px 0 0}
.agent-calls-note code{background:var(--control, #0b131f);border:1px solid var(--line);padding:1px 5px;border-radius:4px;font-family:var(--mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace)}
.agent-group{display:grid;gap:8px}
.agent-group-head{display:flex;align-items:baseline;gap:8px}
.agent-group-head h3{font-size:14px}
.agent-item{border:1px solid var(--line);border-radius:10px;padding:10px 12px;background:var(--surface-alt, #152131);display:grid;gap:8px;min-width:0}
.agent-row{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:6px 12px}
.agent-main{display:grid;gap:2px;min-width:0;flex:1 1 220px}
.agent-title{display:flex;align-items:center;flex-wrap:wrap;gap:6px;min-width:0}
.agent-brief{font-size:12px;line-height:1.5;margin:0;overflow-wrap:anywhere}
.agent-undetected-meta{font-size:12px;line-height:1.5;margin:0;overflow-wrap:anywhere}
.agent-sync-hint{font-size:12px;line-height:1.6;margin:2px 0 0}
.agent-actions{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin-left:auto;flex:0 0 auto}
.agent-toggle{padding:4px 10px;font-size:12px;line-height:1.4}
.switch{display:inline-flex;align-items:center;gap:5px;font-size:12px;cursor:pointer;white-space:nowrap}
.switch input{appearance:none;cursor:pointer;width:33px;height:20px;border:0;border-radius:20px;background:#3a4a5e;padding:3px;margin:0}
.switch input::after{display:block;content:"";height:14px;width:14px;border-radius:50%;background:var(--ink)}
.switch input:checked{background:var(--accent)}
.switch input:checked::after{background:var(--paper)}
.switch input:checked::after{transform:translateX(13px)}
.switch input:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
.switch input:disabled{cursor:wait;opacity:.6}
.agent-calls-note .pill{margin-right:6px}
.agent-detail{border-top:1px solid var(--line);padding-top:8px;gap:8px}
.agent-meta{display:flex;flex-wrap:wrap;gap:4px 14px;margin:0;font-size:12px}
.agent-meta div{display:inline-flex;align-items:baseline;gap:4px;min-width:0}
.agent-meta dt{color:var(--muted)}
.agent-meta dd{margin:0;overflow-wrap:anywhere}
.agent-command{background:var(--control, #0b131f);border:1px solid var(--line);padding:1px 5px;border-radius:4px;font-size:12px;font-family:var(--mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace)}
.agent-note{font-size:12px;line-height:1.6;border-radius:8px;padding:7px 9px;background:var(--control, #0b131f);border:1px solid var(--line)}
.agent-note.warn{color:var(--amber, #ffc16c);background:color-mix(in srgb,var(--amber, #ffc16c) 9%,var(--surface, #101925));border-color:color-mix(in srgb,var(--amber, #ffc16c) 26%,var(--line))}
.agent-models{font-size:12px;display:grid;gap:6px;min-width:0;color:var(--muted)}
.agent-models.default-only{color:var(--ink)}
.agent-models.default-only .model-chip{border-color:color-mix(in srgb,var(--accent) 35%,var(--line));background:color-mix(in srgb,var(--accent) 8%,var(--control, #0b131f))}
.agent-models-head{display:flex;flex-wrap:wrap;gap:4px 8px;align-items:baseline}
.agent-models-label{font-weight:600;color:var(--ink)}
.model-match-count{font-size:11px}
.model-search-field{max-width:240px;min-width:0;gap:3px}
.model-search-field span{font-size:11px;color:var(--muted)}
.model-search-field input{padding:4px 7px;font-size:12px;min-height:32px}
.agent-model-chips{display:flex;flex-wrap:wrap;gap:5px;flex:1 1 100%;min-width:0}
.agent-model-chips.expanded{max-height:13rem;overflow-y:auto}
.model-chip{display:inline-flex;align-items:baseline;gap:4px;border:1px solid var(--line);background:var(--control, #0b131f);border-radius:6px;padding:2px 7px;font-size:12px;max-width:100%;overflow-wrap:anywhere}
.model-chip small{color:var(--muted)}
.more-models{justify-self:flex-start;font-size:12px}
.agent-defaults{border-top:1px solid var(--line);padding-top:8px;gap:8px}
.defaults-grid{display:grid;gap:8px;grid-template-columns:repeat(auto-fit,minmax(140px,1fr))}
.field{display:grid;gap:4px;font-size:12px;font-weight:550}
.field select,.field input{width:100%;font-weight:400}
.agent-defaults .btn{padding:6px 10px;font-size:12px}
.chip{display:inline-flex;align-items:center;padding:1px 7px;border-radius:999px;font-size:11px;font-weight:550;line-height:1.65;border:1px solid transparent}
.chip.ok{background:color-mix(in srgb,var(--accent) 14%,transparent);color:var(--accent)}
.chip.warn{background:color-mix(in srgb,var(--amber, #ffc16c) 14%,transparent);color:var(--amber, #ffc16c)}
.chip.neutral{background:color-mix(in srgb,var(--muted) 14%,transparent);color:var(--muted)}
.chip.info{background:color-mix(in srgb,var(--blue, #78b1ff) 14%,transparent);color:var(--blue, #78b1ff)}
.undetected-toggle{justify-self:start;font-size:12px}
.undetected-list{gap:8px}
.agent-undetected-install{font-size:12px;line-height:1.5;margin:0}
.undetected-candidates{border-top:1px solid var(--line);padding-top:6px;gap:5px;font-size:12px;min-width:0}
.undetected-default-line{margin:0;font-size:12px;color:var(--ink)}
.undetected-candidates-count{font-size:12px}
.readonly-models{max-height:10rem;overflow-y:auto}
.agent-hint{font-size:12px;line-height:1.6;margin:0;overflow-wrap:anywhere}
.agent-hint code{background:var(--control, #0b131f);border:1px solid var(--line);padding:1px 5px;border-radius:4px}
.agent-scope{font-size:12px;line-height:1.65;margin-top:0}
.agent-op-error,.agent-notice{font-size:12px;line-height:1.5;margin:0}
@media(max-width:760px){
.agent-controls{align-items:stretch}
.agent-default{flex-basis:100%;padding:8px}
.default-select{flex:1 1 100%}
.default-select select{flex:1 1 auto;min-width:0;max-width:none;width:100%}
.agent-search{flex:1 1 100%}
.agent-item{padding:8px 10px}
.model-search-field{max-width:none;width:100%}
}
@media(max-width:420px){
.default-select{flex-wrap:wrap}
.agent-actions{width:100%;justify-content:flex-start;margin-left:0}
.agent-actions .switch{margin-right:4px}
}
</style>
