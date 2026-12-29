// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import Settings from '../Settings.vue'
import { command, get } from '../api'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => vi.resetAllMocks())

const DEFAULT_MODEL = '@agent-default'
const rev = (letter: string) => letter.repeat(64)

async function settle() {
  await flushPromises()
  await flushPromises()
  await flushPromises()
}

function agentRow(
  provider: string,
  name: string,
  models: Array<{ id: string; efforts: string[] }>,
  agentOverrides: Record<string, unknown> = {},
  channelOverrides: Record<string, unknown> = {},
) {
  return {
    provider,
    name,
    mode: 'cli',
    installed: true,
    auth: 'unknown',
    models,
    revision: rev('a'),
    description: '',
    ...channelOverrides,
    agent: {
      command: provider.toLowerCase(),
      orca_id: provider.toLowerCase(),
      adapter: 'orca',
      source: 'host',
      catalog: 'orca',
      supported: true,
      enabled: true,
      preferred: false,
      is_default: false,
      model: '',
      effort: '',
      stale: false,
      config_revision: 'cfg-1',
      calls_enabled: false,
      ...agentOverrides,
    },
  }
}

async function open(data: {
  channels?: unknown[]
  profiles?: unknown[]
  team?: Record<string, string>
  teams?: unknown[]
}): Promise<VueWrapper> {
  vi.mocked(get).mockImplementation(async (path: string) => {
    if (path === '/api/studio/channels') return (data.channels ?? []) as never
    if (path === '/api/studio/profiles') return (data.profiles ?? []) as never
    if (path === '/api/studio/team') return (data.team ?? {}) as never
    if (path === '/api/studio/teams') return (data.teams ?? []) as never
    if (path === '/api/studio/templates') return [] as never
    return [] as never
  })
  vi.mocked(command).mockResolvedValue({ ok: true, id: 'cfg-2' } as never)
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  })
  const wrapper = mount(Settings, {
    global: {
      plugins: [[VueQueryPlugin, { queryClient: client }]],
      stubs: { RouterLink: true },
    },
  })
  await settle()
  return wrapper
}

function namedModels(count: number, prefix = 'model') {
  return Array.from({ length: count }, (_, index) => ({
    id: `${prefix}-${index}`,
    efforts: index % 2 === 0 ? ['low', 'high'] : [],
  }))
}

