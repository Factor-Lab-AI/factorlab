<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { Copy, Info, Plus, RefreshCw, Trash2 } from 'lucide-vue-next'
import { command, get } from '../api'
import ProfileList from './ProfileList.vue'
import ResponsiveModelSelect from './ResponsiveModelSelect.vue'
import type { ModelPickerOption } from './ModelPicker.vue'
import { errorMessage, profileName, savedId, shortId, type TeamProfile } from './team'
import {
  applyEffort,
  applyModel,
  autoProfileName,
  buildCommandSnippet,
  channelAuthLabel,
  channelModeLabel,
  channelModelOptions,
  channelSelectLabel,
  channelStatusLabel,
  defaultCommandForm,
  matchExistingProfile,
  normalizeChannels,
  reconcileRow,
  type Channel,
} from './settings-logic'
import {
  isAgentDefaultModel,
  modelCandidateSummary,
  modelChipEffortLabel,
  modelDisplayName,
  modelOptionLabel,
  replaceAgentDefaultMarker,
  smallCatalogLimit,
} from './agent-display'
import {
  agentChannelIssue,
  agentPreferenceSelection,
  defaultCreatorSelection,
  type AgentSelection,
  hasAgentData,
  selectAgentChannel,
} from './agent-logic'
import {
  autoProfileNameEn,
  bi,
  channelAuthLabelEn,
  channelDescriptionEn,
  channelModeLabelEn,
  channelSelectLabelEn,
  commandErrorEn,
  errorEn,
  errorPair,
  modelCandidateSummaryEn,
  modelChipEffortLabelEn,
  modelDisplayNameEn,
  modelOptionLabelEn,
  profileNameEn,
  type BiText,
} from './i18n-text'
import { t } from '../studio/i18n'

const props = defineProps<{
  profiles: TeamProfile[]
  loading?: boolean
  error?: string
}>()
const emit = defineEmits<{ retry: [] }>()
const cache = useQueryClient()
const expanded = reactive<Record<string, boolean>>({})
const previewSize = 2

function visibleChannelModels(channel: Channel) {
  const list = channelModelOptions(channel)
  if (list.length <= smallCatalogLimit || expanded[channel.provider] === true) return list
  return list.slice(0, previewSize)
}

function channelModelMore(channel: Channel): boolean {
  return channelModelOptions(channel).length > smallCatalogLimit
}
const commandForm = reactive(defaultCommandForm())
const showCommandErrors = ref(false)
const copyNotice = ref<BiText | null>(null)
const copyError = ref<BiText | null>(null)
const commandSnippet = computed(() => buildCommandSnippet(commandForm))
watch(
  commandForm,
  () => {
    showCommandErrors.value = true
    copyNotice.value = null
    copyError.value = null
  },
  { deep: true },
)
function addCommandModel() {
  commandForm.models.push({ id: '', efforts: '' })
}
function removeCommandModel(index: number) {
  if (commandForm.models.length <= 1) return
  commandForm.models.splice(index, 1)
}
async function copySnippet() {
  if (!commandSnippet.value.ok) return
  copyError.value = null
  copyNotice.value = null
  try {
    const clipboard = navigator.clipboard
    if (!clipboard || typeof clipboard.writeText !== 'function') {
      throw new Error('当前浏览器不支持自动复制，请手动选择上方文本。')
    }
    await clipboard.writeText(commandSnippet.value.file)
    copyNotice.value = bi(
      '已复制授权文件片段。保存为本地 JSON 后，将 FACTORLAB_CHANNELS_FILE 指向该文件并点击「刷新登记」。',
      'Authorization file snippet copied. Save it as a local JSON file, point FACTORLAB_CHANNELS_FILE to it and click "Refresh registry".',
    )
  } catch (e) {
    copyError.value = bi(
      errorMessage(e),
      e instanceof Error && e.message === '当前浏览器不支持自动复制，请手动选择上方文本。'
        ? 'This browser does not support automatic copying. Select the text above manually.'
        : errorEn(e),
    )
  }
}
const channelsQuery = useQuery({
  queryKey: ['channels'],
  queryFn: async () => normalizeChannels(await get<Channel[]>('/api/studio/channels')),
})
const channels = computed(() => channelsQuery.data.value ?? [])
const showAgentMode = computed(() => hasAgentData(channels.value))
const visibleChannels = computed(() =>
  showAgentMode.value
    ? channels.value.filter((channel) => !channel.agent)
    : channels.value,
)
const creatorChannels = computed(() =>
  channels.value.filter((channel) => !channel.agent || agentChannelIssue(channel) === ''),
)
const registryUnavailable = computed(() => channelsQuery.isFetching.value || channelsQuery.isError.value)

