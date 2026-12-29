// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import PreferenceHistory from './PreferenceHistory.vue'
import { get, putPreference } from '../api'
import { setLocale } from '../studio/i18n'

vi.mock('../api', () => ({ get: vi.fn(), command: vi.fn(), putPreference: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => {
  setLocale('zh-CN')
  vi.resetAllMocks()
})

const SELECTION_A = {
  provider: 'CODEX', mode: 'cli', model: 'gpt-a', effort: 'high', revision: 'rev-codex', local: false,
}
const SELECTION_B = {
  provider: 'LAB', mode: 'compatible', model: 'unit', effort: '', revision: 'rev-lab', local: false,
}
const ROLE_A = { lead: 'manual', researcher: '', engineer: '', reviewer: 'manual', analyst: '' }
const ROLE_B = { lead: '', researcher: 'manual', engineer: '', reviewer: '', analyst: 'manual' }

function snapshot() {
  return {
    schema: 1,
    project_id: 'a1'.repeat(16),
    revision: 'r'.repeat(64),
    agents: {
      id: 'agent-cur',
      value: {
        default: { provider: 'CODEX', revision: 'rev-codex' },
        disabled: ['CURSOR'],
        models: { CODEX: { model: 'gpt-a', effort: 'high', revision: 'rev-codex' } },
      },
    },
    roles: { id: 'roles-cur', value: ROLE_B },
    profiles: [],
    teams: [],
    templates: [],
    chat: {
      L1: null,
      L2: { id: 'chat-cur', value: SELECTION_A },
      L3: null,
      L4: null,
      L5: null,
    },
    history: {
      agents: [
        { id: 'agent-cur', at: '2026-12-28T10:00:00+00:00', action: 'update', actor: 'browser-a', value: {
          default: { provider: 'CODEX', revision: 'rev-codex' }, disabled: ['CURSOR'],
          models: { CODEX: { model: 'gpt-a', effort: 'high', revision: 'rev-codex' } },
        } },
        { id: 'agent-old', at: '2026-12-27T09:00:00+00:00', action: 'legacy', actor: 'legacy', value: {
          default: { provider: 'CURSOR', revision: 'rev-cursor' }, disabled: [],
          models: {},
        } },
      ],
      roles: [
        { id: 'roles-cur', at: '2026-12-28T10:00:00+00:00', action: 'save', actor: 'browser-a', value: ROLE_B },
        { id: 'roles-old', at: '2026-12-27T09:00:00+00:00', action: 'legacy', actor: 'legacy', value: ROLE_A },
      ],
      chat: {
        L1: [],
        L2: [
          { id: 'chat-cur', at: '2026-12-28T10:00:00+00:00', action: 'select', actor: 'browser-a', value: SELECTION_A },
          { id: 'chat-old', at: '2026-12-27T09:00:00+00:00', action: 'legacy', actor: 'legacy', value: SELECTION_B },
        ],
        L3: [], L4: [], L5: [],
      },
    },
    migrations: [
      { name: 'upgrade:initial', at: '2026-12-27T09:00:00+00:00', detail: {
        conflicts: [{ kind: 'roles', sources: ['run-a'] }],
        rejected: [{ run_id: 'run-b', reason: 'receipt_hash' }],
      } },
    ],
  }
}

async function settle() {
  await flushPromises()
  await flushPromises()
}

async function open(data: unknown = snapshot()) {
  vi.mocked(get).mockResolvedValue(data as never)
  vi.mocked(putPreference).mockResolvedValue({ ok: true } as never)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const wrapper = mount(PreferenceHistory, {
    props: { profiles: [{ id: 'abcdefghijklmnop', name: '模型甲', mode: 'compatible', model: 'qwen' }] },
    global: { plugins: [[VueQueryPlugin, { queryClient: client }] as never] },
  })
  await settle()
  return wrapper
}

it('renders current values, history, migration notices and explicit restore controls', async () => {
  const wrapper = await open()
  const section = wrapper.get('[data-preference-history]')
  expect(section.text()).toContain('默认 CODEX')
  expect(section.text()).toContain('已停用 CURSOR')
  expect(section.text()).toContain('负责人: 人工交接')
  expect(section.text()).toContain('LAB · unit')
  expect(section.text()).toContain('旧运行迁入')
  expect(wrapper.get('[data-preference-migrations]').text()).toContain('1 项版本冲突')
  expect(wrapper.get('[data-preference-migrations]').text()).toContain('1 个来源未通过核对')
  // Current version buttons are disabled; historical versions can be restored.
  const agentCurrent = wrapper.get('[data-history-kind="agents"] button[data-version="agent-cur"]')
  expect(agentCurrent.attributes('disabled')).toBeDefined()
  expect(agentCurrent.text()).toContain('当前版本')
  expect(vi.mocked(putPreference)).not.toHaveBeenCalled()
  setLocale('en')
  await settle()
  expect(section.get('[data-history-kind="roles"]').text()).toContain('Lead: Manual handoff')
  expect(section.get('[data-history-kind="roles"]').text()).not.toContain('负责人')
})

it('restores agent, role and chat history versions with expected revisions', async () => {
  const wrapper = await open()
  await wrapper.get('[data-history-kind="agents"] button[data-version="agent-old"]').trigger('click')
  await settle()
  expect(putPreference).toHaveBeenCalledWith('restore', {
    kind: 'agents', id: 'agent-old', expected_revision: 'agent-cur',
  })
  expect(wrapper.find('[role="status"]').text()).toContain('已恢复所选历史版本')
  await wrapper.get('[data-history-kind="roles"] button[data-version="roles-old"]').trigger('click')
  await settle()
  expect(putPreference).toHaveBeenLastCalledWith('restore', {
    kind: 'roles', id: 'roles-old', expected_revision: 'roles-cur',
  })
  await wrapper.get('[data-layer-history="L2"] button[data-version="chat-old"]').trigger('click')
  await settle()
  expect(putPreference).toHaveBeenLastCalledWith('restore', {
    kind: 'chat', key: 'L2', id: 'chat-old', expected_revision: 'chat-cur',
  })
  expect(vi.mocked(get)).toHaveBeenCalledWith('/api/studio/preferences')
})

it('projects actual default, defaults and enable events, not just old generic update events', async () => {
  const data = snapshot()
  const [first] = data.history.agents
  data.history.agents = ['enable', 'defaults', 'default'].map((action, index) => ({
    ...first, action, id: index === 0 ? 'agent-cur' : 'agent-' + action,
  }))
  const wrapper = await open(data)
  const rows = wrapper.findAll('[data-history-kind="agents"] .history-row')
  expect(rows).toHaveLength(3)
  expect(rows[0].get('small').text()).toContain('启停')
  expect(rows[1].get('small').text()).toContain('模型偏好')
  expect(rows[2].get('small').text()).toContain('默认智能体')
  await rows[2].get('button').trigger('click')
  await settle()
  expect(putPreference).toHaveBeenCalledWith('restore', {
    kind: 'agents', id: 'agent-default', expected_revision: 'agent-cur',
  })
})

it('shows restore validation errors and keeps no implicit write on mount', async () => {
  const wrapper = await open()
  vi.mocked(putPreference).mockRejectedValueOnce(new Error('角色版本引用的配置不存在'))
  await wrapper.get('[data-history-kind="roles"] button[data-version="roles-old"]').trigger('click')
  await settle()
  expect(wrapper.find('[role="alert"]').text()).toContain('角色版本引用的配置不存在')
  expect(vi.mocked(get)).toHaveBeenCalledTimes(1)
})

it('does not offer restoration for missing or invalid payloads and can retry the read', async () => {
  const empty = await open([])
  expect(empty.find('[data-preference-history]').exists()).toBe(false)
  vi.mocked(get).mockResolvedValueOnce(snapshot() as never)
  await empty.get('[data-preference-reload]').trigger('click')
  await settle()
  expect(empty.get('[data-preference-history]').text()).toContain('默认 CODEX')
  expect(putPreference).not.toHaveBeenCalled()
  const undefinedData = await open(null)
  expect(undefinedData.find('[data-preference-history]').exists()).toBe(false)
  expect(putPreference).not.toHaveBeenCalled()
})

it('handles optional or malformed history fields and profile labels gracefully', async () => {
  const data = snapshot()
  data.profiles = [{ id: 'abcdefghijklmnop', name: '模型甲', mode: 'compatible', model: 'qwen' }] as never
  data.roles = { id: 'roles-cur', value: { ...ROLE_B, lead: 'abcdefghijklmnop', engineer: '1234567890abcdef' } } as never
  const malformedHistory: { agents: unknown[], roles: unknown[] } = data.history
  malformedHistory.agents = [
    { id: 'bad1', at: 'x', action: 'unknown', value: {} },
    { id: 'agent-old', at: 'not-a-date', action: 'legacy', value: data.history.agents[1].value },
    'not-an-entry' as never,
  ]
  malformedHistory.roles = [{ id: 'roles-old', at: '2026-12-27T09:00:00+00:00', action: 'legacy', value: ROLE_A }]
  data.chat.L2 = { id: 'chat-cur', value: SELECTION_A } as never
  data.chat.L1 = { id: 'chat-local', value: { ...SELECTION_A, local: true, mode: 'local', provider: 'LOCAL_RECIPE', model: 'local-fast' }, updated_at: '2026-12-28T00:00:00+00:00' } as never
  data.chat.L5 = { id: 'chat-empty', value: {} } as never
  data.history.chat.L2 = [
    { id: 'chat-old', at: '2026-12-27T09:00:00+00:00', action: 'legacy', value: SELECTION_B },
  ] as never
  data.migrations = [{ name: 'upgrade:initial', at: 'x', detail: { conflicts: 'not-list' } }] as never
  const wrapper = await open(data)
  const section = wrapper.get('[data-preference-history]')
  expect(section.text()).toContain('模型甲')
  expect(section.text()).toContain('not-a-date')
  expect(section.text()).toContain('内置离线规则')
  expect(section.text()).toContain('未保存选择')
  expect(wrapper.find('[data-preference-migrations]').exists()).toBe(false)
  expect(wrapper.get('[data-history-kind="agents"]').text()).not.toContain('bad1')
  expect(wrapper.get('[data-layer-history="L1"]').text()).toContain('内置离线规则')
  expect(wrapper.get('[data-layer-history="L5"]').text()).toContain('未保存选择')
  expect(putPreference).not.toHaveBeenCalled()
})

it('refreshes after an outdated restoration and never reapplies it by itself',async()=>{
  const page=await open()
  const fresh=snapshot()
  fresh.agents.id='elsewhere'
  vi.mocked(get).mockResolvedValueOnce(fresh as never)
  vi.mocked(putPreference).mockRejectedValueOnce(Object.assign(new Error('另一个窗口已保存'),{code:'STALE_PREFERENCE'}))
  expect(page.find('[data-restore-kind=agents]').exists()).toBe(true)
  await page.get('button[data-version="agent-old"]').trigger('click')
  await settle()
  expect(get).toHaveBeenCalledTimes(2)
  expect(putPreference).toHaveBeenCalledTimes(1)
  expect(page.get('[role=alert]').text()).toBeTruthy()
  expect(page.get('button[data-version="agent-cur"]').attributes('disabled')).toBeUndefined()
})
