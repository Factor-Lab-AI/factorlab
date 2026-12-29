<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ChevronRight, Copy, Hourglass, Pause, Play, Plus, RefreshCw, Square } from 'lucide-vue-next'
import { t } from '../studio/i18n'
import type { JobState, JobSummary, Layer, Template } from './types'
import { shortId } from './wizard/studio21'
import {
  canPause,
  canResume,
  canStop,
  configSummary,
  formatDateTime,
  formatScore,
  progressPercent,
  stateLabel,
  stateTone,
  trialLimit,
} from './logic'

const props = defineProps<{
  jobs: JobSummary[]
  jobsLoading: boolean
  jobsError: string | null
  templates: Template[]
  templatesLoading: boolean
  templatesError: string | null
  pendingKey: string | null
  stateFilter?: string
}>()

const emit = defineEmits<{
  (e: 'open', runId: string): void
  (e: 'clone', runId: string): void
  (e: 'create'): void
  (e: 'action', payload: { run_id: string; action: 'pause' | 'resume' | 'stop'; expected_revision: number }): void
  (e: 'apply-template', templateId: string): void
  (e: 'retry-jobs'): void
  (e: 'retry-templates'): void
  (e: 'clear-state'): void
}>()

type LaneKey = 'waiting' | 'running' | 'paused' | 'completed' | 'failed' | 'stopped' | 'other'
const LANE_ORDER: LaneKey[] = ['waiting', 'running', 'paused', 'completed', 'failed', 'stopped', 'other']
const KNOWN_STATES = new Set(['queued', 'running', 'waiting', 'paused', 'stopped', 'completed', 'failed'])

const layerFilter = ref<'all' | Layer>('all')
const confirmStop = ref<{ run_id: string; revision: number } | null>(null)
const selectedId = ref<string | null>(null)

const tabs = computed<Array<{ value: 'all' | Layer; label: string }>>(() => [
  { value: 'all', label: t('全部', 'All') },
  { value: 'L2', label: t('L2 因子', 'L2 Factors') },
  { value: 'L3', label: t('L3 模型', 'L3 Models') },
  { value: 'L4', label: t('L4 策略', 'L4 Strategies') },
])

const activeState = computed<LaneKey | ''>(() => {
  const raw = (props.stateFilter ?? '').trim()
  if (raw === '') return ''
  if (raw === 'running' || raw === 'queued') return 'running'
  return (LANE_ORDER as string[]).includes(raw) ? (raw as LaneKey) : ''
})

function jobLayer(job: JobSummary): string {
  return job.layer || job.config?.layer || ''
}

function knownState(state: JobState | string): boolean {
  return KNOWN_STATES.has(state)
}

function laneOf(state: JobState | string): LaneKey {
  if (state === 'queued') return 'running'
  if ((LANE_ORDER as string[]).includes(state)) return state as LaneKey
  return 'other'
}

function laneRank(state: JobState | string): number {
  const index = (LANE_ORDER as string[]).indexOf(laneOf(state))
  return index < 0 ? LANE_ORDER.length : index
}

const filtered = computed(() =>
  props.jobs
    .filter((job) => activeState.value === '' || laneOf(job.state) === activeState.value)
    .filter((job) => layerFilter.value === 'all' || jobLayer(job) === layerFilter.value),
)
const visibleInOrder = computed(() => {
  const rows = filtered.value.map((job, index) => ({ job, index }))
  rows.sort((a, b) => laneRank(a.job.state) - laneRank(b.job.state) || a.index - b.index)
  return rows.map((row) => row.job)
})
const counts = computed(() => {
  const visible = filtered.value
  return {
    running: visible.filter((job) => laneOf(job.state) === 'running').length,
    waiting: visible.filter((job) => job.state === 'waiting').length,
    paused: visible.filter((job) => job.state === 'paused').length,
    total: visible.length,
  }
})
const groups = computed(() =>
  LANE_ORDER.map((key) => ({
    key,
    label: key === 'other' ? t('其他', 'Other') : stateLabel(key),
    tone: stateTone(key as JobState),
    jobs: filtered.value.filter((job) => laneOf(job.state) === key),
  })).filter((group) => group.jobs.length > 0),
)
const selectedJob = computed<JobSummary | null>(() => {
  const list = visibleInOrder.value
  if (!list.length) return null
  return list.find((job) => job.run_id === selectedId.value) ?? list[0]
})
const selectedPercent = computed(() =>
  selectedJob.value ? progressPercent(selectedJob.value.completed, trialLimit(selectedJob.value.config)) : 0,
)
const showingStopConfirm = computed(() => {
  const job = selectedJob.value
  const target = confirmStop.value
  return !!job && !!target && target.run_id === job.run_id && target.revision === job.revision
})

