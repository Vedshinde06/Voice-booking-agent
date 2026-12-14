import { useEffect, useRef, useState, useCallback } from 'react'
import type { Room as LiveKitRoom } from 'livekit-client'
import { API_BASE } from '../config'
import { Phone, Loader2, X, RotateCcw } from 'lucide-react'
import { apiErrorFromResponse, describeFailure } from '../lib/apiErrors'
import { LimitReachedCard } from './LimitReachedCard'
import { useVoiceStatus } from '../hooks/useVoiceStatus'
import { voiceStatusLabel, type VoiceStatus } from '../lib/voiceStatus'
import { headingIsLiveRegion, voiceCallHeading, type VoiceConnectionState } from './voiceCallHeading'

type ConnectionState = VoiceConnectionState

/**
 * One calm status line near the call controls. The height is reserved while
 * the call is live, so the layout never shifts; nothing is shown when the
 * agent state is unavailable. Animated dots stand in for the label's "...".
 */
function VoiceStatusLine({ status }: { status: VoiceStatus | null }) {
  const label = voiceStatusLabel(status)
  const thinking = status === 'thinking'
  return (
    <p
      className="h-6 max-w-full flex items-center justify-center gap-1 whitespace-nowrap font-serif text-sm italic text-accent"
      aria-live="polite"
      data-testid="voice-status"
    >
      <span>{thinking ? label.replace(/\.\.\.$/, '') : label}</span>
      <span
        className="inline-flex items-end gap-[3px] w-5 h-3 pb-[2px]"
        aria-hidden="true"
        style={{ visibility: thinking ? 'visible' : 'hidden' }}
      >
        <span className="w-1 h-1 rounded-full bg-accent animate-typing-dots" />
        <span className="w-1 h-1 rounded-full bg-accent animate-typing-dots" />
        <span className="w-1 h-1 rounded-full bg-accent animate-typing-dots" />
      </span>
    </p>
  )
}

interface SessionTokenResponse {
  server_url: string
  token: string
  room_name: string
  participant_identity: string
  expires_in: number
}

