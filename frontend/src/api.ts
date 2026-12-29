import { resultDescription } from './team/team'
import { agentErrorMessage } from './team/agent-logic'
import { CommandNotice, StudioError } from './command-notice'
import { REASON_EN } from './team/i18n-text'
import { t } from './studio/i18n'
import { apiObserver, logSession, settleTrace } from './studio/browser-log'

let session: Promise<string> | undefined
export function bootstrap() {
  return session ??= fetch('/api/session').then(async response => {
    if (!response.ok) throw new StudioError('本地会话不可用','Local session is unavailable')
    const token=String((await response.json()).csrf_token)
    logSession(token)
    return token
  }).catch(error => {session=undefined; logSession(''); throw error})
}
// A completed operation on another profile must not discard a lost receipt.
interface Operation { id: string; pending?: Promise<unknown> }
const operations = new Map<string, Map<string, Operation>>()
async function request<T>(path:string, body?:string, retry=true, method='POST'):Promise<T> {
  const token=await bootstrap()
  if (!body && path.startsWith('/api/studio/diagnostics?')) {
    await settleTrace(new URLSearchParams(path.slice(path.indexOf('?'))).get('trace_id'))
  }
  const observe=apiObserver(path,!!body)
  const response=await fetch(path,body ? {method,body,headers:{'Content-Type':'application/json','X-CSRF-Token':token}} : {})
    .catch(error=>{observe(); throw error})
  if (response.status===401 && retry) {
    logSession('')
    session=undefined
    return request<T>(path,body,false,method)
  }
  const result=await response.json().catch(error=>{observe(response,true); throw error})
  const traceId=observe(response)
  if (!response.ok || result.ok===false) {
    const code = result.code || result.error || response.status
    const agentError = typeof code === 'string' && /^AGENT_(DISABLED|SETTINGS_STALE|INVALID)$/.test(code)
    const message = agentError
      ? agentErrorMessage(code)
      : typeof code === 'string' && /^(CHANNEL|AGENT)_/.test(code)
      ? resultDescription(code)
      : [result.message,code].filter(Boolean).join(' · ')
    throw new ResponseError(message, String(code), response.status, traceId)
  }
  return result as T
}
const errors: Readonly<Record<string,string>> = {
  STALE_REVISION: 'The item has changed. Refresh and review it before retrying.',
  STALE_ATTEMPT: 'The attempt has changed. Refresh and check the latest handoff.',
  AGENT_SETTINGS_STALE: 'Agent settings changed. Refresh and try again.',
  AGENT_DISABLED: 'The selected agent is disabled.',
  AGENT_INVALID: 'Check the agent settings and refresh the catalog.',
  MODEL_CONFIRMATION_REQUIRED: 'Confirm the model calls for this run.',
  MODEL_UNAVAILABLE: 'The selected model is unavailable. Review the channel.',
  HANDOFF_MISMATCH: 'This handoff has changed. Refresh the task.',
  CALL_LIMIT: 'The call budget is exhausted. Continue manually.',
  SESSION_REQUIRED: 'Your local session expired. Reload the page.',
  CSRF_REJECTED: 'The session could not be verified. Reload the page.',
  COMMAND_CONFLICT: 'Check the previous receipt before submitting another command.',
  INVALID_COMMAND: 'Check the command fields and try again.',
  INVALID_PROFILE: 'Check the selected model configuration.',
  PREFERENCE_INVALID: 'Check the preference fields and selection.',
  STALE_PREFERENCE: 'Preferences have changed. Refresh before saving again.',
  PREFERENCE_VERSION_NOT_FOUND: 'The saved preference version could not be found.',
  PREFERENCE_CONFLICT: 'These preferences do not belong to this project or location.',
  PREFERENCE_CORRUPT: 'The saved preferences could not be verified. Check the project backup.',
  PREFERENCE_UNAVAILABLE: 'Preferences are unavailable. Check free space and directory permissions.',
  LOG_FILTER_INVALID: 'Check the log filters and time range.',
  LOG_PATH_UNSAFE: 'The project log directory cannot be used safely.',
  LOG_UNAVAILABLE: 'Diagnostics are temporarily unavailable.',
  INVALID_QUERY: 'Check the query parameters.',
  ARTIFACT_UNAVAILABLE: 'The release could not be verified.',
  TABLE_UNAVAILABLE: 'The table is temporarily unavailable.',
  TOO_LARGE: 'The request exceeds the 1 MiB limit.',
  IDEMPOTENCY_CONFLICT: 'This command was already used with different parameters.',
  PRODUCTION_INPUT_INVALID: 'Check the input text and attachments.',
  PRODUCTION_FILES_REQUIRED: 'Add the required CSV files.',
  PRODUCTION_SCOPE: 'This request is outside the supported scope.',
  PRODUCTION_UNKNOWN: 'The call outcome is not confirmed. Check the activity log and Data center list; do not resubmit.',
  PRODUCTION_SKILL_UNAVAILABLE: 'The data generation Skill is unavailable or its digest check failed.',
  PRODUCTION_INVALID_DRAFT: 'The draft is no longer valid. Generate it again.',
  PRODUCTION_UNSUPPORTED: 'Adjust the request to the supported daily operations.',
  PRODUCTION_WINDOW: 'The data range does not satisfy research window limits.',
  PRODUCTION_UNAVAILABLE: 'The production service is unavailable.',
  ASSISTANT_SCOPE: 'This chat no longer matches the layer, source or version. Re-enter from the list.',
  ASSISTANT_INVALID_DRAFT: 'The draft is no longer valid. Generate it again before starting.',
  ASSISTANT_INPUT_INVALID: 'Check the request text and try again.',
  ASSISTANT_UNSUPPORTED: 'Built-in offline rules do not support this request. Pick an example or choose a real model.',
  ASSISTANT_UNKNOWN: 'The outcome is unknown. Check the activity log and list before resubmitting.',
  ASSISTANT_SKILL_UNAVAILABLE: 'The required Skill is unavailable or its digest check failed.',
  INVALID_PARAMS: 'Check the draft parameters and choices.',
  BUDGET_LIMIT: 'The search budget exceeds the available choices.',
  INVALID_PLAN: 'The selected plan is invalid or no longer available.',
  INVALID_CONFIG: 'Check the configuration values and ranges.',
  SEARCH_SPACE_EXHAUSTED: 'No candidate combinations remain. Unlock a parameter or lower the budget.',
  ENDPOINT_CHANGED: 'The endpoint changed. Refresh and review the request.',
  PROJECT_CONFLICT: 'The project changed. Refresh before retrying.',
}
class ResponseError extends StudioError {
  readonly code: string
  constructor(message:string, code:string, public status:number, readonly traceId:string) {
    const explanation = Object.hasOwn(errors,code) ? errors[code]
      : Object.hasOwn(REASON_EN,code) ? REASON_EN[code] : 'Request failed.'
    super(message, explanation + ' · ' + code)
    this.code = code
  }
}
export const get=<T>(path:string)=>request<T>(path)
export const putPreference=<T=Record<string,unknown>>(action:string,payload:object,commandId?:string) =>
  command<T>('preferences',action,payload,commandId)
