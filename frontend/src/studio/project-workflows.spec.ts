import { describe, it, expect } from 'vitest'
import { articles } from './articles'
import { normalizeTopic, type GuideTopic } from './guide'
import { searchTopics, topicLink } from './navigation'

describe('Studio project workflows',()=>{
  it('explains bounded plugin design and explicit registration separately from parameter tuning',()=>{
    expect(searchTopics('从假设生成')).toContain('research')
    for(const i of [0,1]) {
      const text=articles.research.steps.map(step=>step[i]).join(' ')
      for(const word of (i?['From hypothesis','Existing plugins','Generate plugin','Confirm start','trial budget']:['从假设生成','已有插件','生成插件','确认启动','试验预算']))expect(text).toContain(word)
    }
  })
  it('connects project versions with the history section and names the limits of a restore',()=>{
    const id=normalizeTopic('history')
    expect(id).toBe('history')
    expect(topicLink[id]).toBe('/settings')
    expect(searchTopics('偏好 历史')).toContain(id)
    expect(searchTopics('preference history')).toContain(id)
    const article=articles[id as GuideTopic]
    expect(article.steps.flat().join(' ')).toContain('授权')
    expect(article.steps.flat().join(' ')).toContain('restart')
  })
  it('lets users find the same trace by ID on the command line and in the activity log',()=>{
    for(const i of [0,1]) {
      const text=articles.records.steps.map(step=>step[i]).join(' ')
      for(const word of ['artifacts/logs','factorlab logs','--trace-id','100 MB',i?'7 days':'7 天',i?'model':'模型'])expect(text).toContain(word)
    }
    expect(searchTopics('追踪 ID')).toContain('records')
  })
})
