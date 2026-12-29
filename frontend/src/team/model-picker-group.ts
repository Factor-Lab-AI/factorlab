let closeOpen: (() => void) | null = null

export function openModelPicker(close: () => void) {
  if (closeOpen && closeOpen !== close) closeOpen()
  closeOpen = close
}

export function closeModelPicker(close: () => void) {
  if (closeOpen === close) closeOpen = null
}