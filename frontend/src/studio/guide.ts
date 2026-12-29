import { shallowRef, type InjectionKey, type Ref } from 'vue'

export const topics = [
  'start', 'research', 'budget', 'roles', 'models', 'agents', 'templates',
  'books', 'costs', 'data', 'produce', 'handoff', 'records', 'history', 'compose',
] as const
export type GuideTopic = typeof topics[number]
export const guideContext: InjectionKey<Ref<GuideTopic | null>> = Symbol('studio-guide-topic')
export type HelpMode = 'guide' | 'library' | 'search'
export const help = shallowRef<{mode: HelpMode, topic: GuideTopic} | null>(null)

export function normalizeTopic(topic: unknown): GuideTopic {
  return topics.find(id => id === topic) ?? 'start'
}

export function openHelp(mode: HelpMode, topic: GuideTopic = 'start') {
  help.value = { mode, topic: normalizeTopic(topic) }
}

export function openGuide(topic: GuideTopic) {
  openHelp('guide', topic)
}

export function closeHelp() {
  help.value = null
}

export function currentTopic(path: string, query: Record<string,unknown>): GuideTopic {
  if (path === '/settings') return 'models'
  if (path === '/data/produce') return 'produce'
  if (path === '/research/compose' || path === '/books/compose') return 'compose'
  if (path === '/research' && query.id) return 'handoff'
  if (path === '/help') return normalizeTopic(query.topic)
  return normalizeTopic(path.slice(1))
}
