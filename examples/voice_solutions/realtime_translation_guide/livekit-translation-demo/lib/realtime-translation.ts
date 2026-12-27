"use client"

import * as React from "react"

import {
  REALTIME_TRANSLATION_CALL_URL,
  TRANSLATION_LANGUAGES,
  buildSessionUpdate,
} from "@/lib/realtime-translation-config"

export type TranslationLanguage = {
  value: string
  label: string
}

export { TRANSLATION_LANGUAGES }

export type TranslationStatus = "idle" | "connecting" | "connected" | "error"

type TranslationTokenResponse = {
  clientSecret: string
  expiresAt: number | null
}

type UseRemoteTranslationOptions = {
  enabled: boolean
  sourceTrack: MediaStreamTrack | null
  language: string
  sourceTranscriptionEnabled: boolean
  noiseReductionEnabled: boolean
  audioOutputDeviceId?: string
  translatedVolume: number
}

export type UseRemoteTranslationResult = {
  status: TranslationStatus
  error: string | null
  sourceTranscript: string
  translatedTranscript: string
  sourceSubtitle: string
  translatedSubtitle: string
  hasOutputAudio: boolean
}

type TranslationSessionConfig = {
  language: string
  sourceTranscriptionEnabled: boolean
  noiseReductionEnabled: boolean
}

type RealtimeEvent = {
  type?: unknown
  delta?: unknown
  error?: unknown
}

export function useRemoteTranslation({
  enabled,
  sourceTrack,
  language,
  sourceTranscriptionEnabled,
  noiseReductionEnabled,
  audioOutputDeviceId,
  translatedVolume,
}: UseRemoteTranslationOptions): UseRemoteTranslationResult {
  const [status, setStatus] = React.useState<TranslationStatus>("idle")
  const [error, setError] = React.useState<string | null>(null)
  const [sourceTranscript, setSourceTranscript] = React.useState("")
  const [translatedTranscript, setTranslatedTranscript] = React.useState("")
  const [hasOutputAudio, setHasOutputAudio] = React.useState(false)
  const dataChannelRef = React.useRef<RTCDataChannel | null>(null)
  const translatedAudioRef = React.useRef<HTMLAudioElement | null>(null)
  const translatedVolumeRef = React.useRef(translatedVolume)
  const outputDeviceRef = React.useRef(audioOutputDeviceId)
  const sessionConfigRef = React.useRef<TranslationSessionConfig>({
    language,
    sourceTranscriptionEnabled,
    noiseReductionEnabled,
  })
  const active = enabled && !!sourceTrack

  React.useEffect(() => {
    translatedVolumeRef.current = translatedVolume
    if (translatedAudioRef.current) {
      translatedAudioRef.current.volume = translatedVolume
    }
  }, [translatedVolume])

  React.useEffect(() => {
    outputDeviceRef.current = audioOutputDeviceId
    const audio = translatedAudioRef.current
    if (audio?.setSinkId) {
      void audio.setSinkId(audioOutputDeviceId || "").catch(() => {
        if (audio === translatedAudioRef.current) {
          setError("Could not switch translation audio output.")
        }
      })
    }
  }, [audioOutputDeviceId])

  React.useEffect(() => {
    const nextConfig = {
      language,
      sourceTranscriptionEnabled,
      noiseReductionEnabled,
    }
    sessionConfigRef.current = nextConfig

    const dataChannel = dataChannelRef.current
    if (!active || !dataChannel || dataChannel.readyState !== "open") {
      return
    }

    dataChannel.send(JSON.stringify(buildTranslationSessionUpdate(nextConfig)))
  }, [active, language, noiseReductionEnabled, sourceTranscriptionEnabled])

  React.useEffect(() => {
    if (!active || !sourceTrack) {
      return
    }

    const activeSourceTrack = sourceTrack
    const controller = new AbortController()
    const { signal } = controller
    let peerConnection: RTCPeerConnection | null = null
    let dataChannel: RTCDataChannel | null = null
    let translatedAudio: HTMLAudioElement | null = null

    async function connect() {
      const initialSessionConfig = sessionConfigRef.current
      setStatus("connecting")
      setError(null)
      setSourceTranscript("")
      setTranslatedTranscript("")
      setHasOutputAudio(false)

      try {
        const tokenResponse = await fetch("/api/realtime/translation-token", {
          signal,
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            language: initialSessionConfig.language,
            inputTranscriptionEnabled:
              initialSessionConfig.sourceTranscriptionEnabled,
            noiseReductionEnabled: initialSessionConfig.noiseReductionEnabled,
          }),
        })

        if (!tokenResponse.ok) {
          throw new Error(await tokenResponse.text())
        }

        const token = (await tokenResponse.json()) as TranslationTokenResponse

        if (signal.aborted) {
          return
        }

        peerConnection = new RTCPeerConnection()
        dataChannel = peerConnection.createDataChannel("oai-events")
        translatedAudio = new Audio()
        translatedAudio.setAttribute("playsinline", "")
        translatedAudio.volume = translatedVolumeRef.current

        dataChannelRef.current = dataChannel
        translatedAudioRef.current = translatedAudio

        peerConnection.ontrack = async ({ streams, track }) => {
          if (!translatedAudio || signal.aborted) {
            return
          }

          const audio = translatedAudio
          const output = outputDeviceRef.current
          try {
            if (output && audio.setSinkId) await audio.setSinkId(output)
            if (signal.aborted) return
            audio.srcObject = streams[0] ?? new MediaStream([track])
            await audio.play()
            if (!signal.aborted) setHasOutputAudio(true)
          } catch (audioError) {
            if (signal.aborted) return
            setError(getErrorMessage(audioError))
            setStatus("error")
          }
        }

        peerConnection.onconnectionstatechange = () => {
          if (!peerConnection || signal.aborted) {
            return
          }

          if (peerConnection.connectionState === "failed") {
            setError("Translation WebRTC connection failed")
            setStatus("error")
          }

          if (peerConnection.connectionState === "connected") {
            setStatus("connected")
          }
        }

        dataChannel.onopen = () => {
          if (!dataChannel || signal.aborted) {
            return
          }

          dataChannel.send(
            JSON.stringify(
              buildTranslationSessionUpdate(sessionConfigRef.current)
            )
          )
        }
        dataChannel.onmessage = (event) => {
          if (!signal.aborted) {
            void handleRealtimeEvent(event.data, {
              onSessionReady: () => setStatus("connected"),
              // Deltas can split words or arrive in languages without spaces.
              onInputTranscript: (delta) => {
                setSourceTranscript((current) => current + delta)
              },
              onOutputTranscript: (delta) => {
                setTranslatedTranscript((current) => current + delta)
              },
              onError: (message) => {
                setError(message)
                setStatus("error")
              },
            })
          }
        }
        dataChannel.onerror = () => {
          if (!signal.aborted) {
            setError("Translation data channel failed")
            setStatus("error")
          }
        }

        peerConnection.addTrack(
          activeSourceTrack,
          new MediaStream([activeSourceTrack])
        )

        const offer = await peerConnection.createOffer()
        await peerConnection.setLocalDescription(offer)

        const sdpResponse = await fetch(REALTIME_TRANSLATION_CALL_URL, {
          signal,
          method: "POST",
          headers: {
            Authorization: `Bearer ${token.clientSecret}`,
            "Content-Type": "application/sdp",
          },
          body: offer.sdp,
        })

        const answerSdp = await sdpResponse.text()
        if (!sdpResponse.ok) {
          throw new Error(answerSdp)
        }

        await peerConnection.setRemoteDescription({
          type: "answer",
          sdp: answerSdp,
        })

        if (!signal.aborted) {
          setStatus("connected")
        }
      } catch (connectError) {
        if (!signal.aborted) {
          setError(getErrorMessage(connectError))
          setStatus("error")
        }
      }
    }

    void connect()

    return () => {
      controller.abort()
      dataChannel?.close()
      peerConnection?.close()

      if (translatedAudio) {
        translatedAudio.pause()
        translatedAudio.srcObject = null
      }

      if (dataChannelRef.current === dataChannel) {
        dataChannelRef.current = null
      }
      if (translatedAudioRef.current === translatedAudio) {
        translatedAudioRef.current = null
      }
    }
  }, [active, sourceTrack])

  return {
    status: active ? status : "idle",
    error: active ? error : null,
    sourceTranscript,
    translatedTranscript,
    sourceSubtitle: getSubtitle(sourceTranscript),
    translatedSubtitle: getSubtitle(translatedTranscript),
    hasOutputAudio:
      active && status === "connected" && !error && hasOutputAudio,
  }
}