it('test_review_ui_small_catalog_shows_all_large_catalog_collapses_with_searchable_dropdown', async () => {
  const wrapper = await open({
    channels: [
      agentRow('CURSOR', 'Cursor', namedModels(4, 'cursor')),
      agentRow('CODEX', 'Codex', namedModels(42, 'codex')),
    ],
  })
  const agents = wrapper.get('.agent-settings')
  await agents.get('button[aria-label="展开 Cursor"]').trigger('click')
  const cursorDetail = agents.get('#agent-detail-CURSOR')
  expect(cursorDetail.text()).toContain('模型候选 · 共 4 个')
  expect(cursorDetail.findAll('.model-chip')).toHaveLength(4)
  expect(cursorDetail.find('button[aria-label="展开 Cursor 模型列表"]').exists()).toBe(false)

  await agents.get('button[aria-label="展开 Codex"]').trigger('click')
  const detail = agents.get('#agent-detail-CODEX')
  expect(detail.text()).toContain('模型候选 · 共 42 个')
  const chips = () => detail.findAll('.model-chip')
  expect(chips()).toHaveLength(2)
  const more = detail.get('button[aria-label="展开 Codex 模型列表"]')
  expect(more.text()).toContain('展开全部 42 个模型')
  await more.trigger('click')
  expect(chips()).toHaveLength(42)
  expect(detail.get('.agent-model-chips').classes()).toContain('expanded')
  await detail.get('button[aria-label="收起 Codex 模型列表"]').trigger('click')
  expect(chips()).toHaveLength(2)

  const modelSelect = () => detail.get('select[aria-label="Codex 默认模型"]')
  expect(modelSelect().findAll('option')).toHaveLength(43)
  const search = detail.get('input[aria-label="查找 Codex 模型"]')
  await search.setValue('codex-41')
  expect(chips()).toHaveLength(1)
  expect(chips()[0].text()).toContain('codex-41')
  expect(detail.text()).toContain('匹配 1 个')
  expect(modelSelect().findAll('option').map((item) => item.attributes('value'))).toEqual([
    '',
    'codex-41',
  ])
  await search.setValue('')
  expect(chips()).toHaveLength(2)
  expect(modelSelect().findAll('option')).toHaveLength(43)
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('test_review_ui_default_only_copy_is_clear_and_compact', async () => {
  const wrapper = await open({
    channels: [
      agentRow(
        'MIMO',
        'MiMo Code',
        [{ id: DEFAULT_MODEL, efforts: [] }],
        {
          command: 'mimo',
          orca_id: 'mimo-code',
          catalog: 'default',
          is_default: true,
        },
        { revision: rev('m') },
      ),
    ],
  })
  const agents = wrapper.get('.agent-settings')
  expect(agents.findAll('.agent-sync-hint')).toHaveLength(1)
  expect(agents.text()).toContain('刷新只重读目录，不执行真实 CLI')
  expect(agents.text()).toContain('Orca 同步目录由宿主显式导入后重新同步')
  expect(agents.text()).toContain('不代表已登录或已实测可用')
  expect(agents.text()).not.toContain('安装与登记不代表已登录或试调成功；Orca 同步目录')
  expect(agents.text().split('登录').length - 1).toBeLessThanOrEqual(1)
  expect(agents.get('input[aria-label="搜索智能体"]').attributes('placeholder')).toContain('标识')

  await agents.get('button[aria-label="展开 MiMo Code"]').trigger('click')
  const detail = agents.get('#agent-detail-MIMO')
  expect(detail.text()).not.toContain(DEFAULT_MODEL)
  expect(detail.text()).toContain('模型候选 · 跟随智能体默认，实际模型未知')
  expect(detail.text()).not.toContain('共 0 个')
  expect(detail.get('.agent-models').classes()).toContain('default-only')
  expect(detail.findAll('.model-chip')).toHaveLength(1)
  expect(detail.get('.model-chip').text()).toContain('智能体默认')
  expect(detail.get('.model-chip').text()).toContain('实际模型未知')
  expect(detail.text()).toContain('跟随智能体默认，实际模型未知')
  expect(detail.text().split('登录').length - 1).toBe(0)
  wrapper.unmount()
})

it('test_review_ui_model_center_fallback_covers_default_only_and_named_without_prefill', async () => {
  const wrapper = await open({
    channels: [
      agentRow(
        'MIMO',
        'MiMo Code',
        [{ id: DEFAULT_MODEL, efforts: [] }],
        {
          command: 'mimo',
          orca_id: 'mimo-code',
          catalog: 'default',
          is_default: false,
        },
        { revision: rev('m') },
      ),
      agentRow(
        'NAMED',
        'Named',
        [
          { id: 'named-1', efforts: ['high'] },
          { id: 'named-2', efforts: [] },
        ],
        {
          command: 'named',
          orca_id: 'named-cli',
          catalog: 'orca',
          is_default: false,
        },
        { revision: rev('n') },
      ),
    ],
  })
  const creator = wrapper.get('.profile-creator')
  const channelField = () => creator.get('select[aria-label="渠道模型通道"]')
  const modelField = () => creator.get('select[aria-label="渠道模型"]')
  const effortField = () => creator.get('select[aria-label="渠道模型强度"]')
  expect((channelField().element as HTMLSelectElement).value).toBe('')
  expect((modelField().element as HTMLSelectElement).value).toBe('')

  const agents = wrapper.get('.agent-settings')
  await agents.get('button[aria-label="展开 MiMo Code"]').trigger('click')
  await agents.get('button[aria-label="带入快速创建 MiMo Code"]').trigger('click')
  await settle()
  expect((channelField().element as HTMLSelectElement).value).toBe('MIMO')
  expect((modelField().element as HTMLSelectElement).value).toBe(DEFAULT_MODEL)
  expect(modelField().findAll('option').map((item) => item.text())).toEqual([
    '请选择模型',
    '跟随智能体默认（实际模型未知）',
  ])
  expect((effortField().element as HTMLSelectElement).disabled).toBe(true)
  expect(creator.get('[role="status"]').text()).toContain('智能体默认')
  expect(creator.text()).not.toContain(DEFAULT_MODEL)
  expect(command).not.toHaveBeenCalled()

  await agents.get('button[aria-label="展开 Named"]').trigger('click')
  await agents.get('button[aria-label="带入快速创建 Named"]').trigger('click')
  await settle()
  expect((channelField().element as HTMLSelectElement).value).toBe('NAMED')
  expect((modelField().element as HTMLSelectElement).value).toBe('')
  expect(creator.get('[role="status"]').text()).toContain('请选择模型与强度后创建模型版本')
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('test_review_ui_model_center_cards_small_all_large_preview', async () => {
  const material = (provider: string, name: string, count: number) => ({
    provider,
    name,
    mode: 'command',
    installed: true,
    auth: 'ready',
    models: namedModels(count, provider.toLowerCase()),
    revision: rev(provider[0].toLowerCase()),
    description: '',
  })
  const wrapper = await open({
    channels: [
      material('EMPTY', 'Empty', 0),
      material('SMALL', 'Small', 8),
      material('LARGE', 'Large', 42),
    ],
  })
  const cards = wrapper.findAll('.channel-card')
  expect(cards).toHaveLength(3)
  const [, small, large] = cards
  expect(small.text()).toContain('模型候选 · 共 8 个')
  expect(small.findAll('.model-chip')).toHaveLength(8)
  expect(small.find('button').exists()).toBe(false)
  expect(large.text()).toContain('模型候选 · 共 42 个')
  expect(large.findAll('.model-chip')).toHaveLength(2)
  const more = large.get('button')
  expect(more.text()).toContain('展开全部 42 个模型')
  await more.trigger('click')
  expect(large.findAll('.model-chip')).toHaveLength(42)
  expect(large.get('.model-chips').classes()).toContain('expanded')
  await large.get('button').trigger('click')
  expect(large.findAll('.model-chip')).toHaveLength(2)
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()
})


it('keeps the selected target visible when filtering the model list', async () => {
  const wrapper = await open({ channels: [agentRow('CODEX', 'Codex', namedModels(14, 'id'))] })
  await wrapper.get('button[aria-label="展开 Codex"]').trigger('click')
  const card = wrapper.get('#agent-detail-CODEX')
  const select = card.get('select[aria-label="Codex 默认模型"]')
  await select.setValue('id-6')
  await card.get('select[aria-label="Codex 默认强度"]').setValue('high')
  const search = card.get('input[aria-label="查找 Codex 模型"]')
  await search.setValue('id-11')
  expect((select.element as HTMLSelectElement).value).toBe('id-6')
  expect(card.findAll('.model-chip')).toHaveLength(1)
  await search.setValue('does-not-match')
  expect((select.element as HTMLSelectElement).value).toBe('id-6')
  expect(card.text()).toContain('匹配 0 个')
  expect(command).not.toHaveBeenCalled()
  await search.setValue('')
  expect(select.findAll('option')).toHaveLength(15)
  expect((select.element as HTMLSelectElement).value).toBe('id-6')
  await card.get('button[aria-label="带入快速创建 Codex"]').trigger('click')
  expect((wrapper.get('select[aria-label="渠道模型"]').element as HTMLSelectElement).value).toBe('id-6')
  expect((wrapper.get('select[aria-label="渠道模型强度"]').element as HTMLSelectElement).value).toBe('high')
  expect(command).not.toHaveBeenCalled()
  wrapper.unmount()
})


it('shows a nine model catalog without hiding seven of its choices', async () => {
  const wrapper = await open({channels: [agentRow('CODEX', 'Codex', namedModels(9, 'sample'))]})
  await wrapper.get('button[aria-label="展开 Codex"]').trigger('click')
  const detail = wrapper.get('#agent-detail-CODEX')
  expect(detail.findAll('.model-chip')).toHaveLength(9)
  expect(detail.find('button[aria-label="展开 Codex 模型列表"]').exists()).toBe(false)
  const modelSelect = detail.get('select[aria-label="Codex 默认模型"]')
  expect(modelSelect.findAll('option')).toHaveLength(10)
  wrapper.unmount()
})


it('leaves ten or more models searchable and compact with the full dropdown', async () => {
  const wrapper = await open({ channels: [agentRow('CURSOR', 'Cursor', namedModels(10, 'live'))] })
  await wrapper.get('button[aria-label="展开 Cursor"]').trigger('click')
  const detail = wrapper.get('#agent-detail-CURSOR')
  expect(detail.findAll('.model-chip')).toHaveLength(2)
  expect(detail.get('select[aria-label="Cursor 默认模型"]').findAll('option')).toHaveLength(11)
  await detail.get('button[aria-label="展开 Cursor 模型列表"]').trigger('click')
  expect(detail.findAll('.model-chip')).toHaveLength(10)
  wrapper.unmount()
})
