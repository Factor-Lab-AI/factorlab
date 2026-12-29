import { shallowRef, type App } from 'vue'
import type { Router } from 'vue-router'

const paths: Record<string, string> = {
  '/': 'workbench', '/data': 'data', '/data/produce': 'produce', '/settings': 'settings',
  '/research': 'research', '/books': 'books', '/research/compose': 'compose',
  '/books/compose': 'compose', '/help': 'help', '/records': 'records',
}
type PageEvent = {
  event: 'browser.page' | 'browser.action' | 'browser.error' | 'browser.network' | 'browser.stream'
  page: string
  trace_id?: string
  code?: string
  duration_ms?: number
}
export const lastIncident = shallowRef<{code: string, traceId: string} | null>(null)
const queue: PageEvent[] = []
const reporting = new Map<string, Promise<void>>()
let csrf = ''
let active = false
let offline = false
let page = 'other'
let timer: number | undefined

function schedule() {
  if (active && csrf && queue.length && timer === undefined) timer = window.setTimeout(flush, 200)
}

// Never route this through the instrumented client. Transport errors and invalid sessions
// discard only this batch and cannot trigger recovery of a business command.
function flush() {
  if (timer !== undefined) window.clearTimeout(timer)
  timer = undefined
  if (!active || !csrf || !queue.length) return
  const events = queue.splice(0, 20)
  const upload = fetch('/api/studio/diagnostics/events', {
    method: 'PUT', keepalive: true, credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
    body: JSON.stringify({ events }),
  }).then(() => undefined, () => undefined)
  const ids = events.flatMap(event => event.trace_id ? [event.trace_id] : [])
  if (ids.length) {
    // Do not hold up diagnosis if the service cannot accept client events.
    let timeout: number
    const settled = Promise.race([upload, new Promise<void>(resolve => {
      timeout = window.setTimeout(resolve, 800)
    })]).finally(() => {
      window.clearTimeout(timeout)
      for (const id of ids) if (reporting.get(id) === settled) reporting.delete(id)
    })
    for (const id of ids) reporting.set(id, settled)
  }
  schedule()
}

/** An immediate click on a trace can otherwise beat the 200 ms batch timer. */
export function settleTrace(id: string | null) {
  if (!active || !id) return
  const index = queue.findIndex(e => e.trace_id === id)
  if (index >= 0) {
    queue.unshift(...queue.splice(index, 1))
    flush()
  }
  return reporting.get(id)
}

function push(item: PageEvent) {
  if (!active || queue.length >= 80) return
  queue.push(item)
  schedule()
}

export function logSession(token: string) {
  csrf = token
  schedule()
}

export function streamState(connected: boolean) {
  if (!active || offline !== connected) return
  offline = !connected
  push({ event: 'browser.stream', page, code: connected ? 'UI_STREAM_RECONNECTED' : 'UI_STREAM_DISCONNECTED' })
}

export function apiObserver(path: string, write: boolean) {
  const at = performance.now()
  const source = page
  const observe = active && !path.startsWith('/api/studio/diagnostics')
  return (response?: Response, badEnvelope = false) => {
    const id = response?.headers.get('X-Trace-Id') ?? ''
    const traceId = /^[a-f0-9]{32}$/.test(id) ? id : ''
    if (!observe) return traceId
    const duration_ms = Math.min(86400000, Math.max(0, Math.round(performance.now() - at)))
    const code = response?.headers.get('X-Error-Code') ?? ''
    if (!response || badEnvelope) {
      push({ event: 'browser.network', page: source, duration_ms, trace_id: traceId,
        code: !response ? 'UI_NETWORK_FAILED' : 'UI_RESPONSE_INVALID' })
    } else if (write || !response.ok) {
      push({ event: 'browser.action', page: source, duration_ms, trace_id: traceId })
    }
    if (traceId && code && /^[A-Z][A-Z0-9_]{1,63}$/.test(code) && source === page) {
      lastIncident.value = { code, traceId }
    }
    return traceId
  }
}

export function installBrowserLog(app: App, router: Router) {
  active = true
  const previous = app.config.errorHandler
  const fault = (code: string) => push({ event: 'browser.error', page, code })
  const error = (e: Event) => fault(e.target instanceof Element ? 'UI_RESOURCE_FAILED' : 'UI_SCRIPT_FAILED')
  const rejection = () => fault('UI_UNHANDLED_REJECTION')
  const unroute = router.afterEach((to, _from, failure) => {
    if (failure) return
    lastIncident.value = null
    page = paths[to.path] ?? 'other'
    if (page !== 'records') push({ event: 'browser.page', page })
  })
  const unerror = router.onError(() => fault('UI_ROUTE_FAILED'))
  app.config.errorHandler = (err, instance, info) => {
    fault('UI_RENDER_FAILED')
    previous?.(err, instance, info)
  }
  window.addEventListener('error', error, true)
  window.addEventListener('unhandledrejection', rejection)
  window.addEventListener('pagehide', flush)
  return () => {
    window.removeEventListener('pagehide', flush)
    window.removeEventListener('error', error, true)
    window.removeEventListener('unhandledrejection', rejection)
    app.config.errorHandler = previous
    unroute()
    unerror()
    active = false
    if (timer !== undefined) window.clearTimeout(timer)
    timer = undefined
    queue.length = 0
    reporting.clear()
    offline = false
    csrf = ''
    lastIncident.value = null
  }
}