async function handleRealtimeEvent(
  payload: unknown,
  handlers: {
    onSessionReady: () => void
    onInputTranscript: (delta: string) => void
    onOutputTranscript: (delta: string) => void
    onError: (message: string) => void
  }
) {
  const text =
    typeof payload === "string"
      ? payload
      : payload instanceof Blob
        ? await payload.text()
        : null

  if (!text) {
    return
  }

  let event: RealtimeEvent
  try {
    event = JSON.parse(text) as RealtimeEvent
  } catch {
    return
  }

  if (!event || typeof event !== "object") return

  if (event.type === "session.updated") {
    handlers.onSessionReady()
    return
  }

  if (event.type === "session.input_transcript.delta") {
    if (typeof event.delta === "string") {
      handlers.onInputTranscript(event.delta)
    }
    return
  }

  if (event.type === "session.output_transcript.delta") {
    if (typeof event.delta === "string") {
      handlers.onOutputTranscript(event.delta)
    }
    return
  }

  if (event.type === "error") {
    const error = event.error
    if (error && typeof error === "object" && !Array.isArray(error)) {
      const message = (error as Record<string, unknown>).message
      handlers.onError(
        typeof message === "string" ? message : "Translation error"
      )
      return
    }

    handlers.onError("Translation error")
  }
}

function buildTranslationSessionUpdate(config: TranslationSessionConfig) {
  return buildSessionUpdate({
    language: config.language,
    inputTranscriptionEnabled: config.sourceTranscriptionEnabled,
    noiseReductionEnabled: config.noiseReductionEnabled,
  })
}

function getSubtitle(transcript: string) {
  const normalized = transcript.replace(/\s+/g, " ").trim()

  if (!normalized) {
    return ""
  }

  const sentenceStart = Math.max(
    normalized.lastIndexOf(". "),
    normalized.lastIndexOf("? "),
    normalized.lastIndexOf("! ")
  )
  const latest =
    sentenceStart >= 0 ? normalized.slice(sentenceStart + 2) : normalized

  return latest.length > 180 ? latest.slice(latest.length - 180) : latest
}

function getErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Translation failed"
}
