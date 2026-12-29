import { describe, expect, it } from 'vitest'
import { assistantErrorPair } from './copy'

const CODES = [
  'ASSISTANT_SCOPE',
  'ASSISTANT_INVALID_DRAFT',
  'ASSISTANT_INPUT_INVALID',
  'ASSISTANT_UNSUPPORTED',
  'ASSISTANT_UNKNOWN',
  'ASSISTANT_SKILL_UNAVAILABLE',
  'INVALID_PARAMS',
  'BUDGET_LIMIT',
  'INVALID_PLAN',
  'STATE_LOCKED',
  'INVALID_CONFIG',
  'SEARCH_SPACE_EXHAUSTED',
  'ENDPOINT_CHANGED',
  'PROJECT_CONFLICT',
  'IDEMPOTENCY_CONFLICT',
  'MODEL_CALLS_DISABLED',
  'MODEL_UNAVAILABLE',
  'MODEL_CONFIRMATION_REQUIRED',
  'CHANNEL_REVISION_STALE',
] as const

describe('assistantErrorPair', () => {
  it('maps every contracted error code to distinct zh/en messages', () => {
    for (const code of CODES) {
      const pair = assistantErrorPair(code)
      expect(pair, code).not.toBeNull()
      expect(pair, code).toHaveLength(2)
      const [zh, en] = pair!
      expect(zh.length, code).toBeGreaterThan(3)
      expect(en.length, code).toBeGreaterThan(3)
      expect(zh, code).not.toBe(en)
      expect(zh, code).not.toBe(code)
      expect(en, code).not.toBe(code)
      expect(zh, code).not.toContain('\n')
      expect(en, code).not.toContain('\n')
      expect(zh, code).not.toMatch(/Traceback|Error:|Exception/)
      expect(en, code).not.toMatch(/Traceback|Error:|Exception/)
      expect(assistantErrorPair(code), code).toEqual(pair)
    }
  })

  it('explains the required recovery for key assistant codes', () => {
    const [unknownZh, unknownEn] = assistantErrorPair('ASSISTANT_UNKNOWN')!
    expect(unknownZh).toContain('操作记录')
    expect(unknownZh).toContain('不要重复提交')
    expect(unknownEn).toContain('activity log')
    expect(unknownEn).toContain('do not resubmit')

    const [unsupportedZh, unsupportedEn] = assistantErrorPair('ASSISTANT_UNSUPPORTED')!
    expect(unsupportedZh).toContain('离线')
    expect(unsupportedZh).toContain('示例建议')
    expect(unsupportedZh).toContain('实际模型')
    expect(unsupportedEn).toContain('offline')
    expect(unsupportedEn).toContain('example')
    expect(unsupportedEn).toContain('model')

    const [draftZh, draftEn] = assistantErrorPair('ASSISTANT_INVALID_DRAFT')!
    expect(draftZh).toContain('草稿')
    expect(draftZh).toContain('重新生成')
    expect(draftEn).toContain('draft')
    expect(draftEn).toContain('Generate it again')

    const [scopeZh, scopeEn] = assistantErrorPair('ASSISTANT_SCOPE')!
    expect(scopeZh).toContain('层')
    expect(scopeZh).toContain('来源')
    expect(scopeZh).toContain('版本')
    expect(scopeZh).toContain('返回')
    expect(scopeEn).toContain('layer')
    expect(scopeEn).toContain('source')
    expect(scopeEn).toContain('version')
    expect(scopeEn).toContain('Go back')

    const [skillZh, skillEn] = assistantErrorPair('ASSISTANT_SKILL_UNAVAILABLE')!
    expect(skillZh).toContain('Skill')
    expect(skillZh).toContain('不可用')
    expect(skillEn).toContain('Skill')
    expect(skillEn).toContain('unavailable')
  })

  it('returns null for unknown or prototype-named codes', () => {
    for (const code of [
      '',
      'NOT_A_CODE',
      'assistant_scope',
      'ASSISTANT_SCOPE_EXTRA',
      'toString',
      'constructor',
      '__proto__',
      'valueOf',
      'hasOwnProperty',
    ]) {
      expect(assistantErrorPair(code), code).toBeNull()
    }
  })
})
