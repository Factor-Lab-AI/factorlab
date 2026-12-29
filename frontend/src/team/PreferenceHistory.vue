<script setup lang="ts">
import { computed, ref } from 'vue'
import { History, RotateCcw } from 'lucide-vue-next'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { get, putPreference } from '../api'
import { t } from '../studio/i18n'
import { errorPair, type BiText } from './i18n-text'
import { shortId, type TeamProfile } from './team'
import { historyView, type Series } from './history-view'

const props = defineProps<{ profiles?: TeamProfile[] }>()
const cache = useQueryClient()
const { data, isPending, isFetching, refetch, isError } = useQuery({
  queryKey: ['preferences'],
  queryFn: () => get<unknown>('/api/studio/preferences').then(value => value ?? null),
})
const view = computed(() => isError.value ? null : historyView(data.value, props.profiles ?? []))
const saving = ref(false)
const restored = ref('')
const failure = ref<BiText | null>(null)

async function restore(series: Series, id: string) {
  if (saving.value || series.current === id) return
  const payload = {
    kind: series.kind,
    id,
    expected_revision: series.current,
    ...(series.layer ? { key: series.layer } : {}),
  }
  failure.value = null
  restored.value = ''
  saving.value = true
  try {
    await putPreference('restore', payload)
    const targets = ['preferences', 'records']
    if (series.kind === 'agents') targets.push('channels', 'jobs')
    if (series.kind === 'roles') targets.push('team')
    await Promise.all(targets.map(key => cache.invalidateQueries({ queryKey: [key] })))
    restored.value = shortId(id)
  } catch (error) {
    failure.value = errorPair(error)
    if (error && typeof error === 'object' && 'code' in error && error.code === 'STALE_PREFERENCE') {
      await refetch()
    }
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div v-if="!view" class="panel restore-empty">
    <span v-if="isPending">{{ t('读取项目偏好…', 'Loading project preferences…') }}</span>
    <template v-else>
      <span>{{ t('暂时无法读取项目偏好，请检查项目目录和操作记录。', 'Unable to read preferences. Check the project directory and activity log.') }}</span>
      <button type="button" class="btn small" data-preference-reload :disabled="isFetching"
        @click="refetch()">{{ t('重新读取偏好', 'Reload preferences') }}</button>
    </template>
  </div>
  <div v-else data-preference-history class="stack project-history" :aria-busy="saving">
    <header>
      <h2><History :size="18" />{{ t('项目偏好历史', 'Project preference history') }}</h2>
      <p class="muted">{{ t(
        '偏好按项目保存，重启和切换运行后仍有效。恢复只更新设置，不启动研究、不调用模型，也不转移授权。',
        'Preferences stay with the project across restarts and runs. Restoring a version does not start a study, call a model or transfer permissions.',
      ) }}</p>
      <p v-if="view.conflictCount || view.rejectedCount" class="migration" data-preference-migrations>
        {{ t(
          '旧运行中有 ' + view.conflictCount + ' 项版本冲突，' + view.rejectedCount + ' 个来源未通过核对。请从已验证版本中选择。',
          'Legacy versions include ' + view.conflictCount + ' conflicts and ' + view.rejectedCount + ' unverified sources. Choose a verified version below.',
        ) }}
      </p>
      <p v-if="failure" class="negative" role="alert">{{ t(failure.zh, failure.en) }}</p>
      <p v-if="restored" class="positive" role="status">
        {{ t('已恢复所选历史版本', 'Restored the selected version') }} · <code>{{ restored }}</code>
      </p>
    </header>
    <section v-for="series in [...view.project, ...view.layers]" :key="series.layer || series.kind"
      class="panel series" :data-history-kind="series.kind" :data-layer-history="series.layer">
      <div class="series-head">
        <h3>{{ series.title }}</h3>
        <span v-if="series.rows.length" class="muted">{{ t('版本', 'Versions') }} · {{ series.rows.length }}</span>
      </div>
      <p class="current-choice">
        <span class="muted">{{ t('当前', 'Current') }}</span>
        <span>{{ series.summary }}</span>
      </p>
      <div v-for="row in series.rows" :key="row.id" class="history-row">
        <div>
          <small class="muted">{{ row.label }} · {{ row.date }} · <code>{{ shortId(row.id) }}</code></small>
          <p>{{ row.summary }}</p>
        </div>
        <button type="button" class="btn small" :disabled="saving || row.id === series.current"
          :data-version="row.id" :data-layer="series.layer" :data-restore-kind="series.kind"
          :aria-label="t('恢复', 'Restore') + ' ' + series.title + ' · ' + shortId(row.id)"
          @click="restore(series, row.id)">
          <RotateCcw v-if="row.id !== series.current" :size="13" />
          {{ row.id === series.current ? t('当前版本', 'Current') : t('恢复此版本', 'Restore version') }}
        </button>
      </div>
    </section>
    <p class="muted">{{ t(
      '模型配置和模板的其他版本可在「模型版本」「角色分工」和「模板」中复用。',
      'Reuse saved models and templates under Model versions, Roles and Templates.',
    ) }}</p>
  </div>
</template>

<style scoped>
.project-history { gap: 12px; font-size: 13px; line-height: 1.6; overflow-wrap: anywhere }
.project-history h2, .series-head, .restore-empty, .current-choice, .history-row {
  display: flex; gap: 8px; align-items: center; flex-wrap: wrap;
}
.project-history h2 { margin-bottom: 6px; font-size: 16px }
.migration { color: var(--amber); margin-top: 6px }
.series { padding: 14px 16px; min-width: 0 }
.series-head, .history-row, .restore-empty { justify-content: space-between }
.series-head h3 { font-size: 14px }
.series-head span, .current-choice .muted { font-size: 12px }
.current-choice { margin-top: 5px; color: var(--accent) }
.history-row { margin-top: 12px; padding-top: 9px; border-top: 1px solid var(--line) }
.history-row > div { flex: 1 1 320px; min-width: 0 }
.history-row p { margin-top: 3px }
.history-row code { font-family: var(--mono); font-size: 11px }
</style>
