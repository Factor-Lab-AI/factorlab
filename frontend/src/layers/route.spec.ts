import { expect, it } from 'vitest'
import {
  booksComposeRoute,
  composeQuery,
  layerLocked,
  researchComposeRoute,
  resolveComposeRoute,
  switchableLayers,
} from './route'

it('resolves research compose routes for L2, L3 and L4 and rejects other layers', () => {
  for (const layer of ['L2', 'L3', 'L4'] as const) {
    expect(resolveComposeRoute('research', { layer })).toEqual({
      ok: true,
      query: { layer, source: '', target: '' },
    })
  }
  expect(resolveComposeRoute('research', {})).toEqual({ ok: false })
  expect(resolveComposeRoute('research', { layer: '' })).toEqual({ ok: false })
  expect(resolveComposeRoute('research', { layer: 'L5' })).toEqual({ ok: false })
  expect(resolveComposeRoute('research', { layer: 'l2' })).toEqual({ ok: false })
  expect(resolveComposeRoute('research', { layer: 'L2', source: '', target: '' })).toEqual({
    ok: true,
    query: { layer: 'L2', source: '', target: '' },
  })
})

it('resolves books compose only for L5 and trims query values', () => {
  expect(resolveComposeRoute('books', { layer: 'L5' })).toEqual({
    ok: true,
    query: { layer: 'L5', source: '', target: '' },
  })
  for (const layer of ['L2', 'L3', 'L4', '', undefined, 'l5']) {
    expect(resolveComposeRoute('books', { layer })).toEqual({ ok: false })
  }
  expect(resolveComposeRoute('research', {
    layer: ['L3'],
    source: [' run-1 '],
    target: ' plugin-a ',
    ignored: 'value',
  })).toEqual({
    ok: true,
    query: { layer: 'L3', source: 'run-1', target: 'plugin-a' },
  })
  expect(resolveComposeRoute('books', { layer: 'L5', source: 'acc-9' })).toEqual({
    ok: true,
    query: { layer: 'L5', source: 'acc-9', target: '' },
  })
})

it('builds compose queries and entry links for new and edit modes', () => {
  expect(composeQuery('L2')).toEqual({ layer: 'L2' })
  expect(composeQuery('L4', { source: ' run ', target: ' t ' })).toEqual({ layer: 'L4', source: 'run', target: 't' })
  expect(composeQuery('L5', { source: '   ', target: '' })).toEqual({ layer: 'L5' })
  expect(researchComposeRoute()).toEqual({ path: '/research/compose', query: { layer: 'L2' } })
  expect(researchComposeRoute('run-7', 'L3')).toEqual({
    path: '/research/compose',
    query: { layer: 'L3', source: 'run-7' },
  })
  expect(booksComposeRoute()).toEqual({ path: '/books/compose', query: { layer: 'L5' } })
  expect(booksComposeRoute(' acc-1 ')).toEqual({
    path: '/books/compose',
    query: { layer: 'L5', source: 'acc-1' },
  })
})

it('locks source layers and computes switchable layers', () => {
  expect(layerLocked('')).toBe(false)
  expect(layerLocked('   ')).toBe(false)
  expect(layerLocked('run-1')).toBe(true)
  expect(switchableLayers('research', '')).toEqual(['L2', 'L3', 'L4'])
  expect(switchableLayers('research', 'run-1')).toEqual([])
  expect(switchableLayers('books', '')).toEqual(['L5'])
  expect(switchableLayers('books', 'acc-1')).toEqual([])
})
