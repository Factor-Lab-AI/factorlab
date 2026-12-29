// @vitest-environment jsdom
import { expect, it } from 'vitest'
import { mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import TeamSection from './TeamSection.vue'
import type { DesignRoles } from './design'

const roles: DesignRoles = {
  lead: 'p1',
  researcher: 'p2',
  engineer: 'manual',
  reviewer: '',
  analyst: '',
}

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

const profiles = [
  {
    id: 'p1',
    name: '一号',
    model: 'gpt-5',
    mode: 'cli',
    provider: 'CODEX',
    effort: 'high',
    revision: 'r'.repeat(64),
  },
  {
    id: 'p2',
    name: '二号',
    model: 'gpt-5',
    mode: 'command',
    provider: 'LOCAL',
    effort: '',
  },
]

const templates = [
  {
    id: 't1',
    name: '模板一',
    roles: { lead: 'p1', researcher: '', engineer: 'manual', reviewer: '', analyst: '' },
    role_limits: { lead: 3 },
  },
  { id: 't2', name: '模板二', roles: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' }, role_limits: {} },
]

function baseProps(overrides: Record<string, unknown> = {}) {
  return {
    mode: 'explore',
    roles,
    maxCalls: 8,
    profiles,
    teamLoading: false,
    teamError: null,
    teamLoaded: true,
    roleLimits: { lead: 2 },
    channels,
    teamTemplates: templates,
    teamTemplatesLoading: false,
    teamTemplatesError: null,
    selectedTeamTemplateId: 't1',
    appliedTeamTemplateId: '',
    profileChecks: {},
    busy: false,
    ...overrides,
  }
}

function must(w: VueWrapper | DOMWrapper<Element>, selector: string) {
  const found = w.find(selector)
  expect(found.exists(), `missing selector ${selector}`).toBe(true)
  return found
}

function button(w: DOMWrapper<Element> | VueWrapper, text: string) {
  const found = w.findAll('button').find((item) => item.text().trim() === text)
  expect(found, `missing button ${text}`).toBeDefined()
  return found as DOMWrapper<Element>
}

function buttonIn(w: DOMWrapper<Element>, text: string) {
  const found = w.findAll('button').find((item) => item.text().trim() === text)
  expect(found, `missing button ${text}`).toBeDefined()
  return found as DOMWrapper<Element>
}

it('team_section_templates_profiles_limits_checks', async () => {
  const w = mount(TeamSection, {
    props: baseProps() as never,
  })
  const templateSelect = must(w, '#team-template')
  expect(templateSelect.findAll('option').map((item: DOMWrapper<Element>) => item.text())).toEqual([
    '自定义（不套用模板）',
    '模板一',
    '模板二',
  ])
  await templateSelect.setValue('t2')
  expect(w.emitted('select-team-template')?.[0]).toEqual(['t2'])
  expect(w.text()).toContain('团队模板')
  await button(w, '复制到本次运行').trigger('click')
  expect(w.emitted('copy-team-template')).toHaveLength(1)
  await button(w, '刷新团队模板').trigger('click')
  expect(w.emitted('refresh-team-templates')).toHaveLength(1)

  const rows = w.findAll('.role-field')
  expect(rows).toHaveLength(5)
  const leadRow = rows[0]
  expect(leadRow.text()).toContain('渠道 CODEX（Codex CLI）')
  expect(leadRow.text()).toContain('模型 gpt-5')
  expect(leadRow.text()).toContain('强度 high')
  expect(leadRow.text()).toContain('版本 p1')
  expect(rows[1].text()).toContain('强度 默认')
  expect(rows[1].text()).toContain('模型 gpt-5')
  expect(rows[2].text()).toContain('人工交接')

  const limit = must(w, '#role-limit-lead')
  expect((limit.element as HTMLInputElement).value).toBe('2')
  await limit.setValue('9')
  expect(w.emitted('update:roleLimits')?.[0]?.[0]).toEqual({ lead: 9 })
  await limit.setValue('')
  expect(w.emitted('update:roleLimits')?.[1]?.[0]).toEqual({ lead: '' })

  await leadRow.get('.role-reset').trigger('click')
  expect(w.emitted('reset-role')?.[0]).toEqual(['lead'])
  expect(leadRow.get('.role-reset').attributes('aria-label')).toContain('负责人')

  await buttonIn(leadRow, '静态检查').trigger('click')
  expect(w.emitted('check-profile')?.[0]?.[0]).toEqual({
    role: 'lead',
    profile_id: 'p1',
    kind: 'check',
  })
  await buttonIn(leadRow, '连接检查').trigger('click')
  expect(w.emitted('check-profile')?.[1]?.[0]).toEqual({
    role: 'lead',
    profile_id: 'p1',
    kind: 'probe',
  })
  await buttonIn(leadRow, '真实试调').trigger('click')
  expect(w.emitted('check-profile')).toHaveLength(2)
  expect(leadRow.text()).toContain('可能产生费用')
  await buttonIn(leadRow, '取消').trigger('click')
  expect(leadRow.text()).not.toContain('可能产生费用')
  await buttonIn(leadRow, '真实试调').trigger('click')
  await buttonIn(leadRow, '确认试调').trigger('click')
  expect(w.emitted('check-profile')?.[2]?.[0]).toEqual({
    role: 'lead',
    profile_id: 'p1',
    kind: 'test',
  })

  await w.setProps({
    ...baseProps(),
    roleLimits: { lead: '' },
    selectedTeamTemplateId: '',
    appliedTeamTemplateId: 't1',
    profileChecks: { 'lead:p1': { kind: 'probe', busy: false, ready: false, reason: 'TIMEOUT' } },
  } as never)
  expect(w.text()).toContain('已复制团队模板「模板一」到本次运行')
  expect(w.text()).toContain('连接检查未通过：TIMEOUT')
  expect(button(w, '复制到本次运行').attributes('disabled')).toBeDefined()

  const batch = mount(TeamSection, {
    props: baseProps({ mode: 'batch', roles: { lead: '', researcher: '', engineer: '', reviewer: '', analyst: '' } }) as never,
  })
  expect(batch.text()).toContain('不调用模型')
  expect(batch.find('.team-template-box').exists()).toBe(false)
  expect(batch.find('#role-limit-lead').exists()).toBe(false)

  const errored = mount(TeamSection, {
    props: baseProps({ teamTemplates: [], teamTemplatesError: '模板离线' }) as never,
  })
  expect(must(errored, '.team-template-error').text()).toContain('模板离线')
  await button(errored, '重试读取团队模板').trigger('click')
  expect(errored.emitted('refresh-team-templates')).toHaveLength(1)
})

it('team_section_effective_limit_hint', () => {
  const w = mount(TeamSection, { props: baseProps() as never })
  const rows = w.findAll('.role-field')
  expect(rows[0].text()).toContain('实际模型调用上限：2 次')
  expect(rows[1].text()).toContain('实际模型调用上限：8 次（跟随共享）')

  const blank = mount(TeamSection, { props: baseProps({ roleLimits: {} }) as never })
  expect(blank.findAll('.role-field')[0].text()).toContain('实际模型调用上限：8 次（跟随共享）')
})

it('binds trial confirmation to target and clears on role or list changes', async () => {
  const w = mount(TeamSection, {
    props: { ...baseProps(), confirmationEpoch: 0 } as never,
  })
  const rowAt = (index: number) => w.findAll('.role-field')[index]

  await buttonIn(rowAt(0), '真实试调').trigger('click')
  let panel = must(rowAt(0), '.test-confirm')
  expect(panel.text()).toContain('负责人')
  expect(panel.text()).toContain('渠道 CODEX（Codex CLI）')
  expect(panel.text()).toContain('模型 gpt-5')
  expect(panel.text()).toContain('强度 high')
  expect(panel.text()).toContain('版本 p1')
  expect(w.emitted('check-profile')).toBeUndefined()

  await w.setProps({
    ...baseProps(),
    roles: { ...roles, lead: 'p2' },
    appliedTeamTemplateId: 't1',
    confirmationEpoch: 0,
  } as never)
  expect(w.find('.test-confirm').exists()).toBe(false)
  expect(w.emitted('check-profile')).toBeUndefined()
  await buttonIn(rowAt(0), '真实试调').trigger('click')
  panel = must(rowAt(0), '.test-confirm')
  expect(panel.text()).toContain('渠道 LOCAL')
  expect(panel.text()).toContain('强度 默认')
  expect(panel.text()).toContain('版本 p2')
  await buttonIn(panel, '确认试调').trigger('click')
  expect(w.emitted('check-profile')).toEqual([
    [{ role: 'lead', profile_id: 'p2', kind: 'test' }],
  ])

  await w.setProps({
    ...baseProps(),
    roles: { ...roles },
    confirmationEpoch: 0,
  } as never)
  expect(w.find('.test-confirm').exists()).toBe(false)
  await buttonIn(rowAt(0), '真实试调').trigger('click')
  expect(must(rowAt(0), '.test-confirm').text()).toContain('版本 p1')
  await buttonIn(rowAt(0), '取消').trigger('click')
  expect(w.find('.test-confirm').exists()).toBe(false)
  await buttonIn(rowAt(0), '真实试调').trigger('click')
  await buttonIn(rowAt(0), '确认试调').trigger('click')
  expect(w.emitted('check-profile')).toEqual([
    [{ role: 'lead', profile_id: 'p2', kind: 'test' }],
    [{ role: 'lead', profile_id: 'p1', kind: 'test' }],
  ])

  await buttonIn(rowAt(0), '真实试调').trigger('click')
  await w.setProps({
    ...baseProps(),
    roles: { ...roles },
    confirmationEpoch: 1,
  } as never)
  expect(w.find('.test-confirm').exists()).toBe(false)

  await w.setProps({
    ...baseProps(),
    roles: { ...roles },
    confirmationEpoch: 1,
    profileChecks: { 'researcher:p1': { kind: 'test', busy: true } },
  } as never)
  expect(buttonIn(rowAt(0), '真实试调').attributes('disabled')).toBeDefined()
})
