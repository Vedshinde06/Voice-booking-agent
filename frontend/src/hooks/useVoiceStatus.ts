import { useEffect, useState } from 'react'
import type { RemoteParticipant, Room } from 'livekit-client'
import {
  AGENT_STATE_ATTRIBUTE,
  createVoiceStatusTracker,
  parseAgentState,
  type VoiceStatus,
} from '../lib/voiceStatus'

function findAgent(room: Room): RemoteParticipant | undefined {
  const remotes = Array.from(room.remoteParticipants.values())
  return (
    remotes.find((p) => p.isAgent) ??
    remotes.find((p) => AGENT_STATE_ATTRIBUTE in (p.attributes ?? {}))
  )
}

/**
 * The call status from the agent's published state and the local mic.
 * Returns null (show nothing) when there is no room or no readable agent state.
 * Event names are plain strings so livekit-client stays lazily loaded.
 */
export function useVoiceStatus(room: Room | null): VoiceStatus | null {
  const [status, setStatus] = useState<VoiceStatus | null>(null)

  useEffect(() => {
    if (!room) return
    const tracker = createVoiceStatusTracker(setStatus)

    const readAgent = () => {
      try {
        const agent = findAgent(room)
        tracker.setAgentState(parseAgentState(agent?.attributes?.[AGENT_STATE_ATTRIBUTE]))
      } catch {
        tracker.setAgentState(null) // never break the call over the status line
      }
    }
    const onCallerSpeaking = (speaking: boolean) => tracker.setCallerSpeaking(speaking)

    readAgent()
    tracker.setCallerSpeaking(Boolean(room.localParticipant?.isSpeaking))

    room.on('participantAttributesChanged', readAgent)
    room.on('participantConnected', readAgent)
    room.on('participantDisconnected', readAgent)
    room.localParticipant?.on('isSpeakingChanged', onCallerSpeaking)

    return () => {
      room.off('participantAttributesChanged', readAgent)
      room.off('participantConnected', readAgent)
      room.off('participantDisconnected', readAgent)
      room.localParticipant?.off('isSpeakingChanged', onCallerSpeaking)
      tracker.dispose()
    }
  }, [room])

  return room ? status : null
}
