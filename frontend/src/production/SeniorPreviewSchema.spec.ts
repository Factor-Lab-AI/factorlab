// @vitest-environment jsdom
import { mount } from "@vue/test-utils"
import { expect, it } from "vitest"
import Card from './CollectorPreviewCard.vue'
import { preview } from './senior-preview-fixture'
it('reviews the declared column type', () => {
  const card = mount(Card, { props: { preview } })
  expect(card.element.querySelector('[data-collector-preview-schema]')?.textContent).toContain('value REAL')
  card.unmount()
})
