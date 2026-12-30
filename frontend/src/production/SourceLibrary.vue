<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { Database } from 'lucide-vue-next'
import { useRoute } from 'vue-router'
import { get } from '../api'
import { CommandNotice } from '../command-notice'
import { t } from '../studio/i18n'
import {
  COLLECTOR_REVIEW_NOTICE,
  collectorErrorCode,
  collectorErrorPair,
  collectorReadError,
  isCollectorDraftInvalidatingError,
  parseLegacySourceDetail,
  previewTransferSource,
  transferSource,
} from './collectors'
import type { LegacyCollectorPreview } from './collector-types'
import type { SavedSource } from './types'
import CollectorSummaryCard from './CollectorSummaryCard.vue'
import SourcePlanCard from './SourcePlanCard.vue'

const props = defineProps<{ sources: SavedSource[], runId: string, revision: number }>()
const route = useRoute()
const selected = ref('')
watch(() => route.query.source, key => { selected.value = typeof key === 'string' ? key : '' }, { immediate: true })
const current = computed(() => props.sources.find(s => s.source_id === selected.value))
const queryClient = useQueryClient()
const detailKey = computed(() => ['source-definition', props.runId, current.value?.source_id] as const)
const detail = useQuery({
  queryKey: detailKey,
  enabled: computed(() => !!current.value),
  retry: false,
  queryFn: async ({ queryKey, signal }) => {
    const ref = props.sources.find(source => source.source_id === queryKey[2])
    if (queryKey[1] !== props.runId || !ref) throw new Error('INVALID_RESPONSE')
    const response = await get('/api/studio/production/sources/' + ref.source_id)
    signal.throwIfAborted()
    const parsed = parseLegacySourceDetail(response, ref)
    if (!parsed) throw Object.assign(new Error('INVALID_RESPONSE'), { code: 'INVALID_RESPONSE' })
    return parsed
  },
})

const transferPreview = ref<LegacyCollectorPreview | null>(null)
const transferSaving = ref(false)
const transferError = ref('')
let disposed = false
let transferToken = 0

const detailError = computed(() => collectorReadError(detail.error.value))
const transferUnknown = computed(() => transferError.value === 'PRODUCTION_UNKNOWN')
const transferErrorPair = computed<readonly [string, string]>(() => transferUnknown.value
  ? ['转存操作结果未知，请先核对来源记录，再决定是否手动重试。', 'The transfer outcome is unknown. Check the source record before retrying manually.'] as const
  : collectorErrorPair(transferError.value))
const shownCollector = computed(() => detail.data.value?.collector ?? null)

watch([() => selected.value, () => props.runId], () => {
  transferPreview.value = null
  transferError.value = ''
  transferToken++
  transferSaving.value = false
}, { flush: 'sync' })
watch(detail.isError, failed => {
  const source = current.value
  if (!failed || !source) return
  transferPreview.value = null
  transferError.value = ''
  transferSaving.value = false
  transferToken++
})
onBeforeUnmount(() => {
  disposed = true
  transferToken++
})

function transferFailure(caught: unknown): string {
  if (caught instanceof CommandNotice) {
    return caught.kind === 'unknown' ? 'PRODUCTION_UNKNOWN' : 'CANCELLED_NO_SUBMIT'
  }
  return collectorErrorCode(caught, 'PRODUCTION_UNAVAILABLE')
}

function uuid(): string {
  // This value is only a command idempotency id passed as command_id to `command(...)`;
  // it is never used as a security token, so the fallback below needs no CSPRNG.
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, ch => {
    const value = Math.floor(Math.random() * 16)
    return (ch === 'x' ? value : (value & 0x3) | 0x8).toString(16)
  })
}

async function startTransfer() {
  const source = current.value
  if (!source || transferSaving.value) return
  const sourceId = source.source_id
  const token = ++transferToken
  transferSaving.value = true
  transferError.value = ''
  transferPreview.value = null
  try {
    const preview = await previewTransferSource({ run_id: props.runId, revision: props.revision, pin: sourceId }, uuid())
    if (disposed || token !== transferToken || !current.value || current.value.source_id !== sourceId) return
    transferSaving.value = false
    transferPreview.value = preview
  } catch (caught) {
    if (disposed || token !== transferToken) return
    transferSaving.value = false
    transferError.value = transferFailure(caught)
  }
}

