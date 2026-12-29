// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { nextTick } from 'vue'
import { enableAutoUnmount, mount } from '@vue/test-utils'
import { setLocale } from '../studio/i18n'
import CreateForm from './CreateForm.vue'
import { defaultStartForm, strategyLabel } from './lib'
import type { Plan } from './types'

enableAutoUnmount(afterEach)

const plan: Plan = {
  strategy: 'strategy/strategies/' + 'd3'.repeat(32),
  strategy_sha: 'a'.repeat(64),
  symbols: ['X', 'Y'],
  start: '2025-01-02',
  end_excl: '2025-01-30',
  fee_bps: 4,
  slippage_bps: 2,
  benchmark: 'MKT',
}
const longPlan: Plan = {
  ...plan,
  strategy: 'strategy/custom/' + 'x'.repeat(80),
  strategy_sha: 'c'.repeat(64),
}
const draftPlan: Plan = {
  ...plan,
  strategy: 'strategy/custom/v1',
  strategy_sha: 'e'.repeat(64),
}
const zhDefault = defaultStartForm([plan]).name

function nameInput(view: ReturnType<typeof mount>): HTMLInputElement {
  return view.get('input[name="name"]').element as HTMLInputElement
}

afterEach(() => {
  setLocale('zh-CN')
  localStorage.clear()
})

describe('CreateForm default account name', () => {
  it('initializes a new simulation in English with an English default name that survives locale switches', async () => {
    setLocale('en')
    const view = mount(CreateForm, { props: { plans: [plan], draft: null } })
    const initial = nameInput(view).value
    expect(initial).toContain(strategyLabel(plan.strategy))
    expect(initial).toContain('simulation')
    expect(initial).not.toContain('模拟')
    expect(initial.length).toBeLessThanOrEqual(60)
    expect(initial).not.toBe(zhDefault)
    expect(view.text()).toContain('New simulation')
    setLocale('zh-CN')
    await nextTick()
    expect(nameInput(view).value).toBe(initial)
    expect(view.text()).toContain('新建模拟盘')
    setLocale('en')
    await nextTick()
    expect(nameInput(view).value).toBe(initial)
  })

  it('preserves the original Chinese default in zh-CN and does not rewrite it after switching to English', async () => {
    setLocale('zh-CN')
    const view = mount(CreateForm, { props: { plans: [plan], draft: null } })
    expect(nameInput(view).value).toBe(zhDefault)
    expect(nameInput(view).value).toContain('模拟')
    setLocale('en')
    await nextTick()
    expect(nameInput(view).value).toBe(zhDefault)
    expect(view.text()).toContain('New simulation')
    setLocale('zh-CN')
    await nextTick()
    expect(nameInput(view).value).toBe(zhDefault)
  })

  it('uses New simulation without plans and bounds the English plan default name to 60 characters', () => {
    setLocale('en')
    const empty = mount(CreateForm, { props: { plans: [], draft: null } })
    expect(nameInput(empty).value).toBe('New simulation')
    const long = mount(CreateForm, { props: { plans: [longPlan], draft: null } })
    const expected = `${strategyLabel(longPlan.strategy).slice(0, 49)} simulation`
    expect(nameInput(long).value).toBe(expected)
    expect(nameInput(long).value.length).toBe(60)
    expect(nameInput(long).value).not.toContain('模拟')
  })

  it('preserves custom user input and copied draft names across locale switches', async () => {
    setLocale('en')
    const view = mount(CreateForm, { props: { plans: [plan], draft: null } })
    await view.get('input[name="name"]').setValue('My paper')
    await view.get('input[name="fee_bps"]').setValue('9')
    setLocale('zh-CN')
    await nextTick()
    expect(nameInput(view).value).toBe('My paper')
    expect((view.get('input[name="fee_bps"]').element as HTMLInputElement).value).toBe('9')
    setLocale('en')
    await nextTick()
    expect(nameInput(view).value).toBe('My paper')
    expect((view.get('input[name="fee_bps"]').element as HTMLInputElement).value).toBe('9')

    const copied = mount(CreateForm, {
      props: {
        plans: [plan, draftPlan],
        draft: { name: '来源盘 · 副本', mode: 'replay', initial_cash: 750, plan: draftPlan },
      },
    })
    expect(nameInput(copied).value).toBe('来源盘 · 副本')
    setLocale('zh-CN')
    await nextTick()
    expect(nameInput(copied).value).toBe('来源盘 · 副本')
  })

  it('fills the asynchronous plan default in the locale active on arrival without overwriting custom names', async () => {
    setLocale('en')
    const view = mount(CreateForm, { props: { plans: [], draft: null } })
    expect(nameInput(view).value).toBe('New simulation')
    await view.setProps({ plans: [plan] })
    await nextTick()
    const englishDefault = `${strategyLabel(plan.strategy)} simulation`
    expect(nameInput(view).value).toBe(englishDefault)
    expect(nameInput(view).value).not.toContain('模拟')
    expect(nameInput(view).value.length).toBeLessThanOrEqual(60)
    setLocale('zh-CN')
    await nextTick()
    expect(nameInput(view).value).toBe(englishDefault)

    setLocale('en')
    const custom = mount(CreateForm, { props: { plans: [], draft: null } })
    await custom.get('input[name="name"]').setValue('My custom name')
    await custom.setProps({ plans: [plan] })
    await nextTick()
    expect(nameInput(custom).value).toBe('My custom name')

    const cleared = mount(CreateForm, { props: { plans: [], draft: null } })
    await cleared.get('input[name="name"]').setValue('')
    await cleared.setProps({ plans: [plan] })
    await nextTick()
    expect(nameInput(cleared).value).toBe(englishDefault)

    setLocale('zh-CN')
    const pending = mount(CreateForm, { props: { plans: [], draft: null } })
    expect(nameInput(pending).value).toBe('新模拟盘')
    setLocale('en')
    await nextTick()
    await pending.setProps({ plans: [plan] })
    await nextTick()
    expect(nameInput(pending).value).toBe(englishDefault)

    setLocale('zh-CN')
    const zhPending = mount(CreateForm, { props: { plans: [], draft: null } })
    await zhPending.setProps({ plans: [plan] })
    await nextTick()
    expect(nameInput(zhPending).value).toBe(zhDefault)
  })
})
