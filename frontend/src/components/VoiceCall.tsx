import { useEffect, useRef, useState, useCallback } from 'react'
import type { Room as LiveKitRoom } from 'livekit-client'
import { API_BASE } from '../config'
import { VoicePoweredOrb } from '@/components/ui/voice-powered-orb'
import { Mic, Loader2, X, CheckCircle, AlertCircle, Settings, Volume2, VolumeX, ArrowRight } from 'lucide-react'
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
  const [muted, setMuted] = useState(false)
  const roomRef = useRef<LiveKitRoom | null>(null)
  const audioContainerRef = useRef<HTMLDivElement>(null)
  const startingRef = useRef(false)
  const orbContainerRef = useRef<HTMLDivElement>(null)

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
      } catch { }
      room.disconnect()
    }
    audioContainerRef.current?.replaceChildren()
    setAgentPresent(false)
    setConnection('idle')
  }

  const toggleMute = useCallback(async () => {
    const room = roomRef.current
    if (!room) return
    try {
      await room.localParticipant.setMicrophoneEnabled(!muted)
      setMuted(!muted)
      setMicrophone(muted ? 'allowed' : 'denied')
    } catch { }
  }, [muted])

  const toggleSettings = useCallback(() => setShowSettings(s => !s), [])

  const getStatusConfig = () => {
    switch (connection) {
      case 'connected':
        return { icon: CheckCircle, color: 'text-emerald-400', label: 'LIVE', desc: 'Session active' }
      case 'connecting':
      case 'permission':
      case 'token':
        return { icon: Loader2, color: 'text-primary', label: 'CONNECTING', desc: 'Establishing link' }
      case 'error':
        return { icon: AlertCircle, color: 'text-red-400', label: 'ERROR', desc: 'Connection failed' }
      case 'ending':
        return { icon: X, color: 'text-muted-foreground', label: 'ENDING', desc: 'Closing session' }
      default:
        return { icon: Mic, color: 'text-muted-foreground/50', label: 'READY', desc: 'Awaiting command' }
    }
  }

  const statusConfig = getStatusConfig()
  const StatusIcon = statusConfig.icon

  return (
    <div className="relative min-h-screen w-full overflow-hidden bg-background noise-overlay" style={{ fontFamily: 'var(--font-ui)' }}>
      {/* Copper Aurora Background */}
      <div className="copper-aurora" aria-hidden="true" />

      {/* Ambient orbital rings */}
      <div className="pointer-events-none absolute inset-0" aria-hidden="true">
        <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[600px] h-[600px] rounded-full border border-primary/10 animate-pulse-ring" />
        <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[800px] h-[800px] rounded-full border border-primary/5 animate-pulse-ring" style={{ animationDelay: '1.5s' }} />
        <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[1000px] h-[1000px] rounded-full border border-primary/3 animate-pulse-ring" style={{ animationDelay: '3s' }} />
      </div>

      {/* Corner accents */}
      <div className="pointer-events-none absolute inset-0" aria-hidden="true">
        <div className="absolute top-8 left-8 w-px h-12 bg-primary/30" />
        <div className="absolute top-8 left-8 w-12 h-px bg-primary/30" />
        <div className="absolute top-8 right-8 w-px h-12 bg-primary/30" />
        <div className="absolute top-8 right-8 w-12 h-px bg-primary/30" />
        <div className="absolute bottom-8 left-8 w-px h-12 bg-primary/30" />
        <div className="absolute bottom-8 left-8 w-12 h-px bg-primary/30" />
        <div className="absolute bottom-8 right-8 w-px h-12 bg-primary/30" />
        <div className="absolute bottom-8 right-8 w-12 h-px bg-primary/30" />
      </div>

      {/* Main Layout - Asymmetric */}
      <main className="relative z-10 flex min-h-screen w-full items-center justify-center px-6 lg:px-16">
        <div className="relative w-full max-w-7xl">
          
          {/* Left Column - Typography Hero */}
          <div className="absolute left-0 top-1/2 -translate-y-1/2 w-[45%] min-w-[320px] lg:w-[40%] pr-12 lg:pr-20 z-20">
            {/* Status Badge */}
            <div className={cn('inline-flex items-center gap-2 px-4 py-1.5 rounded-full text-xs font-semibold tracking-widest uppercase mb-8 animate-in stagger-1', 
              active ? 'bg-primary/15 border border-primary/30 text-primary' : 
              connection === 'error' ? 'bg-red-500/15 border border-red-500/30 text-red-400' : 
              'bg-white/5 border border-white/10 text-foreground/70'
            )}>
              <StatusIcon className={cn('h-3 w-3 flex-shrink-0', statusConfig.color)} />
              <span>{statusConfig.label}</span>
              <span className="w-px h-4 bg-white/10 mx-1" />
              <span className="text-[10px] font-normal tracking-normal text-foreground/50">{statusConfig.desc}</span>
            </div>

            {/* Main Headline */}
            <h1 className="font-display font-bold text-5xl lg:text-7xl xl:text-8xl leading-[0.95] tracking-tight text-foreground mb-6 animate-in stagger-2" style={{ fontFamily: 'var(--font-display)' }}>
              <span className="block">Voice</span>
              <span className="block bg-gradient-to-r from-primary via-amber-400 to-primary bg-clip-text text-transparent animate-shimmer">
                Assistant
              </span>
            </h1>

            {/* Description */}
            <p className="text-lg lg:text-xl text-foreground/70 max-w-lg leading-relaxed mb-10 animate-in stagger-3">
              Speak naturally. Book instantly. No forms, no friction — just conversation.
            </p>

            {/* Feature pills */}
            <div className="flex flex-wrap gap-2 animate-in stagger-4">
              <span className="px-3 py-1.5 rounded-full bg-white/5 border border-white/10 text-xs text-foreground/60">
                Real-time voice
              </span>
              <span className="px-3 py-1.5 rounded-full bg-white/5 border border-white/10 text-xs text-foreground/60">
                Natural language
              </span>
              <span className="px-3 py-1.5 rounded-full bg-white/5 border border-white/10 text-xs text-foreground/60">
                Secure & private
              </span>
              <span className="px-3 py-1.5 rounded-full bg-primary/15 border border-primary/30 text-xs text-primary">
                LiveKit powered
              </span>
            </div>

            {/* Bottom brand */}
            <div className="absolute bottom-8 left-0 flex items-center gap-3 text-xs text-foreground/40 animate-in stagger-8">
              <span className="font-mono tracking-wider">Booking Agent</span>
              <span className="w-px h-3 bg-white/10" />
              <span className="font-mono tracking-wider">LiveKit</span>
            </div>
          </div>

          {/* Right Column - Orb Stage */}
          <div className="relative w-full lg:w-[60%] lg:ml-auto flex items-center justify-center min-h-[70vh]">
            
            {/* Orb Container */}
            <div 
              ref={orbContainerRef}
              className="relative w-full max-w-[480px] aspect-square"
            >
              {/* Outer glow rings */}
              <div className="absolute inset-0 animate-rotate-slow" aria-hidden="true">
                <div className="absolute inset-0 rounded-full bg-gradient-to-r from-primary/20 via-transparent to-amber-400/20 blur-2xl opacity-30" />
              </div>
              
              {/* Pulse rings when active */}
              {active && agentPresent && (
                <>
                  <div className="absolute inset-4 rounded-full border border-primary/30 animate-pulse-ring" />
                  <div className="absolute inset-12 rounded-full border border-primary/20 animate-pulse-ring" style={{ animationDelay: '1s' }} />
                  <div className="absolute inset-20 rounded-full border border-primary/10 animate-pulse-ring" style={{ animationDelay: '2s' }} />
                </>
              )}

              {/* The Voice Orb - Center Stage */}
              <div className="relative z-10 w-full h-full">
                {active && (
                  <VoicePoweredOrb
                    enableVoiceControl={active && agentPresent}
                    className="w-full h-full rounded-full"
                    onVoiceDetected={() => {}}
                    hue={24}
                    voiceSensitivity={0.8}
                    maxRotationSpeed={0.3}
                    maxHoverIntensity={0.2}
                  />
                )}

                {/* Idle State */}
                {!active && connection !== 'error' && (
                  <div className="w-full h-full flex flex-col items-center justify-center gap-6 p-8">
                    <div className="relative w-48 h-48 rounded-full bg-gradient-to-br from-primary/10 to-amber-400/10 border border-primary/20 flex items-center justify-center animate-breathe">
                      <div className="w-40 h-40 rounded-full bg-gradient-to-br from-primary/5 to-amber-400/5 border border-primary/10 flex items-center justify-center">
                        <Mic className="h-20 w-20 text-primary/60" />
                      </div>
                      {/* Rotating accent ring */}
                      <div className="absolute inset-[-4px] rounded-full border-2 border-primary/20 animate-rotate-slow" />
                    </div>
                    <div className="text-center max-w-xs">
                      <p className="font-display font-semibold text-3xl text-foreground mb-2" style={{ fontFamily: 'var(--font-display)' }}>
                        Start a Session
                      </p>
                      <p className="text-base text-foreground/60 leading-relaxed">
                        Begin a secure voice call. The assistant listens, understands, and books for you.
                      </p>
                    </div>
                  </div>
                )}

                {/* Error State */}
                {connection === 'error' && (
                  <div className="w-full h-full flex flex-col items-center justify-center gap-4 p-8 text-center">
                    <div className="relative w-48 h-48 rounded-full bg-red-500/10 border border-red-500/20 flex items-center justify-center">
                      <AlertCircle className="h-24 w-24 text-red-500/80" />
                    </div>
                    <div className="max-w-xs">
                      <p className="font-display font-semibold text-2xl text-red-400 mb-2" style={{ fontFamily: 'var(--font-display)' }}>
                        Connection Error
                      </p>
                      <p className="text-sm text-foreground/60">{error}</p>
                    </div>
                  </div>
                )}
              </div>

              {/* Orb Caption */}
              <div className="absolute bottom-[-60px] left-1/2 -translate-x-1/2 text-center animate-in stagger-5">
                <p className="text-xs font-medium text-foreground/50 uppercase tracking-widest">
                  {active && agentPresent ? 'Listening…' : active ? 'Waiting for assistant…' : 'Tap to begin'}
                </p>
                {active && agentPresent && (
                  <div className="mt-2 flex items-center justify-center gap-1.5">
                    <div className="w-1.5 h-1.5 rounded-full bg-primary animate-breathe" />
                    <div className="w-1.5 h-1.5 rounded-full bg-primary animate-breathe" style={{ animationDelay: '0.15s' }} />
                    <div className="w-1.5 h-1.5 rounded-full bg-primary animate-breathe" style={{ animationDelay: '0.3s' }} />
                  </div>
                )}
              </div>
            </div>

            {/* Floating Controls - Orbiting the orb */}
            <div className="pointer-events-none absolute inset-0" aria-hidden="true">
              {/* Top control - Settings */}
              <div className="pointer-events-auto absolute top-4 right-4 animate-in stagger-6">
                <button
                  onClick={toggleSettings}
                  className="group w-12 h-12 rounded-xl glass-copper flex items-center justify-center transition-all duration-300 hover:scale-105 hover:bg-white/8 hover:border-white/15"
                  aria-label="Settings"
                >
                  <Settings className="h-5 w-5 text-foreground/60 group-hover:text-foreground transition-colors" />
                  <div className="absolute inset-0 rounded-xl border border-primary/20 opacity-0 group-hover:opacity-100 transition-opacity" />
                </button>
              </div>

              {/* Right control - Mute */}
              <div className="pointer-events-auto absolute right-4 top-1/2 -translate-y-1/2 animate-in stagger-7">
                <button
                  onClick={toggleMute}
                  disabled={!active}
                  className={cn(
                    'group w-12 h-12 rounded-xl flex items-center justify-center transition-all duration-300 hover:scale-105',
                    muted ? 'glass-copper border border-red-500/30 bg-red-500/10' : 'glass-copper',
                    !active && 'opacity-40 pointer-events-none'
                  )}
                  aria-label={muted ? 'Unmute' : 'Mute'}
                >
                  {muted ? (
                    <VolumeX className="h-5 w-5 text-red-400" />
                  ) : (
                    <Volume2 className="h-5 w-5 text-foreground/60 group-hover:text-foreground transition-colors" />
                  )}
                  <div className="absolute inset-0 rounded-xl border border-primary/20 opacity-0 group-hover:opacity-100 transition-opacity" />
                </button>
              </div>

              {/* Bottom left - Mic status */}
              <div className="pointer-events-auto absolute bottom-4 left-4 animate-in stagger-7">
                <div className={cn('glass-copper px-4 py-2 rounded-xl flex items-center gap-2', microphone === 'allowed' ? 'border-primary/30' : 'border-white/10')}>
                  <div className={cn('w-2 h-2 rounded-full', (microphone === 'allowed' ? 'bg-emerald-400 animate-breathe' : microphone === 'denied' ? 'bg-red-400' : 'bg-muted-foreground animate-pulse'))} />
                  <span className="text-xs font-medium text-foreground/70 capitalize">{microphone}</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </main>

      {/* Action Bar - Bottom */}
      <div className="relative z-20 absolute bottom-0 left-0 right-0 px-6 lg:px-16 pb-8 animate-in stagger-8">
        <div className="max-w-7xl mx-auto flex flex-col sm:flex-row items-center justify-between gap-4">
          
          {/* Primary Action */}
          <div className="w-full sm:w-auto flex-1">
            {!hasRoomSession ? (
              <button
                onClick={() => void startSession()}
                disabled={busy}
                className={cn(
                  'group relative w-full h-16 sm:h-18 rounded-2xl font-display font-semibold text-base sm:text-lg overflow-hidden transition-all duration-300',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:ring-offset-background',
                  'disabled:cursor-wait disabled:opacity-50 disabled:hover:scale-100',
                  busy 
                    ? 'bg-white/5 border border-white/10 text-foreground/50' 
                    : 'bg-gradient-to-r from-primary via-orange-500 to-primary bg-[length:200%_100%] text-primary-foreground copper-glow-strong hover:animate-shimmer active:scale-[0.98]'
                )}
              >
                <span className="relative z-10 flex items-center justify-center gap-3">
                  {busy ? (
                    <>
                      <Loader2 className="h-5 w-5 animate-spin" />
                      <span>Starting…</span>
                    </>
                  ) : (
                    <>
                      <Mic className="h-5 w-5" />
                      <span>Start Voice Session</span>
                      <ArrowRight className="h-5 w-5 group-hover:translate-x-1 transition-transform" />
                    </>
                  )}
                </span>
                {/* Shimmer overlay */}
                {!busy && (
                  <div className="absolute inset-0 bg-gradient-to-r from-transparent via-white/20 to-transparent animate-shimmer" />
                )}
              </button>
            ) : (
              <button
                onClick={() => void endSession()}
                disabled={connection === 'ending'}
                className={cn(
                  'group relative w-full h-16 sm:h-18 rounded-2xl font-display font-semibold text-base sm:text-lg overflow-hidden transition-all duration-300',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:ring-offset-background',
                  'disabled:cursor-wait disabled:opacity-50',
                  connection === 'ending'
                    ? 'bg-white/5 border border-white/10 text-foreground/50'
                    : 'glass-copper-strong border border-white/10 text-foreground hover:bg-white/8 hover:border-primary/30 active:scale-[0.98]'
                )}
              >
                <span className="relative z-10 flex items-center justify-center gap-3">
                  <X className="h-5 w-5" />
                  <span>End Session</span>
                </span>
              </button>
            )}
          </div>

          {/* Secondary hint */}
          <div className="w-full sm:w-auto text-right">
            <p className="text-[11px] font-medium text-foreground/40 uppercase tracking-wider">
              Microphone access required
            </p>
          </div>
        </div>
      </div>

      {/* Settings Panel */}
      {showSettings && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 animate-in">
          <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={() => setShowSettings(false)} />
          <div className="relative z-10 w-full max-w-md rounded-3xl glass-copper-strong p-8 animate-in stagger-1">
            <div className="flex items-center justify-between mb-8">
              <h3 className="font-display font-semibold text-xl" style={{ fontFamily: 'var(--font-display)' }}>Settings</h3>
              <button
                onClick={() => setShowSettings(false)}
                className="w-10 h-10 rounded-xl glass-copper flex items-center justify-center hover:bg-white/5 transition-colors"
              >
                <X className="h-5 w-5 text-foreground/60" />
              </button>
            </div>
            <div className="space-y-6">
              <div>
                <label className="text-xs font-medium text-foreground/50 uppercase tracking-widest mb-3 block">Microphone</label>
                <select className="w-full h-12 rounded-xl glass-copper border border-white/10 bg-white/3 px-4 text-sm focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/20 appearance-none">
                  <option>Default Device</option>
                  <option>External Microphone</option>
                </select>
              </div>
              <div>
                <label className="text-xs font-medium text-foreground/50 uppercase tracking-widest mb-3 block">Voice Activity</label>
                <label className="flex items-center gap-3 cursor-pointer">
                  <input type="checkbox" className="w-5 h-5 rounded-lg border border-white/20 bg-white/3 text-primary focus:ring-primary accent-primary" defaultChecked />
                  <span className="text-sm text-foreground">Auto-detect speech</span>
                </label>
              </div>
              <button
                onClick={() => setShowSettings(false)}
                className="w-full h-12 rounded-xl bg-gradient-to-r from-primary to-orange-500 text-primary-foreground font-medium transition-all hover:copper-glow active:scale-[0.98]"
              >
                Done
              </button>
            </div>
          </div>
        </div>
      )}

      <div ref={audioContainerRef} className="absolute inset-0 -z-10 overflow-hidden" aria-hidden="true" />
    </div>
  )
}