watch(
  () => visibleInOrder.value.map((job) => job.run_id).join('\u0000'),
  () => {
    const list = visibleInOrder.value
    if (!list.length) {
      selectedId.value = null
      return
    }
    if (!selectedId.value || !list.some((job) => job.run_id === selectedId.value)) {
      selectedId.value = list[0].run_id
    }
  },
  { immediate: true },
)
watch(
  () => (selectedJob.value ? `${selectedJob.value.run_id}:${selectedJob.value.revision}` : ''),
  () => {
    if (!showingStopConfirm.value) confirmStop.value = null
  },
)

function selectJob(id: string) {
  selectedId.value = id
  confirmStop.value = null
}

function isPending(job: JobSummary): boolean {
  return props.pendingKey === `job:${job.run_id}`
}

function requestStop(job: JobSummary) {
  if (!knownState(job.state) || isPending(job) || props.pendingKey) return
  confirmStop.value = { run_id: job.run_id, revision: job.revision }
}

function doStop(job: JobSummary) {
  const target = confirmStop.value
  if (
    !target ||
    target.run_id !== job.run_id ||
    target.revision !== job.revision ||
    !knownState(job.state)
  ) {
    return
  }
  confirmStop.value = null
  if (isPending(job) || props.pendingKey) return
  emit('action', { run_id: job.run_id, action: 'stop', expected_revision: target.revision })
}

function doAction(job: JobSummary, action: 'pause' | 'resume') {
  if (!knownState(job.state) || isPending(job) || props.pendingKey) return
  emit('action', { run_id: job.run_id, action, expected_revision: job.revision })
}
</script>

