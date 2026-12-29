// @vitest-environment jsdom
import { afterEach, expect, it } from 'vitest'
import { enableAutoUnmount, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import CreateForm from './CreateForm.vue'
import { setLocale } from '../studio/i18n'
import type { Plan } from './types'

enableAutoUnmount(afterEach)
afterEach(() => setLocale('zh-CN'))

const plan: Plan = {
  strategy: 'strategy/strategies/1', strategy_sha: '7'.repeat(64),
  symbols: ['A', 'B'], start: '2025-03-04', end_excl: '2025-03-22',
  fee_bps: 3, slippage_bps: 2, initial_cash: 6000, benchmark: 'A',
}

it('keeps a fee typed before the plan arrived, including a locale change, and fills untouched defaults', async () => {
  const view = mount(CreateForm, { props: { plans: [], draft: null, plansPending: true } })
  await view.get('input[name=name]').setValue('模拟 QA 02')
  await view.get('input[name=fee_bps]').setValue('4.5')
  setLocale('en')
  await view.setProps({ plans: [plan], plansPending: false })
  await nextTick()
  expect(view.get('input[name=fee_bps]').element).toHaveProperty('value', '4.5')
  expect(view.get('input[name=initial_cash]').element).toHaveProperty('value', '6000')
  expect(view.get('input[name=slippage_bps]').element).toHaveProperty('value', '2')
  await view.get('form').trigger('submit')
  expect(view.emitted('submit')).toEqual([[{
    ...plan, fee_bps: 4.5, mode: 'replay', frequency: '1d', name: '模拟 QA 02',
  }]])
})

it('preserves an explicit zero and custom dates, symbols and cash until an intentional plan change', async () => {
  const view = mount(CreateForm, { props: { plans: [], draft: null, plansPending: true } })
  const other = { ...plan, strategy: 'strategy/other/2', fee_bps: 9, slippage_bps: 6 }
  await view.get('[name=mode]').setValue('daily')
  await view.get('[name=start]').setValue('2025-03-05')
  await view.get('[name=end_excl]').setValue('2025-03-15')
  await view.get('[name=symbols]').setValue('B')
  await view.get('[name=fee_bps]').setValue('0')
  await view.get('[name=slippage_bps]').setValue('0')
  await view.get('[name=initial_cash]').setValue('3500')
  await view.setProps({ plans: [plan, other], plansPending: false })
  await view.setProps({ plans: [{ ...plan }, { ...other }] })
  await view.get('form').trigger('submit')
  expect(view.emitted('submit')?.[0][0]).toMatchObject({
    strategy: plan.strategy, mode: 'daily', initial_cash: 3500, symbols: ['B'],
    start: '2025-03-05', end_excl: '2025-03-15', fee_bps: 0, slippage_bps: 0,
  })
  await view.get('[name=plan]').setValue('1')
  await view.get('form').trigger('submit')
  expect(view.emitted('submit')?.[1][0]).toMatchObject({ ...other, mode: 'daily', initial_cash: 3500 })
})
