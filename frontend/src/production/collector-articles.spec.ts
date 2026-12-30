import { describe, expect, it } from 'vitest'
import { articles } from '../studio/articles'
import { searchTopics } from '../studio/navigation'
import type { GuideTopic } from '../studio/guide'

function articleText(topic: GuideTopic, locale: 0 | 1): string {
  const article = articles[topic]
  return [
    article.title[locale],
    article.keywords,
    article.intro[locale],
    ...article.steps.map(step => step[locale]),
    article.example[locale],
    article.fix[locale],
  ].join(' ')
}

describe('collector articles', () => {
  it('documents the collector workflow in both languages', () => {
    const zh = articleText('produce', 0)
    const en = articleText('produce', 1)
    for (const phrase of [
      '采集脚本', '采集方案', 'production/collectors', 'collect.py',
      '.venv/bin/python -I -m factorlab collect', '--project', 'current.json',
      '研究发布', '沙箱', '联网', '依赖', '审阅', '上次', '完整性', '转存',
    ]) expect(zh, 'zh missing ' + phrase).toContain(phrase)
    for (const phrase of [
      'collector', 'production/collectors', 'collect.py',
      '.venv/bin/python -I -m factorlab collect', '--project', 'current.json',
      'research release', 'sandbox', 'network', 'dependencies', 'review',
      'last valid', 'integrity', 'transfer',
    ]) expect(en.toLowerCase(), 'en missing ' + phrase).toContain(phrase.toLowerCase())

    for (const locale of [0, 1] as const) {
      const text = articleText('produce', locale)
      expect(text).toContain('production/collectors/<source_id>/collect.py')
      expect(text).toContain('.venv/bin/python -I -m factorlab collect <source_id>')
      expect(text).toContain('--project DIR')
      expect(text).toContain('current.json')
      expect(text).toContain('Studio')
    }
    expect(zh).toMatch(/不会.*执行|不执行/)
    expect(zh).toContain('失败')
    expect(en.toLowerCase()).toContain('never execute')
    expect(en.toLowerCase()).toContain('failure')
    expect(searchTopics('采集脚本')).toContain('produce')
    expect(searchTopics('collector')).toContain('produce')
    expect(articles.produce.title).toEqual(['用对话制作 L1 行情', 'Author market data with chat'])
  })

  it('documents the data center collector list and detail readback in both languages', () => {
    const zh = articleText('data', 0)
    const en = articleText('data', 1)
    for (const phrase of ['采集脚本', '完整脚本', '表结构', '样本', '刷新', '转存', '旧 pin', '上次有效']) {
      expect(zh, 'zh missing ' + phrase).toContain(phrase)
    }
    for (const phrase of ['collection script', 'full script', 'schema', 'sample', 'refresh', 'transfer', 'legacy pin', 'last valid']) {
      expect(en.toLowerCase(), 'en missing ' + phrase).toContain(phrase.toLowerCase())
    }
    expect(searchTopics('采集脚本')).toContain('data')
    expect(searchTopics('collector')).toContain('data')
    expect(articles.data.related).toContain('produce')
    expect(articles.data.fix[0]).toContain('无需先选')
    expect(articles.data.fix[1]).toContain('without selecting')
  })

  it('keeps the existing production and data center article content intact', () => {
    const produceZh = articleText('produce', 0)
    const produceEn = articleText('produce', 1)
    for (const phrase of ['内置离线规则', '不调用外部模型', '保存为新版本', 'NO_CLOSE_AT_SIGNAL', '768 KiB', '4 KiB', '独立来源校验', '保留原默认选择', '自然日']) {
      expect(produceZh, 'produce zh missing ' + phrase).toContain(phrase)
    }
    for (const phrase of ['Built-in offline rules', 'no external model call', 'Save as new version', '768 KiB', 'reconstruction', 'independent source check', 'keeps the default selection', 'calendar days']) {
      expect(produceEn, 'produce en missing ' + phrase).toContain(phrase)
    }
    const dataZh = articleText('data', 0)
    const dataEn = articleText('data', 1)
    for (const phrase of ['AI 修改', '新建', 'bars', '新建数据源']) expect(dataZh).toContain(phrase)
    for (const phrase of ['AI edit', 'New source', 'bars']) expect(dataEn).toContain(phrase)
  })
})
