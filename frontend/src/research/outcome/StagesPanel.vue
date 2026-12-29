<script setup lang="ts">
import { computed } from 'vue'
import { t } from '../../studio/i18n'
import { stageRows } from './model'

const props = defineProps<{ stages?: unknown }>()
const rows = computed(() => stageRows(props.stages))
</script>

<template>
  <section class="panel stages-panel" :aria-label="t('阶段复盘', 'Stage review')">
    <div class="row section-head">
      <div>
        <div class="eyebrow">{{ t('审计', 'Audit') }}</div>
        <h2>{{ t('阶段复盘', 'Stage review') }}</h2>
      </div>
      <span class="muted">{{ t(`共 ${rows.length} 条`, `${rows.length} items`) }}</span>
    </div>
    <p v-if="!rows.length" class="muted stages-empty">
      {{ t('尚无逐角色阶段记录。', 'No per-role stage records yet.') }}
    </p>
    <div v-else class="table-wrap">
      <table class="stages-table">
        <thead>
          <tr>
            <th scope="col">{{ t('候选', 'Trial') }}</th>
            <th scope="col">{{ t('角色', 'Role') }}</th>
            <th scope="col">{{ t('执行方', 'Handler') }}</th>
            <th scope="col">{{ t('提案摘要', 'Proposal summary') }}</th>
            <th scope="col">{{ t('原始提案', 'Raw proposal') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, index) in rows" :key="index">
            <td class="mono">#{{ row.index + 1 }}</td>
            <td>{{ row.roleLabel }}</td>
            <td>{{ row.sourceLabel }}</td>
            <td class="stage-proposal">{{ row.proposalText }}</td>
            <td>
              <details>
                <summary>{{ t('查看', 'View') }}</summary>
                <code class="code-block">{{ row.proposalJson }}</code>
              </details>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.stages-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  max-width: 100%;
}
.section-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 0;
}
.section-head h2 {
  font-size: 16px;
  font-weight: 650;
  margin: 0;
  color: var(--ink);
}
.eyebrow {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--accent);
}
.muted {
  color: var(--muted);
}
.stages-empty {
  margin: 0;
  font-size: 13px;
}
.table-wrap {
  max-width: 100%;
  min-width: 0;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
  margin: 0 -4px;
  padding: 0 4px;
}
table.stages-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
  min-width: 620px;
}
table.stages-table th {
  text-align: left;
  font-weight: 600;
  color: var(--muted);
  font-size: 11.5px;
  padding: 6px 8px;
  border-bottom: 1px solid var(--line);
  white-space: nowrap;
}
table.stages-table td {
  padding: 8px;
  border-bottom: 1px solid var(--line);
  vertical-align: top;
  overflow-wrap: anywhere;
}
table.stages-table tr:last-child td {
  border-bottom: 0;
}
.mono {
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.stage-proposal {
  line-height: 1.5;
}
.code-block {
  display: block;
  margin: 6px 0 0;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--control);
  border: 1px solid var(--line);
  font-family: var(--mono);
  font-size: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-height: 220px;
  overflow: auto;
  color: var(--ink);
}
summary {
  cursor: pointer;
  color: var(--accent);
  font-size: 12px;
}
@media (max-width: 620px) {
  table.stages-table {
    min-width: 560px;
  }
}
</style>