const creatorChannel = ref('')
const creatorSelection = reactive({ model: '', effort: '' })
const creatorName = ref('')
const creatorNotice = ref<BiText | null>(null)
const creatorError = ref<BiText | null>(null)
const creatorEdited = ref(false)
const creating = ref(false)
const registrationEpoch = ref(0)
const creatorChannelObj = computed(() =>
  channels.value.find((item) => item.provider === creatorChannel.value),
)
const creatorModels = computed(() => channelModelOptions(creatorChannelObj.value))
const creatorEfforts = computed(() => {
  const model = creatorModels.value.find(
    (item) => item.id === creatorSelection.model,
  )
  return model?.efforts ?? []
})
const creatorPlaceholder = computed(() => {
  const channel = creatorChannelObj.value
  if (!channel || creatorSelection.model === '') {
    return t('例如：CODEX · gpt-6-luna · high', 'e.g. CODEX · gpt-6-luna · high')
  }
  return t(
    autoProfileName(channel, creatorSelection.model, creatorSelection.effort),
    autoProfileNameEn(channel, creatorSelection.model, creatorSelection.effort),
  )
})
const creatorExisting = computed(() => {
  const channel = creatorChannelObj.value
  if (!channel || creatorSelection.model === '') return undefined
  return matchExistingProfile(
    props.profiles,
    channel,
    creatorSelection.model,
    creatorSelection.effort,
  )
})

const creatorChannelOptions = computed<ModelPickerOption[]>(() => [
  { value: '', label: t('请选择通道', 'Select a channel') },
  ...creatorChannels.value.map((channel) => ({
    value: channel.provider,
    label: t(channelSelectLabel(channel), channelSelectLabelEn(channel)),
  })),
])
const creatorModelOptions = computed<ModelPickerOption[]>(() => [
  { value: '', label: t('请选择模型', 'Select a model') },
  ...creatorModels.value.map((model) => ({
    value: model.id,
    label: t(modelOptionLabel(model.id), modelOptionLabelEn(model.id)),
  })),
])
const creatorEffortOptions = computed<ModelPickerOption[]>(() => [
  {
    value: '',
    label: isAgentDefaultModel(creatorSelection.model)
      ? t('智能体自身决定', 'Agent decides')
      : t('默认（服务决定）', 'Default (service decides)'),
  },
  ...creatorEfforts.value.map((effort) => ({ value: effort, label: effort })),
])

function setCreatorChannel(value: string) {
  creatorEdited.value = true
  creatorError.value = null
  creatorNotice.value = null
  const channel = channels.value.find((item) => item.provider === value)
  if (value !== '' && (!channel || agentChannelIssue(channel) !== '')) {
    creatorChannel.value = ''
    creatorSelection.model = ''
    creatorSelection.effort = ''
    creatorError.value = bi(
      '该模型通道当前不可用，请选择已启用且受支持的 CLI 或兼容服务。',
      'This model channel is currently unavailable. Choose an enabled and supported CLI or compatible service.',
    )
    return
  }
  creatorChannel.value = value
  if (!channel) {
    creatorSelection.model = ''
    creatorSelection.effort = ''
    return
  }
  const next = channel.agent
    ? selectAgentChannel(channel, creatorSelection)
    : reconcileRow(channel, creatorSelection)
  creatorSelection.model = next.model
  creatorSelection.effort = next.effort
}

function onCreatorChannel(event: Event) {
  setCreatorChannel((event.target as HTMLSelectElement).value)
}

function setCreatorModel(value: string) {
  creatorEdited.value = true
  const next = applyModel(
    creatorChannelObj.value,
    creatorSelection,
    value,
  )
  creatorSelection.model = next.model
  creatorSelection.effort = next.effort
  creatorError.value = null
  creatorNotice.value = null
}

function onCreatorModel(event: Event) {
  setCreatorModel((event.target as HTMLSelectElement).value)
}

function setCreatorEffort(value: string) {
  creatorEdited.value = true
  const next = applyEffort(
    creatorChannelObj.value,
    creatorSelection,
    value,
  )
  creatorSelection.model = next.model
  creatorSelection.effort = next.effort
  creatorError.value = null
  creatorNotice.value = null
}

function onCreatorEffort(event: Event) {
  setCreatorEffort((event.target as HTMLSelectElement).value)
}

function onCreatorNameInput() {
  creatorEdited.value = true
  creatorNotice.value = null
  creatorError.value = null
}

watch(
  channels,
  (list) => {
    registrationEpoch.value += 1
    if (!creatorEdited.value) {
      const prefill = defaultCreatorSelection(list)
      creatorNotice.value = null
      creatorError.value = null
      if (prefill.provider !== '') {
        creatorChannel.value = prefill.provider
        creatorSelection.model = prefill.model
        creatorSelection.effort = prefill.effort
        return
      }
      if (hasAgentData(list)) {
        creatorChannel.value = ''
        creatorSelection.model = ''
        creatorSelection.effort = ''
        return
      }
    }
    const hadChannel = creatorChannel.value !== ''
    const channel = list.find((item) => item.provider === creatorChannel.value)
    if (!channel || agentChannelIssue(channel) !== '') {
      if (hadChannel) {
        creatorNotice.value = null
        creatorError.value = bi(
          '已选通道在登记刷新后不可用，请重新选择。',
          'The selected channel is unavailable after refreshing the registry. Select another one.',
        )
      }
      creatorChannel.value = ''
      creatorSelection.model = ''
      creatorSelection.effort = ''
      return
    }
    if (hadChannel) {
      creatorNotice.value = null
      creatorError.value = null
    }
    const next = reconcileRow(channel, creatorSelection)
    creatorSelection.model = next.model
    creatorSelection.effort = next.effort
  },
  { immediate: true },
)

