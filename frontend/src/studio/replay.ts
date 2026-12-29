import { get } from '../api'
import { percentages } from '../overview'

export interface NavPoint {
  at: string
  seq?: number
  nav: number
}
interface Page<T> { items: T[], total: number }
export interface Benchmark { name: string, points: Map<string, number> }

export async function readNav(pin: string): Promise<NavPoint[]> {
  const url = '/api/artifacts/table?table=nav&release_sha256=' + encodeURIComponent(pin) + '&page_size=100'
  const points: NavPoint[] = []
  for (let page = 1; ; page++) {
    const batch = await get<Page<NavPoint>>(url + '&page=' + page)
    if (!batch.items.length && batch.total > points.length) throw new Error('INCOMPLETE_NAV')
    points.push(...batch.items)
    if (points.length >= batch.total) return points.sort((a,b) =>
      Date.parse(a.at) - Date.parse(b.at) || (a.seq ?? 0) - (b.seq ?? 0))
  }
}

/** Never invent a benchmark from the strategy or borrow a different publication. */
export function parseBenchmark(raw: unknown): Benchmark | null {
  if (typeof raw !== 'string') return null
  try {
    const request = JSON.parse(raw)
    if (!Array.isArray(request?.events) || typeof request.benchmark !== 'string') return null
    const points = new Map<string, number>()
    for (const event of request.events) {
      if (typeof event?.at !== 'string' || points.has(event.at)) return null
      if (!Number.isFinite(event.benchmark) || event.benchmark <= 0) return null
      points.set(event.at, event.benchmark)
    }
    return { name: request.benchmark, points }
  } catch {
    return null
  }
}

export async function readBenchmark(pin: string) {
  const result = await get<Page<{request: string}>>(
    '/api/artifacts/table?table=replay&columns=request&page_size=1&release_sha256=' + encodeURIComponent(pin))
  return parseBenchmark(result.items?.[0]?.request)
}

export function replayWindow(all: NavPoint[], benchmark: Benchmark | null, count: number) {
  const points = count > 0 ? all.slice(-count) : all
  if (!points.length || points[0].nav <= 0 ||
      points.some(row=>!Number.isFinite(row.nav) || !Number.isFinite(Date.parse(row.at)))) return null
  const values = percentages(points.map(row=>row.nav))
  if (!values.every(Number.isFinite)) return null
  const peer = benchmark ? percentages(points.map(row=>benchmark.points.get(row.at) ?? NaN)) : []
  let drawdown = 0
  let peak = points[0].nav
  let high = 0
  let low = 0
  for (let i = 0; i < points.length; i++) {
    peak = Math.max(peak, points[i].nav)
    drawdown = Math.min(drawdown, (points[i].nav / peak - 1) * 100)
    high = Math.max(high, values[i], peer[i] ?? 0)
    low = Math.min(low, values[i], peer[i] ?? 0)
  }
  // Nice, zero-inclusive scale for tiny and large ranges. Retain the original observed points.
  const unit = Math.pow(10, Math.floor(Math.log10((high - low || 1) / 4)))
  const step = unit * ([1, 2, 2.5, 5, 10].find(v=>v*unit*5 >= high-low) ?? 10)
  const ceiling = Math.ceil(high / step + 0.05) * step
  const floor = Math.floor(low / step - 0.05) * step
  const ticks = Array.from({length: Math.round((ceiling-floor)/step)+1},(_,i)=>ceiling-i*step)
  return { points, values, peer, drawdown, ceiling, floor, ticks, step }
}

export type WindowData = NonNullable<ReturnType<typeof replayWindow>>
export function percent(n: number) {
  const text = (Math.abs(n)<0.005 ? 0 : n).toFixed(2)
  return (Number(text)>0 ? '+' : '') + text + '%'
}
