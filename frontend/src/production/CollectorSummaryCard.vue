<script setup lang="ts">
import CollectorReviewFields from './CollectorReviewFields.vue'
import { computed, ref, watch } from 'vue'
import { t } from '../studio/i18n'
import { collectorCollectedPair, collectorErrorPair, collectorRangeText, collectorStatusPair, normalizeCollectorError } from './collectors'
import type { CollectorSummary } from './collector-types'
const props = defineProps<{ summary: CollectorSummary; legacyPin?: string | null; embedded?: boolean }>()
const attemptCode = computed(() => {
  const code = props.summary.last_attempt?.error_code
  return code ? normalizeCollectorError(code, 'COLLECTION_FAILED') : ''
})
const copied = ref(false)
const copyFailed = ref(false)
let copyGeneration = 0
watch(() => props.summary.command, () => {
  copyGeneration++
  copied.value = false
  copyFailed.value = false
})
async function copyCommand() {
  const request = ++copyGeneration
  copied.value = false
  copyFailed.value = false
  try {
    await navigator.clipboard.writeText(props.summary.command)
    if (request === copyGeneration) copied.value = true
  } catch {
    if (request === copyGeneration) copyFailed.value = true
  }
}
</script>
<template>
  <section class="collector-summary" data-collector-summary :data-pin="summary.pin" :data-status="summary.status"><header>
      <div v-if="!embedded"><h3>{{ summary.spec.title }}</h3><p class="muted">{{ summary.spec.provider }}</p></div>
      <span class="collector-status" v-if="summary.status !== 'collected' || !summary.collected" data-collector-status>{{ t(...collectorStatusPair(summary.status)) }}</span>
      <span class="collector-status" :data-collector-status="summary.status === 'collected' && summary.collected ? '' : undefined" data-collector-collected>{{ t(...collectorCollectedPair(summary.status !== 'integrity_error' && summary.collected)) }}</span>
    </header>
    <p v-if="summary.status === 'integrity_error'" data-collector-integrity data-collector-integrity-notice role="alert">
      {{ t('本次产出物校验失败。文件已损坏，拒绝读取。', 'Current artifact validation failed. The damaged file cannot be read.') }}
      <code>ARTIFACT_INTEGRITY</code>
    </p>
    <p v-if="summary.last_attempt" data-collector-attempt>
      {{ t('最近尝试', 'Latest attempt') }} <time>{{ summary.last_attempt.at }}</time> · {{ ['collected', 'ok'].includes(summary.last_attempt.status) ? t('成功', 'Succeeded')
        : summary.last_attempt.status === 'running' ? t('运行中', 'Running')
        : attemptCode ? t('失败', 'Failed') : t('有运行记录', 'Attempt recorded') }}
      <template v-if="attemptCode">
        <code>{{ attemptCode }}</code>
        <span data-collector-attempt-hint :data-collector-failure-notice="summary.status === 'failed' ? '' : undefined">
          {{ t(...collectorErrorPair(attemptCode)) }}
          {{ t('核对失败原因后，可运行采集命令重试。', 'Review the error before retrying the collection command.') }}
        </span>
      </template>
    </p>
    <p v-else-if="embedded" data-collector-attempt>{{ t('暂无运行记录', 'No attempts yet') }}</p>
    <p v-if="legacyPin">{{ t('旧来源 pin', 'Legacy source pin') }} <code>{{ legacyPin }}</code></p>
    <div v-if="summary.latest" class="collector-latest" data-collector-latest>
      <p data-collector-historical-label>
        {{ summary.status === 'integrity_error'
          ? t('上次有效版本（历史）', 'Last valid version (historical)')
          : summary.status === 'collected' && summary.collected
            ? t('最新有效版本', 'Latest valid version')
            : t('上次有效版本', embedded ? 'Last valid version' : 'Last valid snapshot') }}
      </p>
      <p v-if="summary.status !== 'collected'" data-collector-historical>
        {{ t('历史产出，来自上一次成功采集。', 'Historical output from a previous successful collection.') }}
      </p>
      <p v-if="summary.status === 'failed' && !attemptCode" data-collector-failure-notice>
        {{ t('本次采集失败，已保留上次有效版本。', 'This collection failed. The last valid version is preserved.') }}
      </p>
      <div class="collector-snapshot-facts" :data-collector-readable-summary="embedded ? '' : undefined">
        <p>{{ summary.latest.table }} · {{ t(`共 ${summary.latest.row_count} 行`, `Total ${summary.latest.row_count} rows`) }} · {{ collectorRangeText(summary.latest) }}</p>
        <time>{{ summary.latest.collected_at }}</time>
      </div>
      <div v-if="!embedded" class="collector-assets">
      <p><code>{{ summary.latest.release_sha256 }}</code></p>
      <ul data-collector-files>
        <li v-for="file in summary.latest.files" :key="file" data-collector-file><code>{{ file }}</code></li>
        <li v-if="!summary.latest.files.length">—</li>
      </ul>
      </div>
    </div>
    <slot />
    <CollectorReviewFields :source="summary" :detail="embedded">
      <template #copy-command>
    <button type="button" class="btn" data-copy-command data-collector-copy-command @click="copyCommand">
      {{ copied ? t('已复制', 'Copied') : t('复制命令', 'Copy command') }}
    </button>
    <span v-if="copyFailed" role="status">{{ t('复制失败，请手动选择命令。', 'Copy failed. Select the command manually.') }}</span>
      </template>
    </CollectorReviewFields>
  </section>
</template>

<style scoped>
.collector-summary { min-width: 0; overflow-wrap: anywhere; }
header { display: flex; flex-wrap: wrap; align-items: baseline; gap: 8px; }
header > div { flex: 1 1 12rem; min-width: 0; }
.collector-summary { display: grid; gap: 8px; }
.collector-summary p, .collector-summary h3 { margin: 0; }
.collector-status { color: var(--soft); font-weight: 650; }
.collector-latest { display: flex; flex-wrap: wrap; gap: 4px 12px; align-items: baseline; color: var(--soft); }
[data-collector-historical-label] { font-weight: 650; }
.collector-assets { flex-basis: 100%; font-size: 12px; overflow-wrap: anywhere; }
.collector-assets ul { display: flex; flex-wrap: wrap; gap: 4px 12px; margin: 4px 0 0; padding: 0; list-style: none; }
[data-collector-integrity] { color: var(--soft); border-inline-start: 2px solid var(--line); padding-inline-start: 8px; }
</style>