async function refreshChannels() {
  registrationEpoch.value += 1
  creatorNotice.value = null
  creatorError.value = null
  await channelsQuery.refetch()
}

function adjustProfile(profile: TeamProfile) {
  creatorError.value = null
  creatorNotice.value = null
  const mode = profile.mode
  if (mode !== 'cli' && mode !== 'command' && mode !== 'compatible') {
    creatorError.value = bi(
      '仅支持调整 CLI、命令或目录兼容配置。',
      'Only CLI, command or catalog-compatible profiles can be adjusted.',
    )
    return
  }
  const channel = channels.value.find(
    (item) => item.provider === profile.provider && item.mode === mode,
  )
  if (!channel) {
    creatorError.value = bi(
      '无法调整：未找到对应的已登记模型通道（可能未安装、已移除或不是目录兼容配置），请重新选择通道创建新版本。',
      'Cannot adjust: no matching registered model channel was found (it may be missing, removed or not catalog-compatible). Select a channel and create a new version.',
    )
    return
  }
  if (archiveChannelBlocked(channel)) {
    return
  }
  if (profile.revision && profile.revision !== channel.revision) {
    creatorError.value = bi(
      '配置已失效：模型通道版本已更新，请重新选择模型或创建新版本。',
      'Profile is stale: the model channel version changed. Select a model again or create a new version.',
    )
    return
  }
  const model = channelModelOptions(channel).find((item) => item.id === profile.model)
  if (!model) {
    creatorError.value = bi(
      '配置已失效：该模型已不在通道模型清单中，请重新选择。',
      'Profile is stale: the model is no longer in the channel model list. Select another one.',
    )
    return
  }
  const effort = profile.effort ?? ''
  if (!isAgentDefaultModel(model.id) && effort !== '' && !model.efforts.includes(effort)) {
    creatorError.value = bi(
      '配置已失效：该强度已不在模型支持列表中，请重新选择强度。',
      'Profile is stale: the effort is no longer supported by this model. Select another effort.',
    )
    return
  }
  creatorEdited.value = true
  creatorChannel.value = channel.provider
  creatorSelection.model = model.id
  creatorSelection.effort = isAgentDefaultModel(model.id) ? '' : effort
  creatorName.value =
    typeof profile.name === 'string' ? replaceAgentDefaultMarker(profile.name) : ''
  creatorNotice.value = isAgentDefaultModel(model.id)
    ? bi(
        '已带回该配置（智能体默认，实际模型未知）；可继续修改并创建模型版本，旧任务引用不变。',
        'Profile loaded (agent default, actual model unknown). You can keep editing and create a model version; existing jobs keep their reference.',
      )
    : bi(
        '已带回该配置的方式、模型与强度；修改强度后点击「创建模型版本」另存新版本，旧任务引用不变。',
        'The profile mode, model and effort were loaded. Adjust the effort and click "Create model version" to save a new version; existing jobs keep their reference.',
      )
}

function archiveChannelBlocked(channel: Channel): boolean {
  if (agentChannelIssue(channel) === '') return false
  creatorError.value = bi(
    '无法调整：该模型通道当前不可用（已停用、仅识别或缺少模型目录），请重新选择有效通道创建新版本。',
    'Cannot adjust: this model channel is unavailable (disabled, recognize-only or missing a model catalog). Select a valid channel and create a new version.',
  )
  return true
}

function creatorTargetKey(): string {
  const channel = creatorChannelObj.value
  const selection = creatorSelection
  if (!channel) {
    return JSON.stringify(['', creatorChannel.value, selection.model, selection.effort])
  }
  return JSON.stringify([
    channel.mode,
    channel.provider,
    channel.revision,
    selection.model,
    selection.effort,
  ])
}

