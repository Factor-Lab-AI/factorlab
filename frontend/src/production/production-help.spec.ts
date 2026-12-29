// @vitest-environment jsdom
import { afterEach, expect, it } from 'vitest'
import { mount, enableAutoUnmount, flushPromises } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent } from 'vue'
import WorkspaceShell from '../studio/WorkspaceShell.vue'
import GuideArticle from '../studio/GuideArticle.vue'
import { articles } from '../studio/articles'
import { closeHelp, currentTopic, normalizeTopic, openGuide, topics } from '../studio/guide'
import { searchTopics, topicLink } from '../studio/navigation'
import { setLocale } from '../studio/i18n'

enableAutoUnmount(afterEach)

it('keeps the host override in detailed troubleshooting, outside the settings page quick guide', async () => {
  const compact = mount(GuideArticle, { props: { topic: 'agents', compact: true } })
  const full = mount(GuideArticle, { props: { topic: 'agents' } })
  for (const locale of ['zh-CN', 'en'] as const) {
    setLocale(locale)
    await flushPromises()
    expect(compact.text()).toContain(locale === 'en' ? 'by default' : '默认允许')
    expect(compact.text()).not.toContain('FACTORLAB_ENABLE_MODEL_CALLS')
    expect(full.get('.guide-fix').text()).toContain('FACTORLAB_ENABLE_MODEL_CALLS=0')
  }
})

it('documents unbound sources, direct send, safe recovery and the host default in each locale', () => {
  const text = (topic: keyof typeof articles, locale: number) => {
    const a = articles[topic]
    return [a.intro, ...a.steps, a.fix].map(row => row[locale]).join(' ')
  }
  for (const word of ['从零新建', '查看范围', '未采集', 'yfinance', '重新发送', 'CHANNEL_OUTPUT_SCHEMA_INVALID']) {
    expect(text('produce', 0)).toContain(word)
  }
  for (const word of ['From scratch', 'View scope', 'Not collected', 'yfinance', 'send again', 'CHANNEL_OUTPUT_PARSE_FAILED']) {
    expect(text('produce', 1)).toContain(word)
  }
  expect(text('agents', 0)).toContain('默认允许')
  expect(text('agents', 1)).toContain('by default')
  for (const locale of [0, 1]) {
    expect(text('start', locale)).toContain('./start.sh')
    expect(text('agents', locale)).toContain('FACTORLAB_ENABLE_MODEL_CALLS=0')
    expect(text('agents', locale)).not.toContain('FACTORLAB_ENABLE_MODEL_CALLS=1')
  }
})
afterEach(() => {
  closeHelp()
  setLocale('zh-CN')
})

it('registers the production guide topic and maps the produce route to it', () => {
  expect(topics).toContain('produce')
  expect(normalizeTopic('produce')).toBe('produce')
  expect(currentTopic('/data/produce', { mode: 'new', release: 'x' })).toBe('produce')
  expect(currentTopic('/data/produce', {})).toBe('produce')
  expect(Object.hasOwn(topicLink, 'produce')).toBe(true)
  expect(currentTopic('/help', { topic: 'produce' })).toBe('produce')
})

it('provides complete bilingual documentation for the production flow', () => {
  const article = articles.produce
  expect(article).toBeDefined()
  if (!article) return
  expect(article.title).toEqual(['用对话制作 L1 行情', 'Author market data with chat'])
  expect(article.steps.length).toBeGreaterThanOrEqual(3)
  expect(article.related).toContain('data')
  expect(article.related).toContain('models')
  expect(topics).toContain('models')
  expect(searchTopics('produce')).toContain('produce')
  expect(searchTopics('L1 行情 对话')).toContain('produce')
  expect(searchTopics(article.title[0])).toContain('produce')
  expect(searchTopics(article.title[1])).toContain('produce')
  const zh = [...article.intro, ...article.steps.flat(), ...article.example, ...article.fix].join(' ')
  const en = [...article.intro, ...article.steps.flat(), ...article.example, ...article.fix].join(' ')
  expect(zh).toContain('内置离线规则')
  expect(zh).toContain('不调用外部模型')
  expect(zh).toContain('确认')
  expect(zh).toContain('768 KiB')
  expect(zh).toContain('4 KiB')
  expect(zh).toContain('重建')
  expect(zh).toContain('保存为新版本')
  expect(zh).toContain('操作记录')
  expect(en).toContain('Built-in offline rules')
  expect(en).toContain('no external model call')
  expect(zh).toContain('NO_CLOSE_AT_SIGNAL')
  expect(zh).toContain('收盘信号时点')
  expect(zh).toContain('L1 数据仍可保存')
  expect(en).toContain('close signal')
  expect(en).toContain('L1 data can still be saved')
  expect(en).toContain('768 KiB')
  expect(en).toContain('reconstruction')
  expect(en).toContain('Save as new version')
})

