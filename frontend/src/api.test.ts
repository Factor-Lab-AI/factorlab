import { it, expect, vi, beforeEach } from 'vitest'
import { command, get } from './api'

beforeEach(()=>{vi.restoreAllMocks()})
it('persists a preference with a CSRF-bound PUT and reuses its key after a lost response', async () => {
  vi.resetModules()
  const api = await import('./api')
  const http = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(Response.json({ csrf_token: 'one' }))
    .mockResolvedValueOnce(Response.json({}, { status: 401 }))
    .mockResolvedValueOnce(Response.json({ csrf_token: 'two' }))
    .mockRejectedValueOnce(new TypeError('disconnected'))
    .mockResolvedValueOnce(Response.json({ ok: true }))
  expect(typeof api.putPreference).toBe('function')
  await expect(api.putPreference('chat', {layer:'L1'}, 'op-1')).rejects.toMatchObject({kind:'unknown'})
  await expect(api.putPreference('chat', {layer:'L1'}, 'op-2')).resolves.toEqual({ok:true})
  const sent = http.mock.calls.filter(([url]) => url === '/api/studio/preferences')
  expect(sent.map(([, init]) => init?.method)).toEqual(['PUT','PUT','PUT'])
  expect(sent.map(([, init]) => new Headers(init?.headers).get('X-CSRF-Token'))).toEqual(['one','two','two'])
  expect(sent.map(([, init]) => JSON.parse(String(init?.body)).command_id)).toEqual(['op-1','op-1','op-1'])
})
it('binds a session and preserves the operation id after a lost response',async()=>{
  const http=vi.spyOn(globalThis,'fetch').mockResolvedValueOnce(Response.json({csrf_token:'test'}))
    .mockRejectedValueOnce(new TypeError('network error')).mockResolvedValueOnce(Response.json({ok:true}))
  await expect(command('jobs','start',{seed:1})).rejects.toThrow()
  await command('jobs','start',{seed:1})
  expect(http.mock.calls[1][1]?.body).toEqual(http.mock.calls[2][1]?.body)
  expect(new Headers(http.mock.calls[1][1]?.headers).get('X-CSRF-Token')).toBe('test')
})
it('surfaces rejection and can re-establish a session',async()=>{
  const http=vi.spyOn(globalThis,'fetch').mockResolvedValueOnce(Response.json({}, {status:401}))
    .mockResolvedValueOnce(Response.json({csrf_token:'new'}))
    .mockResolvedValueOnce(Response.json([{ok:true}]))
  expect(await get('/api/studio/jobs')).toEqual([{ok:true}])
  http.mockResolvedValueOnce(Response.json({code:'STALE_REVISION'},{status:409}))
  await expect(command('books','stop',{})).rejects.toThrow(/STALE_REVISION/)
})

it('keeps uncertain trial IDs isolated across multiple model targets', async () => {
  vi.resetModules()
  const { command: send } = await import('./api')
  const confirm = vi.fn(() => true)
  vi.stubGlobal('window', { confirm })
  const attempts: string[] = []
  let finishB!: (response: Response) => void
  const waiting = new Promise<Response>(resolve => { finishB = resolve })
  vi.spyOn(globalThis,'fetch').mockImplementation(async (path, init) => {
    if (path === '/api/session') return Response.json({csrf_token:'temp'})
    const { command_id, payload } = JSON.parse(String(init?.body))
    attempts.push(command_id)
    if (payload.profile_id === 'B') return waiting
    if (attempts.length === 1) throw new TypeError('lost A')
    return Response.json({ok:true})
  })
  const trial = (profile_id:string, key:string) => send('team','test',{profile_id},key)
  try {
    await expect(trial('A','A-1')).rejects.toThrow('结果尚未确认')
    confirm.mockReturnValueOnce(false)
    await expect(trial('B','B-cancel')).rejects.toThrow('请核对上次操作')
    const pendingB=trial('B','B-1')
    finishB(Response.json({ok:true}))
    await pendingB
    await trial('A','A-2')
    expect(attempts).toEqual(['A-1','B-1','A-1'])
    expect(confirm).toHaveBeenCalledTimes(2)
    await trial('A','A-3')
    expect(attempts.at(-1)).toBe('A-3')
  } finally { vi.unstubAllGlobals() }
})

it('coalesces in-flight duplicates without treating other pending targets as lost replies', async () => {
  vi.resetModules()
  const { command: send } = await import('./api')
  const confirm = vi.fn(() => true)
  vi.stubGlobal('window', { confirm })
  const attempts: string[] = []
  let release!: () => void
  const waiting = new Promise<void>(resolve => { release = resolve })
  vi.spyOn(globalThis,'fetch').mockImplementation(async (path, init) => {
    if (path === '/api/session') return Response.json({csrf_token:'temp'})
    const { command_id, payload } = JSON.parse(String(init?.body))
    attempts.push(command_id)
    if (payload.profile_id === 'A') await waiting
    return Response.json({ok:true,id:payload.profile_id})
  })
  try {
    const trial = (profile_id:string, key:string) => send('team','test',{profile_id},key)
    const a=trial('A','pending-A')
    const b=trial('B','pending-B')
    const again=trial('A','repeat-A')
    await b
    release()
    expect(await Promise.all([a, again])).toEqual([{ok:true,id:'A'},{ok:true,id:'A'}])
    expect(attempts).toEqual(['pending-A','pending-B'])
    expect(confirm).not.toHaveBeenCalled()
  } finally { vi.unstubAllGlobals() }
})

