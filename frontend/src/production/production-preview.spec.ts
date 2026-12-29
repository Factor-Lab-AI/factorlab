// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import type { VueWrapper } from '@vue/test-utils'
import ProductionPreview from './ProductionPreview.vue'
import type { Preview, PreviewTab } from './types'
import { setLocale } from '../studio/i18n'

function makePreview(overrides: Partial<Preview> = {}): Preview {
  return {
    draft_id: 'draft-a',
    digest: 'a'.repeat(64),
    name: 'l1_synthetic_daily',
    version: 'v2',
    release_sha256: 'b'.repeat(64),
    parent: 'c'.repeat(64),
    days: 65,
    symbols: 4,
    rows: 260,
    previous: { days: 60, symbols: 4, rows: 240 },
    sample: [
      { sid: 'SYN.A', bar_end: '2025-04-07T16:00:00Z', close: 12.5, volume: null },
      { sid: 'SYN.B', bar_end: '2025-04-07T16:00:00Z', close: 8.25, volume: 100, note: 'extra' },
    ],
    script: 'def build():\n    return "new"\n',
    previous_script: 'def build():\n    return "old"\n',
    module: 'l1_synthetic_daily',
    files: [
      { name: 'artifact.sqlite', sha256: 'd'.repeat(64), bytes: 4096 },
      { name: 'manifest.json', sha256: 'e'.repeat(64), bytes: 512 },
    ],
    checks: ['daily', 'events', 'manifest', 'window', 'script'],
    source: 'sample',
    ...overrides,
  }
}

function mountPreview(overrides: Partial<Preview> = {}, initialTab?: PreviewTab) {
  return mount(ProductionPreview, {
    props: { preview: makePreview(overrides), initialTab: initialTab ?? 'rows' },
  })
}

function metric(view: VueWrapper, label: string) {
  return view.findAll('.metric').find((item) => item.find('dt').text() === label)
}

async function clickTab(view: VueWrapper, text: string) {
  const tabs = view.findAll('button.review-tab')
  const target = tabs.find((item) => item.text() === text)
  expect(target, `tab button "${text}"`).toBeTruthy()
  await target!.trigger('click')
}

beforeEach(() => setLocale('zh-CN'))
afterEach(() => setLocale('zh-CN'))

