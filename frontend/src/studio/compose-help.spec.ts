import { expect, it } from 'vitest'
import { articles, type Article } from './articles'
import { currentTopic, normalizeTopic, topics } from './guide'
import { searchPages, searchTopics, topicLink } from './navigation'

const compose = (articles as unknown as Record<string, unknown>).compose as Article | undefined
const links = topicLink as unknown as Record<string, unknown>

function zhOf(article: Article) {
  return [article.title[0], article.intro[0], ...article.steps.map(step => step[0]), article.example[0], article.fix[0]].join(' ')
}
function enOf(article: Article) {
  return [article.title[1], article.intro[1], ...article.steps.map(step => step[1]), article.example[1], article.fix[1]].join(' ')
}
function expectAll(text: string, phrases: string[]) {
  for (const phrase of phrases) expect(text).toContain(phrase)
}
function getCompose() {
  expect(compose).toBeDefined()
  if (!compose) throw new Error('compose article missing')
  return compose
}
function stepWith(phrase: string) {
  const article = getCompose()
  const step = article.steps.find(item => item[0].includes(phrase))
  expect(step, `compose step containing ${phrase}`).toBeDefined()
  if (!step) throw new Error(`compose step missing: ${phrase}`)
  return step
}

it('registers the compose topic and routes without changing existing topics', () => {
  expect(topics).toContain('compose')
  expect(topics.at(-1)).toBe('compose')
  expect(normalizeTopic('compose')).toBe('compose')
  expect(normalizeTopic('missing-topic')).toBe('start')
  expect(currentTopic('/research/compose', { layer: 'L2' })).toBe('compose')
  expect(currentTopic('/books/compose', { layer: 'L5', source: 'acc' })).toBe('compose')
  expect(currentTopic('/help', { topic: 'compose' })).toBe('compose')
  expect(currentTopic('/settings', {})).toBe('models')
  expect(currentTopic('/data/produce', { mode: 'new' })).toBe('produce')
  expect(currentTopic('/research', { id: 'run' })).toBe('handoff')
  expect(currentTopic('/research', {})).toBe('research')
  expect(currentTopic('/books', {})).toBe('books')
  expect(currentTopic('/help', { topic: 'records' })).toBe('records')
  expect(currentTopic('/help', { topic: '__proto__' })).toBe('start')
})

it('maps compose to the chat link and searchable destination entries', () => {
  expect(Object.hasOwn(topicLink, 'compose')).toBe(true)
  expect(links.compose).toBe('/research/compose?layer=L2')
  const aiPaths = searchPages('AI 新建').map(page => page.path)
  expect(aiPaths).toContain('/research/compose?layer=L2')
  expect(aiPaths).toContain('/books/compose?layer=L5')
  expect(searchPages('AI new research').map(page => page.path)).toContain('/research/compose?layer=L2')
  expect(searchPages('AI new simulation').map(page => page.path)).toContain('/books/compose?layer=L5')
  expect(searchPages('new research').map(page => page.path)).toContain('/research/compose?layer=L2')
  expect(searchPages('new simulation').map(page => page.path)).toContain('/books/compose?layer=L5')
  expect(searchPages('DATA   center').map(page => page.path)).toEqual(['/data'])
})

it('finds the compose article through topic search', () => {
  const article = getCompose()
  expect(searchTopics(article.title[0])).toContain('compose')
  expect(searchTopics(article.title[1])).toContain('compose')
  for (const query of ['AI 新建研究', '确认启动', '恢复原配置']) {
    expect(searchTopics(query)).toContain('compose')
  }
  expect(searchTopics('滑点')[0]).toBe('costs')
})

