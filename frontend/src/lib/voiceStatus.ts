/**
 * Voice call status line: "Listening" / "Got it, thinking..." / "Speaking".
 *
 * Framework-free so it can be unit tested with fake timers. Inputs:
 * - the agent state the LiveKit agents worker publishes as the participant
 *   attribute "lk.agent.state" (initializing | idle | listening | thinking | speaking);
 * - the local microphone's "is speaking" flag.
 *
 * "Thinking" is shown while the agent reports thinking, and also from the
 * moment the caller stops speaking (after a 400 ms debounce, so a pause
 * mid-sentence does not flicker) until the agent starts speaking. That covers
 * the end-of-turn wait, before the agent itself switches to thinking.
 * It is never shown while the agent is speaking.
 */

export const AGENT_STATE_ATTRIBUTE = 'lk.agent.state'

export type AgentState = 'initializing' | 'idle' | 'listening' | 'thinking' | 'speaking'
export type VoiceStatus = 'listening' | 'thinking' | 'speaking'

const AGENT_STATES: ReadonlySet<string> = new Set([
  'initializing',
  'idle',
  'listening',
  'thinking',
  'speaking',
])

export const VOICE_STATUS_LABELS: Record<VoiceStatus, string> = {
  listening: 'Listening',
  thinking: 'Got it, thinking...',
  speaking: 'Speaking',
}

/** Debounce after the caller stops speaking before showing "thinking". */
export const CALLER_STOP_DEBOUNCE_MS = 400
/**
 * If the caller stopped speaking but the agent never starts thinking or
 * speaking (e.g. a noise, not a turn), stop showing "thinking" after this.
 */
export const PENDING_TURN_MAX_MS = 10_000

/** The attribute value as an AgentState, or null when absent or unknown. */
export function parseAgentState(value: string | undefined | null): AgentState | null {
  return value && AGENT_STATES.has(value) ? (value as AgentState) : null
}

/** Pure mapping. null agent state means "unavailable": show nothing. */
export function deriveVoiceStatus(input: {
  agentState: AgentState | null
  callerSpeaking: boolean
  turnPending: boolean
}): VoiceStatus | null {
  const { agentState, callerSpeaking, turnPending } = input
  if (agentState === null) return null
  if (agentState === 'speaking') return 'speaking'
  if (agentState === 'thinking') return 'thinking'
  if (turnPending && !callerSpeaking) return 'thinking'
  return 'listening'
}

export function voiceStatusLabel(status: VoiceStatus | null): string {
  return status === null ? '' : VOICE_STATUS_LABELS[status]
}

export interface VoiceStatusTracker {
  setAgentState(state: AgentState | null): void
  setCallerSpeaking(speaking: boolean): void
  getStatus(): VoiceStatus | null
  dispose(): void
}

/**
 * Tracks the caller's end of turn and reports the status on every change.
 * onChange is called only when the derived status actually changes.
 */
export function createVoiceStatusTracker(
  onChange: (status: VoiceStatus | null) => void,
  options: { debounceMs?: number; maxPendingMs?: number } = {},
): VoiceStatusTracker {
  const debounceMs = options.debounceMs ?? CALLER_STOP_DEBOUNCE_MS
  const maxPendingMs = options.maxPendingMs ?? PENDING_TURN_MAX_MS

  let agentState: AgentState | null = null
  let callerSpeaking = false
  let turnPending = false
  let debounceTimer: ReturnType<typeof setTimeout> | null = null
  let pendingTimer: ReturnType<typeof setTimeout> | null = null
  let last: VoiceStatus | null | undefined = undefined // first emit always fires
  let disposed = false

  const clearDebounce = () => {
    if (debounceTimer !== null) clearTimeout(debounceTimer)
    debounceTimer = null
  }
  const clearPending = () => {
    if (pendingTimer !== null) clearTimeout(pendingTimer)
    pendingTimer = null
    turnPending = false
  }
  const emit = () => {
    if (disposed) return
    const next = deriveVoiceStatus({ agentState, callerSpeaking, turnPending })
    if (next !== last) {
      last = next
      onChange(next)
    }
  }

  return {
    setAgentState(state) {
      const previous = agentState
      agentState = state
      if (state === 'speaking' || state === null) {
        // The reply has started (or the agent is gone): the wait is over.
        clearDebounce()
        clearPending()
      } else if (state === 'thinking') {
        // The agent has taken the turn; its own state now drives "thinking".
        clearPending()
      } else if (previous === 'thinking') {
        // Finished thinking without speaking: nothing more to wait for.
        clearPending()
      }
      emit()
    },
    setCallerSpeaking(speaking) {
      if (speaking === callerSpeaking) return
      callerSpeaking = speaking
      clearDebounce()
      if (speaking) {
        clearPending()
      } else if (agentState !== null && agentState !== 'speaking') {
        debounceTimer = setTimeout(() => {
          debounceTimer = null
          if (callerSpeaking || agentState === null || agentState === 'speaking') return
          turnPending = true
          pendingTimer = setTimeout(() => {
            pendingTimer = null
            turnPending = false
            emit()
          }, maxPendingMs)
          emit()
        }, debounceMs)
      }
      emit()
    },
    getStatus() {
      return deriveVoiceStatus({ agentState, callerSpeaking, turnPending })
    },
    dispose() {
      disposed = true
      clearDebounce()
      clearPending()
    },
  }
}
