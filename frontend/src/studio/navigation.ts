import {
  BookOpen, ChartNoAxesCombined, Database, FlaskConical, History,
  LayoutDashboard, Plus, Settings2, Sparkles,
} from 'lucide-vue-next'
import { articles } from './articles'
import { topics, type GuideTopic } from './guide'
import { t } from './i18n'

export const pages = [
  { path: '/', icon: LayoutDashboard, names: ['工作台', 'Overview'] },
  { path: '/data', icon: Database, names: ['数据中心', 'Data center'] },
  { path: '/research', icon: FlaskConical, names: ['RSI 研究', 'RSI research'] },
  { path: '/books', icon: ChartNoAxesCombined, names: ['模拟盘', 'Simulation'] },
  { path: '/settings', icon: Settings2, names: ['模型与角色', 'Models & roles'] },
  { path: '/records', icon: History, names: ['操作记录', 'Activity log'] },
  { path: '/help', icon: BookOpen, names: ['帮助中心', 'Help center'] },
] as const
const destinations = [
  ...pages,
  { path: '/research?new=1', icon: Plus, names: ['新建研究', 'New research'] },
  { path: '/books?new=1', icon: Plus, names: ['新建模拟盘', 'New simulation'] },
  { path: '/research/compose?layer=L2', icon: Sparkles, names: ['AI 新建研究', 'AI new research'] },
  { path: '/books/compose?layer=L5', icon: Sparkles, names: ['AI 新建模拟盘', 'AI new simulation'] },
] as const

export type Destination = typeof destinations[number]
export function pageLabel(page: Destination) {
  return t(page.names[0],page.names[1])
}

const index = topics.map(id => {
  const a = articles[id]
  return { id, fields: [a.title.join(' '), a.keywords,
    [...a.intro, ...a.steps.flat(), ...a.example, ...a.fix].join(' ')].map(s=>s.toLowerCase()) }
})
const terms = (query:string) => query.toLowerCase().trim().split(/\s+/u)
export function searchTopics(query:string): GuideTopic[] {
  const tokens = terms(query)
  return index.map(({id,fields}) => {
    const ranks = tokens.map(word => fields.findIndex(field => field.includes(word)))
    return {id, rank:ranks.includes(-1) ? -1 : ranks.reduce((a,b) => a + b, 0)}
  }).filter(item => item.rank >= 0).sort((a,b) => a.rank-b.rank).map(item => item.id)
}
export function searchPages(query:string) {
  return destinations.filter(d => terms(query).every(term =>
    d.names.join(' ').toLowerCase().includes(term)))
}
export const topicLink: Record<GuideTopic,string> = {
  start: '/', data:'/data', produce:'/data', books:'/books?new=1', costs:'/books?new=1',
  templates:'/research', research:'/research?new=1', budget:'/research?new=1',
  models:'/settings', agents:'/settings', roles:'/settings', handoff:'/research?state=waiting', records:'/records',
  compose: '/research/compose?layer=L2', history:'/settings',
}
