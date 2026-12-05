import { useEffect, useRef, useState } from 'react'
import type { Room as LiveKitRoom } from 'livekit-client'
import { API_BASE } from '../config'
import { SonarGrid } from '@/components/ui/sonar-grid'
import { Mic, MicOff, Loader2, X, CheckCircle, AlertCircle, Settings, HelpCircle } from 'lucide-react'
import { cn } from '@/lib/utils'

type ConnectionState = 'idle' | 'permission' | 'token' | 'connecting' | 'connected' | 'ending' | 'error'
type MicrophoneState = 'not requested' | 'requesting' | 'allowed' | 'denied'

interface SessionTokenResponse {
  server_url: string
  token: string
  room_name: string
  participant_identity: string
  expires_in: number
}

export function VoiceCall() {
  const [connection, setConnection] = useState<ConnectionState>('idle')
  const [microphone, setMicrophone] = useState<MicrophoneState>('not requested')
  const [agentPresent, setAgentPresent] = useState(false)
  const [error, setError] = useState('')
  const [showSettings, setShowSettings] = useState(false)
  const roomRef = useRef<LiveKitRoom | null>(null)
  const audioContainerRef = useRef<HTMLDivElement>(null)
  const startingRef = useRef(false)
  const visualizerRef = useRef<HTMLDivElement>(null)
  const barsRef = useRef<number[]>(Array.from({ length: 24 }, () => Math.random() * 0.3))

  const active = connection === 'connected'
  const hasRoomSession = active || connection === 'ending'
  const busy = ['permission', 'token', 'connecting', 'ending'].includes(connection)

  useEffect(() => () => {
    const room = roomRef.current
    if (room) {
      void room.localParticipant.setMicrophoneEnabled(false).catch(() => undefined)
      room.disconnect()
      roomRef.current = null
    }
  }, [])

  // Visualizer animation loop
  useEffect(() => {
    if (!active || !agentPresent || !visualizerRef.current) return

    let raf = 0
    const animate = () => {
      barsRef.current = barsRef.current.map(() => Math.random() * 0.7 + 0.15)
      visualizerRef.current!.innerHTML = barsRef.current
        .map(
          (h, i) =>
            `<div style="height:${h * 100}%;animation-delay:${i * 25}ms" class="visualizer-bar"></div>`
        )
        .join('')
      raf = requestAnimationFrame(animate)
    }
    animate()
    return () => cancelAnimationFrame(raf)
  }, [active, agentPresent])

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
      const tokenResponse = await fetch(`${API_BASE}/api/session-token`, {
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

  const getStatusConfig = () => {
    switch (connection) {
      case 'connected':
        return { icon: CheckCircle, color: 'text-emerald-500', label: 'Connected', desc: 'Live session' }
      case 'connecting':
      case 'permission':
      case 'token':
        return { icon: Loader2, color: 'text-primary', label: 'Connecting...', desc: 'Establishing link' }
      case 'error':
        return { icon: AlertCircle, color: 'text-red-500', label: 'Error', desc: 'Connection failed' }
      case 'ending':
        return { icon: X, color: 'text-muted-foreground', label: 'Ending...', desc: 'Closing session' }
      default:
        return { icon: Mic, color: 'text-muted-foreground', label: 'Ready', desc: 'Awaiting command' }
    }
  }

  const statusConfig = getStatusConfig()

  return (
    <SonarGrid
      className="min-h-screen w-full"
      spacing={36}
      dotRadius={1.6}
      baseOpacity={0.06}
      pingEvery={5}
      speed={160}
      ringWidth={160}
      amplitude={2.2}
      interactive={true}
      pingArea={[0.05, 0.1, 0.95, 0.9]}
    >
      <div className="relative z-10 flex min-h-screen w-full flex-col">
        {/* Mobile Header */}
        <header className="lg:hidden flex h-14 shrink-0 items-center justify-between border-b border-border/50 px-4 bg-background/80 backdrop-blur">
          <div className="flex items-center gap-3">
            <div className="flex h-8 w-8 items-center justify-center rounded-full bg-primary/10">
              <Mic className="h-5 w-5 text-primary" />
            </div>
            <span className="font-semibold text-foreground">Voice Session</span>
          </div>
          <div className="flex items-center gap-1">
            <button
              onClick={() => setShowSettings(!showSettings)}
              className="h-8 w-8 rounded-lg hover:bg-muted transition-colors"
              aria-label="Settings"
            >
              <Settings className="h-4 w-4 text-muted-foreground" />
            </button>
            <HelpCircle className="h-5 w-5 text-muted-foreground/50" />
          </div>
        </header>

        {/* Settings Panel */}
        {showSettings && (
          <div className="lg:hidden fixed inset-0 z-50 bg-background/95 backdrop-blur-sm flex items-end sm:items-center sm:justify-center p-4">
            <div className="w-full max-w-sm rounded-t-2xl sm:rounded-2xl bg-background border border-border shadow-2xl p-6 animate-in">
              <div className="flex items-center justify-between mb-6">
                <h3 className="font-display font-semibold text-lg">Settings</h3>
                <button
                  onClick={() => setShowSettings(false)}
                  className="h-8 w-8 rounded-lg hover:bg-muted transition-colors"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="space-y-4">
                <div>
                  <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide mb-2 block">Microphone</label>
                  <select className="w-full h-10 rounded-xl border border-border bg-background px-4 text-sm focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/15">
                    <option>Default Device</option>
                    <option>External Microphone</option>
                  </select>
                </div>
                <div>
                  <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide mb-2 block">Voice Activity</label>
                  <label className="flex items-center gap-3 cursor-pointer">
                    <input type="checkbox" className="h-4 w-4 rounded border-border text-primary focus:ring-primary" defaultChecked />
                    <span className="text-sm">Auto-detect speech</span>
                  </label>
                </div>
                <button
                  onClick={() => setShowSettings(false)}
                  className="w-full h-10 rounded-xl bg-primary text-primary-foreground font-medium hover:shadow-[0_4px_20px_rgba(234,88,12,0.3)] transition-all"
                >
                  Done
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Main Content */}
        <main className="flex-1 flex items-center justify-center px-4 py-8 lg:px-8 lg:py-12">
          <div className="w-full max-w-lg">
            {/* Session Card - Compact */}
            <article className="glass-strong rounded-2xl p-6 lg:p-8 shadow-xl border border-border/30 relative overflow-hidden">
              {/* Accent top bar */}
              <div className="absolute top-0 left-0 right-0 h-1 bg-gradient-to-r from-transparent via-primary/50 to-transparent" aria-hidden="true" />

              {/* Header Row */}
              <div className="flex items-center gap-4 mb-6 relative z-10">
                <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-primary/10">
                  <Mic className="h-6 w-6 text-primary" />
                </div>
                <div className="flex-1 min-w-0">
                  <p className="text-xs font-semibold text-muted-foreground uppercase tracking-widest mb-1">Voice Session</p>
                  <h1 className="font-display font-semibold text-2xl text-foreground tracking-tight">Booking Assistant</h1>
                </div>
                <div className="flex items-center gap-2">
                  <div className="hidden sm:flex flex-col items-end gap-0.5">
                    <span className={cn('text-xs font-medium', statusConfig.color)}>{statusConfig.label}</span>
                    <span className="text-[10px] text-muted-foreground">{statusConfig.desc}</span>
                  </div>
                  <div
                    className={cn(
                      'flex h-2.5 w-2.5 shrink-0 rounded-full transition-all duration-300',
                      active ? 'bg-emerald-500 shadow-[0_0_0_4px_rgba(16,185,129,0.2)]' : 'bg-muted-foreground/30'
                    )}
                    aria-label={active ? 'Connected' : 'Not connected'}
                  />
                </div>
              </div>

              {/* Visualizer - Compact */}
              <div className="relative mb-6">
                <div
                  className="aspect-square max-w-[280px] mx-auto rounded-xl bg-gradient-to-br from-muted/50 to-muted/20 border border-border/30 flex items-center justify-center overflow-hidden relative"
                >
                  {/* Sonar rings when connected */}
                  {active && agentPresent && (
                    <>
                      <div className="absolute inset-0 flex items-center justify-center" aria-hidden="true">
                        <div className="sonar-ring" style={{ animationDelay: '0ms' }} />
                        <div className="sonar-ring" style={{ animationDelay: '1000ms' }} />
                        <div className="sonar-ring" style={{ animationDelay: '2000ms' }} />
                      </div>
                      <div className="relative flex flex-col items-center gap-2 z-10">
                        <div className="flex gap-1" ref={visualizerRef} style={{ height: '32px', width: '96px' }}>
                          {barsRef.current.map((h, i) => (
                            <div
                              key={i}
                              className="visualizer-bar flex-1 rounded-t bg-primary/70"
                              style={{ height: `${h * 100}%`, animationDelay: `${i * 25}ms` }}
                            />
                          ))}
                        </div>
                        <p className="text-xs text-muted-foreground font-medium">Listening…</p>
                      </div>
                    </>
                  )}

                  {/* Idle state */}
                  {!active && (
                    <div className="flex flex-col items-center justify-center gap-4 text-center p-6">
                      <div className="flex h-20 w-20 items-center justify-center rounded-full bg-primary/5">
                        <Mic className="h-10 w-10 text-primary/40" />
                      </div>
                      <div>
                        <p className="font-display font-medium text-lg text-foreground">Start a Session</p>
                        <p className="text-sm text-muted-foreground mt-1 max-w-xs text-center">
                          Begin a secure voice call with the assistant
                        </p>
                      </div>
                    </div>
                  )}

                  {/* Error state */}
                  {connection === 'error' && (
                    <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 text-center p-6 bg-red-500/5 rounded-xl">
                      <AlertCircle className="h-10 w-10 text-red-500" />
                      <p className="font-medium text-red-600">Connection Error</p>
                      <p className="text-sm text-red-500 max-w-sm">{error}</p>
                    </div>
                  )}
                </div>
              </div>

              {/* Status Hint */}
              <div className="mb-5 text-center relative z-10">
                <p className="text-sm text-muted-foreground leading-relaxed max-w-lg mx-auto" aria-live="polite">
                  {active
                    ? agentPresent
                      ? 'Assistant is in the room. Speak naturally to book.'
                      : 'Connected. Waiting for assistant…'
                    : connection === 'error'
                    ? 'Connection failed. Try starting a new session.'
                    : 'Start a secure voice session when ready.'}
                </p>
              </div>

              {/* Microphone Status */}
              <div className={cn('mb-5 flex items-center justify-center gap-2 text-sm', microphone === 'allowed' ? 'text-emerald-600' : 'text-muted-foreground')}>
                <span className="flex h-7 w-7 items-center justify-center rounded-full bg-muted/50">
                  {microphone === 'allowed' ? (
                    <Mic className="h-3.5 w-3.5" />
                  ) : microphone === 'denied' ? (
                    <MicOff className="h-3.5 w-3.5" />
                  ) : (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  )}
                </span>
                <span className="font-medium">Microphone: <strong className="capitalize">{microphone}</strong></span>
              </div>

              {/* Action Buttons */}
              <div className="flex flex-col gap-3 relative z-10">
                {!hasRoomSession ? (
                  <button
                    onClick={() => void startSession()}
                    disabled={busy}
                    className={cn(
                      'group flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-primary text-primary-foreground font-semibold text-sm transition-all duration-200',
                      'hover:shadow-[0_6px_24px_rgba(234,88,12,0.35)] hover:-translate-y-0.5 active:scale-[0.98]',
                      'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2',
                      'disabled:cursor-wait disabled:opacity-50 disabled:hover:shadow-none disabled:hover:translate-y-0'
                    )}
                  >
                    {busy ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" />
                        <span>Starting…</span>
                      </>
                    ) : (
                      <>
                        <Mic className="h-4 w-4" />
                        <span>Start Voice Session</span>
                      </>
                    )}
                  </button>
                ) : (
                  <button
                    onClick={() => void endSession()}
                    disabled={connection === 'ending'}
                    className={cn(
                      'group flex h-12 w-full items-center justify-center gap-2 rounded-xl border border-border bg-background text-foreground font-semibold text-sm transition-all duration-200',
                      'hover:bg-accent hover:border-border/50 active:scale-[0.98]',
                      'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2',
                      'disabled:cursor-wait disabled:opacity-50'
                    )}
                  >
                    <X className="h-4 w-4" />
                    <span>End Session</span>
                  </button>
                )}

                <p className="text-[10px] text-center text-muted-foreground">
                  Browser will request microphone permission
                </p>
              </div>

              <div ref={audioContainerRef} className="remote-audio absolute inset-0 -z-10 overflow-hidden" aria-hidden="true" />
            </article>

            {/* Footer */}
            <p className="text-center text-[10px] text-muted-foreground mt-4 tracking-wide uppercase">
              Booking Agent · LiveKit
            </p>
          </div>
        </main>
      </div>
    </SonarGrid>
  )
}