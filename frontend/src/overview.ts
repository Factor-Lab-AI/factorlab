interface Item {state:string}
export function summary(jobs:Item[],accounts:Item[]){
  return {
    running:jobs.filter(x=>['queued','running'].includes(x.state)).length,
    waiting:jobs.filter(x=>x.state==='waiting').length,
    books:accounts.filter(x=>x.state==='running').length
  }
}
export function percentages(values:number[]){
  if(!values.length || !values[0] || !values.every(Number.isFinite))return []
  return values.map(x=>100*(x/values[0]-1))
}
export const status:Record<string,string>={running:'运行中',waiting:'待交接',queued:'排队中',completed:'已完成',failed:'失败',stopped:'已停止',paused:'已暂停',error:'异常'}
export const labels:Record<string,string>={dataset:'数据',factor:'因子',model:'模型',strategy:'策略',simulation:'回放'}
export type { StudioOptions as Options } from './research/types'
