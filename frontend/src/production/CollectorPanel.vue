<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { t } from '../studio/i18n'
import { collectorReadError, collectorErrorPair, isCollectorPin, listCollectors } from './collectors'
import type { CollectorSummary } from './collector-types'
import CollectorSummaryCard from './CollectorSummaryCard.vue'
import CollectorDetail from './CollectorDetail.vue'

const route = useRoute()
const router = useRouter()
const collectors = ref<CollectorSummary[]>([])
const loading = ref(true)
const error = ref('')
let disposed = false
let requestToken = 0

const selectedPin = computed(() => {
  const value = route.query.collector
  return typeof value === 'string' && isCollectorPin(value) ? value : ''
})
const errorPair = computed(() => collectorErrorPair(error.value))

async function load() {
  const token = ++requestToken
  loading.value = true
  error.value = ''
  try {
    const list = await listCollectors()
    if (disposed || token !== requestToken) return
    collectors.value = list
    loading.value = false
  } catch (caught) {
    if (disposed || token !== requestToken) return
    loading.value = false
    collectors.value = []
    error.value = collectorReadError(caught)
  }
}

onMounted(() => { void load() })
onBeforeUnmount(() => {
  disposed = true
  requestToken++
})

function updateQuery(collector: string | null) {
  const next: Record<string, string | string[]> = {}
  for (const [key, value] of Object.entries(route.query)) {
    if (key === 'collector') continue
    if (typeof value === 'string') next[key] = value
    else if (Array.isArray(value)) next[key] = value.filter((item): item is string => typeof item === 'string')
  }
  if (collector) next.collector = collector
  void router.push({ query: next })
}
function toggle(pin: string) {
  updateQuery(selectedPin.value === pin ? null : pin)
}
function onItemClick(pin: string, event?: Event) {
  const target = event?.target as HTMLElement | null
  if (target && typeof target.closest === 'function' && target.closest('button,a')) return
  toggle(pin)
}
function closeDetail() {
  updateQuery(null)
}
</script>

<template>
  <section class="panel collector-panel" data-collector-panel>
    <header class="headline collector-panel-head">
      <div>
        <h2>{{ t('采集脚本', 'Collection scripts') }}</h2>
        <p class="muted">{{ t('项目采集脚本的状态、命令与上次有效版本。采集不会自动执行，也不会改变研究发布。', 'Project collection scripts with status, command and last valid snapshot. Nothing runs automatically and research releases stay unchanged.') }}</p>
      </div>
      <button type="button" class="btn" data-collector-refresh :disabled="loading" @click="load">
        {{ loading ? t('正在刷新…', 'Refreshing…') : t('刷新', 'Refresh') }}
      </button>
    </header>
    <p v-if="error" class="negative collector-error" role="alert" data-collector-error>
      {{ t(...errorPair) }} · {{ error }}
      <button type="button" class="btn" data-collector-retry @click="load">{{ t('重试', 'Retry') }}</button>
    </p>
    <p v-if="loading" role="status" data-collector-loading>{{ t('正在加载采集脚本…', 'Loading collection scripts…') }}</p>
    <template v-else-if="collectors.length">
      <div class="collector-list">
        <article v-for="item in collectors" :key="item.pin" class="collector-item" :class="{ selected: selectedPin === item.pin }"
          :data-collector-item="item.pin" @click="onItemClick(item.pin, $event)">
          <CollectorSummaryCard :summary="item" />
          <button type="button" class="btn collector-open" data-collector-open :aria-expanded="selectedPin === item.pin"
            @click.stop="toggle(item.pin)">
            {{ selectedPin === item.pin ? t('收起详情', 'Hide details') : t('查看详情', 'View details') }}
          </button>
        </article>
      </div>
    </template>
    <p v-else-if="!error" class="muted" data-collector-empty>
      {{ t('还没有保存的采集脚本。可在“新建行情数据”对话中生成并保存。', 'No collection scripts saved yet. Generate and save one from the New market data conversation.') }}
    </p>
    <CollectorDetail v-if="selectedPin" :pin="selectedPin" @close="closeDetail" />
  </section>
</template>

<style scoped>
.collector-panel { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.collector-panel-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.collector-panel-head h2 { margin: 0; }
.collector-panel-head p { margin: 4px 0 0; }
.collector-error { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 0; }
.collector-list { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.collector-item {
  display: flex; flex-direction: column; gap: 8px; min-width: 0; padding: 10px;
  border: 1px solid var(--line); border-radius: 12px; background: var(--control);
}
.collector-item.selected { border-color: var(--accent); }
.collector-open { align-self: flex-start; }
</style>
