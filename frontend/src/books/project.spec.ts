// @vitest-environment jsdom
import { expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import CreateForm from './CreateForm.vue'
import { buildStartPayload, defaultStartForm, validateStartForm } from './lib'

const plan = {
  strategy: 'strategy/strategies/' + 'd3'.repeat(32),
  strategy_sha: 'aa'.repeat(32),
  initial_cash: 7512.5, benchmark: 'X', symbols: ['X', 'Y'],
  fee_bps: 0, slippage_bps: 3, start: '2025-03-04', end_excl: '2025-03-26',
}

it('builds a valid name for an immutable project release, retaining the complete reference', () => {
  const form = defaultStartForm([plan])
  expect(validateStartForm(form, [plan])).toEqual([])
  expect(form.name).toContain('d3d3d3')
  expect(form.initial_cash).toBe(7512.5)
  expect(buildStartPayload(form, [plan])).toMatchObject({
    initial_cash: plan.initial_cash, strategy: plan.strategy, strategy_sha: plan.strategy_sha,
  })
})

it('applies the project cash when the asynchronous plans arrive and displays no fixed currency', async () => {
  const view = mount(CreateForm, {props: {plans: [], draft: null}})
  await view.setProps({plans:[plan]})
  expect((view.get('input[name=initial_cash]').element as HTMLInputElement).value).toBe('7512.5')
  expect(view.text()).not.toContain('USD')
  expect(view.text()).not.toContain(plan.strategy)
  await view.get('form').trigger('submit')
  expect(view.emitted('submit')?.[0][0]).toMatchObject({initial_cash:7512.5,strategy:plan.strategy})
  view.unmount()
})
