// @vitest-environment jsdom
import { mount } from "@vue/test-utils"
import { expect, it } from "vitest"
import Card from './CollectorPreviewCard.vue'
import { preview } from './senior-preview-fixture'
it('renders the script without losing its last newline', () => {
  const card = mount(Card, { props: { preview } })
  expect(card.element.querySelector('[data-collector-preview-script]')?.textContent).toBe(preview.script)
  card.unmount()
})