async function createProfile() {
  if (creating.value || registryUnavailable.value) return
  creatorError.value = null
  creatorNotice.value = null
  const channel = creatorChannelObj.value
  if (!channel || agentChannelIssue(channel) !== '') {
    creatorError.value = channel
      ? bi('该模型通道当前不可用，请重新选择。', 'This model channel is currently unavailable. Select another one.')
      : bi('请选择模型通道', 'Select a model channel')
    return
  }
  const normalized = reconcileRow(channel, creatorSelection)
  if (normalized.model === '') {
    creatorError.value = bi('请选择模型', 'Select a model')
    return
  }
  const target = creatorTargetKey()
  const model = normalized.model
  const effort = normalized.effort
  const enteredName = creatorName.value
  const name =
    enteredName.trim() ||
    autoProfileName(channel, model, effort)
  creating.value = true
  try {
    const answer = await command<{ ok?: boolean; id?: string }>('profiles', 'save', {
      name,
      mode: channel.mode,
      provider: channel.provider,
      model,
      effort,
      revision: channel.revision,
    })
    const id = savedId(answer)
    await cache.invalidateQueries({ queryKey: ['profiles'] })
    if (creatorTargetKey() !== target) return
    if (creatorName.value !== enteredName) {
      creatorNotice.value = bi(
        `已创建模型版本（${shortId(id)}）「${name}」。当前名称尚未保存。`,
        `Model version created (${shortId(id)}) for "${name}". The current name has not been saved.`,
      )
    } else {
      creatorNotice.value = bi(
        `已创建模型版本（${shortId(id)}），可在角色分配、研究配置或失败换模时直接选择。`,
        `Model version created (${shortId(id)}). Pick it in role assignment, research configuration or failure recovery.`,
      )
      creatorName.value = ''
    }
  } catch (e) {
    if (creatorTargetKey() === target) creatorError.value = errorPair(e)
  } finally {
    creating.value = false
  }
}

function useAgent(provider: string, draft?: AgentSelection): boolean {
  creatorError.value = null
  creatorNotice.value = null
  const channel = channels.value.find(
    (item) => item.provider === provider && item.agent !== undefined,
  )
  if (!channel || agentChannelIssue(channel) !== '') {
    creatorError.value = bi(
      '该智能体当前不可用于新建配置，请启用已检测且受支持的 CLI 并重试。',
      'This agent cannot be used for a new profile. Enable a detected, supported CLI and try again.',
    )
    return false
  }
  if (registryUnavailable.value) {
    creatorError.value = bi('模型通道正在刷新，请稍后重试。', 'Model channels are refreshing. Try again shortly.')
    return false
  }
  creatorEdited.value = true
  creatorChannel.value = channel.provider
  let preference = draft
    ? reconcileRow(channel, draft)
    : agentPreferenceSelection(channel)
  if (preference.model === '' && channel.agent?.stale !== true) {
    const options = channelModelOptions(channel)
    if (options.length === 1 && isAgentDefaultModel(options[0].id)) {
      preference = { model: options[0].id, effort: '' }
    }
  }
  creatorSelection.model = preference.model
  creatorSelection.effort = preference.effort
  creatorName.value = ''
  creatorNotice.value = draft
    ? bi('已带入本次选择。默认偏好未更改。', 'This selection was loaded. Default preferences are unchanged.')
    : preference.model === ''
      ? bi(
          '已选择该智能体通道；请选择模型与强度后创建模型版本。',
          'Agent channel selected. Choose a model and effort, then create a model version.',
        )
      : isAgentDefaultModel(preference.model)
        ? bi(
            '已带入智能体默认（实际模型未知）；可继续修改并创建模型版本。',
            'Agent default loaded (actual model unknown). You can keep editing and create a model version.',
          )
        : bi(
            '已带入该智能体的有效模型与强度偏好；可继续修改并创建模型版本。',
            'The agent’s valid model and effort preferences were loaded. You can keep editing and create a model version.',
          )
  return true
}

defineExpose({ useAgent })

