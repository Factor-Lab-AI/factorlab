// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { expect, it } from 'vitest'
import CollectorPreviewCard from './CollectorPreviewCard.vue'
import { preview } from './senior-preview-fixture'

it('shows the full pin of the draft under review', () => {
  const card = mount(CollectorPreviewCard, { props: { preview } })
  expect(card.element.querySelector('[data-collector-preview-pin]')?.textContent).toBe(preview.pin)
  card.unmount()
})