it('keeps compose steps short, bilingual and paired', () => {
  const article = getCompose()
  expect(article.title).toEqual(['用对话新建研究与模拟盘', 'Create studies and simulations with chat'])
  expect(article.steps.length).toBeGreaterThanOrEqual(8)
  expect(article.steps.length).toBeLessThanOrEqual(10)
  for (const [zh, en] of article.steps) {
    expect(zh.trim().length).toBeGreaterThan(20)
    expect(en.trim().length).toBeGreaterThan(20)
    expect(zh.length).toBeLessThanOrEqual(240)
    expect(en.length).toBeLessThanOrEqual(480)
    expect(zh.split('。').filter(part => part.trim()).length).toBeLessThanOrEqual(3)
    expect(en.split(/\.\s+(?=[A-Z])/u).length).toBeLessThanOrEqual(3)
  }
  expect(article.related.length).toBeGreaterThan(0)
  expect(article.related.every(id => topics.includes(id))).toBe(true)
  for (const id of ['research', 'books', 'models', 'produce', 'records'] as const) {
    expect(article.related).toContain(id)
  }
  for (const pair of [article.intro, article.example, article.fix]) {
    expect(pair[0].trim().length).toBeGreaterThan(0)
    expect(pair[1].trim().length).toBeGreaterThan(0)
  }
})

it('covers entry, edit, chat and offline semantics in compose steps', () => {
  const entry = stepWith('AI 新建研究')
  expectAll(entry[0], ['AI 新建模拟盘', 'L2 因子、L3 模型或 L4 策略', '手工表单'])
  expectAll(entry[1], ['AI new research', 'AI new simulation', 'L2 factor, L3 model and L4 strategy', 'Manual forms'])

  const edit = stepWith('AI 修改')
  expectAll(edit[0], ['锁定原层级与原目标', '只复制配置创建新任务或新模拟账户', '旧对象与历史不变', 'L5 修改只复制起始配置，不复制持仓或账本'])
  expectAll(edit[1], ['lock the original layer and target', 'old objects and history stay unchanged', 'without positions or the ledger'])

  const chat = stepWith('示例建议')
  expectAll(chat[0], ['多轮修订', '只填入输入框、不会发送', 'Enter 发送', 'Shift+Enter 换行', '输入法组字时不发送'])
  expectAll(chat[1], ['multiple rounds', 'only fills the input without sending', 'Enter sends', 'Shift+Enter adds a line', 'IME composition does not send'])

  const controls = stepWith('停止会弃用本次结果')
  expectAll(controls[0], ['已发出的调用可能计费', '未发送的输入，请先确认', '重置、离开或刷新会清空对话和草稿', '打开帮助或切换语言会保留输入'])
  expectAll(controls[1], ['discards the result', 'may still be billed', 'Confirm before changing', 'unsent input', 'clears the conversation and draft', 'help and language changes keep your input'])

  const offline = stepWith('内置离线规则')
  expectAll(offline[0], ['不调用外部模型', '使用当前配置', '恢复原配置', 'lookback=auto', 'L2–L4 只做脚本评估，不继承自动角色', '人工交接或模型调用权限'])
  expectAll(offline[1], ['do not call an external model', 'Use current settings', 'Restore original settings', 'lookback=auto', 'script evaluation only', 'without inheriting automated roles, manual handoffs or model permissions'])
})

it('explains name sharing, disclosure and per-message consent without a second dialog', () => {
  const names = stepWith('本轮主动输入的名称')
  expectAll(names[0], ['会随文本发送', '已有名称', '项目标识', '策略路径和摘要', '账本', '原始行情', '源码', '历史消息', '角色设置不会自动发送', '请勿输入凭据'])
  expectAll(names[1], ['name you type', 'sent with the text', 'Existing names', 'project IDs', 'strategy paths and digests', 'ledgers', 'raw quotes', 'code', 'previous messages', 'role settings stay local'])

  const model = stepWith('范围详情显示')
  expectAll(model[0], ['上轮草稿或起始配置', '插件、版本、可选值、固定参数', '代数、轮数、候选数、预算、耐心代数、最小改善量和种子', '当前资金、费用、滑点、标的、区间、模式', '固定基准', '计划允许的标的和日期'])
  expectAll(model[1], ['last draft or initial settings', 'plugin, version, choices, fixed values', 'generations, rounds, candidates, budget, patience, minimum improvement and seed', 'cash, fees, slippage, symbols, dates, mode, benchmark', 'allowed dates and symbols'])

  const safety = stepWith('选择真实模型')
  expectAll(safety[0], ['查看范围', '本轮文本', '模型通道', '推理强度', '层级和 Skill', '点击发送或按 Enter', '仅授权本轮', '查看不会调用模型', '不会自动换用其他模型或离线规则', '不执行代码'])
  expectAll(safety[1], ['View scope', 'message, channel, model, effort, layer and Skill', 'Click Send or press Enter', 'this turn only', 'no call', 'automatic fallback', 'only suggest settings or ask a question'])
  expect(safety[0]).not.toContain('确认发送')
  expect(safety[1]).not.toContain('Confirm send')
})

