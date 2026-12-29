// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'

afterEach(() => {
  vi.restoreAllMocks()
  vi.resetModules()
})

it('reports the actual command key to callers including reused keys after unknown outcomes', async () => {
  vi.resetModules()
  const { bootstrap, command } = await import('../api')
  const fetch = vi.spyOn(globalThis, 'fetch')
    .mockResolvedValueOnce(Response.json({ csrf_token: 'test' }))
    .mockRejectedValueOnce(new Error('connection lost'))
    .mockResolvedValueOnce(Response.json({ ok: true, status: 'clarify', answer: 'retry' }))
    .mockResolvedValueOnce(Response.json({ ok: true, status: 'clarify', answer: 'different' }))
  const firstKeys: string[] = []
  await expect(command('production', 'generate', { message: 'same', source: 'sample' }, 'first-key', id => firstKeys.push(id)))
    .rejects.toThrow()
  const retryKeys: string[] = []
  const retry = await command('production', 'generate', { message: 'same', source: 'sample' }, 'must-not-be-used', id => retryKeys.push(id))
  expect(retry).toEqual({ ok: true, status: 'clarify', answer: 'retry' })
  expect(firstKeys).toEqual(['first-key'])
  expect(retryKeys).toEqual(['first-key'])
  expect(JSON.parse(String(fetch.mock.calls[2][1]?.body))).toMatchObject({ command_id: 'first-key' })

  const otherKeys: string[] = []
  await command('production', 'generate', { message: 'different', source: 'sample' }, 'second-key', id => otherKeys.push(id))
  expect(otherKeys).toEqual(['second-key'])
  expect(JSON.parse(String(fetch.mock.calls[3][1]?.body))).toMatchObject({ command_id: 'second-key' })
  await expect(bootstrap()).resolves.toBe('test')
})

it('reports the existing key when joining an in-flight identical command', async () => {
  vi.resetModules()
  const { command } = await import('../api')
  let release!: (response: Response) => void
  const response = new Promise<Response>(resolve => { release = resolve })
  const fetch = vi.spyOn(globalThis, 'fetch')
    .mockResolvedValueOnce(Response.json({ csrf_token: 'test' }))
    .mockImplementationOnce(() => response)
  const firstKeys: string[] = []
  const secondKeys: string[] = []
  const first = command('production', 'generate', { message: 'inflight', source: 'sample' }, 'inflight-key', id => firstKeys.push(id))
  const second = command('production', 'generate', { message: 'inflight', source: 'sample' }, 'ignored-key', id => secondKeys.push(id))
  expect(firstKeys).toEqual(['inflight-key'])
  expect(secondKeys).toEqual(['inflight-key'])
  release(Response.json({ ok: true, status: 'clarify', answer: 'joined' }))
  await expect(Promise.all([first, second])).resolves.toEqual([
    { ok: true, status: 'clarify', answer: 'joined' },
    { ok: true, status: 'clarify', answer: 'joined' },
  ])
  expect(fetch).toHaveBeenCalledTimes(2)
  expect(JSON.parse(String(fetch.mock.calls[1][1]?.body))).toMatchObject({ command_id: 'inflight-key' })
})
