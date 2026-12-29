import { afterEach, expect, it, vi } from 'vitest'
import { setLocale } from '../studio/i18n'

afterEach(() => {
  setLocale('zh-CN')
  vi.restoreAllMocks()
})

const cases: Array<[string, string]> = [
  ['ASSISTANT_SCOPE', 'This chat no longer matches the layer, source or version. Re-enter from the list.'],
  ['ASSISTANT_INVALID_DRAFT', 'The draft is no longer valid. Generate it again before starting.'],
  ['ASSISTANT_INPUT_INVALID', 'Check the request text and try again.'],
  ['ASSISTANT_UNSUPPORTED', 'Built-in offline rules do not support this request. Pick an example or choose a real model.'],
  ['ASSISTANT_UNKNOWN', 'The outcome is unknown. Check the activity log and list before resubmitting.'],
  ['ASSISTANT_SKILL_UNAVAILABLE', 'The required Skill is unavailable or its digest check failed.'],
  ['INVALID_PARAMS', 'Check the draft parameters and choices.'],
  ['BUDGET_LIMIT', 'The search budget exceeds the available choices.'],
  ['INVALID_PLAN', 'The selected plan is invalid or no longer available.'],
  ['INVALID_CONFIG', 'Check the configuration values and ranges.'],
  ['SEARCH_SPACE_EXHAUSTED', 'No candidate combinations remain. Unlock a parameter or lower the budget.'],
  ['ENDPOINT_CHANGED', 'The endpoint changed. Refresh and review the request.'],
  ['PROJECT_CONFLICT', 'The project changed. Refresh before retrying.'],
]

it('renders bilingual English fallback copy for assistant and layer error codes', async () => {
  vi.resetModules()
  const { get } = await import('../api')
  const i18n = await import('../studio/i18n')
  i18n.setLocale('en')
  let call = 0
  vi.spyOn(globalThis, 'fetch').mockImplementation(async () => {
    call += 1
    if (call === 1) return Response.json({ csrf_token: 'test' })
    const [code] = cases[call - 2]
    return Response.json({ code, message: 'server detail' }, { status: 422 })
  })
  for (const [code, explanation] of cases) {
    const error = await get('/api/studio/assistant').catch((reason: unknown) => reason)
    expect(error).toBeInstanceOf(Error)
    expect((error as Error).message).toBe(`${explanation} · ${code}`)
  }
})

it('keeps the server message and code for Chinese rendering without exposing stack details', async () => {
  vi.resetModules()
  const { get } = await import('../api')
  vi.spyOn(globalThis, 'fetch')
    .mockResolvedValueOnce(Response.json({ csrf_token: 'test' }))
    .mockResolvedValueOnce(Response.json({ code: 'ASSISTANT_UNKNOWN', message: '请先核对操作记录' }, { status: 422 }))
  await expect(get('/api/studio/assistant')).rejects.toThrow(/^请先核对操作记录 · ASSISTANT_UNKNOWN$/)
})