async function confirmTransfer() {
  const preview = transferPreview.value
  if (!preview || transferSaving.value) return
  const token = ++transferToken
  const key = detailKey.value
  transferSaving.value = true
  transferError.value = ''
  try {
    const result = await transferSource({
      run_id: props.runId,
      draft_id: preview.draft_id,
      revision: preview.revision,
      pin: preview.pin,
      legacy_pin: preview.legacy_pin,
    }, uuid())
    if (disposed || token !== transferToken) return
    await queryClient.cancelQueries({ queryKey: key, exact: true })
    if (disposed || token !== transferToken || key !== detailKey.value) return
    transferSaving.value = false
    queryClient.setQueryData<NonNullable<typeof detail.data.value>>(key, previous =>
      previous && (previous.collector ? previous : { ...previous, collector: result.collector }))
    transferPreview.value = null
  } catch (caught) {
    if (disposed || token !== transferToken) return
    transferSaving.value = false
    const code = transferFailure(caught)
    transferError.value = code
    if (isCollectorDraftInvalidatingError(code)) transferPreview.value = null
  }
}

function cancelTransfer() {
  if (transferSaving.value) return
  transferPreview.value = null
  transferError.value = ''
}
</script>

<template>
  <section class="panel library" data-source-library>
    <h2>{{ t('已保存的数据源', 'Saved data sources') }}</h2>
    <div class="row">
      <button v-for="s in sources" :key="s.source_id" type="button" class="btn" :data-saved-source="s.source_id"
        :aria-expanded="current === s" @click="selected = selected === s.source_id ? '' : s.source_id">
        <Database :size="15" aria-hidden="true" /> {{ s.spec.symbol }} · yfinance · {{ s.spec.days }}
        {{ s.spec.unit === 'sessions' ? t('个交易日', 'sessions') : t('个自然日', 'days') }}
      </button>
    </div>
    <template v-if="current">
      <small v-if="detail.isPending.value">{{ t('正在读取定义…', 'Reading definition…') }}</small>
      <p v-else-if="detail.isError.value" role="alert">
        {{ t('数据源不可用，请刷新后重试。', 'Source unavailable. Refresh and try again.') }}
        {{ t(...collectorErrorPair(detailError)) }} · {{ detailError }}
      </p>
      <template v-else-if="detail.data.value">
        <SourcePlanCard :plan="detail.data.value.plan" saved />
        <div class="legacy-meta" data-legacy-meta>
          <p><small>{{ t('旧来源 pin', 'Legacy pin') }}</small> <code data-legacy-pin>{{ detail.data.value.plan.source_id }}</code></p>
          <p><small>{{ t('旧脚本摘要', 'Legacy script SHA-256') }}</small> <code data-legacy-sha>{{ detail.data.value.plan.script_sha256 }}</code></p>
        </div>
        <section v-if="shownCollector" class="transferred" data-legacy-collector>
          <p class="positive">{{ t('已转存到项目采集脚本', 'Transferred to a project collection script') }}</p>
          <CollectorSummaryCard :summary="shownCollector" :legacy-pin="detail.data.value.plan.source_id" />
        </section>
        <section v-else class="transfer-box" data-transfer-box>
          <p>{{ t('可把旧 yfinance 定义显式转存为项目采集脚本。转存会按旧参数生成合规的 collect() 脚本并保存到项目 production/collectors/<id>/collect.py，不改变旧 pin 或旧脚本，也不会执行脚本或联网。', 'You can explicitly transfer the legacy yfinance definition to a project collection script. This generates a compliant collect() script from the old parameters and saves it to production/collectors/<id>/collect.py without changing the legacy pin or script, executing it or accessing the network.') }}</p>
          <button v-if="!transferPreview" type="button" class="btn" data-transfer-preview :disabled="transferSaving" @click="startTransfer">
            {{ transferSaving ? t('正在生成转换预览…', 'Preparing transfer preview…') : t('转存到项目采集脚本', 'Transfer to project collector') }}
          </button>
          <div v-if="transferPreview" class="transfer-confirm" data-transfer-confirm>
            <h4>{{ t('确认转存', 'Confirm transfer') }}</h4>
            <p><strong>{{ transferPreview.spec.title }}</strong> · {{ transferPreview.spec.provider }}</p>
            <p>{{ transferPreview.spec.description }}</p>
            <p><small>{{ t('将保存到', 'Will save to') }}</small> <code data-transfer-path>{{ transferPreview.script_path }}</code></p>
            <p><small>{{ t('脚本摘要', 'Script SHA-256') }}</small> <code data-transfer-sha>{{ transferPreview.script_sha256 }}</code></p>
            <p><small>{{ t('来源 pin', 'Source pin') }}</small> <code>{{ transferPreview.pin }}</code></p>
            <p class="transfer-warning">{{ t('请先审阅下面的转换脚本。确认后才写入项目；转存不会执行脚本或联网，不改变旧 pin 或旧脚本。', 'Review the converted script below first. Nothing is written until you confirm; the transfer does not execute the script, accesses the network or changes the legacy pin or script.') }}</p>
            <pre tabindex="0" data-transfer-script>{{ transferPreview.script }}</pre>
            <section class="transfer-deps" data-transfer-deps>
              <template v-if="transferPreview.spec.dependencies.length">
                <p>{{ t('需由你确认并自行安装的依赖：', 'Dependencies you must review and install yourself:') }}</p>
                <ul>
                  <li v-for="dependency in transferPreview.spec.dependencies" :key="dependency"><code>{{ dependency }}</code></li>
                </ul>
              </template>
              <p v-else>{{ t('无第三方依赖', 'No third-party dependencies') }}</p>
            </section>
            <p class="transfer-warning">{{ t(...COLLECTOR_REVIEW_NOTICE) }}</p>
            <div class="row">
              <button type="button" class="btn primary" data-transfer-confirm-button :disabled="transferSaving"
                :aria-busy="transferSaving ? 'true' : undefined" @click="confirmTransfer">
                {{ transferSaving ? t('正在转存…', 'Transferring…') : t('确认转存', 'Confirm transfer') }}
              </button>
              <button type="button" class="btn" data-transfer-cancel :disabled="transferSaving" @click="cancelTransfer">
                {{ t('取消', 'Cancel') }}
              </button>
            </div>
          </div>
          <p v-if="transferError" class="negative" role="alert" data-transfer-error>
            {{ t(...transferErrorPair) }} · {{ transferError }}
            <button v-if="transferUnknown" class="btn" type="button" data-transfer-check
              :disabled="detail.isFetching.value" @click="detail.refetch()">
              {{ t('核对来源记录', 'Check source record') }}
            </button>
          </p>
        </section>
      </template>
    </template>
  </section>