function shortRevision(revision: string): string {
  return revision.slice(0, 10)
}
</script>
<template>
<section class="panel stack model-center" id="model-center">
<div>
<div class="eyebrow">{{ t('模型版本与通道','MODEL CENTER') }}</div>
<h2>{{ t('模型中心', 'Model center') }}</h2>
<p class="muted">{{ t('模型版本按项目保存，重启后仍可选用。恢复设置不会调用模型。', 'Model versions are saved per project across restarts. Restoring settings does not call a model.') }}</p>
</div>
<div class="channel-section stack">
<div class="headline">
<div><h3>{{ t('连接与可用通道', 'Connections & available channels') }}</h3><p class="muted">{{ t('自动发现本机 CLI、已登记命令与 HTTP 兼容服务。', 'Automatically discovers local CLIs, registered commands and HTTP-compatible services.') }}</p><p class="muted channel-sync-hint">{{ t('刷新登记只重读目录，不执行真实 CLI。', 'Refreshing the registry only re-reads catalogs and never executes a real CLI.') }}</p></div>
<button type="button" class="btn" :disabled="channelsQuery.isFetching.value" @click="refreshChannels"><RefreshCw :size="15"/>{{ t('刷新登记', 'Refresh registry') }}</button>
</div>
<p v-if="channelsQuery.isError.value" class="negative">{{ t('读取失败：', 'Failed to load: ') }}{{ errorMessage(channelsQuery.error.value) }} <button type="button" class="textlink" @click="refreshChannels">{{ t('重试', 'Retry') }}</button></p>
<p v-else-if="channelsQuery.isPending.value" class="muted">{{ t('正在读取模型通道…', 'Loading model channels…') }}</p>
<p v-else-if="!visibleChannels.length" class="muted">{{ showAgentMode ? t('本机 CLI 已在上方「智能体」中管理；下方可登记 HTTP 兼容服务或本机自定义命令。', 'Local CLIs are managed under Agents below; you can register an HTTP-compatible service or a local custom command here.') : t('尚未发现模型通道，可继续使用下方 HTTP 兼容服务或登记本机自定义命令。', 'No model channel discovered yet. You can still use an HTTP-compatible service or register a local custom command below.') }}</p>
<div v-else class="channel-grid">
<article v-for="channel in visibleChannels" :key="channel.provider" class="channel-card">
<div class="channel-head">
<strong>{{ channel.name }}</strong>
<div class="row badges">
<span class="pill">{{ channel.provider }}</span>
<span class="pill soft">{{ t(channelModeLabel(channel.mode), channelModeLabelEn(channel.mode)) }}</span>
</div>
</div>
<p v-if="channel.description" class="muted">{{ t(channel.description, channelDescriptionEn(channel.description)) }}</p>
<div class="row status-line">
<template v-if="channel.mode === 'compatible'">
<span :class="['chip', channel.installed ? 'ok' : 'warn']">{{ channel.installed ? t('配置完整', 'Configuration complete') : t('配置不完整', 'Configuration incomplete') }}</span>
<span class="chip neutral">{{ t('未测试连接', 'Connection untested') }}</span>
</template>
<template v-else>
<span :class="['chip', channel.installed ? 'ok' : 'warn']">{{ channel.installed ? t('已安装', 'Installed') : t('未安装', 'Not installed') }}</span>
<span :class="['chip', channel.auth === 'ready' ? 'ok' : channel.auth === 'missing' ? 'bad' : 'neutral']">{{ t(channelAuthLabel(channel.auth), channelAuthLabelEn(channel.auth)) }}</span>
<span v-if="channelStatusLabel(channel) === '不可安全调用'" class="chip bad">{{ t('不可安全调用', 'Unsafe to call') }}</span>
</template>
<span v-if="channel.revision" class="muted rev">{{ t('版本', 'Version') }} {{ shortRevision(channel.revision) }}</span>
</div>
<div class="muted channel-model-count">{{ t(modelCandidateSummary(channel.models, channel.agent?.catalog), modelCandidateSummaryEn(channel.models, channel.agent?.catalog)) }}</div>
<div class="model-chips" :class="{expanded: expanded[channel.provider]}">
<span v-for="model in visibleChannelModels(channel)" :key="model.id" class="model-chip">
<b>{{ t(modelDisplayName(model.id), modelDisplayNameEn(model.id)) }}</b>
<small>{{ t(modelChipEffortLabel(model.id, model.efforts), modelChipEffortLabelEn(model.id, model.efforts)) }}</small>
</span>
<span v-if="!channelModelOptions(channel).length" class="muted">{{ t('未发现可用模型', 'No models discovered') }}</span>
</div>
<button v-if="channelModelMore(channel)" type="button" class="textlink more-models"
  :aria-expanded="!!expanded[channel.provider]" @click="expanded[channel.provider] = !expanded[channel.provider]">
  {{ expanded[channel.provider] ? t('收起模型', 'Collapse models') : t(`展开全部 ${channelModelOptions(channel).length} 个模型`, `Show all ${channelModelOptions(channel).length} models`) }}
</button>
</article>
</div>
</div>
<div class="profile-creator stack">
<div><h3>{{ t('快速创建模型版本', 'Quick model version') }}</h3><p class="muted">{{ t('不占用角色，直接从通道、模型与强度生成配置版本，供研究配置或失败换模直接选用。', 'Without assigning a role, create a configuration version from a channel, model and effort for research configuration or failure recovery.') }}</p></div>
<div class="creator-grid">
<label class="field"><span>{{ t('通道', 'Channel') }}</span>
<ResponsiveModelSelect
  :ariaLabel="t('渠道模型通道', 'Model channel')"
  :model-value="creatorChannel"
  :options="creatorChannelOptions"
  @update:model-value="setCreatorChannel"
/>
</label>
<label class="field"><span>{{ t('模型', 'Model') }}</span>
<ResponsiveModelSelect
  :ariaLabel="t('渠道模型', 'Channel model')"
  :model-value="creatorSelection.model"
  :options="creatorModelOptions"
  :disabled="!creatorChannelObj"
  @update:model-value="setCreatorModel"
/>
</label>
<label class="field"><span>{{ t('强度', 'Effort') }}</span>
<ResponsiveModelSelect
  :ariaLabel="t('渠道模型强度', 'Channel effort')"
  :model-value="creatorSelection.effort"
  :options="creatorEffortOptions"
  :disabled="!creatorSelection.model || isAgentDefaultModel(creatorSelection.model)"
  @update:model-value="setCreatorEffort"