export function VoiceCall() {
  const [connection, setConnection] = useState<ConnectionState>('idle')
  const [agentPresent, setAgentPresent] = useState(false)
  const [speaking, setSpeaking] = useState(false)
  const [error, setError] = useState('')
  const [limitReached, setLimitReached] = useState(false)
  const [notice, setNotice] = useState(false)
  const [muted, setMuted] = useState(false)
  // The connected room, as state, for the status line (refs are not read during render)
  const [liveRoom, setLiveRoom] = useState<LiveKitRoom | null>(null)
  const voiceStatus = useVoiceStatus(connection === 'live' ? liveRoom : null)
  const [callStartTime, setCallStartTime] = useState<number | null>(null)
  const [callDuration, setCallDuration] = useState(0)
  const roomRef = useRef<LiveKitRoom | null>(null)
  const audioContainerRef = useRef<HTMLDivElement>(null)
  const startingRef = useRef(false)
  const timerRef = useRef<number | null>(null)
  const wasLiveRef = useRef(false)
  const roomEventRef = useRef<{ ActiveSpeakersChanged: string; TrackSubscribed: string; TrackUnsubscribed: string; ParticipantConnected: string; ParticipantDisconnected: string; Disconnected: string } | null>(null)

  const isLive = connection === 'live'
  const busy = ['permission', 'token', 'connecting', 'ending'].includes(connection)

  // Cleanup on unmount
  useEffect(() => () => {
    const room = roomRef.current
    if (room) {
      void room.localParticipant.setMicrophoneEnabled(false).catch(() => undefined)
      room.disconnect()
      roomRef.current = null
    }
    if (timerRef.current) {
      clearInterval(timerRef.current)
    }
  }, [])

  // Call timer
  useEffect(() => {
    if (isLive && callStartTime) {
      timerRef.current = window.setInterval(() => {
        setCallDuration(Math.floor((Date.now() - callStartTime) / 1000))
      }, 1000)
      setCallDuration(0)
    } else {
      if (timerRef.current) {
        clearInterval(timerRef.current)
        timerRef.current = null
      }
      if (!isLive) {
        setCallStartTime(null)
        setCallDuration(0)
      }
    }
    return () => {
      if (timerRef.current) {
        clearInterval(timerRef.current)
        timerRef.current = null
      }
    }
  }, [isLive, callStartTime])

  // Speaking detection from ActiveSpeakersChanged
  useEffect(() => {
    const room = roomRef.current
    const RoomEvent = roomEventRef.current
    if (!room || !isLive || !RoomEvent) return

    const handleActiveSpeakers = () => {
      const activeSpeakers = room.activeSpeakers
      const hasRemoteSpeaker = activeSpeakers.some(
        (p) => p.sid !== room.localParticipant.sid
      )
      setSpeaking(hasRemoteSpeaker)
    }

    // RoomEvent.ActiveSpeakersChanged is a string constant
    const eventName = 'activeSpeakersChanged' as const
    room.on(eventName, handleActiveSpeakers)
    return () => {
      room.off(eventName, handleActiveSpeakers)
    }
  }, [isLive])

  // Heading per state; while live it is a neutral "On the call"
  const { title, sub } = voiceCallHeading({ connection, agentPresent, error })

  // Map error to user-friendly message
  const getErrorMessage = (caught: unknown): string => {
    const mediaError =
      caught instanceof DOMException &&
      (caught.name === 'NotAllowedError' || caught.name === 'PermissionDeniedError')
    if (mediaError) {
      return 'Microphone access is blocked. Allow it in your browser\'s site settings, then try again.'
    }
    const view = describeFailure(caught)
    return view.kind === 'limit' ? '' : view.message
  }

  async function startSession() {
    if (startingRef.current || roomRef.current) return
    startingRef.current = true
    setError('')
    setLimitReached(false)
    setNotice(false)
    setAgentPresent(false)
    setSpeaking(false)
    setConnection('permission')

    let newRoom: LiveKitRoom | null = null
    try {
      const permissionStream = await navigator.mediaDevices.getUserMedia({ audio: true })
      permissionStream.getTracks().forEach((track) => track.stop())

      setConnection('token')
      const tokenResponse = await fetch(`${API_BASE}/api/session-token`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{}',
      })
      if (!tokenResponse.ok) {
        throw await apiErrorFromResponse(tokenResponse)
      }
      const credentials = await tokenResponse.json() as SessionTokenResponse

      setConnection('connecting')
      const { Room, RoomEvent: RoomEventClass, Track } = await import('livekit-client')
      roomEventRef.current = RoomEventClass
      newRoom = new Room({ adaptiveStream: true, dynacast: true })
      newRoom.on(RoomEventClass.TrackSubscribed, (track: { kind: unknown; attach: () => HTMLAudioElement }) => {
        if (track.kind === Track.Kind.Audio && audioContainerRef.current) {
          const audioElement = track.attach()
          audioElement.autoplay = true
          audioElement.setAttribute('playsinline', 'true')
          audioContainerRef.current.appendChild(audioElement)
        }
      })
      newRoom.on(RoomEventClass.TrackUnsubscribed, (track: { detach: () => HTMLElement[] }) => {
        track.detach().forEach((element: HTMLElement) => element.remove())
      })
      newRoom.on(RoomEventClass.ParticipantConnected, () => setAgentPresent(true))
      newRoom.on(RoomEventClass.ParticipantDisconnected, () => {
        const currentRoom = roomRef.current
        setAgentPresent(Boolean(currentRoom && currentRoom.remoteParticipants.size > 0))
      })
      newRoom.on(RoomEventClass.Disconnected, () => {
        if (roomRef.current !== newRoom) return
        roomRef.current = null
        setLiveRoom(null)
        setAgentPresent(false)
        setSpeaking(false)
        // If we were live, show ended state; otherwise error
        // Use a ref to track if we were live at the time of disconnect
        if (wasLiveRef.current) {
          setConnection('idle')
        } else {
          setConnection('error')
          setError('The voice room disconnected. Start a new session to try again.')
        }
      })

      await newRoom.connect(credentials.server_url, credentials.token)
      roomRef.current = newRoom
      setLiveRoom(newRoom)
      wasLiveRef.current = true
      setAgentPresent(newRoom.remoteParticipants.size > 0)
      await newRoom.localParticipant.setMicrophoneEnabled(true)
      setConnection('live')
      setCallStartTime(Date.now())
    } catch (caught) {
      if (newRoom) {
        newRoom.disconnect()
      }
      roomRef.current = null
      setLiveRoom(null)
      wasLiveRef.current = false
      setConnection('error')
      const failureKind = describeFailure(caught).kind
      setLimitReached(failureKind === 'limit')
      setNotice(failureKind === 'notice')
      setError(getErrorMessage(caught))
    } finally {
      startingRef.current = false
    }
  }

  async function endSession() {
    setConnection('ending')
    const room = roomRef.current
    roomRef.current = null
    setLiveRoom(null)
    wasLiveRef.current = false
    if (room) {
      try {
        await room.localParticipant.setMicrophoneEnabled(false)
      } catch { }
      room.disconnect()
    }
    audioContainerRef.current?.replaceChildren()
    setAgentPresent(false)
    setSpeaking(false)
    setConnection('idle')
    if (timerRef.current) {
      clearInterval(timerRef.current)
      timerRef.current = null
    }
    setCallStartTime(null)
    setCallDuration(0)
  }

  const toggleMute = useCallback(async () => {
    const room = roomRef.current
    if (!room) return
    try {
      await room.localParticipant.setMicrophoneEnabled(!muted)
      setMuted(!muted)
    } catch { }
  }, [muted])

  const formatTime = (seconds: number) => {
    const m = Math.floor(seconds / 60)
    const s = seconds % 60
    return `${m}:${s.toString().padStart(2, '0')}`
  }

  // Determine if we should show the ended state (was live, now idle)
  const showEnded = connection === 'idle' && callDuration > 0

  // Determine button states
  const isIdleOrEnded = connection === 'idle' || showEnded
  const isConnecting = ['permission', 'token', 'connecting'].includes(connection)
  const isError = connection === 'error'
  const isLimited = isError && limitReached

  return (
    <div className="flex flex-col h-full w-full bg-surface">
      {/* Top row */}
      <div className="h-12 px-6 border-b border-line flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span
            className="w-2 h-2 rounded-full"
            aria-hidden="true"
            style={{
              backgroundColor: isLive ? 'var(--color-accent)' : 'var(--color-line)'
            }}
          />
          <span className="text-sm font-medium text-ink">Assistant</span>
        </div>
        {isLive && (
          <span className="text-sm text-ink-soft tabular-nums" aria-hidden="true">
            {formatTime(callDuration)}
          </span>
        )}
      </div>

      {/* Center */}
      <div className="flex-1 flex flex-col items-center justify-center gap-6 px-6 text-center overflow-auto">
        {/* Stage */}
        <div
          className="relative"
          style={{ width: '160px', height: '160px' }}
          aria-hidden="true"
        >
          {/* Speaking ring */}
          <style>{`
            @keyframes speak-ring {
              0% { transform: scale(1); opacity: 0.5; }
              100% { transform: scale(1.25); opacity: 0; }
            }
          `}</style>
          <div
            className="absolute inset-0 rounded-full border-2 border-accent"
            style={{
              opacity: speaking ? 1 : 0,
              animation: speaking ? 'speak-ring 1.6s ease-out infinite' : 'none',
            }}
          />

          {/* Core */}
          <div
            className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[112px] h-[112px] rounded-full bg-accent-soft flex items-center justify-center transition-colors duration-150"
            style={{
              borderWidth: isLive && !speaking ? '2px' : '0',
              borderColor: isLive && !speaking ? 'var(--color-accent)' : 'transparent',
              borderStyle: isLive && !speaking ? 'solid' : 'none',
            }}
          >
            {isConnecting ? (
              <svg
                className="w-[28px] h-[28px] text-accent animate-spin"
                viewBox="0 0 24 24"
                fill="none"
                xmlns="http://www.w3.org/2000/svg"
              >
                <circle
                  cx="12"
                  cy="12"
                  r="10"
                  stroke="currentColor"
                  strokeWidth="3"
                  strokeLinecap="round"
                  strokeDasharray="31.4 31.4"
                />
              </svg>
            ) : (
              <svg
                className="w-[40px] h-[40px] text-accent"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.5"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <path d="M12 2a3 3 0 0 1 3 3v7a3 3 0 0 1-6 0V5a3 3 0 0 1 3-3z" />
                <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
                <line x1="12" y1="19" x2="12" y2="22" />
              </svg>
            )}
          </div>
        </div>

        {/* Title & Sub (the limit card carries its own heading) */}
        {!isLimited && (
          <div
            className="max-w-[36ch]"
            aria-live={headingIsLiveRegion(connection) ? 'polite' : 'off'}
            aria-atomic="true"
          >
            <h2 className="font-serif text-2xl font-semibold text-ink">{title}</h2>
            <p className="text-sm text-ink-soft mt-1">{sub}</p>
          </div>
        )}

        {/* Demo allowance used up: friendly card instead of an error */}
        {isLimited && <LimitReachedCard className="max-w-[44ch]" />}

        {/* Error banner */}
        {isError && !isLimited && (
          <div
            className={
              notice
                ? 'rounded-lg border border-line bg-muted text-ink text-sm px-3 py-2 max-w-[44ch]'
                : 'rounded-lg bg-danger-soft text-danger text-sm px-3 py-2 max-w-[44ch]'
            }
            role={notice ? 'status' : 'alert'}
          >
            {error}
          </div>
        )}

        {/* Live status: listening / thinking / speaking */}
        {isLive && <VoiceStatusLine status={voiceStatus} />}

        {/* Actions */}
        <div className="flex items-center justify-center gap-3">
          {isIdleOrEnded && (
            <button
              onClick={() => void startSession()}
              disabled={busy}
              className="h-11 px-6 rounded-lg bg-accent text-white font-medium hover:bg-accent-hover disabled:opacity-50 disabled:cursor-not-allowed transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2"
              aria-label="Start call"
            >
              <span className="flex items-center gap-2">
                <Phone className="h-5 w-5" aria-hidden="true" />
                <span>{showEnded ? 'Start new call' : 'Start call'}</span>
              </span>
            </button>
          )}
          {isConnecting && (
            <button
              disabled
              className="h-11 px-6 rounded-lg bg-line text-ink-soft font-medium cursor-wait"
              aria-label="Connecting"
            >
              <span className="flex items-center gap-2">
                <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" />
                <span>Connecting</span>
              </span>
            </button>
          )}
          {isLive && (
            <>
              <button
                onClick={toggleMute}
                className="h-11 px-5 rounded-lg border border-line bg-surface hover:bg-muted font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2"
                aria-label={muted ? 'Unmute' : 'Mute'}
              >
                <span className="flex items-center gap-2">
                  {muted ? (
                    <svg className="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M9 9v3a3 3 0 0 0 5.12 2.12M15 9a3 3 0 0 0-5.12-2.12" />
                      <path d="M18.89 13.23A7 7 0 0 1 18 20c-2.7 0-5.17-.86-7.22-2.24" />
                      <line x1="2" y1="2" x2="22" y2="22" />
                    </svg>
                  ) : (
                    <svg className="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M12 2a3 3 0 0 1 3 3v7a3 3 0 0 1-6 0V5a3 3 0 0 1 3-3z" />
                      <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
                      <line x1="12" y1="19" x2="12" y2="22" />
                    </svg>
                  )}
                  <span>{muted ? 'Unmute' : 'Mute'}</span>
                </span>
              </button>
              <button
                onClick={() => void endSession()}
                className="h-11 px-6 rounded-lg bg-danger text-white hover:opacity-90 transition-opacity focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-danger focus-visible:ring-offset-2"
                aria-label="End call"
              >
                <span className="flex items-center gap-2">
                  <X className="h-5 w-5" aria-hidden="true" />
                  <span>End call</span>
                </span>
              </button>
            </>
          )}
          {isError && !isLimited && (
            <button
              onClick={() => void startSession()}
              className="h-11 px-6 rounded-lg bg-accent text-white font-medium hover:bg-accent-hover transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2"
              aria-label="Try again"
            >
              <span className="flex items-center gap-2">
                <RotateCcw className="h-5 w-5" aria-hidden="true" />
                <span>Try again</span>
              </span>
            </button>
          )}
        </div>
      </div>

      {/* Bottom row */}
      <div className="px-6 py-4 border-t border-line">
        <p className="text-xs text-ink-soft text-center">
          Calls end automatically after a few minutes. Don't share real personal information.
        </p>
      </div>

      {/* Hidden audio container for remote tracks */}
      <div ref={audioContainerRef} className="absolute inset-0 -z-10 overflow-hidden" aria-hidden="true" />
    </div>
  )
}