it('retains separate lost operations after a server error and clears a definitive rejection', async () => {
  vi.resetModules()
  const { command: send } = await import('./api')
  vi.stubGlobal('window', { confirm: vi.fn(() => true) })
  const http=vi.spyOn(globalThis,'fetch')
    .mockResolvedValueOnce(Response.json({csrf_token:'temp'}))
    .mockResolvedValueOnce(Response.json({}, {status: 503}))
    .mockRejectedValueOnce(new Error('lost'))
    .mockResolvedValueOnce(Response.json({code:'INVALID_PROFILE'}, {status:422}))
    .mockResolvedValueOnce(Response.json({ok:true}))
    .mockResolvedValueOnce(Response.json({ok:true}))
  const trial = (profile_id:string, id:string) => send('team','test',{profile_id},id)
  try {
    await expect(trial('A','first')).rejects.toThrow('503')
    await expect(trial('B','second')).rejects.toThrow('结果尚未确认')
    await expect(trial('B','resend-B')).rejects.toThrow('INVALID_PROFILE')
    await trial('B','retry-B')
    await trial('A','retry-A')
    expect(http.mock.calls.slice(1).map(([,args])=>JSON.parse(String(args?.body)).command_id))
      .toEqual(['first','second','second','retry-B','first'])
  } finally { vi.unstubAllGlobals() }
})

it('renders channel rejections consistently for settings and research commands', async () => {
  vi.resetModules()
  const {command:send}=await import('./api')
  const http=vi.spyOn(globalThis,'fetch').mockResolvedValueOnce(Response.json({csrf_token:'test'}))
  for (const [resource,action] of [['profiles','save'],['jobs','start'],['models','retry']]) {
    http.mockResolvedValueOnce(Response.json({code:'CHANNEL_MODEL_UNAVAILABLE',message:'请核对任务参数和版本'}, {status:422}))
    await expect(send(resource,action,{})).rejects.toThrow('模型不在通道模型清单中（CHANNEL_MODEL_UNAVAILABLE）')
  }
  http.mockResolvedValueOnce(Response.json({code:'CHANNEL_UNKNOWN',message:'unexpected /private/command'}, {status:422}))
  await expect(send('profiles','save',{})).rejects.toThrow(/^未找到对应的模型通道（CHANNEL_UNKNOWN）$/)
  http.mockResolvedValueOnce(Response.json({code:'CHANNEL_NEW_REASON',message:'unexpected /private/command'}, {status:422}))
  await expect(send('profiles','save',{})).rejects.toThrow(/^未识别的结果（CHANNEL_NEW_REASON）$/)
})

it('marks a lost command receipt and a cancelled submission without declaring a failed trial', async () => {
  vi.resetModules()
  const {command: send} = await import('./api')
  vi.stubGlobal('window', {confirm: vi.fn(() => false)})
  const transport = vi.spyOn(globalThis, 'fetch')
    .mockResolvedValueOnce(Response.json({csrf_token:'temp'}))
    .mockRejectedValueOnce(new TypeError('PRIVATE_TRANSPORT_DETAILS'))
    .mockResolvedValueOnce(Response.json({ok:true,ready:true}))
    .mockResolvedValueOnce(Response.json({message:'PRIVATE_5XX'}, {status:503}))
  const trial = (profile_id:string) => send('team','test',{profile_id},'test-'+profile_id)
  try {
    const pending = await Promise.allSettled([trial('A'),trial('A')])
    for (const entry of pending) {
      if (entry.status !== 'rejected') throw new Error('Expected an unknown receipt')
      expect(entry.reason.message).toContain('结果尚未确认')
      expect(entry.reason.message).toContain('核对操作记录')
      expect(entry.reason.message).not.toContain('PRIVATE')
    }
    await expect(trial('B')).rejects.toThrow('本次未提交')
    expect(transport).toHaveBeenCalledTimes(2)
    await expect(trial('A')).resolves.toEqual({ok:true,ready:true})
    const other = await send('models','retry',{},'retry').catch(error => error)
    expect(other.message).toContain('503')
    expect(other.message).toContain('结果尚未确认')
    expect(other.message).not.toContain('PRIVATE')
  } finally { vi.unstubAllGlobals() }
})

it('returns public agent errors without propagating commands, home paths or diagnostics',async()=>{
  vi.resetModules()
  const {command:send}=await import('./api')
  const http=vi.spyOn(globalThis,'fetch').mockResolvedValueOnce(Response.json({csrf_token:'test'}))
  for (const [error,keyword] of [['AGENT_DISABLED','停用'],['AGENT_SETTINGS_STALE','刷新'],['AGENT_INVALID','无效'],['AGENT_OTHER','未识别']]) {
    http.mockResolvedValueOnce(Response.json({code:error,message:'PRIVATE_SHELL /tmp/host-binary'}, {status:422}))
    const result=await send('agents','default',{}).catch(e=>e)
    expect(result.message).toContain(keyword)
    expect(result.message).toContain(error)
    expect(result.message).not.toContain('PRIVATE_SHELL')
  }
  http.mockResolvedValueOnce(Response.json({code:'AGENT_PREVIEW /private/value',message:'secret'}, {status:422}))
  await expect(send('agents','default',{})).rejects.toThrow(/^未知结果$/)
})
