import { describe, expect, it } from 'vitest'
import { diffScript, type ScriptDiffLine } from './preview-diff'

// Independent oracle: split the same way the contract describes (empty = 0 lines,
// one trailing newline is a terminator, every other byte is kept literally).
function lines(text: string): string[] {
  if (text === '') return []
  const parts = text.split('\n')
  if (parts[parts.length - 1] === '') parts.pop()
  return parts
}

function lcsLength(a: string[], b: string[]): number {
  const table: number[][] = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0))
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      table[i][j] = a[i] === b[j] ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1])
    }
  }
  return table[0][0]
}

function applyDiff(previous: string, next: string, diff: ScriptDiffLine[]): void {
  const source = lines(previous)
  const rebuilt: string[] = []
  let cursor = 0
  for (const line of diff) {
    if (line.kind === 'remove') {
      expect(line.text).toBe(source[cursor])
      cursor++
    } else if (line.kind === 'same') {
      expect(line.text).toBe(source[cursor])
      rebuilt.push(line.text)
      cursor++
    } else {
      rebuilt.push(line.text)
    }
  }
  expect(cursor).toBe(source.length)
  expect(rebuilt).toEqual(lines(next))
}

describe('diffScript', () => {
  it('treats an empty previous script as all additions', () => {
    expect(diffScript('', 'def build():\n    return data')).toEqual([
      { kind: 'add', text: 'def build():' },
      { kind: 'add', text: '    return data' },
    ])
    expect(diffScript('', 'one\n')).toEqual([{ kind: 'add', text: 'one' }])
    expect(diffScript('', '\n')).toEqual([{ kind: 'add', text: '' }])
    expect(diffScript('', '')).toEqual([])
    // Empty previous is not the same thing as content that happens to be identical.
    expect(diffScript('one', 'one')).toEqual([{ kind: 'same', text: 'one' }])
  })

  it('marks identical scripts as same without trimming or producing a trailing blank line', () => {
    const script = 'line one\n\n  indented  \nlast'
    expect(diffScript(script, script)).toEqual(
      lines(script).map((text): ScriptDiffLine => ({ kind: 'same', text })),
    )
    expect(diffScript('a\nb\n', 'a\nb\n')).toEqual([
      { kind: 'same', text: 'a' },
      { kind: 'same', text: 'b' },
    ])
    expect(diffScript('a\nb', 'a\nb\n')).toEqual([
      { kind: 'same', text: 'a' },
      { kind: 'same', text: 'b' },
    ])
  })

  it('adds lines in place for pure insertion', () => {
    expect(diffScript('a\nb', 'a\nx\nb')).toEqual([
      { kind: 'same', text: 'a' },
      { kind: 'add', text: 'x' },
      { kind: 'same', text: 'b' },
    ])
    expect(diffScript('a\nb', 'a\nb\nc\nd')).toEqual([
      { kind: 'same', text: 'a' },
      { kind: 'same', text: 'b' },
      { kind: 'add', text: 'c' },
      { kind: 'add', text: 'd' },
    ])
  })

  it('removes lines in place for pure deletion', () => {
    expect(diffScript('a\nx\nb', 'a\nb')).toEqual([
      { kind: 'same', text: 'a' },
      { kind: 'remove', text: 'x' },
      { kind: 'same', text: 'b' },
    ])
    expect(diffScript('a\nx\nb', 'b')).toEqual([
      { kind: 'remove', text: 'a' },
      { kind: 'remove', text: 'x' },
      { kind: 'same', text: 'b' },
    ])
  })

  it('reports removals before additions for a modified line in the middle', () => {
    expect(diffScript('a\nb\nc', 'a\nB\nc')).toEqual([
      { kind: 'same', text: 'a' },
      { kind: 'remove', text: 'b' },
      { kind: 'add', text: 'B' },
      { kind: 'same', text: 'c' },
    ])
    expect(diffScript('a\nb\nc', 'a\nB\nC')).toEqual([
      { kind: 'same', text: 'a' },
      { kind: 'remove', text: 'b' },
      { kind: 'remove', text: 'c' },
      { kind: 'add', text: 'B' },
      { kind: 'add', text: 'C' },
    ])
  })

  it('handles repeated lines with a shortest stable diff', () => {
    const previous = 'a\na\na\nb'
    const next = 'a\nb\na'
    const diff = diffScript(previous, next)
    expect(diff).toEqual([
      { kind: 'same', text: 'a' },
      { kind: 'remove', text: 'a' },
      { kind: 'remove', text: 'a' },
      { kind: 'same', text: 'b' },
      { kind: 'add', text: 'a' },
    ])
    expect(diff.filter((line) => line.kind === 'same')).toHaveLength(lcsLength(lines(previous), lines(next)))
    expect(diffScript(previous, next)).toEqual(diff)
  })

  it('keeps empty lines as real lines', () => {
    expect(diffScript('a\n\nb', 'a\nb')).toEqual([
      { kind: 'same', text: 'a' },
      { kind: 'remove', text: '' },
      { kind: 'same', text: 'b' },
    ])
    expect(diffScript('a\nb', 'a\n\nb')).toEqual([
      { kind: 'same', text: 'a' },
      { kind: 'add', text: '' },
      { kind: 'same', text: 'b' },
    ])
    expect(diffScript('a\n\n', 'a\n')).toEqual([
      { kind: 'same', text: 'a' },
      { kind: 'remove', text: '' },
    ])
  })

  it('preserves CRLF literally instead of normalizing line endings', () => {
    expect(diffScript('a\r\nb', 'a\nb')).toEqual([
      { kind: 'remove', text: 'a\r' },
      { kind: 'add', text: 'a' },
      { kind: 'same', text: 'b' },
    ])
    expect(diffScript('', 'a\r\nb\r\n')).toEqual([
      { kind: 'add', text: 'a\r' },
      { kind: 'add', text: 'b\r' },
    ])
  })

  it('treats an empty next script as removing every old line', () => {
    expect(diffScript('a\nb\n', '')).toEqual([
      { kind: 'remove', text: 'a' },
      { kind: 'remove', text: 'b' },
    ])
    expect(diffScript('', '')).toEqual([])
  })

  it('does not trim or normalize line content', () => {
    expect(diffScript(' a', 'a ')).toEqual([
      { kind: 'remove', text: ' a' },
      { kind: 'add', text: 'a ' },
    ])
    expect(diffScript('A\tB', 'A\tB')).toEqual([{ kind: 'same', text: 'A\tB' }])
    expect(diffScript('a  \nb', 'a\nb')).toEqual([
      { kind: 'remove', text: 'a  ' },
      { kind: 'add', text: 'a' },
      { kind: 'same', text: 'b' },
    ])
  })

  it('produces a shortest deterministic ordering for a set of script pairs', () => {
    const cases: Array<[string, string]> = [
      ['', 'x\ny'],
      ['x\ny', ''],
      ['a\nb\nc', 'a\nx\nb\ny\nc'],
      ['def build():\n    return 1\n', 'def build():\n    return 2\n    # comment\n'],
      ['same\nsame\nsame', 'same\nsame'],
      ['\n\n', '\n'],
      ['a\r\nb\rc\nd', 'a\nb\rc\nd\n'],
      ['a\na\nb\na', 'a\nb\na\na'],
    ]
    for (const [previous, next] of cases) {
      const first = diffScript(previous, next)
      const second = diffScript(previous, next)
      expect(first).toEqual(second)
      applyDiff(previous, next, first)
      const sameCount = first.filter((line) => line.kind === 'same').length
      expect(sameCount, `LCS length for ${JSON.stringify([previous, next])}`).toBe(
        lcsLength(lines(previous), lines(next)),
      )
      expect(first.every((line) => ['same', 'add', 'remove'].includes(line.kind))).toBe(true)
    }
  })
})
