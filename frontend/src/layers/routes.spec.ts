import { expect, it } from 'vitest'
import { routes } from '../routes'
import { resolveComposeRoute } from './route'

function record(path: string) {
  return routes.find(route => route.path === path)
}

it('registers the L2–L5 compose pages without changing existing studio paths', async () => {
  const research = record('/research/compose')
  const books = record('/books/compose')
  expect(research).toBeDefined()
  expect(books).toBeDefined()
  const researchComponent = await (research!.component as () => Promise<{ default: unknown }>)()
  const booksComponent = await (books!.component as () => Promise<{ default: unknown }>)()
  const compose = await import('./ComposePage.vue')
  expect(researchComponent.default).toBe(compose.default)
  expect(booksComponent.default).toBe(compose.default)
  for (const path of ['/', '/research', '/books', '/data', '/data/produce', '/settings', '/records', '/help']) {
    expect(record(path), `missing route ${path}`).toBeDefined()
  }
  expect(record('/:pathMatch(.*)*')).toMatchObject({ redirect: '/' })
})

it('keeps compose route component shared between research and books entries', () => {
  expect(resolveComposeRoute('research', { layer: 'L2' }).ok).toBe(true)
  expect(resolveComposeRoute('books', { layer: 'L5' }).ok).toBe(true)
})
