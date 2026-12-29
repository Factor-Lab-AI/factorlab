export interface ModelPanelRect {
  left: number
  top: number
  right: number
  bottom: number
  width: number
  height: number
}

export interface ModelPanelViewport {
  left: number
  top: number
  width: number
  height: number
}

export interface ModelPanelLayoutInput {
  trigger: ModelPanelRect
  viewport: ModelPanelViewport
  naturalHeight: number
  margin?: number
  gap?: number
  desiredWidth?: number
  maxHeightCap?: number
}

export interface ModelPanelLayout {
  placement: 'above' | 'below'
  top: number
  left: number
  width: number
  maxHeight: number
  height: number
}

const DEFAULT_MARGIN = 8
const DEFAULT_GAP = 6
const DEFAULT_WIDTH = 390
const DEFAULT_MAX_HEIGHT = 360
const FALLBACK_HEIGHT = 300
const FALLBACK_WIDTH = 1024
const FALLBACK_VIEWPORT_HEIGHT = 768

function finiteOr(value: number, fallback: number): number {
  return Number.isFinite(value) ? value : fallback
}

function positiveOr(value: number, fallback: number): number {
  return Number.isFinite(value) && value > 0 ? value : fallback
}

export function computeModelPanelLayout(input: ModelPanelLayoutInput): ModelPanelLayout {
  const margin = Math.max(0, finiteOr(input.margin ?? DEFAULT_MARGIN, DEFAULT_MARGIN))
  const gap = Math.max(0, finiteOr(input.gap ?? DEFAULT_GAP, DEFAULT_GAP))
  const desiredWidth = Math.max(0, finiteOr(input.desiredWidth ?? DEFAULT_WIDTH, DEFAULT_WIDTH))
  const maxHeightCap = Math.max(0, finiteOr(input.maxHeightCap ?? DEFAULT_MAX_HEIGHT, DEFAULT_MAX_HEIGHT))
  const viewportLeft = finiteOr(input.viewport.left, 0)
  const viewportTop = finiteOr(input.viewport.top, 0)
  const viewportWidth = positiveOr(input.viewport.width, FALLBACK_WIDTH)
  const viewportHeight = positiveOr(input.viewport.height, FALLBACK_VIEWPORT_HEIGHT)
  const naturalHeight = positiveOr(input.naturalHeight, FALLBACK_HEIGHT)

  const width = Math.max(0, Math.floor(Math.min(desiredWidth, Math.max(0, viewportWidth - margin * 2))))
  const minLeft = viewportLeft + margin
  const maxLeft = Math.max(minLeft, viewportLeft + viewportWidth - margin - width)
  const left = Math.floor(Math.max(minLeft, Math.min(input.trigger.left, maxLeft)))

  const visibleHeight = Math.max(0, viewportHeight - margin * 2)
  const heightLimit = Math.min(maxHeightCap, visibleHeight)
  const roomBelow = viewportTop + viewportHeight - input.trigger.bottom - gap - margin
  const roomAbove = input.trigger.top - gap - (viewportTop + margin)
  const preferredHeight = Math.min(naturalHeight, heightLimit)
  const aboveFits = roomAbove >= preferredHeight
  const belowFits = roomBelow >= preferredHeight
  const placement: 'above' | 'below' = aboveFits
    ? 'above'
    : belowFits
      ? 'below'
      : roomAbove >= roomBelow ? 'above' : 'below'

  const availableRoom = Math.max(0, placement === 'above' ? roomAbove : roomBelow)
  const maxHeight = Math.max(0, Math.floor(Math.min(heightLimit, availableRoom)))
  const height = Math.min(Math.floor(naturalHeight), maxHeight)
  const minTop = viewportTop + margin
  const maxTop = Math.max(minTop, viewportTop + viewportHeight - margin - height)
  const rawTop = placement === 'above' ? input.trigger.top - gap - height : input.trigger.bottom + gap
  const top = Math.floor(Math.max(minTop, Math.min(rawTop, maxTop)))
  return { placement, top, left, width, maxHeight, height }
}

export interface ScrollContainerMetrics {
  scrollTop: number
  scrollHeight: number
  clientHeight: number
}

export function clampScrollTop(value: number, maxScroll: number): number {
  const max = Number.isFinite(maxScroll) ? Math.max(0, maxScroll) : 0
  if (!Number.isFinite(value)) return 0
  return Math.max(0, Math.min(Math.max(0, value), max))
}

export function revealScrollTop(
  itemTop: number,
  itemBottom: number,
  metrics: ScrollContainerMetrics,
  align: 'nearest' | 'center' = 'nearest',
): number {
  const clientHeight = Number.isFinite(metrics.clientHeight) ? Math.max(0, metrics.clientHeight) : 0
  const scrollHeight = Number.isFinite(metrics.scrollHeight) ? Math.max(0, metrics.scrollHeight) : 0
  const maxScroll = Math.max(0, scrollHeight - clientHeight)
  const current = clampScrollTop(metrics.scrollTop, maxScroll)
  if (!Number.isFinite(itemTop) || !Number.isFinite(itemBottom)) return current
  const top = itemTop
  const bottom = Math.max(top, itemBottom)
  if (align === 'center') {
    const itemHeight = bottom - top
    const centered = top - (clientHeight - itemHeight) / 2
    return Math.floor(clampScrollTop(centered, maxScroll))
  }
  if (top < current) return Math.floor(clampScrollTop(top, maxScroll))
  if (bottom > current + clientHeight) return Math.floor(clampScrollTop(bottom - clientHeight, maxScroll))
  return current
}
