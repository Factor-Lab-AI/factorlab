// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import ModelPicker from './ModelPicker.vue'

enableAutoUnmount(afterEach)

it('opens, selects an option, and closes the choice list', async () => {
  const wrapper = mount(ModelPicker, {
    attachTo: document.body,
    props: {
      modelValue: '',
      ariaLabel: '模型',
      options: [
        { value: '', label: '请选择模型' },
        { value: 'gpt-6', label: 'gpt-6' },
        { value: 'qwen', label: 'qwen' },
      ],
    },
  })
  const trigger = wrapper.get('[data-model-picker]')
  expect(trigger.attributes('aria-expanded')).toBe('false')
  await trigger.trigger('click')
  expect(trigger.attributes('aria-expanded')).toBe('true')
  const choices = wrapper.get('.model-picker-choices')
  expect(choices.attributes('hidden')).toBeUndefined()
  await wrapper.get('[data-model-choice][value="gpt-6"]').trigger('click')
  await flushPromises()
  expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['gpt-6'])
  expect(trigger.attributes('aria-expanded')).toBe('false')
  expect(choices.attributes('hidden')).toBe('')
})

it('closes an open picker when another trigger is clicked', async () => {
  const first = mount(ModelPicker, {
    attachTo: document.body,
    props: {
      modelValue: '',
      ariaLabel: '模型 A',
      options: [{ value: '', label: '空' }],
    },
  })
  const second = mount(ModelPicker, {
    attachTo: document.body,
    props: {
      modelValue: '',
      ariaLabel: '模型 B',
      options: [{ value: '', label: '空' }],
    },
  })
  await first.get('[data-model-picker]').trigger('click')
  expect(first.get('[data-model-picker]').attributes('aria-expanded')).toBe('true')
  await second.get('[data-model-picker]').trigger('click')
  expect(first.get('[data-model-picker]').attributes('aria-expanded')).toBe('false')
  expect(second.get('[data-model-picker]').attributes('aria-expanded')).toBe('true')
})

it('closes on Escape and returns focus to the trigger', async () => {
  const wrapper = mount(ModelPicker, {
    attachTo: document.body,
    props: {
      modelValue: 'gpt-6',
      ariaLabel: '模型',
      options: [{ value: 'gpt-6', label: 'gpt-6' }],
    },
  })
  const trigger = wrapper.get('[data-model-picker]').element as HTMLButtonElement
  await wrapper.get('[data-model-picker]').trigger('click')
  const focusSpy = vi.spyOn(trigger, 'focus')
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
  await flushPromises()
  expect(wrapper.get('[data-model-picker]').attributes('aria-expanded')).toBe('false')
  expect(focusSpy).toHaveBeenCalled()
})