/>
</label>
<label class="field"><span>{{ t('配置名称', 'Profile name') }}</span>
<input :aria-label="t('渠道模型名称', 'Channel profile name')" v-model.trim="creatorName" @input="onCreatorNameInput" :placeholder="creatorPlaceholder" maxlength="100" />
</label>
</div>
<p v-if="creatorExisting" class="muted existing-hint">{{ t(`已存在相同版本（${profileName(creatorExisting)}），可直接复用或继续保存。`, `An identical version already exists (${profileNameEn(creatorExisting)}). Reuse it or continue saving.`) }}</p>
<p v-if="creatorError" role="alert" class="negative">{{ t(creatorError.zh, creatorError.en) }}</p>
<p v-if="creatorNotice" role="status" class="positive">{{ t(creatorNotice.zh, creatorNotice.en) }}</p>
<div class="row">
<button type="button" class="btn primary" :disabled="creating || registryUnavailable" @click="createProfile">{{ t('创建模型版本', 'Create model version') }}</button>
<span class="muted">{{ t('模型名称留空时自动按「通道 · 模型 · 强度」命名。', 'Leave the name blank to auto-name it "channel · model · effort".') }}</span>
</div>
</div>
<div class="command-builder stack">
<div><h3>{{ t('本机自定义命令', 'Local custom command') }}</h3>
<p class="muted">{{ t('按下方格式填写后复制本地授权文件片段。内容仅在本机生成，不向服务端发送路径或命令；保存为 JSON 文件并设置', 'Fill the form below and copy the local authorization snippet. It is generated locally and never sends paths or commands to the server. Save it as a JSON file, set') }} <code>FACTORLAB_CHANNELS_FILE</code> {{ t('后，点击上方「刷新登记」。', 'and click "Refresh registry" above.') }}</p></div>
<p class="muted command-runtime-hint">{{ t('首次设置', 'The first time you set') }} <code>FACTORLAB_CHANNELS_FILE</code> {{ t('需重启 Studio 服务；之后在原路径修改内容，点击上方「刷新登记」即可生效。可执行文件需真实存在且可执行、别名不能使用内置 CLI 保留名，否则登记时会被跳过或显示未安装。', 'restart the Studio service. After that, edit the same file and click "Refresh registry" above to apply changes. The executable must exist and be runnable, and the alias must not use a reserved built-in CLI name; otherwise registration skips it or shows it as not installed.') }}</p>
<div class="creator-grid">
<label class="field"><span>{{ t('服务别名（大写）', 'Service alias (uppercase)') }}</span><input :aria-label="t('自定义命令别名', 'Custom command alias')" v-model.trim="commandForm.provider" placeholder="MYLOCAL" maxlength="32" /></label>
<label class="field"><span>{{ t('显示名称', 'Display name') }}</span><input :aria-label="t('自定义命令名称', 'Custom command name')" v-model.trim="commandForm.name" :placeholder="t('本机', 'Local')" maxlength="100" /></label>
<label class="field"><span>{{ t('可执行文件绝对路径', 'Absolute executable path') }}</span><input :aria-label="t('自定义命令可执行文件', 'Custom command executable')" v-model.trim="commandForm.executable" placeholder="/absolute/path" /></label>
<label class="field"><span>{{ t('调用参数（空格分隔）', 'Arguments (space separated)') }}</span><input :aria-label="t('自定义命令参数', 'Custom command arguments')" v-model.trim="commandForm.args" placeholder="--model {model} --effort {effort}" /></label>
<label class="field"><span>{{ t('超时秒数', 'Timeout (seconds)') }}</span><input :aria-label="t('自定义命令超时秒数', 'Custom command timeout seconds')" v-model.trim="commandForm.timeout_s" placeholder="60" inputmode="numeric" /></label>
</div>
<div class="command-models stack">
<div class="headline">
<span class="field-title">{{ t('模型与强度', 'Models & efforts') }}</span>
<button type="button" class="btn small" @click="addCommandModel"><Plus :size="14"/>{{ t('添加模型', 'Add model') }}</button>
</div>
<div v-for="(model, index) in commandForm.models" :key="index" class="command-model-row">
<label class="field"><span>{{ t('模型标识', 'Model ID') }}</span><input :aria-label="t(`模型标识 ${index + 1}`, `Model ID ${index + 1}`)" v-model.trim="model.id" placeholder="qwen" /></label>
<label class="field"><span>{{ t('强度列表（逗号或空格分隔，可留空）', 'Effort list (comma or space separated, optional)') }}</span><input :aria-label="t(`模型强度 ${index + 1}`, `Model efforts ${index + 1}`)" v-model.trim="model.efforts" placeholder="low,high" /></label>
<button type="button" class="btn small" :aria-label="t(`移除模型 ${index + 1}`, `Remove model ${index + 1}`)" :disabled="commandForm.models.length <= 1" @click="removeCommandModel(index)"><Trash2 :size="14"/>{{ t('移除', 'Remove') }}</button>
</div>
</div>
<div class="snippet-box stack">
<div class="headline">
<span class="field-title">{{ t('授权文件片段（本地 JSON）', 'Authorization snippet (local JSON)') }}</span>
<button type="button" class="btn primary" :disabled="!commandSnippet.ok" @click="copySnippet"><Copy :size="15"/>{{ t('复制授权文件片段', 'Copy authorization snippet') }}</button>
</div>
<pre :aria-label="t('授权文件片段', 'Authorization snippet')" class="snippet">{{ commandSnippet.ok ? commandSnippet.file : t('填写绝对路径后生成授权文件片段', 'Enter an absolute path to generate the authorization snippet') }}</pre>
<p v-if="!commandSnippet.ok && !showCommandErrors" class="muted">{{ t('填写可执行文件绝对路径后即可生成可复制的授权文件片段。', 'Enter the absolute executable path to generate a copyable authorization snippet.') }}</p>
<ul v-if="showCommandErrors && !commandSnippet.ok" class="negative command-errors" role="alert">
<li v-for="message in commandSnippet.errors" :key="message">{{ t(message, commandErrorEn(message)) }}</li>
</ul>
<p v-if="copyNotice" role="status" class="positive">{{ t(copyNotice.zh, copyNotice.en) }}</p>
<p v-if="copyError" role="alert" class="negative">{{ t(copyError.zh, copyError.en) }}</p>
</div>
</div>
<ProfileList :profiles="profiles" :loading="loading" :error="error" :confirmation-epoch="registrationEpoch"
  :channels="channels" :registry-unavailable="registryUnavailable" @retry="emit('retry')" @adjust="adjustProfile" />