it('covers preview collapse, confirm start, recovery and L5 limits', () => {
  const preview = stepWith('原值 → 草稿')
  expectAll(preview[0], ['差异、预算和实际试验上限', '模拟资金、区间与成本', '展开可看完整摘要', '启动新任务', '启动新模拟账户', '名称（1–80 字）', '「确认启动」', '新详情页'])
  expectAll(preview[1], ['changes, the budget and trial cap', 'simulation cash, dates and costs', 'Expand the details for full digests', 'Start new study', 'Start new simulation', 'name (1–80 characters)', 'Confirm start', 'new details'])

  const limits = stepWith('费率和滑点')
  expectAll(limits[0], ['至少为 1', '0 至小于 10000 个基点', '标的和日期须在冻结计划内', '不含结束日'])
  expectAll(limits[1], ['initial_cash of at least 1', 'fees and slippage below 10000 bp and at least zero', 'plan symbols and dates', 'exclusive end (end_excl)'])
  const fix = getCompose().fix
  expectAll(fix[0], ['没有可用插件或方案', '草稿失效（ASSISTANT_INVALID_DRAFT）需重新生成', '结果未知时先查操作记录与列表', '避免重复提交', '对象编号'])
  expectAll(fix[1], ['no plugin or plan', 'Regenerate an expired draft (ASSISTANT_INVALID_DRAFT)', 'outcome is unknown', 'object ID', 'activity log', 'list before resubmitting'])
})

it('updates the research, books and records guides for chat entries and recovery', () => {
  const research = articles.research
  expect(research.keywords).toContain('AI 新建研究')
  expect(research.keywords).toContain('AI 修改')
  expect(research.keywords).toContain('对话')
  expectAll(zhOf(research), ['AI 新建研究', 'L2', 'L3', 'L4', '手工表单', 'AI 修改', '复制配置', '原任务保持不变'])
  expectAll(enOf(research), ['AI new research', 'L2', 'L3', 'L4', 'manual form', 'AI edit', 'original unchanged'])

  const books = articles.books
  expect(books.keywords).toContain('AI 新建模拟盘')
  expect(books.keywords).toContain('AI 修改')
  expect(books.keywords).toContain('对话')
  expectAll(zhOf(books), ['AI 新建模拟盘', 'AI 修改', '只复制起始配置', '不复制持仓或账本', '旧账户保持不变'])
  expectAll(enOf(books), ['AI new simulation', 'AI edit', 'starting settings', 'not positions or the ledger', 'old account stays unchanged'])

  const records = articles.records
  expect(records.keywords).toContain('对话')
  expect(records.keywords).toContain('启动')
  expect(records.keywords).toContain('未知')
  expectAll(zhOf(records), ['对话生成或启动超时', '操作记录', '列表', '不要重复提交'])
  expectAll(enOf(records), ['chat generation or start timeout', 'activity log', 'list', 'do not submit again'])
})

it('gives two usable rounds for each demo layer and explains why a higher budget alone may not help', () => {
  const guide = getCompose()
  for (const text of [zhOf(guide), enOf(guide)]) {
    expectAll(text, ['lookback=3', 'ridge=0.1', 'count=1', 'fee_bps=10', 'slippage_bps=0'])
  }
  expectAll(zhOf(guide), ['解除全部固定', '预算只限制', '不会增加候选数', '起始日', '不含结束日', '查看范围'])
  expectAll(enOf(guide), ['unlock all', 'budget alone', 'start date', 'exclusive end', 'View scope'])
})