<template>
  <div class="stack">
    <section class="panel tasks-panel">
      <div class="row section-head">
        <div>
          <div class="eyebrow">{{ t('任务', 'Tasks') }}</div>
          <h2>{{ t('研究任务', 'Research tasks') }}</h2>
        </div>
        <div class="row tabs" role="group" :aria-label="t('按层级筛选', 'Filter by layer')">
          <button
            v-for="tab in tabs"
            :key="tab.value"
            type="button"
            class="btn tab"
            :class="{ active: layerFilter === tab.value }"
            :aria-pressed="layerFilter === tab.value"
            @click="layerFilter = tab.value"
          >
            {{ tab.label }}
          </button>
        </div>
      </div>

      <div class="row stats-row">
        <p class="muted stats-line">
          {{ t('运行中', 'Running') }} {{ counts.running }} · {{ t('等待交接', 'Awaiting handoff') }} {{ counts.waiting }} · {{ t('已暂停', 'Paused') }} {{ counts.paused }} · {{ t('共', 'Total') }} {{ counts.total }} {{ t('个任务', 'tasks') }}
        </p>
        <button
          v-if="activeState"
          type="button"
          class="state-filter-chip"
          :title="t('清除状态筛选', 'Clear state filter')"
          @click="emit('clear-state')"
        >
          {{ t('按状态筛选：', 'Filtered by state: ') }}{{ stateLabel(activeState) }} · {{ t('查看全部', 'View all') }}
        </button>
      </div>

      <div v-if="jobsError" class="banner error" role="alert">
        <span>{{ jobsError }}</span>
        <button type="button" class="btn btn-sm" @click="emit('retry-jobs')">
          <RefreshCw :size="13" /> {{ t('重试', 'Retry') }}
        </button>
      </div>
      <div v-else-if="jobsLoading && !jobs.length" class="empty">{{ t('正在加载研究任务…', 'Loading research tasks…') }}</div>
      <div v-else-if="!jobs.length" class="empty">
        <p>{{ t('还没有研究任务。新建一个任务，配置会冻结到运行实例。', 'Create your first study to save a snapshot of its settings.') }}</p>
        <button type="button" class="btn primary" @click="emit('create')">
          <Plus :size="15" /> {{ t('新建 RSI 研究', 'New RSI research') }}
        </button>
      </div>
      <div v-else-if="!filtered.length" class="empty">
        {{ activeState ? t('没有符合当前筛选的研究任务。', 'No research tasks match the current filter.') : t('该层级暂无研究任务。', 'No research tasks in this layer.') }}
      </div>

      <div v-else class="board-grid">
        <section class="lane-list" :aria-label="t('按状态分组', 'Grouped by state')">
          <section v-for="group in groups" :key="group.key" class="lane" :data-lane="group.key">
            <h2 :class="'lane-title tone-' + group.tone">
              <span>{{ group.label }}</span>
              <span class="lane-count">{{ group.jobs.length }}</span>
            </h2>
            <ul class="lane-jobs">
              <li v-for="job in group.jobs" :key="job.run_id">
                <button
                  type="button"
                  class="lane-job"
                  :class="{ chosen: selectedJob?.run_id === job.run_id }"
                  :aria-pressed="selectedJob?.run_id === job.run_id"
                  @click="selectJob(job.run_id)"
                >
                  <div class="spread">
                    <b>{{ job.name || job.run_id }}</b>
                    <ChevronRight :size="14" aria-hidden="true" />
                  </div>
                  <div class="spread lane-meta">
                    <span class="mono">{{ jobLayer(job) }}{{ job.config?.params?.plugin ? ' / ' + job.config.params.plugin : '' }}</span>
                    <span v-if="laneOf(job.state) === 'other'" class="lane-state-raw mono">{{ job.state }}</span>
                    <time>{{ formatDateTime(job.created_at) }}</time>
                  </div>
                </button>
              </li>
            </ul>
          </section>
        </section>

        <section v-if="selectedJob" class="board-center panel" aria-live="polite">
          <div class="spread board-meta">
            <span class="overline mono">RSI / {{ selectedJob.run_id }}</span>
            <span class="pill st" :class="'st--' + stateTone(selectedJob.state)">{{ stateLabel(selectedJob.state) }}</span>
          </div>
          <h2 class="board-title">
            <button type="button" class="link-btn job-open" @click="emit('open', selectedJob.run_id)">
              {{ selectedJob.name || selectedJob.run_id }}
            </button>
          </h2>
          <p class="muted meta">{{ configSummary(selectedJob.config) }}</p>
          <p class="muted meta">{{ t('创建于', 'Created') }} {{ formatDateTime(selectedJob.created_at) }}</p>
          <p v-if="selectedJob.reason" class="meta reason-text">{{ selectedJob.reason }}</p>

          <div class="board-progress">
            <div class="row progress-line">
              <span class="muted">{{ t('已尝试', 'Attempted') }}</span>
              <b class="progress-num">{{ selectedJob.completed }} / {{ trialLimit(selectedJob.config) }}</b>
              <span class="muted">{{ t('最佳', 'Best') }} <b class="best-score">{{ formatScore(selectedJob.best_score) }}</b></span>
            </div>
            <div
              class="rail"
              role="progressbar"
              :aria-valuenow="Math.round(selectedPercent)"
              aria-valuemin="0"
              aria-valuemax="100"
            >
              <i :style="{ width: selectedPercent + '%' }"></i>
            </div>
          </div>

          <div v-if="selectedJob.state === 'waiting'" class="handoff-hint">
            <Hourglass :size="17" aria-hidden="true" />
            <div>
              <b>{{ t('等待交接', 'Awaiting handoff') }}</b>
              <p class="muted">{{ t('在任务详情中处理人工交接或模型重试。', 'Open the study to review a handoff or retry a model call.') }}</p>
            </div>
            <button type="button" class="textlink" @click="emit('open', selectedJob.run_id)">
              {{ t('处理交接', 'Review handoff') }}
            </button>
          </div>

          <div v-if="knownState(selectedJob.state)" class="row job-actions">
            <button
              v-if="canPause(selectedJob.state)"
              type="button"
              class="btn btn-sm"
              :disabled="isPending(selectedJob) || !!pendingKey"
              @click="doAction(selectedJob, 'pause')"
            >
              <Pause :size="13" /> {{ t('暂停', 'Pause') }}
            </button>
            <button
              v-if="canResume(selectedJob.state)"
              type="button"
              class="btn btn-sm"
              :disabled="isPending(selectedJob) || !!pendingKey"
              @click="doAction(selectedJob, 'resume')"
            >
              <Play :size="13" /> {{ t('继续', 'Resume') }}
            </button>
            <button
              v-if="canStop(selectedJob.state)"
              type="button"
              class="btn btn-sm btn-danger"
              :disabled="isPending(selectedJob) || !!pendingKey"
              @click="requestStop(selectedJob)"
            >
              <Square :size="12" /> {{ t('停止', 'Stop') }}
            </button>
            <button type="button" class="btn btn-sm" @click="emit('clone', selectedJob.run_id)">
              <Copy :size="13" /> {{ t('克隆', 'Clone') }}
            </button>
          </div>

          <div v-if="showingStopConfirm" class="confirm-row" role="alertdialog" :aria-label="t('确认停止任务', 'Confirm stop')">
            <span>{{ t('停止后保留已有记录且不可恢复，确认停止？', 'Stopped runs keep existing records and cannot resume. Confirm stop?') }}</span>
            <span class="row">
              <button type="button" class="btn btn-sm" @click="confirmStop = null">{{ t('取消', 'Cancel') }}</button>
              <button
                type="button"
                class="btn btn-sm btn-danger"
                :disabled="isPending(selectedJob) || !!pendingKey"
                @click="doStop(selectedJob)"
              >
                {{ t('确认停止', 'Confirm stop') }}
              </button>
            </span>
          </div>
        </section>
      </div>
    </section>

    <section class="panel">
      <div class="row section-head">
        <div>
          <div class="eyebrow">{{ t('模板', 'Templates') }}</div>
          <h2>{{ t('研究模板', 'Research templates') }}</h2>
        </div>
        <span class="muted">{{ t('套用后可修改配置；运行中的任务保持原配置', 'You can edit the new study. Running tasks keep their original settings.') }}</span>
      </div>

      <div v-if="templatesError" class="banner error" role="alert">
        <span>{{ templatesError }}</span>
        <button type="button" class="btn btn-sm" @click="emit('retry-templates')">
          <RefreshCw :size="13" /> {{ t('重试', 'Retry') }}
        </button>
      </div>
      <div v-else-if="templatesLoading && !templates.length" class="empty">{{ t('正在加载研究模板…', 'Loading research templates…') }}</div>
      <div v-else-if="!templates.length" class="empty">{{ t('暂无模板。新建研究时可以把当前配置存为模板。', 'No templates yet. Save a setup when you create a study.') }}</div>
      <ul v-else class="template-list">
        <li v-for="tpl in templates" :key="tpl.id" class="template-row">
          <div class="template-main">
            <b>{{ tpl.name }}</b> <span class="muted" :title="tpl.id">{{ t('版本', 'Version') }} {{ shortId(tpl.id) }}</span>
            <div class="muted meta">
              {{ configSummary(tpl.config) }}
              <template v-if="tpl.config.design"> · {{ t('调用总上限', 'Max calls') }} {{ tpl.config.design.max_calls }} {{ t('次', 'calls') }}</template>
            </div>
          </div>
          <button type="button" class="btn btn-sm" @click="emit('apply-template', tpl.id)">{{ t('套用模板', 'Apply template') }}</button>
        </li>
      </ul>
    </section>
  </div>