<details class="env-guide" open>
<summary><Info :size="15"/> {{ t('环境与协议说明', 'Environment & protocol notes') }}</summary>
<ul>
<li><b>{{ t('HTTP 兼容服务', 'HTTP-compatible service') }}</b>{{ t('：地址与密钥使用', ': the URL and key use') }} <code>{{ t('FACTORLAB_<别名>_BASE_URL','FACTORLAB_<ALIAS>_BASE_URL') }}</code> {{ t('和', 'and') }} <code>{{ t('FACTORLAB_<别名>_API_KEY','FACTORLAB_<ALIAS>_API_KEY') }}</code>{{ t('；可用', '; declare optional models with') }} <code>FACTORLAB_HTTP_MODELS</code> {{ t('声明可选模型，内容为 JSON，例如', 'as JSON, for example') }} <code>{"LOCAL":[{"id":"qwen","efforts":["low","high"]}]}</code>{{ t('（别名不要与内置 CLI 冲突）。', ' (the alias must not conflict with a built-in CLI).') }}</li>
<li><b>{{ t('本机 CLI', 'Local CLI') }}</b>{{ t('：可用', ': use') }} <code>FACTORLAB_CHANNELS_CATALOG</code> {{ t('在自动发现结果上增补模型目录（不替换发现项），JSON 格式同上，例如', 'to add model catalogs on top of auto-discovery (it never replaces discovered entries). The JSON format is the same, for example') }} <code>{"CODEX":[{"id":"gpt-6-luna","efforts":["high"]}]}</code>。</li>
<li><b>{{ t('本机智能体', 'Local agents') }}</b>{{ t('：本机 CLI 由宿主发现并仅显示标准命令名；宿主可用', ': local CLIs are discovered by the host and only standard command names are shown. The host can provide a provider-to-absolute-executable JSON map through') }} <code>FACTORLAB_AGENT_EXECUTABLES</code> {{ t('提供 provider 到绝对可执行文件的 JSON 映射后重新检测。浏览器不会安装、执行命令或写入该映射。', 'and re-check. The browser never installs or executes commands and never writes that map.') }}</li>
<li><b>{{ t('本机自定义命令', 'Local custom command') }}</b>{{ t('：通过', ': point') }} <code>FACTORLAB_CHANNELS_FILE</code> {{ t('指向本机授权 JSON 文件；首次设置该环境变量后需重启 Studio 服务，之后在原路径修改内容点击刷新即可。调用时', 'to a local authorization JSON file. Restart the Studio service after setting it for the first time; later edits at the same path apply on refresh. On call,') }} <code>stdin</code> {{ t('传入 JSON 提示对象，', 'receives a JSON prompt object and') }} <code>stdout</code> {{ t('直接输出单个提案 JSON（例如', 'outputs a single proposal JSON (for example') }} <code>{"approve":true}</code>{{ t('），不经过 shell。', ') without a shell.') }}</li>
<li><b>{{ t('外发与项目权限', 'External calls & project scope') }}</b>{{ t('：切换运行后仍可选用同一项目的模板和分工。授权、账户和回执留在原运行。普通项目默认允许真实外部调用，宿主可显式禁用，内置演示始终关闭；关闭时返回 MODEL_CALLS_DISABLED。连接测试点击后即探测；试调可能产生费用、确认后才会发起。本机自定义命令只在本机复制配置片段，不向服务端发送路径或命令。', ': templates and role assignments remain available in the same project. Permissions, accounts and receipts stay with the original run. Ordinary projects allow real external calls by default; the host can disable them explicitly, and the built-in demo always keeps them off; when disabled they return MODEL_CALLS_DISABLED. A connection test probes as soon as you click it; trial calls may incur fees and start only after confirmation. Local custom commands only copy a snippet locally and never send paths or commands to the server.') }}</li>
</ul>
</details>
</section>
</template>
<style scoped>
.model-center{gap:17px}
.channel-section{gap:14px}
.channel-grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(260px,1fr))}
.channel-card{border:1px solid var(--line);border-radius:12px;padding:15px;display:grid;gap:10px;align-content:start;background:var(--surface-alt, #152131);min-width:0;overflow-wrap:anywhere}
.channel-head{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;align-items:flex-start}
.badges{gap:6px}
.pill.soft{background:color-mix(in srgb,var(--muted) 14%,transparent);color:var(--muted)}
.status-line{gap:6px}
.chip{display:inline-flex;align-items:center;padding:2px 8px;border-radius:999px;font-size:12px;font-weight:550;line-height:1.6;border:1px solid transparent}
.chip.ok{background:color-mix(in srgb,var(--accent) 14%,transparent);color:var(--accent)}
.chip.warn{background:color-mix(in srgb,var(--amber, #ffc16c) 14%,transparent);color:var(--amber, #ffc16c)}
.chip.bad{background:color-mix(in srgb,var(--red) 14%,transparent);color:var(--red)}
.chip.neutral{background:color-mix(in srgb,var(--muted) 12%,transparent);color:var(--muted)}
.rev{font-size:12px;font-family:var(--mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace)}
.model-chips{display:flex;flex-wrap:wrap;gap:6px}
.channel-sync-hint{font-size:12px;line-height:1.55;margin:2px 0 0}
.channel-model-count{font-size:12px}
.model-chips.expanded{max-height:18rem;overflow-y:auto}
.more-models{justify-self:start;font-size:13px}
.model-chip{display:inline-flex;flex-wrap:wrap;align-items:baseline;gap:3px 6px;border:1px solid var(--line);background:var(--control, #0b131f);border-radius:7px;padding:4px 8px;font-size:12px;max-width:100%;overflow-wrap:anywhere}
.model-chip small{color:var(--muted)}
.profile-creator{border:1px solid var(--line);border-radius:12px;padding:15px 16px;display:grid;gap:12px;background:var(--surface-alt, #152131)}
.creator-grid{display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(170px,1fr))}
.field{display:grid;gap:5px;font-size:13px;font-weight:550}
.field select,.field input{width:100%;font-weight:400}
.existing-hint{color:var(--amber, #ffc16c);background:color-mix(in srgb,var(--amber, #ffc16c) 9%,var(--surface, #101925));border:1px solid color-mix(in srgb,var(--amber, #ffc16c) 26%,var(--line));border-radius:6px;padding:6px 9px;font-size:12px}
.command-builder{border:1px solid var(--line);border-radius:12px;padding:15px 16px;display:grid;gap:12px;background:var(--surface-alt, #152131)}
.command-builder code, .command-runtime-hint code{background:var(--control, #0b131f);border:1px solid var(--line);padding:1px 5px;border-radius:4px;font-family:var(--mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace)}
.command-runtime-hint{font-size:12px;line-height:1.65;background:color-mix(in srgb,var(--blue, #78b1ff) 6%,var(--surface, #101925));border-left:3px solid color-mix(in srgb,var(--blue, #78b1ff) 50%,var(--line));border-radius:4px;padding:8px 10px}
.field-title{font-size:13px;font-weight:650}
.btn.small{padding:6px 10px;font-size:12px;align-self:end}
.command-models{gap:8px}
.command-model-row{display:grid;gap:10px;grid-template-columns:minmax(140px,1fr) minmax(170px,1.3fr) auto;align-items:end}
.snippet-box{border:1px dashed var(--line);border-radius:10px;padding:12px;background:var(--control, #0b131f);gap:8px}
.snippet{max-height:280px;overflow:auto;margin:0;background:var(--paper);border:1px solid var(--line);font-family:var(--mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace)}
.command-errors{margin:0;padding-left:18px;font-size:13px;display:grid;gap:4px}
.env-guide{border:1px solid var(--line);border-radius:12px;padding:12px 16px;background:var(--surface-alt, #152131)}
.env-guide summary{display:flex;align-items:center;gap:7px;font-weight:600;cursor:pointer}
.env-guide ul{margin:10px 0 0;padding-left:20px;display:grid;gap:6px;color:var(--muted);font-size:13px;line-height:1.7}
.env-guide li b{color:var(--ink)}
.env-guide code{background:var(--control, #0b131f);border:1px solid var(--line);padding:1px 5px;border-radius:4px;color:var(--soft, #bbcadb);font-family:var(--mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace)}
@media(max-width:700px){.command-model-row{grid-template-columns:1fr}.btn.small{justify-self:start}}
@media(max-width:640px){.creator-grid{grid-template-columns:1fr}.channel-grid{grid-template-columns:1fr}}
</style>
