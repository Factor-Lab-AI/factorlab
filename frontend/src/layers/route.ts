// L2–L5 compose page route helpers.

export type ComposeLayer = 'L2' | 'L3' | 'L4' | 'L5'
export type ComposeContext = 'research' | 'books'

export interface ComposeQuery {
  layer: ComposeLayer
  source: string
  target: string
}

export type ComposeRouteResult =
  | { ok: true; query: ComposeQuery }
  | { ok: false }

function queryText(value: unknown): string {
  const raw = Array.isArray(value) ? value[0] : value
  if (raw === null || raw === undefined) return ''
  return String(raw).trim()
}

export function resolveComposeRoute(context: ComposeContext, query: Record<string, unknown>): ComposeRouteResult {
  const layer = queryText(query.layer)
  if (context === 'books') {
    if (layer !== 'L5') return { ok: false }
    return { ok: true, query: { layer: 'L5', source: queryText(query.source), target: queryText(query.target) } }
  }
  if (layer !== 'L2' && layer !== 'L3' && layer !== 'L4') return { ok: false }
  return { ok: true, query: { layer, source: queryText(query.source), target: queryText(query.target) } }
}

export function composeQuery(layer: ComposeLayer, options: { source?: string; target?: string } = {}): Record<string, string> {
  const query: Record<string, string> = { layer }
  const source = (options.source ?? '').trim()
  const target = (options.target ?? '').trim()
  if (source) query.source = source
  if (target) query.target = target
  return query
}

export function researchComposeRoute(source = '', layer: ComposeLayer = 'L2'): { path: string; query: Record<string, string> } {
  return { path: '/research/compose', query: composeQuery(layer, { source }) }
}

export function booksComposeRoute(source = ''): { path: string; query: Record<string, string> } {
  return { path: '/books/compose', query: composeQuery('L5', { source }) }
}

export function layerLocked(source: string): boolean {
  return source.trim() !== ''
}

export function switchableLayers(context: ComposeContext, source: string): ComposeLayer[] {
  if (layerLocked(source)) return []
  return context === 'books' ? ['L5'] : ['L2', 'L3', 'L4']
}
