export interface ScriptDiffLine {
  kind: 'same' | 'add' | 'remove'
  text: string
}

function splitLines(text: string): string[] {
  if (text === '') return []
  const lines = text.split('\n')
  if (lines[lines.length - 1] === '') lines.pop()
  return lines
}

function pushRemaining(target: ScriptDiffLine[], lines: string[], from: number, kind: 'add' | 'remove'): void {
  for (let index = from; index < lines.length; index++) {
    target.push({ kind, text: lines[index] })
  }
}

export function diffScript(previous: string, next: string): ScriptDiffLine[] {
  const before = splitLines(previous)
  const after = splitLines(next)
  const rows = before.length
  const cols = after.length
  const lcs: number[][] = Array.from({ length: rows + 1 }, () => new Array<number>(cols + 1).fill(0))
  for (let i = rows - 1; i >= 0; i--) {
    for (let j = cols - 1; j >= 0; j--) {
      lcs[i][j] = before[i] === after[j]
        ? lcs[i + 1][j + 1] + 1
        : Math.max(lcs[i + 1][j], lcs[i][j + 1])
    }
  }
  const result: ScriptDiffLine[] = []
  let i = 0
  let j = 0
  while (i < rows && j < cols) {
    if (before[i] === after[j]) {
      result.push({ kind: 'same', text: before[i] })
      i++
      j++
    } else if (lcs[i + 1][j] >= lcs[i][j + 1]) {
      result.push({ kind: 'remove', text: before[i] })
      i++
    } else {
      result.push({ kind: 'add', text: after[j] })
      j++
    }
  }
  pushRemaining(result, before, i, 'remove')
  pushRemaining(result, after, j, 'add')
  return result
}
