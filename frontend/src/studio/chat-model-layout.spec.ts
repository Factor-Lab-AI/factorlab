import { describe, expect, it } from 'vitest'
import {
  clampScrollTop, computeModelPanelLayout, revealScrollTop, type ModelPanelLayoutInput,
} from './chat-model-layout'

function input(over: Partial<ModelPanelLayoutInput> = {}): ModelPanelLayoutInput {
  return {
    trigger: { left: 300, top: 500, right: 440, bottom: 532, width: 140, height: 32 },
    viewport: { left: 0, top: 0, width: 1024, height: 768 },
    naturalHeight: 260,
    ...over,
  }
}

describe('computeModelPanelLayout', () => {
  it('prefers opening above the trigger when the space above fits and aligns inside the viewport', () => {
    const layout = computeModelPanelLayout(input())
    expect(layout.placement).toBe('above')
    expect(layout.height).toBe(260)
    expect(layout.maxHeight).toBe(360)
    expect(layout.top).toBe(234)
    expect(layout.left).toBe(300)
    expect(layout.width).toBe(390)
    expect(layout.top).toBeLessThan(500)
    expect(layout.top + layout.height).toBeLessThanOrEqual(768 - 8)
  })

  it('opens below when above is insufficient and clamps right and bottom edges', () => {
    const layout = computeModelPanelLayout(input({
      trigger: { left: 900, top: 70, right: 1050, bottom: 105, width: 150, height: 35 },
      naturalHeight: 300,
    }))
    expect(layout.placement).toBe('below')
    expect(layout.top).toBe(111)
    expect(layout.maxHeight).toBe(360)
    expect(layout.height).toBe(300)
    expect(layout.width).toBe(390)
    expect(layout.left).toBe(1024 - 8 - 390)
    expect(layout.left).toBeGreaterThanOrEqual(8)
    expect(layout.left + layout.width).toBeLessThanOrEqual(1024 - 8)
    expect(layout.top + Math.min(layout.maxHeight, 300)).toBeLessThanOrEqual(768 - 8)
  })

  it('uses the larger side with bounded height and narrow width when neither side fits on a mobile viewport', () => {
    const layout = computeModelPanelLayout(input({
      trigger: { left: 100, top: 200, right: 220, bottom: 230, width: 120, height: 30 },
      viewport: { left: 0, top: 0, width: 360, height: 480 },
      naturalHeight: 300,
    }))
    expect(layout.placement).toBe('below')
    expect(layout.width).toBe(344)
    expect(layout.left).toBe(8)
    expect(layout.left + layout.width).toBeLessThanOrEqual(360 - 8)
    expect(layout.maxHeight).toBe(236)
    expect(layout.height).toBe(236)
    expect(layout.top).toBe(236)
    expect(layout.top + layout.height).toBeLessThanOrEqual(480 - 8)
  })

  it('clamps inside an offset visual viewport and handles off-screen triggers', () => {
    const low = computeModelPanelLayout(input({
      trigger: { left: 0, top: 10, right: 100, bottom: 110, width: 100, height: 100 },
      viewport: { left: 20, top: 30, width: 300, height: 400 },
      naturalHeight: 200,
    }))
    expect(low.placement).toBe('below')
    expect(low.width).toBe(284)
    expect(low.left).toBe(28)
    expect(low.left + low.width).toBeLessThanOrEqual(20 + 300 - 8)
    expect(low.top).toBeGreaterThanOrEqual(30 + 8)
    expect(low.top + low.height).toBeLessThanOrEqual(30 + 400 - 8)
    expect(low.maxHeight).toBe(306)
    expect(low.height).toBe(200)

    const high = computeModelPanelLayout(input({
      trigger: { left: 40, top: 390, right: 140, bottom: 490, width: 100, height: 100 },
      viewport: { left: 20, top: 30, width: 500, height: 400 },
      naturalHeight: 200,
    }))
    expect(high.placement).toBe('above')
    expect(high.top).toBeGreaterThanOrEqual(30 + 8)
    expect(high.top + high.height).toBeLessThanOrEqual(30 + 400 - 8)
    expect(high.left).toBe(40)
  })

  it('falls back to a default natural height and honors custom margin, gap, width and height limits', () => {
    const layout = computeModelPanelLayout(input({
      trigger: { left: 100, top: 400, right: 220, bottom: 430, width: 120, height: 30 },
      viewport: { left: 0, top: 0, width: 800, height: 600 },
      naturalHeight: 0,
      margin: 12,
      gap: 4,
      desiredWidth: 500,
      maxHeightCap: 280,
    }))
    expect(layout.placement).toBe('above')
    expect(layout.width).toBe(500)
    expect(layout.maxHeight).toBe(280)
    expect(layout.height).toBe(280)
    expect(layout.top).toBe(400 - 4 - 280)
    expect(layout.top).toBeGreaterThanOrEqual(12)
    expect(layout.left + layout.width).toBeLessThanOrEqual(800 - 12)
  })

  it('never overflows tiny viewports and clamps zero/negative available space', () => {
    const tiny = computeModelPanelLayout(input({
      trigger: { left: 0, top: 0, right: 40, bottom: 20, width: 40, height: 20 },
      viewport: { left: 0, top: 0, width: 100, height: 80 },
      naturalHeight: 260,
    }))
    expect(tiny.width).toBe(84)
    expect(tiny.left).toBe(8)
    expect(tiny.left + tiny.width).toBeLessThanOrEqual(100 - 8)
    expect(tiny.height).toBeLessThanOrEqual(80 - 16)
    expect(tiny.top).toBeGreaterThanOrEqual(8)
    expect(tiny.top + tiny.height).toBeLessThanOrEqual(80 - 8)

    const noRoom = computeModelPanelLayout(input({
      trigger: { left: 50, top: 10, right: 150, bottom: 40, width: 100, height: 30 },
      viewport: { left: 0, top: 0, width: 200, height: 60 },
      naturalHeight: 300,
      margin: 8,
      gap: 6,
    }))
    // Above: 10 - 6 - 8 = -4, below: 60 - 40 - 6 - 8 = 6; both clamped to non-negative height.
    expect(noRoom.maxHeight).toBe(6)
    expect(noRoom.height).toBe(6)
    expect(noRoom.top).toBeGreaterThanOrEqual(8)
    expect(noRoom.top + noRoom.height).toBeLessThanOrEqual(60 - 8)
  })
})