</template>

<style scoped>
.section-head {
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
  margin-bottom: 6px;
}
.section-head h2 {
  font-size: 16px;
  font-weight: 650;
  margin: 0;
  color: var(--ink);
}
.tabs {
  gap: 6px;
}
.tab {
  padding: 4px 10px;
  font-size: 12px;
  border-radius: 999px;
  min-height: 30px;
  background: var(--control);
  border: 1px solid var(--line);
  color: var(--soft);
}
.tab.active {
  background: color-mix(in srgb, var(--accent) 18%, var(--surface));
  color: var(--accent);
  border-color: color-mix(in srgb, var(--accent) 45%, var(--line));
}
.stats-row {
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}
.stats-line {
  margin: 0;
  font-size: 12px;
}
.state-filter-chip {
  font-size: 12px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid color-mix(in srgb, var(--accent) 45%, var(--line));
  color: var(--accent);
  background: color-mix(in srgb, var(--accent) 10%, var(--surface));
}
.banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: var(--surface-alt);
  font-size: 13px;
  margin: 8px 0;
}
.banner.error {
  border-color: color-mix(in srgb, var(--red) 35%, var(--line));
  background: color-mix(in srgb, var(--red) 8%, var(--surface));
  color: var(--red);
}
.empty {
  padding: 22px 8px;
  text-align: center;
  color: var(--muted);
  font-size: 13px;
  display: grid;
  gap: 10px;
  justify-items: center;
}
.empty p {
  margin: 0;
}
.board-grid {
  display: grid;
  grid-template-columns: minmax(210px, 0.85fr) minmax(0, 1.35fr);
  gap: 16px;
  align-items: start;
  margin-top: 4px;
}
.lane-list {
  display: grid;
  gap: 14px;
  min-width: 0;
}
.lane h2 {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  font-weight: 600;
  margin: 0 0 8px;
  padding: 0 2px;
  color: var(--soft);
}
.lane-count {
  margin-left: auto;
  font: 500 11px var(--mono);
  padding: 2px 7px;
  border-radius: 6px;
  background: var(--control);
  border: 1px solid var(--line);
  color: var(--muted);
}
.tone-ok { color: var(--accent); }
.tone-wait { color: var(--amber); }
.tone-bad { color: var(--red); }
.tone-info { color: var(--blue); }
.tone-neutral { color: var(--muted); }
.lane-jobs {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 8px;
}
.lane-job {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 13px;
  border: 1px solid var(--line);
  background: var(--surface-alt);
  border-radius: 10px;
  text-align: left;
  min-width: 0;
  overflow-wrap: anywhere;
  color: var(--soft);
}
.lane-job:hover {
  border-color: color-mix(in srgb, var(--accent) 35%, var(--line));
}
.lane-job.chosen {
  border-color: color-mix(in srgb, var(--accent) 55%, var(--line));
  background: linear-gradient(110deg, color-mix(in srgb, var(--accent) 13%, var(--surface)), var(--surface));
  color: var(--ink);
}
.lane-job b {
  font-size: 13.5px;
  font-weight: 570;
}
.lane-job > .spread > svg {
  color: var(--muted);
  flex: none;
}
.lane-job.chosen > .spread > svg {
  color: var(--accent);
}
.lane-meta {
  gap: 8px;
  flex-wrap: nowrap;
}
.lane-state-raw {
  color: var(--muted);
  font-size: 11px;
  white-space: nowrap;
}
.lane-meta .mono,
.lane-meta time {
  font-size: 11px;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.board-center {
  padding: 20px;
  background: radial-gradient(ellipse at 100% -10%, color-mix(in srgb, var(--blue) 14%, transparent), transparent 55%), var(--surface);
  display: grid;
  gap: 10px;
  min-width: 0;
}
.board-meta {
  gap: 8px;
}
.overline {
  font: 600 11px var(--mono);
  letter-spacing: 0.08em;
  color: var(--muted);
}
.board-title {
  margin: 0;
  font-size: 20px;
  font-weight: 650;
  line-height: 1.3;
  overflow-wrap: anywhere;
}
.link-btn {
  appearance: none;
  background: none;
  border: 0;
  padding: 0;
  margin: 0;
  font: inherit;
  color: var(--ink);
  cursor: pointer;
  text-align: left;
  white-space: normal;
  overflow-wrap: anywhere;
}
.link-btn:hover {
  color: var(--accent);
  text-decoration: underline;
}
.link-btn:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
  border-radius: 4px;
}
.meta {
  font-size: 12px;
  line-height: 1.5;
  margin: 0;
}
.reason-text {
  padding: 8px 10px;
  border-left: 3px solid var(--accent);
  background: color-mix(in srgb, var(--accent) 7%, var(--surface));
  border-radius: 0 8px 8px 0;
  color: var(--soft);
}
.board-progress {
  display: grid;
  gap: 6px;
  margin-top: 2px;
}
.progress-line {
  gap: 8px;
  font-size: 12px;
}
.progress-line .progress-num {
  margin-right: auto;
}
.progress-num,
.best-score {
  font-variant-numeric: tabular-nums;
  font-weight: 620;
  color: var(--ink);
}
.rail {
  height: 6px;
  border-radius: 999px;
  background: var(--control);
  border: 1px solid var(--line);
  overflow: hidden;
}
.rail i {
  display: block;
  height: 100%;
  background: linear-gradient(90deg, color-mix(in srgb, var(--accent) 70%, transparent), var(--accent));
  border-radius: inherit;
  transition: width 0.25s ease;
}
.handoff-hint {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px;
  border: 1px solid color-mix(in srgb, var(--amber) 40%, var(--line));
  background: linear-gradient(135deg, color-mix(in srgb, var(--amber) 10%, var(--surface)), var(--surface-alt));
  border-radius: 10px;
  color: var(--amber);
}
.handoff-hint > svg {
  flex: none;
  margin-top: 2px;
}
.handoff-hint > div {
  flex: 1;
  min-width: 0;
}
.handoff-hint b {
  display: block;
  font-size: 13px;
  margin-bottom: 2px;
}
.handoff-hint p {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
}
.handoff-hint .textlink {
  flex: none;
  font-size: 12px;
  color: var(--amber);
  background: none;
  border: 0;
  padding: 2px 0;
  cursor: pointer;
  text-decoration: underline;
  text-underline-offset: 3px;
}
.job-actions {
  gap: 6px;
  flex-wrap: wrap;
  margin-top: 4px;
}
.pill.st {
  display: inline-flex;
  align-items: center;
  font-size: 11px;
  font-weight: 560;
  border-radius: 5px;
  padding: 2px 7px;
  white-space: nowrap;
  line-height: 1.5;
}
.st--ok {
  background: color-mix(in srgb, var(--accent) 14%, transparent);
  color: var(--accent);
}
.st--wait {
  background: color-mix(in srgb, var(--amber) 14%, transparent);
  color: var(--amber);
}
.st--bad {
  background: color-mix(in srgb, var(--red) 14%, transparent);
  color: var(--red);
}
.st--info {
  background: color-mix(in srgb, var(--blue) 14%, transparent);
  color: var(--blue);
}
.st--neutral {
  background: var(--surface-alt);
  color: var(--muted);
}
.btn-sm {
  padding: 5px 9px;
  font-size: 12px;
  min-height: 30px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.btn-sm :deep(svg) {
  flex: none;
}
.btn-danger {
  color: var(--red);
  border-color: color-mix(in srgb, var(--red) 35%, var(--line));
}
.confirm-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 9px 12px;
  border-radius: 10px;
  background: color-mix(in srgb, var(--red) 8%, var(--surface));
  border: 1px solid color-mix(in srgb, var(--red) 35%, var(--line));
  color: var(--soft);
  font-size: 12.5px;
}
.template-list {
  list-style: none;
  margin: 6px 0 0;
  padding: 0;
}
.template-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 0;
  border-top: 1px solid var(--line);
}
.template-main {
  min-width: 0;
  display: grid;
  gap: 2px;
}
.template-main b {
  font-size: 14px;
  font-weight: 640;
  color: var(--ink);
  overflow-wrap: anywhere;
}
@media (max-width: 900px) {
  .board-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .lane-list {
    grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  }
}
@media (max-width: 620px) {
  .lane-list {
    display: flex;
    align-items: flex-start;
    gap: 10px;
    overflow-x: auto;
    padding-bottom: 6px;
    scroll-snap-type: x proximity;
  }
  .lane {
    flex: 0 0 85%;
    scroll-snap-align: start;
  }
  .board-center {
    padding: 15px;
  }
  .template-row {
    flex-wrap: wrap;
  }
  .job-actions {
    justify-content: flex-start;
  }
}
</style>
