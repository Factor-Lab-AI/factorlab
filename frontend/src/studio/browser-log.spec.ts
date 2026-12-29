// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createApp } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
const trace = 'afe8'.repeat(8)
const local = 'PRIVATE_SENTINEL'
const root = '/api/studio/diagnostics/events'
let off: (()=>void) | undefined
beforeEach(() => {
  vi.useFakeTimers()
  vi.resetModules()
})
afterEach(() => {
  off?.()
  vi.useRealTimers()
  vi.restoreAllMocks()
})
async function exercise() {
  const api = await import('../api')
  const app = createApp({})
  const router = createRouter({history:createMemoryHistory(),routes:
    ['/data/produce','/research','/records'].map(path => ({path,component:{}}))})
  const reports: Record<string,unknown>[] = []
  const http = vi.spyOn(globalThis,'fetch').mockImplementation(async (url,init) => {
    if (url==='/api/session') return Response.json({ csrf_token:local })
    if (url===root) {
      reports.push(...JSON.parse(String(init?.body)).events)
      throw new TypeError('upload unavailable')
    }
    if (url==='/api/studio/jobs') {
      return Response.json({code:'INVALID_PARAMS',message:local},{status:422,
        headers:{'X-Trace-Id':trace,'X-Error-Code':'INVALID_PARAMS'}})
    }
    if (url==='/api/studio/team') {
      return Response.json({ok:true,ready:false,reason:'TEST_FAILED'},{
        headers:{'X-Trace-Id':trace,'X-Error-Code':'TEST_FAILED'}})
    }
    if (url==='/api/studio/books') throw new TypeError(local)
    if (url==='/api/studio/models') return new Response('invalid')
    return Response.json({ok:true})
  })
  const hooks=await import('./browser-log')
  const registered=vi.spyOn(window,'addEventListener')
  off=hooks.installBrowserLog(app,router)
  await router.push('/data/produce?release='+local)
  await api.bootstrap()
  return {api,app,http,router,reports,hooks,registered}
}
it('sends only bounded same-origin page, fault and command metadata and joins the API trace', async () => {
  const {api,app,reports,http,hooks,registered}=await exercise()
  const handler=registered.mock.calls.find(([kind])=>kind==='error')?.[1]
  expect(handler).toBeTypeOf('function')
  ;(handler as EventListener)(new ErrorEvent('error',{message:local,error:new Error(local)}))
  window.dispatchEvent(new Event('unhandledrejection'))
  app.config.errorHandler?.(new Error(local),null,local)
  await expect(api.command('jobs','start',{name:local},'test')).rejects.toMatchObject({code:'INVALID_PARAMS',traceId:trace})
  await vi.advanceTimersByTimeAsync(1000)
  expect(reports).toContainEqual({event:'browser.page',page:'produce'})
  expect(reports).toContainEqual(expect.objectContaining({event:'browser.action',page:'produce',trace_id:trace}))
  expect(reports.filter(e=>e.event==='browser.error').map(e=>e.code)).toEqual(['UI_SCRIPT_FAILED','UI_UNHANDLED_REJECTION','UI_RENDER_FAILED'])
  expect(JSON.stringify(reports)).not.toContain(local)
  expect(hooks.lastIncident.value).toEqual({code:'INVALID_PARAMS',traceId:trace})
  const batches=http.mock.calls.filter(([path])=>path===root)
  expect(batches).toHaveLength(1)
  expect(batches[0][1]?.method).toBe('PUT')
  expect(new Headers(batches[0][1]?.headers).get('X-CSRF-Token')).toBe(local)
  await vi.advanceTimersByTimeAsync(5000)
  expect(http.mock.calls.filter(([path])=>path===root)).toHaveLength(1)
})
it('distinguishes failed trials, network failure and invalid envelopes without replaying commands', async () => {
  const {api,reports,http,hooks}=await exercise()
  const result=await api.command('team','test',{profile_id:local},'trial')
  expect(result.ready).toBe(false)
  expect(hooks.lastIncident.value).toEqual({code:'TEST_FAILED',traceId:trace})
  await expect(api.command('books','start',{},'book')).rejects.toMatchObject({kind:'unknown'})
  await expect(api.get('/api/studio/models')).rejects.toThrow()
  hooks.streamState(false)
  hooks.streamState(false)
  hooks.streamState(true)
  await vi.advanceTimersByTimeAsync(1200)
  for(const code of ['UI_NETWORK_FAILED','UI_RESPONSE_INVALID','UI_STREAM_DISCONNECTED','UI_STREAM_RECONNECTED'])
    expect(reports.filter(e=>e.code===code)).toHaveLength(1)
  expect(JSON.stringify(reports)).not.toContain(local)
  expect(http.mock.calls.filter(([path])=>path==='/api/studio/books')).toHaveLength(1)
})
it('bounds bursts and never reports reads of the diagnostics page to itself', async () => {
  const {api,reports,http,router}=await exercise()
  await vi.advanceTimersByTimeAsync(1000)
  reports.length=0
  await router.push('/records')
  await api.get('/api/studio/diagnostics?level=ERROR')
  await vi.advanceTimersByTimeAsync(1000)
  expect(reports).toEqual([])
  for(let i=0;i<350;i++) window.dispatchEvent(new Event('unhandledrejection'))
  await vi.advanceTimersByTimeAsync(5000)
  expect(reports.length).toBeGreaterThan(0)
  expect(reports.length).toBeLessThanOrEqual(80)
  expect(http.mock.calls.filter(([u])=>u===root).every(([,r])=>JSON.parse(String(r?.body)).events.length<=20)).toBe(true)
})

it.each([false, true])('settles the matching browser event before querying a trace (in flight %s)', async started => {
  const {api,http}=await exercise()
  await api.command('team','test',{profile_id:'x'},'test')
  const path='/api/studio/diagnostics?limit=50&trace_id='+trace
  let finish!: () => void
  http.mockImplementationOnce(() => new Promise<Response>(resolve=>{
    finish=()=>resolve(Response.json({ok:true,accepted:2}))
  }))
  if (started) await vi.advanceTimersByTimeAsync(210)
  const query=api.get(path)
  await vi.advanceTimersByTimeAsync(1)
  expect(http.mock.calls.at(-1)?.[0]).toBe(root)
  expect(http.mock.calls.filter(([url])=>url===path)).toHaveLength(0)
  finish()
  await query
  expect(http.mock.calls.filter(([url])=>url===path)).toHaveLength(1)
  expect(http.mock.calls.filter(([url])=>url===root)).toHaveLength(1)
})

it('a stalled telemetry PUT cannot block a trace view or cause a retry',async()=>{
  const {api,http}=await exercise()
  await api.command('team','test',{profile_id:'x'},'test')
  http.mockImplementationOnce(()=>new Promise<Response>(()=>{}))
  const path='/api/studio/diagnostics?trace_id='+trace
  const query=api.get(path)
  await vi.advanceTimersByTimeAsync(1200)
  expect(http.mock.calls.map(([url])=>url).slice(-2)).toEqual([root,path])
  await query
})
