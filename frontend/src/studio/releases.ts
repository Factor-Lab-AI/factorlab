import { ChartNoAxesCombined, Cpu, Database, FlaskConical, GitBranch, Layers } from 'lucide-vue-next'
import { t } from './i18n'
import { get } from '../api'
export interface Release {
  name: string
  kind: string
  version: string
  release_sha256: string
  tables: string[]
}
const layers = [
  ['dataset','行情数据','Market data',Database,'blue'],
  ['factor','因子','Factors',FlaskConical,'cyan'],
  ['model','模型','Models',Cpu,'violet'],
  ['strategy','策略','Strategy',GitBranch,'amber'],
  ['simulation','回放','Replay',ChartNoAxesCombined,'mint'],
] as const
export function layerMeta(kind:string) {
  const index=layers.findIndex(item=>item[0]===kind)
  const layer=layers[index]
  return layer ? {label:t(layer[1],layer[2]),tag:'L'+(index+1),icon:layer[3],color:layer[4],index} :
    {label:kind,tag:'',icon:Layers,color:'blue',index:layers.length}
}
export async function readReleases() {
  const all:Release[]=[]
  for(let page=1; ;page++){
    const result=await get<{items:Release[],total:number}>('/api/artifacts?page_size=100&page='+page)
    if(!result.items?.length)break
    all.push(...result.items)
    if(!result.total || all.length>=result.total)break
  }
  return all.sort((a,b)=>layerMeta(a.kind).index-layerMeta(b.kind).index)
}
export function version(release: Release) {
  return release.version.length>12?release.version.slice(0,12)+'…':release.version
}
