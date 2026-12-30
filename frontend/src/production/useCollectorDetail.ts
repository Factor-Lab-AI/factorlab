import { onScopeDispose, ref, watch } from 'vue'
import { collectorReadError, getCollectorDetail, getCollectorRows, isCollectorPin } from './collectors'
import type { Ref } from 'vue'
import { isBoundCollectorPage } from './collector-page-binding'
import type { CollectorDetail, CollectorRows } from './collector-types'

const pageSize = 5

function isIdentifier(value: string): boolean {
  return value.length === 64 && isCollectorPin(value)
}

export function useCollectorDetail(pin: Readonly<Ref<string>>, onClose: () => void) {
  const detail = ref<CollectorDetail | null>(null)
  const loading = ref(false)
  const error = ref('')
  const rows = ref<CollectorRows | null>(null)
  const rowsLoading = ref(false)
  const rowsError = ref('')
  const selectedPage = ref(1)
  const copyState = ref<'ready' | 'copied' | 'failed'>('ready')

  let active = true
  let detailRequest = 0
  let copyRequest = 0

  function clearCopy() {
    ++copyRequest
    copyState.value = 'ready'
  }
  let requestedPage: number | null = null
  let rowRequest = 0

  function clearRows() {
    ++rowRequest
    requestedPage = null
    rows.value = null
    rowsLoading.value = false
    rowsError.value = ''
    selectedPage.value = 1
  }

  function clearDetail() {
    clearCopy()
    clearRows()
    detail.value = null
    loading.value = false
    error.value = ''
  }

  async function refresh() {
    if (!active) return
    const request = ++detailRequest
    clearDetail()
    const source = pin.value
    if (!isIdentifier(source)) {
      error.value = 'INVALID_RESPONSE'
      return
    }
    loading.value = true
    try {
      const result = await getCollectorDetail(source)
      if (request !== detailRequest) return
      if (result.pin !== source || !isIdentifier(result.script_sha256)
        || (result.latest && !isIdentifier(result.latest.release_sha256))) {
        error.value = 'INVALID_RESPONSE'
        return
      }
      detail.value = result
      if (result.status !== 'integrity_error') void loadRows(1)
    } catch (caught) {
      if (request !== detailRequest) return
      error.value = collectorReadError(caught)
    } finally {
      if (request === detailRequest) loading.value = false
    }
  }

  const stopWatching = watch(pin, refresh, { immediate: true, flush: 'sync' })

  async function loadRows(page: number) {
    if (!Number.isSafeInteger(page) || page < 1) return
    const current = detail.value
    if (!current?.latest || current.status === 'saved') return
    const request = ++rowRequest
    requestedPage = page
    rowsError.value = ''
    rowsLoading.value = true
    try {
      const result = await getCollectorRows(current.pin, page, pageSize, current.latest.release_sha256)
      if (request !== rowRequest) return
      if (!isBoundCollectorPage(result, current.latest, page, pageSize)) {
        rows.value = null
        rowsError.value = 'INVALID_RESPONSE'
        return
      }
      rows.value = result
      selectedPage.value = page
    } catch (caught) {
      if (request !== rowRequest) return
      rows.value = null
      rowsError.value = collectorReadError(caught)
    } finally {
      if (request === rowRequest) rowsLoading.value = false
    }
  }
  async function retryRows() {
    if (requestedPage !== null && rowsError.value) await loadRows(requestedPage)
  }
  function deactivate() {
    active = false
    stopWatching()
    ++detailRequest
    clearDetail()
  }

  onScopeDispose(deactivate)

  function close() {
    if (!active) return
    deactivate()
    onClose()
  }
  async function copySummary(text: string) {
    if (!active) return
    const request = ++copyRequest
    let result: 'copied' | 'failed'
    try {
      await navigator.clipboard.writeText(text)
      result = 'copied'
    } catch {
      result = 'failed'
    }
    if (request === copyRequest) copyState.value = result
  }

  return {
    detail, loading, error, rows, rowsLoading, rowsError, selectedPage, copyState, pageSize,
    refresh, loadRows, retryRows, close, copySummary,
  }
}
