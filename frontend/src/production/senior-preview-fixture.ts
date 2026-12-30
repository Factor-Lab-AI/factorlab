import type { CollectorPreview } from './collector-types'

export const preview: CollectorPreview = {
  kind: 'collector', draft_id: 'synthetic', revision: 1, pin: 'a'.repeat(64),
  script_sha256: 'b'.repeat(64), script_path: 'production/collectors/synthetic/collect.py',
  script: '# <b>synthetic</b>\n', command: 'python -I -m factorlab collect ' + 'a'.repeat(64),
  spec: {
    version: 1, provider: 'synthetic', title: 'Synthetic readings', description: 'Local fixture.',
    dependencies: ['example-package'], table: 'readings', columns: [{ name: 'value', type: 'REAL' }],
    keys: ['value'], time_column: null, expected_rows: 4,
  },
}
