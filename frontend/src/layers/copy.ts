// Localized assistant error messages; unknown codes return null so callers fall back.
type Pair = readonly [string, string]

const ERROR_TEXT: Record<string, Pair> = {
  STATE_LOCKED: [
    '其他操作正在使用此账户。请稍后重新确认启动。',
    'The account is busy. Confirm the start again in a moment.',
  ],
  ASSISTANT_SCOPE: [
    '当前层、来源或版本不匹配，请返回重新进入。',
    'The layer, source or version does not match. Go back and enter again.',
  ],
  ASSISTANT_INVALID_DRAFT: [
    '草稿已失效，请重新生成后再启动。',
    'The draft is no longer valid. Generate it again before starting.',
  ],
  ASSISTANT_INPUT_INVALID: [
    '需求内容或输入格式无效，请调整后重试。',
    'The request content or input format is invalid. Adjust it and try again.',
  ],
  ASSISTANT_UNSUPPORTED: [
    '内置离线规则不支持该需求。请点示例建议，或改用实际模型。',
    'Built-in offline rules do not support this request. Pick an example suggestion or switch to a real model.',
  ],
  ASSISTANT_UNKNOWN: [
    '调用结果尚未确认。请先核对操作记录，不要重复提交。',
    'The call outcome is not confirmed. Check the activity log first and do not resubmit.',
  ],
  ASSISTANT_SKILL_UNAVAILABLE: [
    '助手 Skill 不可用或摘要校验失败，无法进入对话。',
    'The assistant Skill is unavailable or its digest check failed; chat is blocked.',
  ],
  INVALID_PARAMS: [
    '参数不在项目声明的可选范围内。',
    'The parameters are outside the project-declared choices.',
  ],
  BUDGET_LIMIT: [
    '试验预算超出允许范围或上限。',
    'The trial budget is outside the allowed range or limit.',
  ],
  INVALID_PLAN: [
    '所选模拟计划不可用或参数不匹配。',
    'The selected simulation plan is unavailable or does not match the parameters.',
  ],
  INVALID_CONFIG: [
    '配置无效，请检查字段类型与范围。',
    'The configuration is invalid. Check field types and ranges.',
  ],
  SEARCH_SPACE_EXHAUSTED: [
    '搜索空间已耗尽，无法满足预算或约束。',
    'The search space is exhausted and cannot satisfy the budget or constraints.',
  ],
  ENDPOINT_CHANGED: [
    '模型端点已变更，请刷新后重新确认。',
    'The model endpoint changed. Refresh and confirm again.',
  ],
  PROJECT_CONFLICT: [
    '项目或运行已变化，请返回重新进入。',
    'The project or run has changed. Return and enter again.',
  ],
  IDEMPOTENCY_CONFLICT: [
    '相同命令编号对应不同的参数，请核对操作记录。',
    'The same command ID was used with different parameters. Check the activity log.',
  ],
  MODEL_CALLS_DISABLED: [
    '宿主未开启模型调用，请使用内置离线规则。',
    'Model calls are disabled by the host. Use the built-in offline rules.',
  ],
  MODEL_UNAVAILABLE: [
    '所选模型不可用，请重新选择，不会自动切换。',
    'The selected model is unavailable. Choose another model; switching is never automatic.',
  ],
  MODEL_CONFIRMATION_REQUIRED: [
    '本轮未获发送授权。请核对发送范围后重新发送。',
    'This turn was not authorized. Review the scope and send again.',
  ],
  CHANNEL_REVISION_STALE: [
    '模型通道已更新，请刷新后重新选择。',
    'The model channel changed. Refresh and choose again.',
  ],
}

export function assistantErrorPair(code: string): readonly [string, string] | null {
  return Object.hasOwn(ERROR_TEXT, code) ? ERROR_TEXT[code] : null
}