</template>

<style scoped>
.library { display: grid; gap: 12px; grid-template-columns: minmax(0, 1fr); }
.row { flex-wrap: wrap; }
.btn { white-space: normal; overflow-wrap: anywhere; max-width: 100%; }
.btn[aria-expanded=true] { border-color: var(--accent); color: var(--accent); }
.legacy-meta { display: grid; gap: 4px; min-width: 0; font-size: 12px; overflow-wrap: anywhere; }
.legacy-meta p { margin: 0; display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
.legacy-meta small { color: var(--muted); }
.transferred, .transfer-box { display: flex; flex-direction: column; gap: 10px; min-width: 0; }
.transfer-box p { margin: 0; }
.transfer-confirm { display: flex; flex-direction: column; gap: 8px; min-width: 0; padding: 12px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface); }
.transfer-confirm h4 { margin: 0; }
.transfer-confirm p { margin: 0; overflow-wrap: anywhere; }
.transfer-confirm code { overflow-wrap: anywhere; }
.transfer-confirm pre {
  margin: 0; padding: 10px 12px; max-height: 300px; overflow: auto; border: 1px solid var(--line);
  border-radius: 7px; background: var(--control); color: #cfdbeb; line-height: 1.7; white-space: pre; overflow-wrap: normal;
}
.transfer-warning { padding: 8px 10px; border: 1px solid #6b5430; border-radius: 8px; background: #211d15; color: #ffd18a; font-size: 12px; }
.transfer-deps { font-size: 12px; }
.transfer-deps ul { margin: 4px 0 0; padding-left: 18px; }
</style>
