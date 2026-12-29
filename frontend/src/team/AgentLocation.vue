<script setup lang="ts">
import {computed, ref} from 'vue'
import type { Channel } from './settings-logic'
import { agentCommand } from './agent-logic'
import { bi, type BiText } from './i18n-text'
import { t } from '../studio/i18n'

const props = defineProps<{channel:Channel}>()
const location = ref('')
const status = ref<BiText|null>(null)
const command = computed(() => agentCommand(props.channel))
const snippet = computed(() =>
  /^\/[^\u0000-\u001F\u007F]+$/.test(location.value) && !location.value.endsWith('/')
    ? JSON.stringify({[props.channel.provider]:location.value}) : '',
)
function reset(event:Event) {
  if (!(event.target as HTMLDetailsElement).open) {
    location.value = ''
    status.value = null
  }
}
async function copy() {
  const text = snippet.value
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    if (text === snippet.value) status.value = bi('已复制，请在宿主机上合并到现有设置。', 'Copied. Merge it into your existing settings on the host.')
  } catch {
    if (text === snippet.value) status.value = bi('请手动复制上方 JSON。', 'Copy the JSON above manually.')
  }
}
</script>

<template>
<details class="command-help" @toggle="reset">
  <summary>{{ t('命令位置 · ', 'Command location · ') }}<code>{{ command }}</code></summary>
  <p>{{ t('安装后把', 'After installation, place') }} <code>{{ command }}</code> {{ t('放入查找目录，再点「重新检测」。浏览器不会安装或执行命令。', 'in a discovery directory and click "Re-check". The browser never installs or executes commands.') }}</p>
  <p>{{ t('其他目录可在启动前加入', 'Add other directories to') }} <code>FACTORLAB_AGENT_PATH</code>{{ t('，修改后重启服务。', ' before launch and restart the service after changes.') }}</p>
  <template v-if="!channel.agent?.preview">
    <label>{{ t(`自定义 ${channel.name} 命令位置`, `Custom ${channel.name} command location`) }}
      <input v-model="location" @input="status = null" autocomplete="off" spellcheck="false"
        :aria-label="t(`自定义 ${channel.name} 命令位置`, `Custom ${channel.name} command location`)"
        :placeholder="'/opt/bin/' + command" maxlength="2048" />
    </label>
    <p>{{ t('在宿主机将以下映射加入', 'Add the mapping below to') }} <code>FACTORLAB_AGENT_EXECUTABLES</code>{{ t('。只在本页生成，路径不会上传。', ' on the host. It is generated only on this page and the path is never uploaded.') }}</p>
    <p v-if="location && !snippet" class="negative">{{ t('请输入可执行文件的绝对路径。', 'Enter an absolute path to the executable.') }}</p>
    <pre v-if="snippet">{{ snippet }}</pre>
    <button type="button" class="btn" :disabled="!snippet" @click="copy">{{ t('复制路径配置', 'Copy path mapping') }}</button>
    <span role="status">{{ status ? t(status.zh, status.en) : '' }}</span>
  </template>
</details>
</template>
<style scoped>
.command-help{min-width:0;overflow-wrap:anywhere;font-size:13px;color:var(--muted)}
summary{cursor:pointer;font-weight:550;color:var(--accent)}
.command-help p,.command-help label,.command-help button,.command-help pre{margin:8px 0 0}
.command-help code{background:var(--control, #0b131f);border:1px solid var(--line);padding:1px 5px;border-radius:4px;font-family:var(--mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace)}
.command-help pre{background:var(--control, #0b131f);border:1px solid var(--line);border-radius:8px;padding:10px;color:var(--soft, #bbcadb);font-family:var(--mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace)}
label{display:grid;gap:5px;max-width:32rem;color:var(--ink)}
input{width:100%;min-width:0}
[role=status]{margin-left:8px}
</style>
