<script setup lang="ts">
import { computed, toRef } from 'vue'
import CollectorSummaryCard from './CollectorSummaryCard.vue'
import { collectorErrorPair, collectorRangeText } from './collectors'
import { useCollectorDetail } from './useCollectorDetail'
import { t } from '../studio/i18n'

const props = defineProps<{ pin: string }>()
const emit = defineEmits<{ close: [] }>()
const {
  detail, rows, rowsError, rowsLoading, pageSize, selectedPage, error, loading, copyState,
  refresh, loadRows, retryRows, close, copySummary,
} = useCollectorDetail(toRef(props, 'pin'), () => emit('close'))

const fullSummary = computed(() => {
  const current = detail.value
  if (!current) return ''
  const latest = current.latest
  return [
    `${t('来源 Pin', 'Pin')}: ${current.pin}`,
    `SHA-256: ${current.script_sha256}`,
    `${t('脚本路径', 'Script path')}: ${current.script_path}`,
    `${t('运行命令', 'Run command')}: ${current.command}`,
    ...(latest ? [
      current.status === 'collected' && current.collected
        ? t('已验证版本', 'Verified release')
        : t('上次有效版本（历史）', 'Last valid version (historical)'),
      `${t('版本摘要', 'Release digest')}: ${latest.release_sha256}`,
      `${t('表', 'Table')}: ${latest.table}`,
      `${t('行数', 'Rows')}: ${latest.row_count}`,
      `${t('范围', 'Range')}: ${collectorRangeText(latest)}`,
      `${t('采集时间', 'Collected at')}: ${latest.collected_at}`,
      ...latest.files,
    ] : []),
  ].join('\n')
})
</script>

