import { afterEach, expect, it, vi } from 'vitest'
import { get } from '../api'
import { parseBenchmark, percent, readNav, replayWindow } from './replay'
import { readReleases, layerMeta, version } from './releases'

vi.mock('../api',()=>({ get: vi.fn() }))
afterEach(()=>{vi.resetAllMocks()})

const series = [100, 120, 90, 110].map((nav,i)=>({nav,seq:i,at:'2025-03-0'+(i+1)+'T15:00:00Z'}))
const event=(i:number, benchmark:number)=>({at:series[i].at,benchmark})
const decode=(events:unknown[])=>parseBenchmark(JSON.stringify({benchmark:'AA',events}))
it('computes signed peak-to-trough drawdown and rebases peer observations over the identical range',()=>{
  const peer=decode([event(0,10),event(1,12),event(3,14),event(2,16)])
  const all=replayWindow(series,peer,0)!
  expect(all.drawdown).toBe(-25)
  expect(percent(all.values[3])).toBe('+10.00%')
  expect(percent(all.peer[3])).toBe('+40.00%')
  const last=replayWindow(series,peer,2)!
  expect(percent(last.peer[1])).toBe('-12.50%')
  expect(percent(last.values[1])).toBe('+22.22%')
  expect(last.drawdown).toBe(0)
  expect(last.ceiling).toBeGreaterThan(last.values[1])
  expect(last.floor).toBeLessThan(last.peer[1])
  expect(percent(-0.00004)).toBe('0.00%')
  expect(replayWindow([series[0]],null,20)?.values).toEqual([0])
  expect(replayWindow([series[0],{...series[1],nav:0}],null,20)?.drawdown).toBe(-100)
  expect(replayWindow([{nav:-1,at:series[0].at}],null,10)).toBeNull()
  expect(replayWindow([{nav:1,at:'invalid'}],null,10)).toBeNull()
  expect(replayWindow([{...series[0],nav:Number.MIN_VALUE},series[1]],null,10)).toBeNull()
})
it('rejects ambiguous, missing and invalid benchmark observations without hiding valid equity',()=>{
  for(const raw of [null,'not JSON','null','{"events":[]}', JSON.stringify({benchmark:0,events:[]})]) {
    expect(parseBenchmark(raw)).toBeNull()
  }
  for(const events of [[null],[{at:0,benchmark:1}],[event(0,1),event(0,2)],[event(0,-5)],[event(1,0)],[event(2,NaN)]]) {
    expect(decode(events)).toBeNull()
  }
  const missing=decode([event(3,40),event(2,10)])
  expect(replayWindow(series,missing,0)?.peer).toEqual([])
  expect(replayWindow(series,missing,2)?.peer).toEqual([0,300])
})
it('does not publish a partial series if the archive ends early', async()=>{
  vi.mocked(get).mockResolvedValueOnce({items:[series[1]],total:4}).mockResolvedValueOnce({items:[],total:4})
  await expect(readNav('a&b')).rejects.toThrow('INCOMPLETE_NAV')
  expect(get).toHaveBeenLastCalledWith(expect.stringContaining('release_sha256=a%26b&page_size=100&page=2'))
  vi.mocked(get).mockResolvedValueOnce({items:[{...series[0],seq:1},series[0]],total:2})
  expect((await readNav('a')).map(p=>p.seq)).toEqual([0,1])
})
it('reads every release page and groups unknown layers last',async()=>{
  const item={name:'a',version:'12345678901234567',tables:['bars'],kind:'dataset',release_sha256:'abc'}
  vi.mocked(get).mockResolvedValueOnce({items:[{...item,kind:'custom'}],total:2}).mockResolvedValueOnce({items:[item],total:2})
  expect((await readReleases()).map(e=>e.kind)).toEqual(['dataset','custom'])
  expect(layerMeta('x').label).toBe('x')
  expect(version(item)).toBe('123456789012…')
  vi.mocked(get).mockResolvedValueOnce({items:[],total:0})
  expect(await readReleases()).toEqual([])
})