describe('scroll containment helpers', () => {
  it('clamps scrollTop to valid bounds and tolerates invalid numbers', () => {
    expect(clampScrollTop(-5, 100)).toBe(0)
    expect(clampScrollTop(40, 100)).toBe(40)
    expect(clampScrollTop(200, 100)).toBe(100)
    expect(clampScrollTop(Number.NaN, 100)).toBe(0)
    expect(clampScrollTop(10, -20)).toBe(0)
    expect(clampScrollTop(10, Number.NaN)).toBe(0)
  })

  it('reveals rows nearest inside their container and supports centering without page scroll', () => {
    const base = { scrollTop: 100, scrollHeight: 1000, clientHeight: 200 }
    expect(revealScrollTop(150, 190, base, 'nearest')).toBe(100)
    expect(revealScrollTop(20, 60, base, 'nearest')).toBe(20)
    expect(revealScrollTop(320, 360, base, 'nearest')).toBe(160)
    expect(revealScrollTop(900, 940, base, 'nearest')).toBe(740)
    expect(revealScrollTop(480, 520, base, 'center')).toBe(400)
    expect(revealScrollTop(0, 40, { ...base, scrollTop: 0 }, 'center')).toBe(0)
    expect(revealScrollTop(960, 1000, base, 'center')).toBe(800)
  })

  it('handles zero or invalid metrics and tiny containers safely', () => {
    const empty = { scrollTop: 0, scrollHeight: 0, clientHeight: 0 }
    expect(revealScrollTop(10, 50, empty)).toBe(0)
    expect(revealScrollTop(10, 50, { scrollTop: -10, scrollHeight: 200, clientHeight: 100 }, 'center')).toBe(0)
    expect(revealScrollTop(120, 120, { scrollTop: 50, scrollHeight: 200, clientHeight: 100 }, 'nearest')).toBe(50)
    expect(revealScrollTop(Number.NaN, Number.NaN, { scrollTop: 20, scrollHeight: 200, clientHeight: 100 }, 'nearest')).toBe(20)
  })
})

