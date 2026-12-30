// @vitest-environment jsdom
import { mount } from "@vue/test-utils"
import { expect, it } from "vitest"
import Card from './CollectorPreviewCard.vue'
import { preview } from './senior-preview-fixture'
it('describes the local execution trust boundary', () => {
  const card = mount(Card, { props: { preview } })
  expect(card.element.querySelector('[data-collector-preview-warning]')?.textContent).toContain('非沙箱')
  card.unmount()
})