export async function command<T=Record<string,unknown>>(resource:string,action:string,payload:object,commandId?:string,onCommandId?:(id:string)=>void):Promise<T>{
  const key=resource+'/'+action
  const signature=JSON.stringify(payload)
  const group = operations.get(key) ?? new Map<string, Operation>()
  const previous = group.get(signature)
  if (previous?.pending) {
    onCommandId?.(previous.id)
    return previous.pending as Promise<T>
  }
  if (!previous && Array.from(group.values()).some(item => !item.pending) &&
     !window.confirm(t('上次操作的结果未知。请先核对记录，确认要以新参数再次提交吗？',
       'The previous result is unknown. Check the activity log first. Submit again with these new settings?'))) throw new CommandNotice('cancelled')
  const operation: Operation = previous ?? {id: commandId || crypto.randomUUID()}
  onCommandId?.(operation.id)
  const body = JSON.stringify({action,payload,command_id:operation.id})
  // All subscribers to the same command must receive the same safe outcome.
  const method = resource === 'preferences' ? 'PUT' : 'POST'
  const pending = request<T>('/api/studio/'+resource,body,true,method).catch((error: unknown) => {
    if (error instanceof ResponseError && error.status < 500) throw error
    throw new CommandNotice('unknown', error instanceof ResponseError ? error.status : undefined)
  })
  operation.pending = pending
  group.set(signature, operation)
  operations.set(key, group)
  try {
    const result = await pending
    group.delete(signature)
    return result
  } catch(error){
    if (error instanceof ResponseError) group.delete(signature)
    throw error
  } finally {
    delete operation.pending
    if (!group.size) operations.delete(key)
  }
}
