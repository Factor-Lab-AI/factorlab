// @vitest-environment jsdom
import { mount } from "@vue/test-utils"
import { expect, it } from "vitest"

import PreviewCard from './CollectorPreviewCard.vue'
import { preview } from './senior-preview-fixture'
it('renders the caller-owned confirmation control', () => {
  const wrapper = mount(PreviewCard, { props: { preview }, slots: {
    default: '<button type="button" data-caller-confirm>Confirm draft</button>',
  } })
  expect(wrapper.element.querySelector('[data-caller-confirm]')?.textContent).toBe('Confirm draft')
  wrapper.unmount()
})
