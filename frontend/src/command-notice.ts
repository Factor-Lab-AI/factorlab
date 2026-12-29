import { t } from './studio/i18n'

/** Keep both renderings so a cached error can be read in the current language. */
export class StudioError extends Error {
  constructor(readonly zh: string, readonly en: string) {
    super()
    Object.defineProperty(this, 'message', { configurable:true, get:() => t(zh,en) })
  }
}

/** Neither a local cancellation nor a lost receipt tells us the model failed. */
export class CommandNotice extends StudioError {
  constructor(readonly kind: 'cancelled' | 'unknown', readonly status?: number) {
    super(
      kind==='cancelled'
        ? '本次未提交，请核对上次操作。'
        : `未收到有效回执${status?'（HTTP '+status+'）':''}，结果尚未确认。请先核对操作记录，避免重复提交。`,
      kind==='cancelled'
        ? 'Request not submitted. Check the previous operation.'
        : `No valid receipt${status?' (HTTP '+status+')':''}. The outcome is unknown. Check the activity log before resubmitting.`,
    )
  }
}
