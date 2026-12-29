import {it,expect} from 'vitest'
import {summary, percentages} from './overview'
it('renders the replay relative to its first observed point',()=>{
  expect(percentages([])).toEqual([])
  expect(percentages([0,2])).toEqual([])
  expect(percentages([100,110,90]).map(x=>Math.round(x))).toEqual([0,10,-10])
  expect(percentages([500,Infinity])).toEqual([])
})
it('counts only active accounts and unfinished research',()=>{
  expect(summary([{state:'waiting'},{state:'completed'},{state:'queued'}],[{state:'stopped'},{state:'running'}])).toEqual({waiting:1,running:1,books:1})
})
