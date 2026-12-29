import { expect, it } from 'vitest'
// @ts-expect-error Node built-in fs is available in Vitest without node types in the app tsconfig.
import { readFileSync } from 'node:fs'

const css = readFileSync(new URL('./compose.css', import.meta.url), 'utf8')

it('uses fixed in-viewport picker panels above the chat container', () => {
  expect(css).toMatch(/\.compose-page\s+\.pick-panel[\s\S]*?position:\s*fixed/)
  expect(css).not.toMatch(/\.composer\s+\.pick-panel\s*\{[^}]*position:\s*absolute/)
  const z = css.match(/\.compose-page\s+\.pick-panel[\s\S]*?z-index:\s*(\d+)/)
  expect(z).not.toBeNull()
  expect(Number(z![1])).toBeGreaterThanOrEqual(50)
  expect(css).toMatch(/\.compose-page\s+\.pick-panel[\s\S]*?overscroll-behavior:\s*contain/)
})

it('styles suggestion chips as reachable buttons with spacing and mobile rules', () => {
  expect(css).toMatch(/\.suggestion-chip\s*\{[\s\S]*?min-height:\s*(3[4-9]|4\d)px/)
  expect(css).toMatch(/\.suggestion-chip\s*\{[\s\S]*?border:\s*1px solid/)
  expect(css).toMatch(/\.suggestion-chip\s*\{[\s\S]*?border-radius:\s*\d+px/)
  expect(css).toMatch(/\.suggestion-chip\s*\{[\s\S]*?background:\s*#/)
  expect(css).toMatch(/\.suggestion-chip\s*\{[\s\S]*?padding:\s*\d+px/)
  expect(css).toMatch(/\.suggestion-chip[\s\S]*?focus-visible/)
  expect(css).toMatch(/\.compose-page\s+\.work-body\.empty[\s\S]*?overflow-x:\s*hidden/)
})

it('keeps context chips on one shrinking line with truncated labels on narrow screens', () => {
  expect(css).toMatch(/\.compose-page\s+\.context-line[\s\S]*?flex-wrap:\s*nowrap/)
  expect(css).toMatch(/\.compose-page\s+\.target-trigger[\s\S]*?min-width:\s*0/)
  expect(css).toMatch(/\.compose-page\s+\.target-trigger span[\s\S]*?text-overflow:\s*ellipsis/)
  expect(css).toMatch(/\.compose-page\s+\.skill-chip[\s\S]*?text-overflow:\s*ellipsis/)
  expect(css).toMatch(/@media\s*\(max-width:\s*380px\)/)
})

it('wraps the send scope disclosure safely on narrow screens', () => {
  expect(css).toMatch(/\.compose-page\s+:deep\(\[data-send-scope\]\)\s*\{[\s\S]*?min-width:\s*0/)
  expect(css).toMatch(/\.compose-page\s+\.confirm-data\s*\{[\s\S]*?min-width:\s*0/)
  expect(css).toMatch(/\.compose-page\s+\.confirm-data\s+\.notice-copy\s*\{[\s\S]*?overflow-wrap:\s*anywhere/)
  const start = css.indexOf('@media (max-width: 520px)')
  const end = css.indexOf('@media (max-width: 380px)')
  expect(start).toBeGreaterThan(-1)
  expect(end).toBeGreaterThan(start)
  const mobile = css.slice(start, end)
  expect(mobile).toMatch(/\.confirm-data\s+\.notice-copy\s*\{[^}]*overflow-wrap:\s*anywhere/)
  expect(mobile).toMatch(/\.confirm-value[\s\S]*?overflow-wrap:\s*anywhere/)
})
