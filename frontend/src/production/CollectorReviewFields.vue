<script setup lang="ts">
import { t } from '../studio/i18n'
import type { CollectorSummary } from './collector-types'

defineProps<{
  source: Pick<CollectorSummary, 'pin' | 'spec' | 'script_sha256' | 'script_path' | 'command'>
  preview?: boolean
  detail?: boolean
}>()

function hook(preview: boolean | undefined, name: string, previewName = name) {
  return { [preview ? 'data-collector-preview-' + previewName : 'data-collector-' + name]: '' }
}
</script>

<template>
  <div class="collector-review-fields">
    <div class="collector-notice" v-bind="hook(preview, 'warning')">
      {{ t(
        '保存不会启动采集。请先审阅代码并安装所需依赖。脚本由你在本机运行，非沙箱环境，可访问本地文件和网络。采集不会更改 current.json 或已有研究发布。',
        'Saving does not start collection. Review the script and install its dependencies first. The script runs as trusted local code in a non-sandboxed environment with access to local files and the network. Collection leaves current.json and existing research releases unchanged.'
      ) }}
    </div>
    <p v-if="preview" class="muted">{{ source.spec.provider }}</p>
    <p v-if="source.spec.description">{{ source.spec.description }}</p>
    <dl class="collector-run">
      <dt>{{ t('运行命令', 'Run command') }}</dt>
      <dd class="collector-command">
        <code v-bind="hook(preview, 'command')">{{ source.command }}</code>
        <slot name="copy-command" />
      </dd>
    </dl>
    <details class="collector-technical" :open="preview || undefined">
      <summary>{{ t('来源、表结构和依赖', 'Source, schema and dependencies') }}</summary>
    <dl>
      <dt>{{ t('来源 Pin', 'Pin') }}</dt>
      <dd><code v-bind="hook(preview, 'pin')">{{ source.pin }}</code></dd>
      <dt>{{ t('脚本 SHA-256', 'Script SHA-256') }}</dt>
      <dd><code v-bind="hook(preview, 'script-sha', 'sha')">{{ source.script_sha256 }}</code></dd>
      <dt>{{ t('脚本路径', 'Script path') }}</dt>
      <dd><code v-bind="hook(preview, 'script-path', 'path')">{{ source.script_path }}</code></dd>
    </dl>
    <section v-bind="hook(preview, 'schema')">
      <h4>{{ t('表结构', 'Table schema') }}</h4>
      <p><code>{{ source.spec.table }}</code></p>
      <ul class="collector-columns">
        <li v-for="column in source.spec.columns" :key="column.name"><code>{{ column.name }}</code> {{ column.type }}</li>
      </ul>
      <dl>
        <dt>{{ t('主键', 'Keys') }}</dt><dd>{{ source.spec.keys.join(', ') || '—' }}</dd>
        <dt>{{ t('时间列', 'Time column') }}</dt>
        <dd v-bind="hook(preview, 'time-column')">{{ source.spec.time_column ?? '—' }}</dd>
        <dt>{{ t('预计行数', 'Expected rows') }}</dt>
        <dd v-bind="hook(preview, 'expected-rows')">{{ source.spec.expected_rows ?? '—' }}</dd>
      </dl>
    </section>
    <div class="collector-deps" v-bind="hook(preview, 'deps')" :data-collector-detail-deps="detail ? '' : undefined">
      <p>{{ t('运行前需自行安装的依赖', 'Dependencies to review and install yourself') }}</p>
      <ul v-if="source.spec.dependencies.length">
        <li v-for="dependency in source.spec.dependencies" :key="dependency"><code>{{ dependency }}</code></li>
      </ul>
      <p v-else>{{ t('无第三方依赖', 'No third-party dependencies') }}</p>
    </div>
    </details>
  </div>
</template>

<style scoped>
 .collector-review-fields { display: grid; gap: 8px; min-width: 0; overflow-wrap: anywhere; }
.collector-review-fields p, .collector-review-fields h4, dl { margin: 0; }
.collector-notice { padding: 8px 12px; border: 1px solid var(--line); border-radius: 8px; color: var(--soft); font-size: 13px; }
.collector-run { border-top: 1px solid var(--line); padding-top: 8px; }
.collector-technical { border: 1px solid var(--line); border-radius: 8px; padding: 8px 12px; }
.collector-technical[open] > summary { margin-bottom: 8px; }
.collector-technical > section, .collector-deps { margin-top: 8px; }
.collector-columns { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(10rem, 100%), 1fr)); gap: 4px 12px; list-style: none; padding: 0; margin: 4px 0; }
.collector-deps ul { display: flex; flex-wrap: wrap; gap: 4px 14px; padding: 0; margin: 4px 0; list-style: none; }
.collector-review-fields summary { cursor: pointer; font-weight: 650; }
.collector-review-fields dt { color: var(--muted); font-size: 12px; }
dd { margin-inline-start: 0; min-width: 0; }
dl { display: grid; grid-template-columns: minmax(0, 1fr); gap: 4px; }
.collector-command { display: flex; flex-wrap: wrap; align-items: start; gap: 8px; }
.collector-command code { flex: 1 1 200px; min-width: 0; white-space: pre-wrap; }
</style>
