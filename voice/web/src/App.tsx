import { useEffect, useRef, useState } from 'react'
import type { Room as LiveKitRoom } from 'livekit-client'

type ConnectionState = 'idle' | 'permission' | 'token' | 'connecting' | 'connected' | 'ending' | 'error'
type MicrophoneState = 'not requested' | 'requesting' | 'allowed' | 'denied'

interface SessionTokenResponse {
  server_url: string
  token: string
  room_name: string
  participant_identity: string
  expires_in: number
}

const statusLabels: Record<ConnectionState, string> = {
  idle: 'Ready to connect',
  permission: 'Waiting for microphone permission',
  token: 'Preparing secure session',
  connecting: 'Connecting to the voice room',
  connected: 'Connected to the voice room',
  ending: 'Ending session',
  error: 'Unable to connect',
}

export function App() {
  const [connection, setConnection] = useState<ConnectionState>('idle')
  const [microphone, setMicrophone] = useState<MicrophoneState>('not requested')
  const [agentPresent, setAgentPresent] = useState(false)
  const [error, setError] = useState('')
  const roomRef = useRef<LiveKitRoom | null>(null)
  const audioContainerRef = useRef<HTMLDivElement>(null)
  const startingRef = useRef(false)

  useEffect(() => () => {
    const room = roomRef.current
    if (room) {
      void room.localParticipant.setMicrophoneEnabled(false).catch(() => undefined)
      room.disconnect()
      roomRef.current = null
    }
  }, [])

  async function startSession() {
    if (startingRef.current || roomRef.current) return
    startingRef.current = true
    setError('')
    setAgentPresent(false)
    setConnection('permission')
    setMicrophone('requesting')

    let room: LiveKitRoom | null = null
    try {
      const permissionStream = await navigator.mediaDevices.getUserMedia({ audio: true })
      permissionStream.getTracks().forEach((track) => track.stop())
      setMicrophone('allowed')

      setConnection('token')
      const tokenResponse = await fetch('/api/session-token', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{}',
      })
      if (!tokenResponse.ok) {
        const body = await tokenResponse.json().catch(() => null) as { detail?: string } | null
        throw new Error(body?.detail ?? `Session token request failed (${tokenResponse.status}).`)
      }
      const credentials = await tokenResponse.json() as SessionTokenResponse

      setConnection('connecting')
      const { Room, RoomEvent, Track } = await import('livekit-client')
      room = new Room({ adaptiveStream: true, dynacast: true })
      room.on(RoomEvent.TrackSubscribed, (track) => {
        if (track.kind === Track.Kind.Audio && audioContainerRef.current) {
          const audioElement = track.attach()
          audioElement.autoplay = true
          audioElement.setAttribute('playsinline', 'true')
          audioContainerRef.current.appendChild(audioElement)
        }
      })
      room.on(RoomEvent.TrackUnsubscribed, (track) => {
        track.detach().forEach((element) => element.remove())
      })
      room.on(RoomEvent.ParticipantConnected, () => setAgentPresent(true))
      room.on(RoomEvent.ParticipantDisconnected, () => {
        const currentRoom = roomRef.current
        setAgentPresent(Boolean(currentRoom && currentRoom.remoteParticipants.size > 0))
      })
      room.on(RoomEvent.Disconnected, () => {
        if (roomRef.current !== room) return
        roomRef.current = null
        setAgentPresent(false)
        setConnection('error')
        setError('The voice room disconnected. Start a new session to try again.')
      })

      await room.connect(credentials.server_url, credentials.token)
      roomRef.current = room
      setAgentPresent(room.remoteParticipants.size > 0)
      await room.localParticipant.setMicrophoneEnabled(true)
      setConnection('connected')
    } catch (caught) {
      if (room) {
        room.disconnect()
      }
      roomRef.current = null
      const mediaError = caught instanceof DOMException
        && (caught.name === 'NotAllowedError' || caught.name === 'PermissionDeniedError')
      if (mediaError) setMicrophone('denied')
      setConnection('error')
      setError(caught instanceof Error ? caught.message : 'The voice session could not be started.')
    } finally {
      startingRef.current = false
    }
  }

  async function endSession() {
    setConnection('ending')
    const room = roomRef.current
    roomRef.current = null
    if (room) {
      try {
        await room.localParticipant.setMicrophoneEnabled(false)
      } catch {
        // Disconnect still ends the room session if the microphone is already gone.
      }
      room.disconnect()
    }
    audioContainerRef.current?.replaceChildren()
    setAgentPresent(false)
    setConnection('idle')
  }

  const active = connection === 'connected'
  const hasRoomSession = active || connection === 'ending'
  const busy = ['permission', 'token', 'connecting', 'ending'].includes(connection)

  return (
    <main className="page-shell">
      <header className="topbar">
        <a className="brand" href="#home" aria-label="Booking Assistant demo home">
          <span className="brand-mark" aria-hidden="true">b</span>
          <span>Booking Assistant</span>
        </a>
        <span className="demo-tag"><span className="tag-dot" /> VOICE DEMO</span>
      </header>

      <section className="hero" id="home">
        <div className="hero-copy">
          <p className="eyebrow"><span /> A simple way to get started</p>
          <h1>Let’s find a time<br />that works <em>for you.</em></h1>
          <p className="intro">Talk to the assistant to book an appointment.</p>
          <div className="notice" role="note">
            <span className="notice-icon" aria-hidden="true">i</span>
            <p><strong>Demo only.</strong> Please don't share real personal information.</p>
          </div>
        </div>

        <section className="session-card" aria-labelledby="session-title">
          <div className="card-topline">
            <div className="assistant-avatar" aria-hidden="true"><span /></div>
            <div>
              <p className="card-kicker">YOUR APPOINTMENT ASSISTANT</p>
              <h2 id="session-title">Booking Assistant</h2>
            </div>
            <span className={`connection-dot ${active ? 'is-live' : ''}`} aria-label={active ? 'Connected' : 'Not connected'} />
          </div>

          <div className="session-visual" aria-hidden="true">
            <div className={`sound-orbit ${active ? 'sound-orbit-live' : ''}`}>
              <div className="sound-core"><span className="sound-wave wave-one" /><span className="sound-wave wave-two" /><span className="sound-wave wave-three" /></div>
            </div>
          </div>

          <div className="live-status" aria-live="polite">
            <span className={`status-indicator ${active ? 'status-active' : ''}`} />
            <span>{statusLabels[connection]}</span>
          </div>
          <p className="session-hint">
            {active
              ? agentPresent ? 'The assistant is in the room. You can speak naturally.' : 'You are connected. Waiting for the assistant to join…'
              : 'Start a secure voice session when you’re ready.'}
          </p>

          <div className="mic-status">
            <span className="mic-icon" aria-hidden="true">{microphone === 'allowed' ? '●' : '◌'}</span>
            <span>Microphone: <strong>{microphone}</strong></span>
          </div>

          {error && <p className="error-message" role="alert">{error}</p>}

          <div className="card-actions">
            {!hasRoomSession ? (
              <button className="primary-button" onClick={() => void startSession()} disabled={busy}>
                <span aria-hidden="true">{busy ? '···' : '⌁'}</span>
                {busy ? 'Starting session' : 'Start voice session'}
              </button>
            ) : (
              <button className="end-button" onClick={() => void endSession()} disabled={connection === 'ending'}>
                <span className="end-symbol" aria-hidden="true" /> End session
              </button>
            )}
          </div>
          <p className="privacy-note">Your browser will ask to use your microphone.</p>
          <div ref={audioContainerRef} className="remote-audio" aria-hidden="true" />
        </section>

        <div className="hero-orb orb-one" aria-hidden="true" />
        <div className="hero-orb orb-two" aria-hidden="true" />
      </section>

      <footer className="footer">
        <span>BOOKING ASSISTANT</span>
        <span>Appointment booking voice assistant</span>
        <span className="footer-secure"><i /> Private room connection</span>
      </footer>
    </main>
  )
}
