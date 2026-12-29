// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import { command, get } from '../api'
import JobForm from './JobForm.vue'
import TeamSection from './wizard/TeamSection.vue'
import { defaultConfig } from './logic'

vi.mock('../api', () => ({ bootstrap: vi.fn(), command: vi.fn(), get: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => {
  vi.resetAllMocks()
})

const profiles = [
  {
    id: 'p1',
    name: '模型一',
    model: 'gpt-5',
    mode: 'cli',
    provider: 'CODEX',
    effort: 'high',
    revision: 'r'.repeat(64),
  },
  { id: 'p2', name: '模型二', model: 'local-m', mode: 'command', provider: 'LOCAL', effort: '' },
  { id: 'p3', name: '人工', model: 'manual', mode: 'manual' },
]

const channels = [
  {
    provider: 'CODEX',
    name: 'Codex CLI',
    mode: 'cli',
    installed: true,
    auth: 'ready',
    models: [{ id: 'gpt-5', efforts: ['low', 'high'] }],
    revision: 'r'.repeat(64),
    description: '本机 Codex',
  },
]

const teamTemplates = [
  {
    id: 't1',
    name: '模板一',
    roles: { lead: 'p1', researcher: 'p2', engineer: 'manual', reviewer: '', analyst: '' },
    role_limits: { lead: 2, engineer: 5 },
  },
  {
    id: 't2',
    name: '模板二',
    roles: { lead: '', researcher: 'p2', engineer: '', reviewer: 'manual', analyst: '' },
    role_limits: {},
  },
]

const options = {
  project: 'orchard',
  project_id: '7'.repeat(32),
  run_id: '1'.repeat(64),
  framework: '0.1.0',
  fills: 25,
  releases: {},
  catalog: {
    L2: [{ id: 'slope', version: 'A', params: { window: 4 }, choices: { window: [4, 8] } }],
    L3: [],
    L4: [],
  },
}

const emptyRoles = (): Record<string, string> => ({
  lead: '',
  researcher: '',
  engineer: '',
  reviewer: '',
  analyst: '',
})

function designInitial(
  overrides: Record<string, unknown> = {},
  configOverrides: Record<string, unknown> = {},
): Record<string, unknown> {
  return {
    ...defaultConfig(),
    name: '团队研究',
    ...configOverrides,
    design: {
      version: 2,
      mode: 'explore',
      hypothesis: '',
      formula: '',
      roles: emptyRoles(),
      max_calls: 8,
      role_limits: {},
      ...overrides,
    },
  }
}

async function settle() {
  await flushPromises()
  await nextTick()
  await flushPromises()
}

function must(w: VueWrapper | DOMWrapper<Element>, selector: string) {
  const found = w.find(selector)
  expect(found.exists(), `missing selector ${selector}`).toBe(true)
  return found
}

function buttonIn(w: VueWrapper | DOMWrapper<Element>, text: string) {
  const found = w.findAll('button').find((button) => button.text().trim() === text)
  expect(found, `missing button ${text}`).toBeDefined()
  return found as DOMWrapper<Element>
}

interface MountOptions {
  initial?: Record<string, unknown>
  source?: 'new' | 'template' | 'clone'
  data?: Record<string, unknown>
  profiles?: unknown
}

async function mountForm(opts: MountOptions = {}) {
  const data: Record<string, unknown> = {
    team: { lead: 'manual', researcher: 'p1', engineer: '', reviewer: '', analyst: '' },
    channels,
    teams: teamTemplates,
    ...(opts.data ?? {}),
  }
  vi.mocked(get).mockReset().mockImplementation(async (path: string) => {
    const key = path.replace('/api/studio/', '')
    const value = data[key]
    if (value instanceof Error) throw value
    if (value === undefined) throw new Error(`未找到 ${key}`)
    return value as never
  })
  vi.mocked(command).mockReset().mockResolvedValue({ ok: true } as never)
  const wrapper = mount(JobForm, {
    props: {
      initial: (opts.initial ?? designInitial()) as never,
      profiles: (opts.profiles ?? profiles) as never,
      options: options as never,
      optionsError: null,
      startBusy: false,
      templateBusy: false,
      error: null,
      notice: null,
      ...(opts.source ? { source: opts.source } : {}),
    } as never,
  })
  await settle()
  return { wrapper, data }
}

beforeEach(() => {
  localStorage.clear()
})

it('loads team defaults and applies templates in new research', async () => {
  const { wrapper } = await mountForm()
  expect(get).toHaveBeenCalledWith('/api/studio/team')
  expect(get).toHaveBeenCalledWith('/api/studio/channels')
  expect(get).toHaveBeenCalledWith('/api/studio/teams')
  const team = must(wrapper, '.team-panel')
  const selects = team.findAll('.role-field select')
  expect(selects).toHaveLength(5)
  expect(selects.map((item) => (item.element as HTMLSelectElement).value)).toEqual([
    'manual',
    'p1',
    '',
    '',
    '',
  ])
  const rows = team.findAll('.role-field')
  expect(rows[0].text()).toContain('人工交接')
  expect(rows[1].text()).toContain('渠道 CODEX（Codex CLI）')
  expect(rows[1].text()).toContain('模型 gpt-5')
  expect(rows[1].text()).toContain('强度 high')
  expect(rows[1].text()).toContain('版本 p1')

  const templateSelect = must(wrapper, '#team-template')
  expect(templateSelect.findAll('option').map((item) => item.text())).toEqual([
    '自定义（不套用模板）',
    '模板一',
    '模板二',
  ])
  await templateSelect.setValue('t1')
  await buttonIn(wrapper, '复制到本次运行').trigger('click')
  await settle()
  expect((must(wrapper, '#role-lead').element as HTMLSelectElement).value).toBe('p1')
  expect((must(wrapper, '#role-engineer').element as HTMLSelectElement).value).toBe('manual')
  expect((must(wrapper, '#role-limit-lead').element as HTMLInputElement).value).toBe('2')
  expect((must(wrapper, '#role-limit-engineer').element as HTMLInputElement).value).toBe('5')
  expect(wrapper.text()).toContain('已复制团队模板「模板一」到本次运行')
  expect(wrapper.text()).toContain('渠道 CODEX（Codex CLI）')
  expect(wrapper.text()).toContain('强度 默认')

  await buttonIn(wrapper, '恢复团队默认').trigger('click')
  await settle()
  expect((must(wrapper, '#role-lead').element as HTMLSelectElement).value).toBe('manual')
  expect((must(wrapper, '#role-researcher').element as HTMLSelectElement).value).toBe('p1')
  expect((must(wrapper, '#role-engineer').element as HTMLSelectElement).value).toBe('')
  expect((must(wrapper, '#role-limit-lead').element as HTMLInputElement).value).toBe('')
  expect(wrapper.text()).not.toContain('已复制团队模板「模板一」到本次运行')

  await must(wrapper, '#role-lead').setValue('')
  await must(wrapper, '#role-limit-lead').setValue('7')
  await wrapper.get('button[aria-label="恢复负责人默认"]').trigger('click')
  await settle()
  expect((must(wrapper, '#role-lead').element as HTMLSelectElement).value).toBe('manual')
  expect((must(wrapper, '#role-limit-lead').element as HTMLInputElement).value).toBe('')
})

it('keeps template, clone and edited roles when team data arrives late', async () => {
  let resolveTemplate: (value: unknown) => void = () => {}
  const templatePromise = new Promise((resolve) => {
    resolveTemplate = resolve
  })
  const template = designInitial(
    {
      roles: { ...emptyRoles(), lead: 'manual' },
    },
    { name: '模板研究' },
  )
  const first = await mountForm({
    initial: template,
    source: 'template',
    data: { team: templatePromise },
  })
  expect(must(first.wrapper, '.team-panel').exists()).toBe(true)
  resolveTemplate({ lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' })
  await settle()
  expect((must(first.wrapper, '#role-lead').element as HTMLSelectElement).value).toBe(
    'manual',
  )

  let resolveClone: (value: unknown) => void = () => {}
  const clonePromise = new Promise((resolve) => {
    resolveClone = resolve
  })
  const clone = await mountForm({
    initial: designInitial(undefined, { name: '克隆研究' }),
    source: 'clone',
    data: { team: clonePromise },
  })
  resolveClone({ lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' })
  await settle()
  expect((must(clone.wrapper, '#role-lead').element as HTMLSelectElement).value).toBe('')

  let resolveEdited: (value: unknown) => void = () => {}
  const editedPromise = new Promise((resolve) => {
    resolveEdited = resolve
  })
  const edited = await mountForm({
    initial: designInitial(),
    source: 'new',
    data: { team: editedPromise },
  })
  await must(edited.wrapper, '#role-lead').setValue('manual')
  resolveEdited({ lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' })
  await settle()
  expect((must(edited.wrapper, '#role-lead').element as HTMLSelectElement).value).toBe(
    'manual',
  )
})

it('recovers channels and team templates and checks profiles with confirmation', async () => {
  const { wrapper, data } = await mountForm({
    data: {
      team: { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' },
      channels: new Error('渠道离线'),
      teams: new Error('模板离线'),
    },
  })
  expect(must(wrapper, '.channel-error').text()).toContain('渠道离线')
  expect(must(wrapper, '.team-template-error').text()).toContain('模板离线')
  data.channels = channels
  data.teams = teamTemplates
  await buttonIn(wrapper, '重试读取渠道').trigger('click')
  await settle()
  expect(wrapper.find('.channel-error').exists()).toBe(false)
  expect(wrapper.text()).toContain('渠道 CODEX（Codex CLI）')
  await buttonIn(wrapper, '重试读取团队模板').trigger('click')
  await settle()
  expect(wrapper.find('.team-template-error').exists()).toBe(false)
  expect(must(wrapper, '#team-template').findAll('option')).toHaveLength(3)

  vi.mocked(command).mockImplementation(async (resource: string, action: string) => {
    if (resource === 'team' && action === 'check') {
      return { ok: true, ready: true, reason: 'CLI_READY' } as never
    }
    if (resource === 'team' && action === 'probe') {
      return { ok: true, ready: false, reason: 'PROBE_UNVERIFIED' } as never
    }
    if (resource === 'team' && action === 'test') {
      return { ok: true, ready: true, reason: 'TEST_PASSED' } as never
    }
    return { ok: true } as never
  })
  const leadRow = wrapper.findAll('.role-field')[0]
  await buttonIn(leadRow, '静态检查').trigger('click')
  await settle()
  expect(command).toHaveBeenCalledWith('team', 'check', { profile_id: 'p1' })
  expect(leadRow.text()).toContain('静态检查通过')
  await buttonIn(leadRow, '连接检查').trigger('click')
  await settle()
  expect(command).toHaveBeenCalledWith('team', 'probe', { profile_id: 'p1' })
  expect(leadRow.text()).toContain('连接检查未验证')
  expect(leadRow.text()).toContain('PROBE_UNVERIFIED')

  const before = vi.mocked(command).mock.calls.length
  await buttonIn(leadRow, '真实试调').trigger('click')
  expect(leadRow.text()).toContain('可能产生费用')
  expect(vi.mocked(command).mock.calls.length).toBe(before)
  await buttonIn(leadRow, '取消').trigger('click')
  expect(leadRow.text()).not.toContain('可能产生费用')
  await buttonIn(leadRow, '真实试调').trigger('click')
  await buttonIn(leadRow, '确认试调').trigger('click')
  await settle()
  expect(command).toHaveBeenCalledWith('team', 'test', { profile_id: 'p1' })
  expect(leadRow.text()).toContain('真实试调通过')
})

it('does not overwrite edits made during a team reset or keep an old approval', async () => {
  const { wrapper, data } = await mountForm()
  await wrapper.get('form').trigger('submit')
  await settle()
  expect(wrapper.find('.start-confirm').exists()).toBe(true)
  let resolve!: (value: unknown) => void
  data.team = new Promise(done => { resolve = done })
  await buttonIn(wrapper, '恢复团队默认').trigger('click')
  const stale = wrapper.find('.start-confirm').exists()
  await wrapper.get('#role-lead').setValue('p2')
  await wrapper.get('#role-limit-lead').setValue('3')
  resolve({ ...emptyRoles(), reviewer: 'p1' })
  await settle()
  expect((wrapper.get('#role-lead').element as HTMLSelectElement).value).toBe('p2')
  expect((wrapper.get('#role-limit-lead').element as HTMLInputElement).value).toBe('3')
  expect(stale).toBe(false)
  expect(wrapper.emitted('submit')).toBeUndefined()
})

it('applies arriving team defaults to roles the user has not customised', async () => {
  let resolve!: (value: unknown) => void
  const team = new Promise(done => { resolve = done })
  const { wrapper } = await mountForm({ data: { team } })
  await wrapper.get('#role-lead').setValue('p2')
  resolve({ ...emptyRoles(), reviewer: 'p1', lead: 'manual' })
  await settle()
  expect((wrapper.get('#role-lead').element as HTMLSelectElement).value).toBe('p2')
  expect((wrapper.get('#role-reviewer').element as HTMLSelectElement).value).toBe('p1')
})

it('invalidates trial confirmation on team list responses templates and resets and isolates trials', async () => {
  const customTemplates = [
    {
      id: 't1',
      name: '模板一',
      roles: { lead: 'p2', researcher: '', engineer: 'manual', reviewer: '', analyst: '' },
      role_limits: { lead: 2 },
    },
  ]
  const { wrapper, data } = await mountForm({
    data: {
      team: { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' },
      teams: customTemplates,
    },
  })
  const rowAt = (index: number) => wrapper.findAll('.role-field')[index]
  const tests = () =>
    vi.mocked(command).mock.calls.filter(
      (call) => call[0] === 'team' && call[1] === 'test',
    )

  await buttonIn(rowAt(0), '真实试调').trigger('click')
  expect(must(rowAt(0), '.test-confirm').text()).toContain('版本 p1')
  await must(wrapper, '#team-template').setValue('t1')
  await buttonIn(wrapper, '复制到本次运行').trigger('click')
  await settle()
  expect(wrapper.find('.test-confirm').exists()).toBe(false)
  expect(tests()).toHaveLength(0)
  expect((must(wrapper, '#role-lead').element as HTMLSelectElement).value).toBe('p2')
  await buttonIn(rowAt(0), '真实试调').trigger('click')
  expect(must(rowAt(0), '.test-confirm').text()).toContain('版本 p2')
  await buttonIn(rowAt(0), '确认试调').trigger('click')
  await settle()
  expect(tests()).toHaveLength(1)
  expect(tests()[0][2]).toEqual({ profile_id: 'p2' })

  await buttonIn(rowAt(0), '真实试调').trigger('click')
  await buttonIn(wrapper, '恢复团队默认').trigger('click')
  await settle()
  expect(wrapper.find('.test-confirm').exists()).toBe(false)
  expect(tests()).toHaveLength(1)
  expect((must(wrapper, '#role-lead').element as HTMLSelectElement).value).toBe('p1')

  await buttonIn(rowAt(0), '真实试调').trigger('click')
  await wrapper.get('button[aria-label="恢复负责人默认"]').trigger('click')
  await settle()
  expect(wrapper.find('.test-confirm').exists()).toBe(false)
  expect(tests()).toHaveLength(1)

  await buttonIn(rowAt(0), '真实试调').trigger('click')
  await must(wrapper, '#role-lead').setValue('p2')
  await settle()
  expect(wrapper.find('.test-confirm').exists()).toBe(false)
  await must(wrapper, '#role-lead').setValue('p1')
  await settle()
  expect(wrapper.find('.test-confirm').exists()).toBe(false)
  expect(tests()).toHaveLength(1)
  await buttonIn(rowAt(0), '真实试调').trigger('click')
  await buttonIn(rowAt(0), '确认试调').trigger('click')
  await settle()
  expect(tests()).toHaveLength(2)
  expect(tests()[1][2]).toEqual({ profile_id: 'p1' })

  let resolveTeam: (value: unknown) => void = () => {}
  const pendingTeam = new Promise((resolve) => {
    resolveTeam = resolve
  })
  const listed = await mountForm({
    initial: designInitial({
      roles: { lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' },
    }),
    data: {
      team: pendingTeam,
      teams: customTemplates,
    },
  })
  const listedTests = () =>
    vi.mocked(command).mock.calls.filter(
      (call) => call[0] === 'team' && call[1] === 'test',
    )
  await buttonIn(listed.wrapper.findAll('.role-field')[0], '真实试调').trigger('click')
  expect(listed.wrapper.find('.test-confirm').exists()).toBe(true)
  resolveTeam({ lead: 'p1', researcher: '', engineer: '', reviewer: '', analyst: '' })
  await settle()
  expect(listed.wrapper.find('.test-confirm').exists()).toBe(false)
  expect(listedTests()).toHaveLength(0)

  const duplicated = await mountForm({
    data: {
      team: { lead: 'p1', researcher: 'p1', engineer: '', reviewer: '', analyst: '' },
      teams: customTemplates,
    },
  })
  let duplicateCalls = 0
  const duplicateResolvers: Array<(value: unknown) => void> = []
  vi.mocked(command).mockImplementation(async (resource: string, action: string) => {
    if (resource === 'team' && action === 'test') {
      duplicateCalls += 1
      return new Promise((resolve) => {
        duplicateResolvers.push(resolve)
      }) as never
    }
    return { ok: true } as never
  })
  const teamChild = duplicated.wrapper.findComponent(TeamSection)
  teamChild.vm.$emit('check-profile', { role: 'lead', profile_id: 'p1', kind: 'test' })
  await nextTick()
  teamChild.vm.$emit('check-profile', { role: 'researcher', profile_id: 'p1', kind: 'test' })
  await settle()
  expect(duplicateCalls).toBe(1)
  duplicateResolvers[0]?.({ ok: true, ready: true, reason: 'TEST_PASSED' })
  await settle()

  const isolated = await mountForm({
    data: {
      team: { lead: 'p1', researcher: 'p1', engineer: '', reviewer: '', analyst: '' },
      teams: customTemplates,
    },
  })
  const pending: Record<string, (value: unknown) => void> = {}
  vi.mocked(command).mockImplementation(async (resource: string, action: string, payload: unknown) => {
    if (resource === 'team' && action === 'test') {
      const profileId = (payload as { profile_id: string }).profile_id
      return new Promise((resolve) => {
        pending[profileId] = resolve
      }) as never
    }
    return { ok: true } as never
  })
  const isoRow = (index: number) => isolated.wrapper.findAll('.role-field')[index]
  await buttonIn(isoRow(0), '真实试调').trigger('click')
  await buttonIn(isoRow(0), '确认试调').trigger('click')
  await settle()
  expect(isoRow(0).text()).toContain('真实试调中')
  expect(buttonIn(isoRow(0), '真实试调').attributes('disabled')).toBeDefined()
  expect(buttonIn(isoRow(1), '真实试调').attributes('disabled')).toBeDefined()
  await must(isolated.wrapper, '#role-lead').setValue('p2')
  await settle()
  await buttonIn(isoRow(0), '真实试调').trigger('click')
  await buttonIn(isoRow(0), '确认试调').trigger('click')
  await settle()
  expect(pending.p2).toBeDefined()
  pending.p2({ ok: true, ready: true, reason: 'TEST_PASSED' })
  await settle()
  expect(isoRow(0).text()).toContain('真实试调通过')
  pending.p1({ ok: true, ready: false, reason: 'TEST_FAILED' })
  await settle()
  expect(isoRow(0).text()).toContain('真实试调通过')
  expect(isoRow(0).text()).not.toContain('真实试调未通过')
})


it('edits and clears hypothesis before confirming without inheriting approval', async () => {
  const original = '  原始假设 😀\n保留空白 '
  const autoRoles = { ...emptyRoles(), lead: 'p1' }
  const { wrapper } = await mountForm({
    initial: designInitial({ hypothesis: original, roles: autoRoles }, { name: '假设编辑' }),
    source: 'template',
  })
  const field = must(wrapper, 'textarea[aria-label="研究假设"]')
  expect((field.element as HTMLTextAreaElement).value).toBe(original)
  expect(field.attributes('maxlength')).toBeUndefined()
  expect(wrapper.text()).toContain('0 / 500'.replace('0', String(Array.from(original).length)))

  await wrapper.get('form').trigger('submit')
  await settle()
  expect(must(wrapper, '.start-confirm').text()).toContain(original)
  expect(must(wrapper, '.start-confirm').text()).toContain('含换行的假设只保存在本地')
  await field.setValue('修改后的假设 😀')
  await settle()
  expect(wrapper.find('.start-confirm').exists()).toBe(false)
  expect(wrapper.emitted('submit')).toBeUndefined()

  await wrapper.get('form').trigger('submit')
  await settle()
  const confirm = must(wrapper, '.start-confirm')
  expect(confirm.text()).toContain('修改后的假设 😀')
  expect(confirm.text()).not.toContain('含换行的假设只保存在本地')
  expect(confirm.text()).toContain(
    '研究假设、负责人和复盘的方向说明会提供给后续模型，请勿填写敏感信息',
  )
  await buttonIn(confirm, '确认启动').trigger('click')
  await settle()
  const submitted = wrapper.emitted('submit')?.[0]?.[0] as {
    design: { hypothesis: string }
    confirm_calls?: boolean
  }
  expect(submitted.design.hypothesis).toBe('修改后的假设 😀')
  expect(submitted.confirm_calls).toBe(true)

  const clearing = await mountForm({
    initial: designInitial({ hypothesis: original, roles: autoRoles }, { name: '清空假设' }),
    source: 'template',
  })
  await clearing.wrapper.get('form').trigger('submit')
  await settle()
  expect(clearing.wrapper.find('.start-confirm').exists()).toBe(true)
  await must(clearing.wrapper, 'textarea[aria-label="研究假设"]').setValue('')
  await settle()
  expect(clearing.wrapper.find('.start-confirm').exists()).toBe(false)
  await clearing.wrapper.get('form').trigger('submit')
  await settle()
  expect(must(clearing.wrapper, '.start-confirm').text()).toContain('未填写研究假设')
  await buttonIn(must(clearing.wrapper, '.start-confirm'), '确认启动').trigger('click')
  await settle()
  expect(
    (clearing.wrapper.emitted('submit')?.[0]?.[0] as { design: { hypothesis: string } }).design.hypothesis,
  ).toBe('')

  const exact = '😀'.repeat(500)
  const boundary = await mountForm({
    initial: designInitial({ hypothesis: original, roles: autoRoles }, { name: '边界假设' }),
    source: 'template',
  })
  await must(boundary.wrapper, 'textarea[aria-label="研究假设"]').setValue(exact)
  await settle()
  expect(boundary.wrapper.text()).toContain('500 / 500')
  await boundary.wrapper.get('form').trigger('submit')
  await settle()
  await buttonIn(must(boundary.wrapper, '.start-confirm'), '确认启动').trigger('click')
  await settle()
  expect(
    (boundary.wrapper.emitted('submit')?.[0]?.[0] as { design: { hypothesis: string } }).design.hypothesis,
  ).toBe(exact)

  const tooLong = await mountForm({
    initial: designInitial({ hypothesis: original, roles: autoRoles }, { name: '超限假设' }),
    source: 'template',
  })
  await must(tooLong.wrapper, 'textarea[aria-label="研究假设"]').setValue('😀'.repeat(501))
  await settle()
  expect(tooLong.wrapper.text()).toContain('501 / 500')
  await tooLong.wrapper.get('form').trigger('submit')
  await settle()
  expect(tooLong.wrapper.find('.start-confirm').exists()).toBe(false)
  expect(tooLong.wrapper.emitted('submit')).toBeUndefined()
  expect(tooLong.wrapper.text()).toContain('研究假设不能超过 500 个字符')
})

it('keeps hypothesis across team templates resets trials and default refresh', async () => {
  const hypothesis = '保留的方向假设 δ'
  const { wrapper } = await mountForm({
    initial: designInitial(
      { hypothesis, roles: { ...emptyRoles(), lead: 'p1' } },
      { name: '团队变更' },
    ),
    source: 'template',
  })
  const field = () => must(wrapper, 'textarea[aria-label="研究假设"]')
  expect((field().element as HTMLTextAreaElement).value).toBe(hypothesis)
  await must(wrapper, '#team-template').setValue('t1')
  await buttonIn(wrapper, '复制到本次运行').trigger('click')
  await settle()
  expect((field().element as HTMLTextAreaElement).value).toBe(hypothesis)
  await buttonIn(wrapper, '恢复团队默认').trigger('click')
  await settle()
  expect((field().element as HTMLTextAreaElement).value).toBe(hypothesis)
  await wrapper.get('button[aria-label="恢复负责人默认"]').trigger('click')
  await settle()
  expect((field().element as HTMLTextAreaElement).value).toBe(hypothesis)

  vi.mocked(command).mockImplementation(async (resource: string, action: string) => {
    if (resource === 'team' && action === 'test') {
      return { ok: true, ready: true, reason: 'TEST_PASSED' } as never
    }
    return { ok: true } as never
  })
  const researcherRow = wrapper.findAll('.role-field')[1]
  await buttonIn(researcherRow, '真实试调').trigger('click')
  await buttonIn(researcherRow, '确认试调').trigger('click')
  await settle()
  expect(researcherRow.text()).toContain('真实试调通过')
  expect((field().element as HTMLTextAreaElement).value).toBe(hypothesis)

  await wrapper.get('form').trigger('submit')
  await settle()
  const confirm = must(wrapper, '.start-confirm')
  expect(confirm.text()).toContain(hypothesis)
  await buttonIn(confirm, '确认启动').trigger('click')
  await settle()
  expect(
    (
      wrapper.emitted('submit')?.[0]?.[0] as {
        design: { hypothesis: string; roles: Record<string, string> }
      }
    ).design.hypothesis,
  ).toBe(hypothesis)
})

it('explains local-only Unicode line separators before approving a model run', async () => {
  const { wrapper } = await mountForm({
    initial: designInitial({ roles: { ...emptyRoles(), lead: 'p1' } }, { name: '分隔符' }),
    source: 'clone',
  })
  const field = must(wrapper, 'textarea[aria-label="研究假设"]')
  for (const separator of ['\u2028', '\u2029', '\u0085', '\v', '\f', '\x1c', '\x1d', '\x1e', '\r', '\n']) {
    await field.setValue('短期' + separator.charCodeAt(0) + separator + '长期')
    await settle()
    expect(wrapper.find('.start-confirm').exists()).toBe(false)
    await wrapper.get('form').trigger('submit')
    await settle()
    expect(must(wrapper, '.start-confirm').text()).toContain('含换行的假设只保存在本地')
    expect(wrapper.emitted('submit')).toBeUndefined()
  }
  await field.setValue('短期与长期')
  await wrapper.get('form').trigger('submit')
  await settle()
  expect(must(wrapper, '.start-confirm').text()).not.toContain('含换行的假设只保存在本地')
  wrapper.unmount()
})

it('invalidates all check results and pending confirmations at a catalog refresh', async () => {
  const { wrapper, data } = await mountForm()
  const row = wrapper.findAll('.role-field')[1]
  vi.mocked(command).mockImplementation(async (_,kind) =>
    ({ok:true,ready:true,reason: {check:'CONFIGURED',probe:'READY',test:'TEST_PASSED'}[kind]}) as never,
  )
  await buttonIn(row, '静态检查').trigger('click')
  await settle()
  await buttonIn(row, '连接检查').trigger('click')
  await settle()
  await buttonIn(row, '真实试调').trigger('click')
  await buttonIn(row, '确认试调').trigger('click')
  await settle()
  expect(row.findAll('.profile-status')).toHaveLength(3)
  expect(row.text()).toContain('静态检查通过')
  expect(row.text()).toContain('连接检查通过')
  expect(row.text()).toContain('真实试调通过')
  expect(row.text()).toContain('未实际连接')
  await buttonIn(row, '真实试调').trigger('click')
  await wrapper.get('form').trigger('submit')
  expect(wrapper.find('.start-confirm').exists()).toBe(true)
  data.channels = [{ ...channels[0], revision: 'updated' }]
  await buttonIn(wrapper, '刷新模型配置').trigger('click')
  await settle()
  expect(wrapper.emitted('refresh-profiles')).toHaveLength(1)
  expect(wrapper.find('.test-confirm').exists()).toBe(false)
  expect(wrapper.find('.start-confirm').exists()).toBe(false)
  expect(row.find('.profile-status').exists()).toBe(false)
  expect(row.text()).toContain('通道版本已变化')
  expect((wrapper.get('#role-researcher').element as HTMLSelectElement).value).toBe('p1')
  expect(command).toHaveBeenCalledTimes(3)
  expect(wrapper.emitted('submit')).toBeUndefined()
})

it('drops late outcomes after a failed refresh and keeps in-flight trials mutually exclusive', async () => {
  const {wrapper, data} = await mountForm()
  const row = wrapper.findAll('.role-field')[1]
  let release!: (value: unknown) => void
  const pending = new Promise(resolve => { release = resolve })
  vi.mocked(command).mockReturnValueOnce(pending as never)
  await buttonIn(row, '真实试调').trigger('click')
  await buttonIn(row, '确认试调').trigger('click')
  data.channels = new Error('目录读取失败')
  await buttonIn(wrapper, '刷新模型配置').trigger('click')
  await settle()
  expect(wrapper.text()).toContain('目录读取失败')
  expect(buttonIn(row, '真实试调').attributes('disabled')).toBeDefined()
  release({ok:true,ready:true,reason:'TEST_PASSED'})
  await settle()
  expect(row.find('.profile-status').exists()).toBe(false)
  expect(command).toHaveBeenCalledTimes(1)
  data.channels = []
  await buttonIn(wrapper, '重试读取渠道').trigger('click')
  await settle()
  expect(wrapper.find('.channel-error').exists()).toBe(false)
  expect(row.text()).toContain('通道未登记')
  expect(command).toHaveBeenCalledTimes(1)
})

it('requires a verifiable profile before authorizing a saved assignment and retains manual mode', async () => {
  const {wrapper} = await mountForm()
  await wrapper.get('form').trigger('submit')
  expect(wrapper.find('.start-confirm').exists()).toBe(true)
  await wrapper.setProps({profiles:null} as never)
  await settle()
  expect(wrapper.find('.start-confirm').exists()).toBe(false)
  await wrapper.get('form').trigger('submit')
  expect(wrapper.text()).toContain('请刷新模型配置')
  expect(wrapper.emitted('submit')).toBeUndefined()
  expect(wrapper.find('.start-confirm').exists()).toBe(false)
  await wrapper.get('#role-researcher').setValue('manual')
  await wrapper.get('form').trigger('submit')
  expect(wrapper.emitted('submit')).toHaveLength(1)
  expect(wrapper.emitted('submit')![0][0]).not.toHaveProperty('confirm_calls')
})

it('keeps only the latest result for each action and drops old success when the target is invalid', async () => {
  const {wrapper} = await mountForm()
  const row = wrapper.findAll('.role-field')[1]
  vi.mocked(command)
    .mockResolvedValueOnce({ok:true,ready:true,reason:'READY'} as never)
    .mockRejectedValueOnce(new Error('连接中断'))
    .mockResolvedValueOnce({ok:true,ready:false,reason:'CHANNEL_REVISION_STALE'} as never)
  await buttonIn(row, '连接检查').trigger('click')
  await settle()
  expect(row.text()).toContain('连接检查通过')
  await buttonIn(row, '连接检查').trigger('click')
  await settle()
  expect(row.text()).toContain('连接中断')
  expect(row.text()).not.toContain('连接检查通过')
  await buttonIn(row, '静态检查').trigger('click')
  await settle()
  expect(row.findAll('.profile-status')).toHaveLength(1)
  expect(row.text()).toContain('通道版本已变化')
  await wrapper.setProps({profiles:[...profiles]} as never)
  expect(row.find('.profile-status').exists()).toBe(false)
})


it('distinguishes same-name role targets and templates through confirmation and submission', async () => {
  const other = {...profiles[0],id:'p4',effort:'low'}
  const highTeam = {...teamTemplates[0],roles:{...emptyRoles(),lead:'p1'}}
  const lowTeam = {...highTeam,id:'t2',roles:{...emptyRoles(),lead:'p4'}}
  const { wrapper } = await mountForm({
    profiles:[...profiles, other], data:{teams:[highTeam,lowTeam]},
  })
  const high=wrapper.get('#role-lead option[value="p1"]').text()
  const low=wrapper.get('#role-lead option[value="p4"]').text()
  expect(low).not.toEqual(high)
  for (const part of ['模型一', 'CODEX', 'gpt-5', '强度 low', '版本 p4']) expect(low).toContain(part)
  expect(high).toContain('强度 high')
  expect(wrapper.get('#role-lead option[value="p3"]').text()).toContain('人工交接')
  const templates=wrapper.get('#team-template')
  expect(templates.findAll('option').slice(1).map(option => option.text())).toEqual([
    '模板一 · 版本 t1', '模板一 · 版本 t2',
  ])
  await templates.setValue('t2')
  const preview=wrapper.get('.team-template-preview').text()
  for (const part of ['模型一','CODEX','gpt-5','强度 low','版本 p4']) expect(preview).toContain(part)
  await buttonIn(wrapper, '复制到本次运行').trigger('click')
  expect(wrapper.get('.team-template-applied').text()).toContain('版本 t2')
  await wrapper.get('form').trigger('submit')
  const panel=must(wrapper, '.start-confirm')
  expect(panel.text()).toContain('强度 low')
  expect(panel.text()).toContain('版本 p4')
  await buttonIn(panel, '确认启动').trigger('click')
  expect(wrapper.emitted('submit')?.[0]?.[0]).toMatchObject({
    design:{roles:{lead:'p4'}},confirm_calls:true,
  })
})

it('distinguishes saved manual versions without exposing hidden model values', async () => {
  const { wrapper } = await mountForm({
    initial:{...defaultConfig(), params:{plugin:'slope'},name:'legacy'},
    profiles:[profiles[2],{...profiles[2],id:'p5',model:'internal-placeholder'}],
  })
  const manual=wrapper.get('select[aria-label="交接配置"]')
  expect(manual.findAll('option').slice(1).map(o=>o.text())).toEqual([
    '手动 · 人工 · 版本 p3','手动 · 人工 · 版本 p5',
  ])
  await manual.setValue('p5')
  await wrapper.get('form').trigger('submit')
  expect(wrapper.emitted('submit')?.[0]?.[0]).toMatchObject({profile_id:'p5'})
})


it('invalidates a shared model for all roles without locking the manual form', async () => {
  const {wrapper,data} = await mountForm()
  const [lead,researcher] = wrapper.findAll('.role-field')
  await wrapper.get('#role-lead').setValue('p1')
  const api=vi.mocked(command)
  api.mockResolvedValueOnce({ready:true,reason:'TEST_PASSED'})
  await buttonIn(lead,'真实试调').trigger('click')
  await buttonIn(lead,'确认试调').trigger('click')
  await settle()
  expect(lead.text()).toContain('真实试调通过')
  await buttonIn(lead,'真实试调').trigger('click')
  await wrapper.get('form').trigger('submit')
  expect(wrapper.find('.start-confirm').exists()).toBe(true)
  api.mockResolvedValueOnce({ready:false,reason:'CHANNEL_EFFORT_UNAVAILABLE'})
  await buttonIn(researcher,'静态检查').trigger('click')
  await settle()
  expect(lead.text()).not.toContain('真实试调通过')
  expect(researcher.text()).toContain('强度不在模型支持列表中')
  expect(wrapper.find('.test-confirm').exists()).toBe(false)
  expect(wrapper.find('.start-confirm').exists()).toBe(false)

  let release!: (catalog: unknown) => void
  data.channels = new Promise(resolve => { release = resolve })
  await buttonIn(wrapper,'刷新模型配置').trigger('click')
  await settle()
  expect(buttonIn(researcher,'真实试调').attributes('disabled')).toBeDefined()
  expect(wrapper.get('#role-lead').attributes('disabled')).toBeUndefined()
  await wrapper.get('#role-lead').setValue('manual')
  await wrapper.get('form').trigger('submit')
  expect(wrapper.find('.start-confirm').exists()).toBe(false)
  release([{...channels[0],revision:'v2'}])
  await settle()
  expect(buttonIn(researcher,'真实试调').attributes('disabled')).toBeDefined()
  await wrapper.get('form').trigger('submit')
  expect(wrapper.find('.start-confirm').exists()).toBe(false)
  expect(wrapper.text()).toContain('通道版本已变化')
  expect(api).toHaveBeenCalledTimes(2)
  await wrapper.get('#role-researcher').setValue('manual')
  await wrapper.get('form').trigger('submit')
  expect(wrapper.emitted('submit')).toHaveLength(1)
  expect(wrapper.emitted('submit')![0][0]).not.toHaveProperty('confirm_calls')
})

it('discards a late positive result after another role found the same profile stale', async () => {
  const {wrapper,data}=await mountForm()
  const [lead,researcher] = wrapper.findAll('.role-field')
  await wrapper.get('#role-lead').setValue('p1')
  let release!:(value:unknown)=>void
  vi.mocked(command).mockImplementationOnce(()=>new Promise(resolve=>{release=resolve}))
    .mockResolvedValueOnce({ready:false,reason:'CHANNEL_UNKNOWN'})
  await buttonIn(lead,'连接检查').trigger('click')
  await buttonIn(researcher,'静态检查').trigger('click')
  await settle()
  release({ready:true,reason:'READY'})
  await settle()
  expect(lead.text()).not.toContain('连接检查通过')
  expect(researcher.text()).toContain('未找到对应的模型通道')
  data.channels=new Error('请重新读取登记')
  await buttonIn(wrapper,'刷新模型配置').trigger('click')
  await settle()
  expect(buttonIn(lead,'真实试调').attributes('disabled')).toBeDefined()
  expect(command).toHaveBeenCalledTimes(2)
})