<template>
  <section class="panel collector-detail" data-collector-detail>
    <header class="collector-actions">
      <div class="collector-heading">
        <p class="muted">{{ t('采集脚本详情', 'Collection script detail') }}</p>
        <h2 v-if="detail">{{ detail.spec.title }}</h2>
        <p v-if="detail" class="muted">{{ detail.spec.provider }}</p>
      </div>
      <button type="button" class="btn" data-collector-detail-refresh @click="refresh">{{ t('刷新', 'Refresh') }}</button>
      <button type="button" class="btn" data-collector-detail-close @click="close">{{ t('关闭', 'Close') }}</button>
    </header>
    <p v-if="loading" role="status" data-collector-detail-loading>{{ t('正在加载', 'Loading') }}</p>
    <div v-if="error" role="alert" data-collector-detail-error>
      {{ error }} · {{ t(...collectorErrorPair(error)) }}
      <button type="button" class="btn" data-collector-detail-retry @click="refresh">{{ t('重试', 'Retry') }}</button>
    </div>
    <div v-if="detail" class="collector-facts">
      <CollectorSummaryCard :key="detail.pin" :summary="detail" embedded>
    <div v-if="detail.latest" class="collector-samples">
      <h3>{{ detail.status === 'collected' ? t('采集样本', 'Collection samples') : t('历史样本', 'Historical samples') }}</h3>
      <div v-if="detail.status === 'integrity_error' && !rows && !rowsLoading && !rowsError" data-collector-rows-refused>
        {{ t('本次产出物不可读取。', 'The current artifact cannot be read.') }}
        <button type="button" class="btn" @click="loadRows(1)">{{ t('读取历史样本', 'Read historical samples') }}</button>
      </div>
      <p v-if="rowsLoading" role="status" data-collector-rows-loading>{{ t('正在加载样本', 'Loading samples') }}</p>
      <div v-if="rowsError" role="alert" data-collector-rows-error>
        {{ rowsError }} · {{ t(...collectorErrorPair(rowsError)) }}
        <button type="button" class="btn" @click="retryRows">{{ t('重试', 'Retry') }}</button>
      </div>
      <div v-if="rows?.rows.length && !rowsLoading && !rowsError" class="collector-table-scroll" tabindex="0" :aria-label="t('采集样本', 'Collection samples')">
        <table data-collector-rows-table>
          <thead><tr><th v-for="column in rows.columns" :key="column.name" scope="col">{{ column.name }}</th></tr></thead>
          <tbody>
            <tr v-for="(row, index) in rows.rows" :key="index">
              <td v-for="column in rows.columns" :key="column.name">{{ row[column.name] ?? '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else-if="rows && !rowsLoading && !rowsError" data-collector-rows-empty>{{ t('本页没有样本', 'No samples on this page') }}</p>
      <nav v-if="rows || rowsLoading" data-collector-rows-pagination :aria-label="t('样本分页', 'Sample pagination')">
        <button type="button" class="btn" data-collector-rows-prev :disabled="rowsLoading || (rows?.page ?? selectedPage) <= 1"
          @click="loadRows((rows?.page ?? selectedPage) - 1)">{{ t('上一页', 'Previous') }}</button>
        <span><span data-collector-rows-page>{{ t(`第 ${rows?.page ?? selectedPage} / ${Math.max(1, Math.ceil(detail.latest.row_count / pageSize))} 页`, `Page ${rows?.page ?? selectedPage} / ${Math.max(1, Math.ceil(detail.latest.row_count / pageSize))}`) }}</span>{{ " " }}<span data-collector-rows-total>{{ t(`· 共 ${detail.latest.row_count} 行`, `· Total ${detail.latest.row_count} rows`) }}</span></span>
        <button type="button" class="btn" data-collector-rows-next :disabled="rowsLoading || (rows?.page ?? selectedPage) * pageSize >= detail.latest.row_count"
          @click="loadRows((rows?.page ?? selectedPage) + 1)">{{ t('下一页', 'Next') }}</button>
      </nav>
    </div>
      </CollectorSummaryCard>
    </div>
    <details v-if="detail" class="collector-script">
      <summary>{{ t('脚本全文', 'Full script') }}</summary>
      <pre tabindex="0" data-collector-script>{{ detail.script }}</pre>
    </details>
    <div v-if="detail" class="collector-values">
      <details data-collector-full-summary>
        <summary data-collector-expand-summary>{{ t('展开完整值', 'Expand full values') }}</summary>
        <textarea readonly class="collector-summary-values" data-collector-summary-values
          :aria-label="t('完整版本摘要', 'Full version summary')" :value="fullSummary">{{ fullSummary }}</textarea>
      </details>
      <div v-if="detail.latest" class="collector-file-list" data-collector-files>
        <code v-for="file in detail.latest.files" :key="file" data-collector-file>{{ file }}</code>
        <span v-if="detail.latest.files.length === 0">—</span>
      </div>
      <button type="button" class="btn" data-collector-copy-summary @click="copySummary(fullSummary)">
        {{ copyState === 'copied' ? t('已复制', 'Copied') : t('复制完整值', 'Copy full values') }}
      </button>
      <p v-if="copyState === 'failed'" role="status">{{ t('复制失败，请展开后手动选择。', 'Copy failed. Expand and select the values manually.') }}</p>
    </div>
  </section>
</template>

<style scoped>
.collector-detail { display: flex; flex-direction: column; gap: 10px; min-width: 0; max-width: 100%; overflow-wrap: anywhere; }
.collector-actions, [data-collector-rows-pagination] { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.collector-heading { flex: 1 1 14rem; min-width: 0; }
.collector-heading p, .collector-heading h2, .collector-samples h3, .collector-values p { margin: 0; }
.collector-samples, .collector-values { display: grid; gap: 8px; min-width: 0; }
.collector-samples { padding: 8px 0; border-top: 1px solid var(--line); }
.collector-script summary, [data-collector-expand-summary] { cursor: pointer; font-weight: 650; }
.collector-script pre { margin: 8px 0 0; max-height: 24rem; overflow: auto; padding: 12px; background: var(--control); border: 1px solid var(--line); border-radius: 8px; }
.collector-file-list { display: flex; flex-wrap: wrap; gap: 4px 12px; }
[data-collector-copy-summary] { justify-self: start; }
.collector-summary-values { box-sizing: border-box; width: 100%; max-width: 100%; min-width: 0; min-height: 8rem; }
.collector-summary-values, pre { white-space: pre-wrap; overflow-wrap: anywhere; }
.collector-facts code { overflow-wrap: anywhere; }
.collector-table-scroll { max-width: 100%; overflow-x: auto; }
.collector-table-scroll:focus-visible, button:focus-visible, summary:focus-visible, textarea:focus-visible {
  outline: 2px solid currentColor;
  outline-offset: 2px;
}
table[data-collector-rows-table] { border-collapse: collapse; width: 100%; }
table[data-collector-rows-table] th, table[data-collector-rows-table] td { border: 1px solid var(--line); padding: 4px 6px; text-align: left; overflow-wrap: anywhere; }
table[data-collector-rows-table] td { min-width: 6rem; max-width: 24rem; }
</style>
