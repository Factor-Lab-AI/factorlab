<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { Database } from 'lucide-vue-next'
import { useRoute } from 'vue-router'
import { get } from '../api'
import { t } from '../studio/i18n'
import { parseSourcePlan } from './logic'
import type { SavedSource } from './types'
import SourcePlanCard from './SourcePlanCard.vue'

const props = defineProps<{ sources: SavedSource[], runId: string }>()
const route = useRoute()
const selected = ref('')
watch(() => route.query.source, key => { selected.value = typeof key === 'string' ? key : '' }, { immediate: true })
const current = computed(() => props.sources.find(s => s.source_id === selected.value))
const detail = useQuery({
  queryKey: computed(() => ['source-definition', props.runId, current.value?.source_id]),
  enabled: computed(() => !!current.value),
  retry: false,
  queryFn: async () => {
    const ref = current.value!
    const plan = parseSourcePlan(await get('/api/studio/production/sources/' + ref.source_id))
    if (!plan || plan.source_id !== ref.source_id || plan.script_sha256 !== ref.script_sha256
      || plan.spec.symbol !== ref.spec.symbol || plan.spec.days !== ref.spec.days || plan.spec.unit !== ref.spec.unit)
      throw new Error('INVALID_RESPONSE')
    return plan
  },
})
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
      <p v-else-if="detail.isError.value" role="alert">{{ t('数据源不可用，请刷新后重试。', 'Source unavailable. Refresh and try again.') }}</p>
      <SourcePlanCard v-else-if="detail.data.value" :plan="detail.data.value" saved />
    </template>
  </section>
</template>

<style scoped>
.library { display: grid; gap: 12px; grid-template-columns: minmax(0, 1fr); }
.row { flex-wrap: wrap; }
.btn { white-space: normal; overflow-wrap: anywhere; max-width: 100%; }
.btn[aria-expanded=true] { border-color: var(--accent); color: var(--accent); }
</style>
