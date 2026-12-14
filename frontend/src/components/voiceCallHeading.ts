/**
 * Heading text for the Voice tab, by connection state.
 *
 * While the call is live (and the assistant has joined) the heading is a
 * neutral "On the call": who is listening, thinking or speaking is shown by
 * the status line near the controls, which is the only live region then.
 */

export type VoiceConnectionState =
  | 'idle'
  | 'permission'
  | 'token'
  | 'connecting'
  | 'live'
  | 'ending'
  | 'error'

export interface VoiceCallHeading {
  title: string
  sub: string
}

const READY: VoiceCallHeading = {
  title: 'Ready to call',
  sub: 'Your browser will ask to use your microphone.',
}

export function voiceCallHeading(input: {
  connection: VoiceConnectionState
  agentPresent: boolean
  error: string
}): VoiceCallHeading {
  const { connection, agentPresent, error } = input
  switch (connection) {
    case 'idle':
      return READY
    case 'permission':
      return {
        title: 'Allow microphone access',
        sub: "Choose Allow in your browser's prompt.",
      }
    case 'token':
    case 'connecting':
      return { title: 'Connecting', sub: 'Setting up a private room.' }
    case 'live':
      if (!agentPresent) {
        return { title: 'Waiting for the assistant', sub: 'This takes a few seconds.' }
      }
      return {
        title: 'On the call',
        sub: 'Speak naturally. The assistant will guide you through the booking.',
      }
    case 'ending':
      return { title: 'Ending call', sub: 'Please wait.' }
    case 'error':
      return { title: "Couldn't start the call", sub: error }
    default:
      return READY
  }
}

/**
 * The heading announces its changes (Connecting, Ending call, ...) only
 * outside a live call; during the call only the status line is a live region.
 */
export function headingIsLiveRegion(connection: VoiceConnectionState): boolean {
  return connection !== 'live'
}
