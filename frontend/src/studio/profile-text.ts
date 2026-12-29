/** Reactive display adapters. Keep the profile IDs and execution settings unchanged. */
import { t } from './i18n'
import { AGENT_DEFAULT_MODEL, profileConfirmNotices } from '../team/agent-logic'
import { profileModelLabel, profileEffortLabel, replaceAgentDefaultMarker } from '../team/agent-display'
import { agentIssueEn, confirmNoticeEn, modelDetailLabelEn, profileEffortLabelEn } from '../team/i18n-text'

export function channelIssueLabel(issue: string) {
  return t(issue, agentIssueEn(issue))
}
export function handoffNotices(...params: Parameters<typeof profileConfirmNotices>) {
  return profileConfirmNotices(...params).map(notice => t(notice,confirmNoticeEn(notice)))
}
export function modelLabel(value: string) {
  return t(profileModelLabel(value),modelDetailLabelEn(value))
}
export function effortLabel(model: unknown, effort: unknown) {
  return t(profileEffortLabel(model,effort),profileEffortLabelEn(model,effort))
}
export function profileLabel(value: string) {
  return t(replaceAgentDefaultMarker(value),value.replaceAll(AGENT_DEFAULT_MODEL,'Agent default'))
}
