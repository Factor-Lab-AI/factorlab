import { t } from '../studio/i18n'
import type { Layer, Plugin } from './types'
import { codePair } from '../production/logic'
import { CommandNotice } from '../command-notice'

export interface PluginDraft {
  layer: Layer
  draft_id: string
  digest: string
  plugin: Plugin
  metric: string
  summary: string
  spec: { operator: string; features?: string[] }
  input_sha256: string
  skill_sha256: string
}
export interface DesignContext {
  run_id: string
  layer: Layer
  calls_enabled: boolean
  skill: { name: string; sha256: string }
}
type Pair = [string, string]
const operators: Record<Layer, Record<string, Pair>> = {
  L2: {
    price_return: ['窗口收盘收益', 'Close-to-close return'],
    intraday_return: ['日内开收盘收益', 'Open-to-close return'],
    return_spread: ['长短期收益差', 'Return spread'],
  },
  L3: {
    label_mean: ['训练折标签均值', 'Training fold mean'],
    ridge_linear: ['标准化岭回归', 'Standardized ridge regression'],
  },
  L4: {
    top_fixed_weight: ['排序选股 · 固定权重', 'Ranked picks · fixed weight'],
    top_equal_weight: ['排序选股 · 等权', 'Ranked picks · equal weight'],
  },
}
const descriptions: Record<string, Pair> = {
  price_return: ['按交易日对齐收盘价，计算区间收益。任一端缺价时留空。', 'Returns use session-aligned closing prices. Missing endpoints produce no value.'],
  intraday_return: ['用当时可见的开盘价和收盘价计算日内收益。', 'Use the open and close visible at signal time.'],
  return_spread: ['计算短窗口收益与长窗口收益之差。', 'Subtract the long-window return from the short-window return.'],
  label_mean: ['预测值为训练折内的标签均值加偏移量，缺失特征不改变预测。', 'Predict the training fold label mean plus the offset, even if features are missing.'],
  ridge_linear: ['按训练折标准化已选特征，使用岭回归预测下一期收益。', 'Standardize selected features in each training fold and fit a ridge model.'],
  top_fixed_weight: ['按分数排序，每只入选证券分配固定权重，剩余资金保留现金。', 'Rank available scores and assign fixed weights. Keep any remaining cash.'],
  top_equal_weight: ['按分数排序，将可用权重平均分给入选证券。', 'Rank available scores and split the allocation equally among selected securities.'],
}
export const examples: Record<Layer,Pair> = {
  L2:['计算过去 3 个交易日的收盘收益，比较 3 日和 5 日窗口，缺价时留空。','Compare 3- and 5-session close returns. Default to 3 sessions and skip missing endpoints.'],
  L3:['用训练折内收益均值预测下一期收益，比较 0.0 和 0.01 两个偏移量。','Predict the next return from the training fold mean. Compare offsets of 0.0 and 0.01.'],
  L4:['按分数从高到低选股，比较持有前 1 只和前 2 只，每只固定权重 0.4。','Rank by descending score. Compare holding 1 or 2 names at a fixed weight of 0.4 each.'],
}
export function title(d:PluginDraft) { return t(...operators[d.layer][d.spec.operator]) }
export function description(d:PluginDraft) { return t(...descriptions[d.spec.operator]) }
export function metricLabel(metric:string) {
  if(metric==='mean_rank_ic') return t('平均秩相关','Mean rank IC')
  if(metric==='neg_mse') return t('负均方误差','Negative MSE')
  return t('总收益率','Total return')
}
const errors:Record<string,Pair> = {
  HYPOTHESIS_SCOPE:['研究层级或运行已改变，请刷新页面。','The layer or run changed. Reload the page.'],
  HYPOTHESIS_INPUT_INVALID:['请用单行文字描述研究假设，移除路径、凭据和代码。','Use a single line without paths, credentials or code.'],
  HYPOTHESIS_BUDGET_INVALID:['每轮设计只授权一次模型调用。','Each design request allows one model call.'],
  HYPOTHESIS_INVALID_DRAFT:['预览已失效，请重新生成后启动。','This draft has expired. Generate a new draft before starting.'],
  HYPOTHESIS_REPLY_INVALID:['回复格式无效，请修改假设后手动重试。','Invalid reply. Adjust the hypothesis and retry manually.'],
  HYPOTHESIS_SPEC_INVALID:['算子或参数不受支持，请明确计算规则和候选范围。','Unsupported design. Specify the calculation and candidate values.'],
  HYPOTHESIS_UNAVAILABLE:['插件存储不可用，请检查项目目录。','Plugin storage is unavailable. Check the project directory.'],
  HYPOTHESIS_UNKNOWN:['结果待核实，请先查看操作记录与研究列表，避免重复计费。','Outcome unknown. Check the activity log and studies before retrying.'],
  INVALID_RESPONSE:['预览不完整或与当前输入不符，请重新生成。','Incomplete or mismatched preview. Generate a new draft.'],
}
export function designError(error:unknown) {
  if(error instanceof CommandNotice) return error.message
  const val=error && typeof error==='object' && 'code' in error ? error.code : ''
  const code=typeof val==='string' && /^[A-Z][A-Z0-9_]{1,63}$/.test(val)? val:'HYPOTHESIS_UNAVAILABLE'
  const pair=Object.hasOwn(errors,code)?errors[code]:codePair(code)
  return (pair ? t(...pair) : t('设计未完成，请检查模型和假设。','Check the model and hypothesis.'))+' · '+code
}
function obj(x:unknown): x is Record<string,unknown> {return !!x && typeof x==='object'&&!Array.isArray(x)}
const pin=(v:unknown):v is string=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v)
const designSkills = { L2: 'factorlab-factors', L3: 'factorlab-models', L4: 'factorlab-strategies' }
export function validContext(raw:unknown,layer:Layer,run:string):raw is DesignContext {
  return obj(raw)&&raw.layer===layer&&raw.run_id===run&&typeof raw.calls_enabled==='boolean'&&obj(raw.skill)
    &&pin(raw.skill.sha256)&&raw.skill.name===designSkills[layer]
}
export function validPreview(raw:unknown,ctx:DesignContext):raw is PluginDraft {
  if(!obj(raw)||raw.layer!==ctx.layer||!pin(raw.digest)||!pin(raw.draft_id)||!pin(raw.input_sha256)
    ||raw.skill_sha256!==ctx.skill.sha256||!obj(raw.plugin)||!obj(raw.spec)||!obj(raw.plugin.params)||!obj(raw.plugin.choices)
    ||typeof raw.summary!=='string'||typeof raw.metric!=='string'||!['mean_rank_ic','neg_mse','total_return'].includes(raw.metric)
    ||typeof raw.spec.operator!=='string'||!Object.hasOwn(operators[ctx.layer],raw.spec.operator)
    ||typeof raw.plugin.id!=='string'||!/^hyp_[0-9a-f]{16}$/.test(raw.plugin.id)
    ||typeof raw.plugin.version!=='string'||!/^1\.0\+[0-9a-f]{12}$/.test(raw.plugin.version)) return false
  const { params, choices }=raw.plugin
  const features=raw.spec.features
  return (features===undefined||Array.isArray(features)&&features.every(x=>typeof x==='string'))
    &&Object.values(params).every(x=>typeof x==='boolean'||Number.isFinite(x))
    &&Object.entries(choices).every(([k,vs])=>Object.hasOwn(params,k)&&Array.isArray(vs)&&vs.length<=16
      &&vs.includes(params[k])&&vs.every(x=>typeof x==='boolean'||Number.isFinite(x)))
}
