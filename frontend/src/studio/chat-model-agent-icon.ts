export type AgentIconKind =
  | 'local'
  | 'codex'
  | 'codebuddy'
  | 'copilot'
  | 'claude'
  | 'gemini'
  | 'terminal'
  | 'compatible'

export interface AgentIconInput {
  provider: string
  channelName?: string
  local?: boolean
  mode?: string
}

const knownAgents = new Map<string, AgentIconKind>([
  ['codex', 'codex'], ['openai', 'codex'], ['chatgpt', 'codex'],
  ['codebuddy', 'codebuddy'], ['copilot', 'copilot'], ['githubcopilot', 'copilot'],
  ['claude', 'claude'], ['claudecode', 'claude'], ['anthropic', 'claude'],
  ['gemini', 'gemini'], ['google', 'gemini'],
])

/** Only the channel metadata can mark a model as offline. Names are user-defined. */
export function agentIconKind(input: AgentIconInput): AgentIconKind {
  if (input.local || input.mode === 'local') return 'local'
  const byName = (name: string) => knownAgents.get(name.replace(/[\s_-]/g, '').toLowerCase())
  return byName(input.provider) ?? byName(input.channelName ?? '')
    ?? (input.mode === 'cli' || input.mode === 'command' ? 'terminal' : 'compatible')
}