it.each(['produce', 'compose'] as const)('documents agent browsing and model commitment in both languages for %s', topic => {
  const steps = articles[topic].steps
  const zh = steps.map(step => step[0]).join(' ')
  const en = steps.map(step => step[1]).join(' ')
  for (const phrase of ['搜索', '左侧', '智能体', '右侧', '底部', '推理强度', '滑块', 'Esc']) expect(zh).toContain(phrase)
  for (const word of ['search', 'left', 'agent', 'right', 'bottom', 'effort', 'slider', 'Esc']) {
    expect(en.toLowerCase()).toContain(word.toLowerCase())
  }
  expect(searchTopics('搜索 智能体 模型')).toContain(topic)
})

it('updates the data center guide with the new production entries', () => {
  const data = articles.data
  const zh = [...data.intro, ...data.steps.flat(), ...data.example, ...data.fix].join(' ')
  const en = [...data.intro, ...data.steps.flat(), ...data.example, ...data.fix].join(' ')
  expect(zh).toContain('AI 修改')
  expect(zh).toContain('新建')
  expect(zh).toContain('bars')
  expect(en).toContain('AI edit')
  expect(en).toContain('+')
  expect(en).toContain('bars')
  expect(data.related).toContain('produce')
})

it('distinguishes new sources, copies, and the selection used by the current study in both guides', () => {
  for (const lang of [0, 1]) {
    const data = articles.data
    const production = articles.produce.steps.map(pair => pair[lang]).join(' ')
    expect(data.steps.map(pair => pair[lang]).join(' ')).toContain(lang ? 'New source' : '新建数据源')
    expect(data.fix[lang]).toContain(lang ? 'without selecting' : '无需先选')
    expect(production).toContain(lang ? 'independent source check' : '独立来源校验')
    expect(production).toContain(lang ? 'keeps the default selection' : '保留原默认选择')
    expect(production).toContain(lang ? 'calendar days' : '自然日')
  }
})

it('shows the production page title in the shell and keeps page help working', async () => {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/data', component: defineComponent({ template: '<div>data</div>' }) },
      { path: '/data/produce', component: defineComponent({ template: '<div data-guide-target="produce">produce</div>' }) },
      { path: '/', component: defineComponent({ template: '<div>home</div>' }) },
      { path: '/research', component: defineComponent({ template: '<div>research</div>' }) },
      { path: '/settings', component: defineComponent({ template: '<div>settings</div>' }) },
      { path: '/books', component: defineComponent({ template: '<div>books</div>' }) },
      { path: '/records', component: defineComponent({ template: '<div>records</div>' }) },
      { path: '/help', component: defineComponent({ template: '<div>help</div>' }) },
    ],
  })
  await router.push('/data/produce?mode=new&release=' + 'a'.repeat(64))
  const wrapper = mount(WorkspaceShell, {
    props: { project: 'Demo', live: true },
    slots: { default: '<RouterView/>' },
    attachTo: document.body,
    global: { plugins: [router] },
  })
  await flushPromises()
  expect(document.title).toContain('新建行情数据')
  expect(wrapper.get('strong.crumb').text()).toBe('新建行情数据')
  await wrapper.get('.page-help').trigger('click')
  await flushPromises()
  expect(wrapper.find('dialog [data-doc-article="produce"]').exists()).toBe(true)
  closeHelp()
  await router.push('/data/produce?mode=edit&release=' + 'a'.repeat(64))
  await flushPromises()
  expect(document.title).toContain('AI 修改')
  expect(wrapper.get('strong.crumb').text()).toBe('AI 修改')
  setLocale('en')
  await flushPromises()
  expect(document.title).toContain('AI edit')
  expect(wrapper.get('strong.crumb').text()).toBe('AI edit')
  openGuide('produce')
  await flushPromises()
  expect(wrapper.find('dialog [data-doc-article="produce"]').text()).toContain('Built-in offline rules')
})
