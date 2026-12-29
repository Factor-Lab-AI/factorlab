// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { setLocale, initialLocale, t } from './i18n'
import { bootstrap, command, get } from '../api'
import { CommandNotice } from '../command-notice'

afterEach(() => {
  vi.restoreAllMocks()
  setLocale('zh-CN')
})

it('uses a safe default if private browsing denies preferences', () => {
  localStorage.setItem('factorlab.studio.locale', 'fr')
  expect(initialLocale()).toBe('zh-CN')
  vi.spyOn(Storage.prototype,'getItem').mockImplementation(()=>{throw Error('denied')})
  vi.spyOn(Storage.prototype,'setItem').mockImplementation(()=>{throw Error('denied')})
  expect(initialLocale()).toBe('zh-CN')
  setLocale('en')
  expect(t('中文','English')).toBe('English')
})

it('renders uncertain receipts and cancellation in both languages', () => {
  const pending=new CommandNotice('unknown',503)
  const cancel=new CommandNotice('cancelled')
  expect(pending.message).toContain('结果尚未确认')
  setLocale('en')
  expect(cancel.message).toContain('not submitted')
  expect(pending.message).toContain('HTTP 503')
  expect(pending.message).toContain('activity log')
  expect(new CommandNotice('unknown').message).not.toContain('HTTP')
  setLocale('zh-CN')
  expect(cancel.message).toContain('本次未提交')
})

it('localizes a failed bootstrap, then reuses the original operation id across a language change',async()=>{
  setLocale('en')
  const fetch=vi.spyOn(globalThis,'fetch')
    .mockResolvedValueOnce(Response.json({}, {status:403}))
    .mockResolvedValueOnce(Response.json({csrf_token:'test'}))
    .mockRejectedValueOnce(Error('connection lost'))
    .mockResolvedValueOnce(Response.json({ok:true}))
  await expect(bootstrap()).rejects.toThrow('Local session')
  const payload={name:'保留原文',seed:7}
  setLocale('zh-CN')
  await expect(command('jobs','start',payload,'fixed')).rejects.toThrow('结果尚未确认')
  setLocale('en')
  const confirm=vi.spyOn(window,'confirm').mockReturnValue(false)
  await expect(command('jobs','start',{name:'other'})).rejects.toThrow('not submitted')
  expect(confirm).toHaveBeenCalledWith(expect.stringContaining('activity log'))
  await command('jobs','start',payload,'must-not-be-used')
  expect(fetch).toHaveBeenCalledTimes(4)
  expect(fetch.mock.calls[2][1]?.body).toBe(fetch.mock.calls[3][1]?.body)
  expect(JSON.parse(String(fetch.mock.calls[3][1]?.body))).toMatchObject({command_id:'fixed',payload})
})

it('keeps stable server codes and explains common rejections in English',async()=>{
  setLocale('en')
  const fetch=vi.spyOn(globalThis,'fetch')
  fetch.mockImplementation(async url => String(url).endsWith('session')?Response.json({csrf_token:'test'}):
    Response.json({code:'MODEL_CALLS_DISABLED',message:'模型调用未开启。'},{status:422}))
  await expect(get('/api/studio/models')).rejects.toThrow(/disabled.*MODEL_CALLS_DISABLED/i)
  fetch.mockResolvedValue(Response.json({code:'STALE_REVISION',message:'版本已改变'},{status:409}))
  await expect(get('/api/studio/jobs')).rejects.toThrow(/refresh.*STALE_REVISION/i)
  fetch.mockImplementation(async () => Response.json({code:'UNLISTED_EXAMPLE',message:'无法执行此命令'},{status:422}))
  await expect(get('/api/studio/jobs')).rejects.toThrow(/UNLISTED_EXAMPLE/)
  setLocale('zh-CN')
  await expect(get('/api/studio/jobs')).rejects.toThrow(/无法执行此命令/)
})
