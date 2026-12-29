// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import SuggestionChips from './SuggestionChips.vue'
import type { SuggestionItem } from './types'
import { setLocale } from '../studio/i18n'

const items: SuggestionItem[] = [
  { id: 'append', label: '追加 5 个交易日', prompt: '追加 5 个交易日', source: 'current' },
  { id: 'delay', label: '调整可知时间', prompt: '收盘后 3 分钟才可知', source: 'current' },
  { id: 'example', label: '导入示例 CSV', prompt: '按示例 CSV 生成日频行情', source: 'example' },
]

beforeEach(() => setLocale('zh-CN'))
afterEach(() => setLocale('zh-CN'))

describe('SuggestionChips', () => {
  it('renders buttons in order with label, aria-label, title, and localized group name', async () => {
    const wrapper = mount(SuggestionChips, { props: { items } })
    const group = wrapper.find('.suggestions')
    expect(group.exists()).toBe(true)
    expect(group.attributes('role')).toBe('group')
    expect(group.attributes('aria-label')).toBe('示例建议')
    const buttons = group.findAll('button.hint-btn')
    expect(buttons).toHaveLength(items.length)
    expect(buttons.map((item) => item.text())).toEqual(items.map((item) => item.label))
    expect(buttons.every((item) => item.attributes('type') === 'button')).toBe(true)
    expect(buttons.map((item) => item.attributes('aria-label'))).toEqual(items.map((item) => item.label))
    expect(buttons.map((item) => item.attributes('title'))).toEqual(items.map((item) => item.label))
    expect(wrapper.emitted('pick')).toBeUndefined()

    setLocale('en')
    await flushPromises()
    expect(wrapper.find('.suggestions').attributes('aria-label')).toBe('Example prompts')
    expect(wrapper.findAll('button.hint-btn').map((item) => item.text())).toEqual(items.map((item) => item.label))
  })

  it('emits the original item exactly once per click', async () => {
    const frozen = Object.freeze(items) as readonly SuggestionItem[]
    const wrapper = mount(SuggestionChips, { props: { items: frozen } })
    const buttons = wrapper.findAll('button.hint-btn')
    expect(buttons).toHaveLength(items.length)

    await buttons[1].trigger('click')
    expect(wrapper.emitted('pick')).toHaveLength(1)
    expect(wrapper.emitted('pick')![0]).toHaveLength(1)
    expect(wrapper.emitted('pick')![0][0]).toBe(items[1])
    expect(wrapper.emitted('pick')![0][0]).toEqual(items[1])

    await buttons[2].trigger('click')
    expect(wrapper.emitted('pick')).toHaveLength(2)
    expect(wrapper.emitted('pick')![1]).toHaveLength(1)
    expect(wrapper.emitted('pick')![1][0]).toBe(items[2])
    expect(Object.keys(wrapper.emitted()).filter((key) => key !== 'click')).toEqual(['pick'])
  })

  it('renders nothing when the list is empty', () => {
    const wrapper = mount(SuggestionChips, { props: { items: [] } })
    expect(wrapper.find('.suggestions').exists()).toBe(false)
    expect(wrapper.findAll('button')).toHaveLength(0)
    expect(wrapper.text()).toBe('')
    expect(wrapper.emitted('pick')).toBeUndefined()
  })

  it('reflects the disabled prop and updates when props change', async () => {
    const wrapper = mount(SuggestionChips, { props: { items, disabled: true } })
    const buttons = wrapper.findAll('button.hint-btn')
    expect(buttons).toHaveLength(3)
    expect(buttons.every((item) => item.attributes('disabled') !== undefined)).toBe(true)
    expect(buttons.every((item) => (item.element as HTMLButtonElement).disabled)).toBe(true)
    expect(wrapper.emitted('pick')).toBeUndefined()

    await wrapper.setProps({ disabled: false })
    expect(wrapper.findAll('button.hint-btn')).toHaveLength(3)
    expect(wrapper.findAll('button.hint-btn').every((item) => item.attributes('disabled') === undefined)).toBe(true)

    await wrapper.setProps({ disabled: undefined })
    expect(wrapper.findAll('button.hint-btn').every((item) => item.attributes('disabled') === undefined)).toBe(true)
  })

  it('replaces buttons when the items prop changes', async () => {
    const wrapper = mount(SuggestionChips, { props: { items } })
    const next: SuggestionItem[] = [
      { id: 'rebuild', label: '重新生成产物', prompt: '重建当前版本', source: 'current' },
      { id: 'csv', label: '上传 CSV', prompt: '使用本机 CSV', source: 'csv' },
    ]
    await wrapper.setProps({ items: next })
    const buttons = wrapper.findAll('button.hint-btn')
    expect(buttons.map((item) => item.text())).toEqual(['重新生成产物', '上传 CSV'])
    expect(wrapper.text()).not.toContain('追加 5 个交易日')
    expect(buttons).toHaveLength(2)
    await buttons[0].trigger('click')
    expect(wrapper.emitted('pick')).toHaveLength(1)
    expect(wrapper.emitted('pick')![0][0]).toBe(next[0])

    await wrapper.setProps({ items: [] })
    expect(wrapper.find('.suggestions').exists()).toBe(false)
  })

  it('keeps special characters and HTML in labels as plain text', () => {
    const label = '<img src=x onerror=alert(1)> & "quotes" \'single\''
    const odd: SuggestionItem[] = [
      { id: 'odd', label, prompt: '<b>prompt</b>', source: 'sample' },
    ]
    const wrapper = mount(SuggestionChips, { props: { items: odd } })
    const button = wrapper.find('button.hint-btn')
    expect(button.exists()).toBe(true)
    expect(button.text()).toBe(label)
    expect(button.attributes('aria-label')).toBe(label)
    expect(button.attributes('title')).toBe(label)
    expect(wrapper.find('img').exists()).toBe(false)
    expect(button.html()).toContain('&lt;img')
    expect(wrapper.emitted('pick')).toBeUndefined()
  })

  it('emits only on click, not on mount or locale switch', async () => {
    const wrapper = mount(SuggestionChips, { props: { items } })
    setLocale('en')
    await flushPromises()
    expect(wrapper.emitted('pick')).toBeUndefined()
    const buttons = wrapper.findAll('button.hint-btn')
    expect(buttons).toHaveLength(items.length)
    await buttons[0].trigger('click')
    expect(wrapper.emitted('pick')).toHaveLength(1)
    expect(wrapper.emitted('pick')![0][0]).toEqual(items[0])
  })
})
