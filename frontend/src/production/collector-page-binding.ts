import type { CollectorLatest, CollectorRows } from './collector-types'

/** Accept only the requested page of the verified release, including empty pages beyond its end. */
export function isBoundCollectorPage(
  response: CollectorRows,
  latest: CollectorLatest,
  page: number,
  pageSize: number,
): boolean {
  if (response.release_sha256 !== latest.release_sha256 || response.table !== latest.table
    || response.page !== page || response.page_size !== pageSize
    || !Number.isSafeInteger(response.total) || response.total < 0 || response.total !== latest.row_count) {
    return false
  }

  const columnsMatch = response.columns.length === latest.columns.length
    && response.columns.every((column, index) => {
      const expected = latest.columns[index]
      return column.name === expected.name && column.type === expected.type
    })
  const remaining = Math.max(0, latest.row_count - (page - 1) * pageSize)
  return columnsMatch && response.rows.length === Math.min(remaining, pageSize)
    && response.rows.every(row => Object.keys(row).length === latest.columns.length
      && latest.columns.every(column => Object.hasOwn(row, column.name)))
}