describe('visual viewport height bounds', () => {
  it('caps maxHeight and height inside the visual viewport after both margins for the reported keyboard case', () => {
    const layout = computeModelPanelLayout(input({
      trigger: { left: 8, top: 531, right: 374, bottom: 571, width: 366, height: 40 },
      viewport: { left: 0, top: 135, width: 390, height: 260 },
      naturalHeight: 340,
    }))
    expect(layout.placement).toBe('above')
    expect(layout.maxHeight).toBe(244)
    expect(layout.height).toBe(244)
    expect(layout.top).toBe(143)
    expect(layout.top).toBeGreaterThanOrEqual(135 + 8)
    expect(layout.top + layout.height).toBeLessThanOrEqual(135 + 260 - 8)
  })

  it('never lets the panel exceed visual viewport height minus margins across short viewports', () => {
    for (const [height, offsetTop] of [[345, 0], [282, 83], [260, 135], [330, 322]] as const) {
      for (const naturalHeight of [260, 300, 340, 500]) {
        const layout = computeModelPanelLayout(input({
          trigger: { left: 8, top: 531, right: 374, bottom: 571, width: 366, height: 40 },
          viewport: { left: 0, top: offsetTop, width: 390, height },
          naturalHeight,
        }))
        const available = height - 16
        expect(layout.maxHeight).toBeLessThanOrEqual(available)
        expect(layout.height).toBeLessThanOrEqual(available)
        expect(layout.height).toBeLessThanOrEqual(layout.maxHeight)
        expect(layout.top).toBeGreaterThanOrEqual(offsetTop + 8)
        expect(layout.top + layout.height).toBeLessThanOrEqual(offsetTop + height - 8)
      }
    }
  })

  it('keeps the constrained panel inside the visual viewport when the trigger is entirely above or below it', () => {
    const viewport = { left: 0, top: 135, width: 390, height: 260 }
    const below = computeModelPanelLayout(input({
      trigger: { left: 8, top: 600, right: 128, bottom: 640, width: 120, height: 40 },
      viewport,
      naturalHeight: 340,
    }))
    expect(below.placement).toBe('above')
    expect(below.maxHeight).toBe(244)
    expect(below.height).toBe(244)
    expect(below.top).toBe(143)
    expect(below.top + below.height).toBeLessThanOrEqual(135 + 260 - 8)

    const above = computeModelPanelLayout(input({
      trigger: { left: 8, top: 0, right: 128, bottom: 40, width: 120, height: 40 },
      viewport,
      naturalHeight: 340,
    }))
    expect(above.placement).toBe('below')
    expect(above.maxHeight).toBe(244)
    expect(above.height).toBe(244)
    expect(above.top).toBe(143)
    expect(above.top + above.height).toBeLessThanOrEqual(135 + 260 - 8)
  })

  it('honors custom margins and keeps zero height when the viewport is smaller than both margins', () => {
    const custom = computeModelPanelLayout(input({
      trigger: { left: 8, top: 531, right: 374, bottom: 571, width: 366, height: 40 },
      viewport: { left: 0, top: 135, width: 390, height: 260 },
      naturalHeight: 340,
      margin: 20,
    }))
    expect(custom.maxHeight).toBe(220)
    expect(custom.height).toBe(220)
    expect(custom.top).toBe(155)
    expect(custom.top + custom.height).toBeLessThanOrEqual(135 + 260 - 20)

    const tiny = computeModelPanelLayout(input({
      trigger: { left: 8, top: 100, right: 128, bottom: 140, width: 120, height: 40 },
      viewport: { left: 0, top: 135, width: 390, height: 10 },
      naturalHeight: 340,
    }))
    expect(tiny.maxHeight).toBe(0)
    expect(tiny.height).toBe(0)
  })
})