describe('ProductionPreview', () => {
  it('renders name, version, real metrics with before/after changes, quality status, and tabs', () => {
    const view = mountPreview()
    expect(view.classes()).toContain('production-preview')

    const heading = view.find('h3')
    expect(heading.exists()).toBe(true)
    expect(heading.text()).toContain('l1_synthetic_daily')
    expect(heading.find('small').text()).toBe('v2')

    const status = view.find('.preview-status')
    expect(status.exists()).toBe(true)
    expect(status.text()).toContain('校验通过')
    expect(status.classes().some((name) => name === 'pass' || name === 'positive')).toBe(true)
    expect(status.classes()).not.toContain('negative')

    const metrics = view.findAll('.metric')
    expect(metrics).toHaveLength(3)
    expect(metrics.map((item) => item.find('dt').text())).toEqual(['交易日', '标的', '行情行数'])
    expect(metrics.map((item) => item.find('strong').text())).toEqual(['65', '4', '260'])

    const days = metric(view, '交易日')!
    expect(days.exists()).toBe(true)
    expect(days.find('del').text()).toBe('60')
    expect(days.find('strong').text()).toBe('65')
    expect(days.html().indexOf('<del')).toBeLessThan(days.html().indexOf('<strong'))
    expect(days.text()).toContain('变更前')
    expect(days.text()).toContain('变更后')

    const symbols = metric(view, '标的')!
    expect(symbols.find('del').exists()).toBe(false)
    expect(symbols.find('strong').text()).toBe('4')

    const rows = metric(view, '行情行数')!
    expect(rows.find('del').text()).toBe('240')
    expect(rows.find('strong').text()).toBe('260')

    const tabs = view.findAll('button.review-tab')
    expect(tabs).toHaveLength(4)
    expect(tabs.map((item) => item.text())).toEqual(['数据', '生产脚本', '产物', '校验'])
    expect(tabs.every((item) => item.attributes('type') === 'button')).toBe(true)
    expect(tabs.map((item) => item.attributes('aria-pressed'))).toEqual(['true', 'false', 'false', 'false'])
  })

  it('omits before/after when there is no previous version or when counts are unchanged', () => {
    const nullPrevious = mountPreview({ previous: null })
    expect(nullPrevious.findAll('del')).toHaveLength(0)
    expect(nullPrevious.findAll('.metric strong').map((item) => item.text())).toEqual(['65', '4', '260'])

    const samePrevious = mountPreview({ previous: { days: 65, symbols: 4, rows: 260 } })
    expect(samePrevious.findAll('del')).toHaveLength(0)

    const zeroPrevious = mountPreview({ previous: { days: 0, symbols: 0, rows: 0 } })
    expect(metric(zeroPrevious, '交易日')!.find('del').text()).toBe('0')
    expect(metric(zeroPrevious, '交易日')!.find('strong').text()).toBe('65')
    expect(metric(zeroPrevious, '标的')!.find('del').text()).toBe('0')
    expect(metric(zeroPrevious, '行情行数')!.find('del').text()).toBe('0')
  })

  it('derives quality status from all five required check codes and accepts extra passed codes', () => {
    const missing = mountPreview({ checks: ['daily', 'events', 'manifest', 'window'] })
    const failed = missing.find('.preview-status')
    expect(failed.exists()).toBe(true)
    expect(failed.text()).toContain('校验未通过')
    expect(failed.classes().some((name) => name === 'warning' || name === 'negative')).toBe(true)
    expect(failed.classes()).not.toContain('positive')
    expect(missing.text()).not.toContain('校验通过')

    const empty = mountPreview({ checks: [] })
    const emptyStatus = empty.find('.preview-status')
    expect(emptyStatus.exists()).toBe(true)
    expect(emptyStatus.text()).toContain('校验未通过')

    const withExtra = mountPreview({ checks: ['daily', 'events', 'manifest', 'window', 'script', 'custom_gate'] })
    const passed = withExtra.find('.preview-status')
    expect(passed.exists()).toBe(true)
    expect(passed.text()).toContain('校验通过')
    expect(passed.classes().some((name) => name === 'pass' || name === 'positive')).toBe(true)
    expect(passed.classes()).not.toContain('negative')
  })

  it('switches tabs on click and preserves the selected tab when the initial tab is given', async () => {
    const view = mountPreview()
    expect(view.find('table').exists()).toBe(true)

    await clickTab(view, '生产脚本')
    let tabs = view.findAll('button.review-tab')
    expect(tabs.map((item) => item.attributes('aria-pressed'))).toEqual(['false', 'true', 'false', 'false'])
    expect(view.text()).toContain('production/l1_synthetic_daily.py')
    expect(view.find('table').exists()).toBe(false)

    await clickTab(view, '产物')
    tabs = view.findAll('button.review-tab')
    expect(tabs.map((item) => item.attributes('aria-pressed'))).toEqual(['false', 'false', 'true', 'false'])
    expect(view.text()).toContain('artifact.sqlite')
    expect(view.find('.checklist').exists()).toBe(false)

    await clickTab(view, '校验')
    tabs = view.findAll('button.review-tab')
    expect(tabs.map((item) => item.attributes('aria-pressed'))).toEqual(['false', 'false', 'false', 'true'])
    expect(view.findAll('.check-item')).toHaveLength(5)

    await clickTab(view, '数据')
    tabs = view.findAll('button.review-tab')
    expect(tabs.map((item) => item.attributes('aria-pressed'))).toEqual(['true', 'false', 'false', 'false'])
    expect(view.find('table').exists()).toBe(true)

    const filesByDefault = mountPreview({}, 'files')
    expect(filesByDefault.findAll('button.review-tab').map((item) => item.attributes('aria-pressed'))).toEqual(['false', 'false', 'true', 'false'])
    expect(filesByDefault.text()).toContain('artifact.sqlite')

    const checksByDefault = mountPreview({}, 'checks')
    expect(checksByDefault.findAll('button.review-tab').map((item) => item.attributes('aria-pressed'))).toEqual(['false', 'false', 'false', 'true'])
  })

  it('renders sample rows using the union of keys in first-appearance order without fabricating rows', () => {
    const sample: Preview['sample'] = [
      { sid: 'SYN.C', close: 0, volume: '', note: null },
      { sid: 'SYN.D', close: 'n/a', extra: 'later' },
    ]
    const view = mountPreview({ sample })
    const table = view.find('table')
    expect(table.exists()).toBe(true)
    expect(table.findAll('thead th').map((item) => item.text())).toEqual(['sid', 'close', 'volume', 'note', 'extra'])
    const rows = table.findAll('tbody tr')
    expect(rows).toHaveLength(2)
    expect(rows[0].findAll('td').map((item) => item.text())).toEqual(['SYN.C', '0', '', '—', '—'])
    expect(rows[1].findAll('td').map((item) => item.text())).toEqual(['SYN.D', 'n/a', '—', '—', 'later'])
    expect(view.text()).not.toContain('SYN.A')
    expect(view.text()).toContain('60')
    expect(view.text()).toContain('260')
  })

  it('shows the empty sample state in both languages', async () => {
    const view = mountPreview({ sample: [] })
    expect(view.find('table').exists()).toBe(false)
    expect(view.text()).toContain('暂无样例行')
    setLocale('en')
    await flushPromises()
    expect(view.text()).toContain('No sample rows')
    expect(view.text()).not.toContain('暂无样例行')
  })

  it('renders the production path and a line diff with markers and line classes', () => {
    const view = mountPreview({
      module: 'l1_custom',
      previous_script: 'def build():\n    return 1\n',
      script: 'def build():\n    return 2\n    # note\n',
    }, 'code')
    expect(view.text()).toContain('production/l1_custom.py')
    const lines = view.findAll('pre .diff')
    expect(lines).toHaveLength(4)
    expect(lines.every((item) => item.classes().includes('diff'))).toBe(true)
    expect(lines.map((item) => item.classes().find((name) => ['plus', 'minus', 'same'].includes(name)))).toEqual(['same', 'minus', 'plus', 'plus'])
    expect(lines.map((item) => item.find('i').element.textContent)).toEqual([' ', '−', '+', '+'])
    expect(lines.map((item) => (item.element.textContent ?? '').slice(1))).toEqual([
      'def build():',
      '    return 1',
      '    return 2',
      '    # note',
    ])
    expect(view.find('pre').attributes('aria-label')).toBeTruthy()
  })

  it('labels the rebuilt original script read-only and never claims a user script', async () => {
    const view = mountPreview({
      previous_script: 'old = 1\n',
      script: 'new = 1\n',
    }, 'code')
    expect(view.text()).toContain('重建原版脚本（只读）')
    expect(view.text().toLowerCase()).not.toContain('user script')
    expect(view.text()).toContain('production/l1_synthetic_daily.py')
    setLocale('en')
    await flushPromises()
    expect(view.text()).toContain('Rebuilt original script (read-only)')
    expect(view.text().toLowerCase()).not.toContain('user script')
  })

  it('labels a generated script when there is no previous script and marks every line as added', () => {
    const view = mountPreview({
      previous_script: '',
      script: 'value = 1\n',
    }, 'code')
    expect(view.text()).toContain('生成脚本')
    expect(view.text()).not.toContain('重建原版脚本')
    const lines = view.findAll('pre .diff')
    expect(lines).toHaveLength(1)
    expect(lines[0].classes()).toContain('plus')
    expect(lines[0].find('i').text()).toBe('+')
    expect(lines[0].text().slice(1)).toBe('value = 1')
  })

  it('shows the no-script state in both languages', async () => {
    const view = mountPreview({ previous_script: '', script: '' }, 'code')
    expect(view.find('pre').exists()).toBe(false)
    expect(view.text()).toContain('暂无脚本')
    setLocale('en')
    await flushPromises()
    expect(view.text()).toContain('No script')
  })

  it('lists artifact files with deterministic byte counts, full sha256, and metadata', () => {
    const release = '9'.repeat(64)
    const parent = '8'.repeat(64)
    const view = mountPreview({ release_sha256: release, parent }, 'files')
    const items = view.findAll('.file-item')
    expect(items).toHaveLength(2)
    expect(items[0].text()).toContain('artifact.sqlite')
    expect(items[0].text()).toContain('4096 B')
    expect(items[0].find('.file-sha').text()).toBe('d'.repeat(64))
    expect(items[0].find('.file-sha').element.tagName).toBe('CODE')
    expect(items[1].text()).toContain('manifest.json')
    expect(items[1].text()).toContain('512 B')
    expect(items[1].find('.file-sha').text()).toBe('e'.repeat(64))
    expect(view.text()).toContain(release)
    expect(view.text()).toContain(parent)
    expect(view.find('.file-meta-line').text()).toContain('父版本')
  })

  it('hides parent metadata when empty and shows empty file state in both languages', async () => {
    const release = '7'.repeat(64)
    const withParent = mountPreview({ release_sha256: release, parent: '6'.repeat(64) }, 'files')
    expect(withParent.text()).toContain('6'.repeat(64))
    const withoutParent = mountPreview({ release_sha256: release, parent: '' }, 'files')
    expect(withoutParent.text()).toContain(release)
    const meta = withoutParent.find('.file-meta-line')
    expect(meta.exists()).toBe(true)
    expect(meta.text()).not.toContain('父版本')
    expect(meta.text()).not.toContain('Parent')

    const empty = mountPreview({ files: [], release_sha256: '', parent: '' }, 'files')
    expect(empty.findAll('.file-item')).toHaveLength(0)
    expect(empty.text()).toContain('暂无产物文件')
    expect(empty.find('.file-meta-line').exists()).toBe(false)
    setLocale('en')
    await flushPromises()
    expect(empty.text()).toContain('No artifact files')
  })

  it('lists all five check codes with localized names and statuses', () => {
    const view = mountPreview({}, 'checks')
    const items = view.findAll('.check-item')
    expect(items).toHaveLength(5)
    expect(items.map((item) => item.find('b').text())).toEqual(['日频结构', '事件与可知时间', '发布清单', '研究窗口', '生产脚本'])
    expect(items.map((item) => item.find('small').text())).toEqual(['已通过', '已通过', '已通过', '已通过', '已通过'])

    const partial = mountPreview({ checks: ['daily', 'events', 'window'] }, 'checks')
    const partialItems = partial.findAll('.check-item')
    expect(partialItems).toHaveLength(5)
    expect(partialItems.map((item) => item.find('small').text())).toEqual(['已通过', '已通过', '未通过', '已通过', '未通过'])
    expect(partialItems.map((item) => item.classes().some((name) => name === 'positive'))).toEqual([true, true, false, true, false])
    expect(partial.find('.preview-status').text()).toContain('校验未通过')

    const empty = mountPreview({ checks: [] }, 'checks')
    expect(empty.findAll('.check-item')).toHaveLength(5)
    expect(empty.findAll('.check-item').map((item) => item.find('small').text())).toEqual(['未通过', '未通过', '未通过', '未通过', '未通过'])
    expect(empty.text()).not.toContain('已通过')
  })

  it('appends unknown extra check codes as passed without hiding them', async () => {
    const view = mountPreview({ checks: ['daily', 'custom_gate', 'events', 'manifest', 'window', 'script', 'another'] }, 'checks')
    const items = view.findAll('.check-item')
    expect(items).toHaveLength(7)
    expect(items.map((item) => item.find('b').text())).toEqual(['日频结构', '事件与可知时间', '发布清单', '研究窗口', '生产脚本', 'custom_gate', 'another'])
    expect(items.map((item) => item.find('small').text())).toEqual(['已通过', '已通过', '已通过', '已通过', '已通过', '已通过', '已通过'])
    expect(view.find('.preview-status').text()).toContain('校验通过')

    const partial = mountPreview({ checks: ['daily', 'extra_only'] }, 'checks')
    const partialItems = partial.findAll('.check-item')
    expect(partialItems).toHaveLength(6)
    expect(partialItems[5].text()).toContain('extra_only')
    expect(partialItems[5].find('small').text()).toBe('已通过')
    expect(partial.find('.preview-status').text()).toContain('校验未通过')

    setLocale('en')
    await flushPromises()
    expect(view.find('.preview-status').text()).toContain('Checks passed')
    expect(view.findAll('.check-item').map((item) => item.find('b').text())).toEqual([
      'Daily schema', 'Events & availability', 'Release manifest', 'Research window', 'Production script', 'custom_gate', 'another',
    ])
    expect(view.findAll('.check-item').map((item) => item.find('small').text())).toEqual(['Passed', 'Passed', 'Passed', 'Passed', 'Passed', 'Passed', 'Passed'])
  })

  it('shows all five checks as not passed in English when checks are empty', async () => {
    const view = mountPreview({ checks: [] }, 'checks')
    setLocale('en')
    await flushPromises()
    expect(view.findAll('.check-item')).toHaveLength(5)
    expect(view.findAll('.check-item small').map((item) => item.text())).toEqual(['Not passed', 'Not passed', 'Not passed', 'Not passed', 'Not passed'])
    expect(view.text()).toContain('Checks failed')
    expect(view.text()).not.toContain('Checks passed')
  })

  it('switches all copy to English while keeping the active tab', async () => {
    const view = mountPreview({}, 'code')
    expect(view.findAll('button.review-tab').map((item) => item.attributes('aria-pressed'))).toEqual(['false', 'true', 'false', 'false'])
    setLocale('en')
    await flushPromises()
    expect(view.findAll('button.review-tab').map((item) => item.text())).toEqual(['Data', 'Production script', 'Artifacts', 'Checks'])
    expect(view.findAll('button.review-tab').map((item) => item.attributes('aria-pressed'))).toEqual(['false', 'true', 'false', 'false'])
    const text = view.text()
    expect(text).toContain('Sessions')
    expect(text).toContain('Symbols')
    expect(text).toContain('Market rows')
    expect(text).toContain('Checks passed')
    expect(text).toContain('Rebuilt original script (read-only)')
    expect(text).toContain('Before')
    expect(text).toContain('After')
    setLocale('zh-CN')
    await flushPromises()
    expect(view.findAll('button.review-tab').map((item) => item.attributes('aria-pressed'))).toEqual(['false', 'true', 'false', 'false'])
    expect(view.text()).toContain('重建原版脚本（只读）')
  })

  it('updates rendered values when the preview prop changes without resetting the tab', async () => {
    const view = mountPreview({}, 'files')
    await view.setProps({
      preview: makePreview({
        name: 'next_version',
        version: 'v3',
        days: 70,
        rows: 280,
        previous: null,
        files: [{ name: 'artifact.sqlite', sha256: '1'.repeat(64), bytes: 8192 }],
      }),
    })
    expect(view.findAll('button.review-tab').map((item) => item.attributes('aria-pressed'))).toEqual(['false', 'false', 'true', 'false'])
    expect(view.text()).toContain('8192 B')
    expect(view.text()).not.toContain('manifest.json')
    expect(view.find('h3').text()).toContain('next_version')
    expect(view.find('h3').text()).toContain('v3')
    expect(view.findAll('del')).toHaveLength(0)
  })

  it('renders every preview field as escaped text and never builds markup from it', async () => {
    const img = '<img src=x onerror=alert(1)>'
    const scriptTag = '<script>alert(2)</script>'
    const svg = '<svg onload=alert(3)>'
    const view = mountPreview({
      name: img,
      version: `<b>${img}</b>`,
      module: `<i>${img}</i>`,
      sample: [{ [img]: scriptTag, close: `<em>${img}</em>` }],
      previous_script: 'old = \'<img src=old onerror=alert(4)>\'\n',
      script: `new = '${scriptTag}'\n`,
      files: [{ name: `<u>${img}</u>`, sha256: `<b>${svg}</b>`, bytes: 1 }],
      checks: ['daily', 'events', 'manifest', 'window', 'script', svg],
    })
    expect(view.find('img').exists()).toBe(false)
    expect(view.find('script').exists()).toBe(false)
    expect(view.findAll('[onerror]')).toHaveLength(0)
    expect(view.findAll('[onload]')).toHaveLength(0)
    const heading = view.find('h3')
    expect(heading.exists()).toBe(true)
    expect(heading.text()).toContain(img)
    expect(view.find('h3 b').exists()).toBe(false)

    await clickTab(view, '生产脚本')
    expect(view.find('img').exists()).toBe(false)
    expect(view.find('script').exists()).toBe(false)
    expect(view.find('.code-heading i').exists()).toBe(false)
    expect(view.find('pre').text()).toContain(scriptTag)
    expect(view.find('pre').text()).toContain('<img src=old onerror=alert(4)>')

    await clickTab(view, '产物')
    expect(view.find('img').exists()).toBe(false)
    expect(view.find('.file-name').text()).toContain(img)
    expect(view.find('.file-sha').text()).toContain(svg)
    expect(view.findAll('[onerror]')).toHaveLength(0)

    await clickTab(view, '校验')
    expect(view.findAll('[onload]')).toHaveLength(0)
    const checkItems = view.findAll('.check-item')
    expect(checkItems).toHaveLength(6)
    expect(view.findAll('.check-item b').at(-1)!.text()).toBe(svg)
    expect(checkItems[5].text()).toContain(svg)

    await clickTab(view, '数据')
    expect(view.find('img').exists()).toBe(false)
    expect(view.find('em').exists()).toBe(false)
    expect(view.findAll('thead th').map((item) => item.text())).toEqual([img, 'close'])
    expect(view.find('tbody').text()).toContain(scriptTag)
    expect(view.html()).not.toContain('<img src=x')
  })

  it('keeps long names, field keys, cells, hashes, and script lines intact', async () => {
    const longName = 'production_' + 'n'.repeat(400)
    const longKey = 'field_' + 'k'.repeat(200)
    const longCell = 'v'.repeat(700)
    const longLine = '    x = "' + 'z'.repeat(600) + '"'
    const longSha = 'f'.repeat(128)
    const view = mountPreview({
      name: longName,
      version: 'v' + '1'.repeat(100),
      module: 'm'.repeat(180),
      sample: [{ [longKey]: longCell }],
      script: `${longLine}\n`,
      previous_script: '',
      files: [{ name: 'f' + 'a'.repeat(180) + '.bin', sha256: longSha, bytes: 123456789 }],
      checks: ['daily', 'events', 'manifest', 'window', 'script', 'c'.repeat(160)],
    })
    expect(view.find('img').exists()).toBe(false)
    expect(view.find('script').exists()).toBe(false)
    const heading = view.find('h3')
    expect(heading.exists()).toBe(true)
    expect(heading.text()).toContain(longName)
    expect(view.find('.preview-table').text()).toContain(longCell)
    expect(view.find('thead th').text()).toBe(longKey)
    await clickTab(view, '生产脚本')
    expect(view.find('.code-heading').text()).toContain('production/' + 'm'.repeat(180) + '.py')
    expect(view.find('pre').text()).toContain(longLine)
    await clickTab(view, '产物')
    expect(view.find('.file-sha').text()).toBe(longSha)
    expect(view.find('.file-item').text()).toContain('123456789 B')
    await clickTab(view, '校验')
    expect(view.findAll('.check-item b').at(-1)!.text()).toBe('c'.repeat(160))
  })

  it('never prints fabricated validation wording and never emits or invents data', async () => {
    const view = mountPreview()
    const forbidden = /模拟通过|模拟校验|mock|demo/i
    for (const tab of ['数据', '生产脚本', '产物', '校验']) {
      await clickTab(view, tab)
      expect(view.text()).not.toMatch(forbidden)
    }
    setLocale('en')
    await flushPromises()
    for (const tab of ['Data', 'Production script', 'Artifacts', 'Checks']) {
      await clickTab(view, tab)
      expect(view.text()).not.toMatch(forbidden)
    }
    expect(Object.keys(view.emitted()).filter((key) => key !== 'click')).toEqual([])
  })
})
