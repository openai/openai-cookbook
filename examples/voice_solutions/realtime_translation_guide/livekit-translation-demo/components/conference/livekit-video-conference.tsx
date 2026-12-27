"use client"

import * as React from "react"
import {
  Room,
  RoomEvent,
  Track,
  VideoPresets,
  type Participant,
  type RoomConnectOptions,
} from "livekit-client"
import {
  AlertCircleIcon,
  CheckIcon,
  ChevronDownIcon,
  CopyIcon,
  LanguagesIcon,
  MicOffIcon,
  PhoneOffIcon,
  VideoOffIcon,
} from "lucide-react"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  Popover,
  PopoverContent,
  PopoverClose,
  PopoverTrigger,
} from "@/components/ui/popover"
import { Separator } from "@/components/ui/separator"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Slider } from "@/components/ui/slider"
import { Spinner } from "@/components/ui/spinner"
import { Switch } from "@/components/ui/switch"
import { useMounted } from "@/hooks/use-mounted"
import { cn } from "@/lib/utils"
import {
  TRANSLATION_LANGUAGES,
  useRemoteTranslation,
  type TranslationStatus,
  type UseRemoteTranslationResult,
} from "@/lib/realtime-translation"

type ConnectionDetails = {
  serverUrl: string
  roomName: string
  participantName: string
  participantToken: string
}

type JoinState = "setup" | "connecting" | "connected"
type MediaPermissionName = "camera" | "microphone"
type MeetingTileModel = {
  participant: Participant
  label: string
  isLocal: boolean
  highlighted: boolean
  visualIndex: number
}
type ParticipantPresence = {
  identity: string
  name: string
}
type ParticipantsResponse = {
  participants: ParticipantPresence[]
}
type MeetingMenu = "audio" | "video" | "language" | "translation"
type DeviceMenuOption = {
  id: string
  label: string
  selected: boolean
  disabled?: boolean
  onSelect: () => void
}
type DeviceMenuSection = {
  label: string
  emptyLabel: string
  options: DeviceMenuOption[]
}
type ParticipantTranslationSnapshot = UseRemoteTranslationResult & {
  participantId: string
  participantName: string
  hasSourceTrack: boolean
}

const mediaOn = "bg-white text-zinc-900 transition-none hover:bg-zinc-200"
const mediaOff = "bg-red-700 text-white transition-none hover:bg-red-800"
const callButton =
  "bg-muted text-foreground hover:bg-accent aria-expanded:bg-accent"
const selectedCallButton =
  "bg-primary text-primary-foreground hover:brightness-95"

const menuPadding = { top: 72, left: 12, right: 12, bottom: 12 }

const DEFAULT_ROOM_NAME = "test-demo"
const DEFAULT_PARTICIPANT_NAME = "Blossom"
const MAX_VISIBLE_PARTICIPANTS = 6
const SPEAKING_LEVEL_FLOOR = 0.08
const LANDSCAPE_VIDEO = VideoPresets.h1080
const LANDSCAPE_VIDEO_CONSTRAINTS = {
  aspectRatio: { ideal: 16 / 9 },
  frameRate: { ideal: 30, max: 30 },
  height: { ideal: LANDSCAPE_VIDEO.height },
  width: { ideal: LANDSCAPE_VIDEO.width },
} satisfies MediaTrackConstraints

const CONNECT_OPTIONS: RoomConnectOptions = {
  autoSubscribe: true,
}

function getDeviceLabel(
  device: MediaDeviceInfo,
  fallbackPrefix: "Camera" | "Microphone" | "Speaker",
  index: number
) {
  const label = device.label.trim() || `${fallbackPrefix} ${index + 1}`
  return label.replace(/\s+\([0-9a-f]{4}:[0-9a-f]{4}\)$/i, "")
}

export function LiveKitVideoConference({
  initialRoomName,
}: {
  initialRoomName?: string
}) {
  const [participantName, setParticipantName] = React.useState(
    DEFAULT_PARTICIPANT_NAME
  )
  const [roomName, setRoomName] = React.useState(
    initialRoomName?.trim() || DEFAULT_ROOM_NAME
  )
  const [translationLanguage, setTranslationLanguage] = React.useState("es")
  const [audioInputs, setAudioInputs] = React.useState<MediaDeviceInfo[]>([])
  const [audioOutputs, setAudioOutputs] = React.useState<MediaDeviceInfo[]>([])
  const [videoInputs, setVideoInputs] = React.useState<MediaDeviceInfo[]>([])
  const [audioDeviceId, setAudioDeviceId] = React.useState("")
  const [audioOutputDeviceId, setAudioOutputDeviceId] = React.useState("")
  const [videoDeviceId, setVideoDeviceId] = React.useState("")
  const [micEnabled, setMicEnabled] = React.useState(true)
  const [cameraEnabled, setCameraEnabled] = React.useState(true)
  const [previewStream, setPreviewStream] = React.useState<MediaStream | null>(
    null
  )
  const [joinState, setJoinState] = React.useState<JoinState>("setup")
  const [room, setRoom] = React.useState<Room | null>(null)
  const [errorMessage, setErrorMessage] = React.useState<string | null>(null)
  const [previewErrorMessage, setPreviewErrorMessage] = React.useState<
    string | null
  >(null)
  const [previewRequestKey, setPreviewRequestKey] = React.useState(0)
  const [permissionRevision, setPermissionRevision] = React.useState(0)
  const [, setRevision] = React.useState(0)
  const [lobbyParticipants, setLobbyParticipants] = React.useState<
    ParticipantPresence[]
  >([])
  const hasMounted = useMounted()

  const pendingJoin = React.useRef<AbortController | null>(null)
  const previewVideoRef = React.useRef<HTMLVideoElement | null>(null)

  React.useEffect(() => {
    let cancelled = false
    const statuses: PermissionStatus[] = []

    async function watchMediaPermissions() {
      const nextStatuses = await Promise.all([
        queryMediaPermission("camera"),
        queryMediaPermission("microphone"),
      ])

      if (cancelled) {
        return
      }

      nextStatuses.forEach((status) => {
        if (!status) {
          return
        }

        statuses.push(status)
        status.onchange = () => {
          setPermissionRevision((current) => current + 1)
        }
      })
    }

    watchMediaPermissions()

    return () => {
      cancelled = true
      statuses.forEach((status) => {
        status.onchange = null
      })
    }
  }, [])

  React.useEffect(() => {
    if (joinState !== "setup") {
      return
    }

    const normalizedRoomName = roomName.trim() || DEFAULT_ROOM_NAME
    let cancelled = false
    let activeController: AbortController | null = null

    async function refreshParticipants() {
      activeController?.abort()
      const controller = new AbortController()
      activeController = controller

      try {
        const participantsUrl = new URL(
          "/api/livekit/participants",
          window.location.origin
        )
        participantsUrl.searchParams.set("roomName", normalizedRoomName)

        const response = await fetch(participantsUrl.toString(), {
          signal: controller.signal,
        })

        if (!response.ok) {
          throw new Error(await response.text())
        }

        const data = (await response.json()) as ParticipantsResponse

        if (!cancelled) {
          setLobbyParticipants(data.participants)
        }
      } catch {
        if (!cancelled && !controller.signal.aborted) {
          setLobbyParticipants([])
        }
      }
    }

    void refreshParticipants()
    const interval = window.setInterval(() => {
      void refreshParticipants()
    }, 3000)

    return () => {
      cancelled = true
      activeController?.abort()
      window.clearInterval(interval)
    }
  }, [joinState, roomName])

  const applyDevices = React.useCallback((devices: MediaDeviceInfo[]) => {
    const nextAudioInputs = devices.filter(
      (device) => device.kind === "audioinput" && device.deviceId
    )
    const nextAudioOutputs = devices.filter(
      (device) => device.kind === "audiooutput" && device.deviceId
    )
    const nextVideoInputs = devices.filter(
      (device) => device.kind === "videoinput" && device.deviceId
    )

    setAudioInputs(nextAudioInputs)
    setAudioOutputs(nextAudioOutputs)
    setVideoInputs(nextVideoInputs)
    setAudioDeviceId((current) =>
      nextAudioInputs.some((device) => device.deviceId === current)
        ? current
        : nextAudioInputs[0]?.deviceId || ""
    )
    setAudioOutputDeviceId((current) =>
      nextAudioOutputs.some((device) => device.deviceId === current)
        ? current
        : nextAudioOutputs.find((device) => device.deviceId === "default")
            ?.deviceId ||
          nextAudioOutputs[0]?.deviceId ||
          ""
    )
    setVideoDeviceId((current) =>
      nextVideoInputs.some((device) => device.deviceId === current)
        ? current
        : nextVideoInputs[0]?.deviceId || ""
    )
  }, [])

  const refreshDevices = React.useCallback(async () => {
    if (!navigator.mediaDevices?.enumerateDevices) {
      return
    }

    applyDevices(await navigator.mediaDevices.enumerateDevices())
  }, [applyDevices])

  React.useEffect(() => {
    if (!navigator.mediaDevices?.enumerateDevices) {
      return
    }

    let cancelled = false

    function loadDevices() {
      navigator.mediaDevices
        .enumerateDevices()
        .then((devices) => {
          if (!cancelled) {
            applyDevices(devices)
          }
        })
        .catch((error) => {
          console.error(error)
        })
    }

    loadDevices()
    navigator.mediaDevices.addEventListener("devicechange", loadDevices)

    return () => {
      cancelled = true
      navigator.mediaDevices.removeEventListener("devicechange", loadDevices)
    }
  }, [applyDevices])

  // biome-ignore lint/correctness/useExhaustiveDependencies(permissionRevision): Restart the preview when permissions change.
  // biome-ignore lint/correctness/useExhaustiveDependencies(previewRequestKey): Retry even when the selected devices stay the same.
  React.useEffect(() => {
    if (joinState !== "setup") {
      return
    }

    if (!cameraEnabled && !micEnabled) {
      setPreviewStream(null)
      setPreviewErrorMessage(null)
      return
    }

    let cancelled = false
    let stream: MediaStream | null = null

    async function startPreview() {
      try {
        const [cameraPermission, microphonePermission] = await Promise.all([
          cameraEnabled ? queryMediaPermission("camera") : null,
          micEnabled ? queryMediaPermission("microphone") : null,
        ])

        if (cancelled) {
          return
        }

        if (
          cameraPermission?.state === "denied" ||
          microphonePermission?.state === "denied"
        ) {
          setPreviewStream(null)
          setPreviewErrorMessage(
            cameraPermission?.state === "denied"
              ? "Camera blocked"
              : "Microphone blocked"
          )
          return
        }

        stream = await navigator.mediaDevices.getUserMedia({
          video: cameraEnabled
            ? {
                deviceId: videoDeviceId ? { exact: videoDeviceId } : undefined,
                ...LANDSCAPE_VIDEO_CONSTRAINTS,
              }
            : false,
          audio: micEnabled
            ? { deviceId: audioDeviceId ? { exact: audioDeviceId } : undefined }
            : false,
        })

        if (cancelled) {
          stopMediaStream(stream)
          return
        }

        setPreviewStream(stream)
        setPreviewErrorMessage(null)
        void refreshDevices().catch(() => {})
      } catch {
        if (!cancelled) {
          setPreviewStream(null)
          setPreviewErrorMessage(
            cameraEnabled && micEnabled
              ? "Camera or microphone unavailable"
              : cameraEnabled
                ? "Camera unavailable"
                : "Microphone unavailable"
          )
        }
      }
    }

    startPreview()

    return () => {
      cancelled = true
      stopMediaStream(stream)
    }
  }, [
    audioDeviceId,
    cameraEnabled,
    joinState,
    micEnabled,
    permissionRevision,
    previewRequestKey,
    refreshDevices,
    videoDeviceId,
  ])

  React.useEffect(() => {
    const previewVideo = previewVideoRef.current

    if (!previewVideo) {
      return
    }

    previewVideo.srcObject = previewStream

    return () => {
      previewVideo.srcObject = null
    }
  }, [previewStream])

  React.useEffect(() => () => pendingJoin.current?.abort(), [])

  React.useEffect(() => {
    if (!room) return

    function onDisconnected() {
      setRoom(null)
      setJoinState("setup")
      setErrorMessage("Disconnected from the room. Join again to reconnect.")
    }

    room.on(RoomEvent.Disconnected, onDisconnected)
    return () => {
      room.off(RoomEvent.Disconnected, onDisconnected)
      void room.disconnect()
    }
  }, [room])

  const roomUrl = React.useMemo(() => {
    if (typeof window === "undefined") {
      return ""
    }

    const url = new URL(window.location.href)
    url.pathname = `/${encodeURIComponent(roomName.trim() || DEFAULT_ROOM_NAME)}`
    url.search = ""
    url.hash = ""
    return url.toString()
  }, [roomName])

  const participants = room
    ? [room.localParticipant, ...Array.from(room.remoteParticipants.values())]
    : []
  const isConnected = joinState === "connected" && room

  React.useEffect(() => {
    document.body.dataset.meetingState = isConnected ? "connected" : "lobby"
    window.dispatchEvent(new CustomEvent("realtime-translation:meeting-state"))

    return () => {
      document.body.dataset.meetingState = "lobby"
      window.dispatchEvent(
        new CustomEvent("realtime-translation:meeting-state")
      )
    }
  }, [isConnected])

  async function joinRoom(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pendingJoin.current) return
    const controller = new AbortController()
    pendingJoin.current = controller

    const normalizedRoomName = roomName.trim() || DEFAULT_ROOM_NAME
    const normalizedParticipantName =
      participantName.trim() || DEFAULT_PARTICIPANT_NAME
    let nextRoom: Room | null = null

    window.history.replaceState(
      null,
      "",
      `/${encodeURIComponent(normalizedRoomName)}`
    )
    setJoinState("connecting")
    setErrorMessage(null)

    try {
      const tokenUrl = new URL("/api/livekit/token", window.location.origin)
      tokenUrl.searchParams.set("roomName", normalizedRoomName)
      tokenUrl.searchParams.set("participantName", normalizedParticipantName)

      const response = await fetch(tokenUrl, { signal: controller.signal })
      if (!response.ok) {
        throw new Error(await response.text())
      }

      const details = (await response.json()) as ConnectionDetails
      controller.signal.throwIfAborted()
      nextRoom = new Room({
        adaptiveStream: true,
        dynacast: true,
        videoCaptureDefaults: {
          deviceId: videoDeviceId || undefined,
          frameRate: 30,
          resolution: LANDSCAPE_VIDEO,
        },
        audioCaptureDefaults: {
          deviceId: audioDeviceId || undefined,
        },
        publishDefaults: {
          red: true,
          simulcast: false,
          videoEncoding: LANDSCAPE_VIDEO.encoding,
        },
      })

      const bumpRevision = () => setRevision((current) => current + 1)
      nextRoom
        .on(RoomEvent.Connected, bumpRevision)
        .on(RoomEvent.ConnectionStateChanged, bumpRevision)
        .on(RoomEvent.ParticipantConnected, bumpRevision)
        .on(RoomEvent.ParticipantDisconnected, bumpRevision)
        .on(RoomEvent.TrackSubscribed, bumpRevision)
        .on(RoomEvent.TrackUnsubscribed, bumpRevision)
        .on(RoomEvent.TrackPublished, bumpRevision)
        .on(RoomEvent.TrackUnpublished, bumpRevision)
        .on(RoomEvent.TrackMuted, bumpRevision)
        .on(RoomEvent.TrackUnmuted, bumpRevision)
        .on(RoomEvent.LocalTrackPublished, bumpRevision)
        .on(RoomEvent.LocalTrackUnpublished, bumpRevision)

      setPreviewStream(null)
      controller.signal.addEventListener(
        "abort",
        () => void nextRoom?.disconnect()
      )

      await nextRoom.connect(
        details.serverUrl,
        details.participantToken,
        CONNECT_OPTIONS
      )

      if (cameraEnabled) {
        await nextRoom.localParticipant.setCameraEnabled(true, {
          deviceId: videoDeviceId || undefined,
          frameRate: 30,
          resolution: LANDSCAPE_VIDEO,
        })
      }

      if (micEnabled) {
        await nextRoom.localParticipant.setMicrophoneEnabled(true, {
          deviceId: audioDeviceId || undefined,
        })
      }

      controller.signal.throwIfAborted()
      setRoom(nextRoom)
      setJoinState("connected")
    } catch (error) {
      void nextRoom?.disconnect()
      if (controller.signal.aborted) return
      const message =
        error instanceof Error ? error.message : "Unable to join the room."
      setErrorMessage(message)
      setJoinState("setup")
      setRoom(null)
    } finally {
      pendingJoin.current = null
    }
  }

  function leaveRoom() {
    setRoom(null)
    setJoinState("setup")
    setErrorMessage(null)
    void refreshDevices().catch(() => {})
  }

  async function copyRoomUrl() {
    return copyTextToClipboard(roomUrl)
  }

  async function toggleMicrophone() {
    const nextEnabled = !micEnabled
    try {
      await room?.localParticipant.setMicrophoneEnabled(nextEnabled, {
        deviceId: audioDeviceId || undefined,
      })
      setMicEnabled(nextEnabled)
      if (room) setErrorMessage(null)
    } catch {
      setErrorMessage(
        "Could not change the microphone. Check its permissions or select another input."
      )
    }
  }

  async function toggleCamera() {
    const nextEnabled = !cameraEnabled
    try {
      await room?.localParticipant.setCameraEnabled(nextEnabled, {
        deviceId: videoDeviceId || undefined,
        frameRate: 30,
        resolution: LANDSCAPE_VIDEO,
      })
      setCameraEnabled(nextEnabled)
      if (room) setErrorMessage(null)
    } catch {
      setErrorMessage(
        "Could not change the camera. Check its permissions or select another input."
      )
    }
  }

  async function selectDevice(kind: MediaDeviceKind, deviceId: string) {
    if (!room) return
    try {
      const changed = await room.switchActiveDevice(kind, deviceId)
      if (!changed) throw new Error("Device unavailable")

      if (kind === "audioinput") setAudioDeviceId(deviceId)
      if (kind === "audiooutput") setAudioOutputDeviceId(deviceId)
      if (kind === "videoinput") setVideoDeviceId(deviceId)
      setErrorMessage(null)
    } catch {
      setErrorMessage(
        "Could not switch devices. Check your browser permissions or try another device."
      )
    }
  }

  function retryPreview() {
    setPreviewErrorMessage(null)
    setPreviewRequestKey((current) => current + 1)
  }

  return (
    <main className="min-h-[calc(100svh-4rem)] bg-background text-foreground">
      <div className="flex min-h-[calc(100svh-4rem)] flex-col">
        <div
          className={cn(
            "flex w-full flex-1 flex-col",
            isConnected
              ? "h-[calc(100dvh-4rem)]"
              : "mx-auto max-w-6xl gap-3 px-4 pb-4 sm:px-6 md:gap-6 md:pb-12"
          )}
        >
          {errorMessage ? (
            <Alert variant="destructive" className="mx-auto w-full max-w-3xl">
              <AlertCircleIcon />
              <AlertTitle>
                {isConnected
                  ? "Device needs attention"
                  : "Connection needs attention"}
              </AlertTitle>
              <AlertDescription className="wrap-anywhere">
                {errorMessage}
              </AlertDescription>
            </Alert>
          ) : null}

          {isConnected ? (
            <ConnectedMeeting
              room={room}
              participants={participants}
              participantName={participantName}
              translationLanguage={translationLanguage}
              micEnabled={micEnabled}
              cameraEnabled={cameraEnabled}
              audioInputs={audioInputs}
              audioOutputs={audioOutputs}
              videoInputs={videoInputs}
              audioDeviceId={audioDeviceId}
              audioOutputDeviceId={audioOutputDeviceId}
              videoDeviceId={videoDeviceId}
              onCopyRoomUrl={copyRoomUrl}
              onLeaveRoom={leaveRoom}
              onTranslationLanguageChange={setTranslationLanguage}
              onAudioDeviceChange={(id) => selectDevice("audioinput", id)}
              onAudioOutputDeviceChange={(id) =>
                selectDevice("audiooutput", id)
              }
              onToggleCamera={toggleCamera}
              onToggleMicrophone={toggleMicrophone}
              onVideoDeviceChange={(id) => selectDevice("videoinput", id)}
            />
          ) : (
            <form
              onSubmit={joinRoom}
              inert={joinState === "connecting"}
              className="grid flex-1 grid-cols-1 content-center items-start gap-6 py-4 md:grid-cols-[minmax(0,1fr)_18rem] md:gap-12 md:py-8 lg:grid-cols-[minmax(0,44rem)_22rem]"
            >
              <section className="flex flex-col items-center gap-4">
                <div className="relative grid aspect-video min-h-52 w-full max-w-[43rem] place-items-center overflow-hidden rounded-xl bg-zinc-900 text-white shadow-lg">
                  {previewStream && cameraEnabled ? (
                    <video
                      ref={previewVideoRef}
                      autoPlay
                      muted
                      playsInline
                      className="absolute inset-0 size-full scale-x-[-1] object-contain"
                    />
                  ) : previewErrorMessage ? (
                    <div
                      role="status"
                      className="flex flex-col items-center gap-3 px-5 pb-12 text-center"
                    >
                      <p className="text-lg font-medium">
                        {previewErrorMessage}
                      </p>
                      <Button
                        type="button"
                        className={mediaOn}
                        onClick={retryPreview}
                      >
                        Retry
                      </Button>
                    </div>
                  ) : (
                    <VideoOffIcon
                      className="size-10 text-white/75"
                      aria-label="Camera off"
                    />
                  )}

                  {cameraEnabled &&
                  (previewStream?.getVideoTracks()[0]?.getSettings().height ??
                    0) >= 720 ? (
                    <Badge
                      variant="secondary"
                      className="absolute end-4 top-4 bg-black/70 text-white"
                    >
                      HD
                    </Badge>
                  ) : null}

                  <div className="absolute inset-x-0 bottom-4 flex items-center justify-center gap-3">
                    <Button
                      type="button"
                      aria-label={
                        micEnabled ? "Mute microphone" : "Unmute microphone"
                      }
                      size="icon-lg"
                      className={micEnabled ? mediaOn : mediaOff}
                      onClick={toggleMicrophone}
                    >
                      <BrandIcon
                        src={
                          micEnabled
                            ? "/icons/microphone.svg"
                            : "/icons/microphone-slash.svg"
                        }
                      />
                    </Button>
                    <Button
                      type="button"
                      aria-label={
                        cameraEnabled ? "Turn camera off" : "Turn camera on"
                      }
                      size="icon-lg"
                      className={cameraEnabled ? mediaOn : mediaOff}
                      onClick={toggleCamera}
                    >
                      <BrandIcon
                        src={
                          cameraEnabled
                            ? "/icons/camera.svg"
                            : "/icons/video-slash.svg"
                        }
                      />
                    </Button>
                  </div>
                </div>

                <div className="flex w-full max-w-[43rem] flex-wrap justify-center gap-2">
                  {hasMounted ? (
                    <>
                      <DeviceSelect
                        value={audioDeviceId}
                        disabled={!audioInputs.length}
                        onValueChange={setAudioDeviceId}
                        placeholder="Microphone"
                        iconSrc="/icons/microphone.svg"
                      >
                        {audioInputs.map((device, index) => (
                          <SelectItem
                            key={device.deviceId}
                            value={device.deviceId}
                          >
                            {getDeviceLabel(device, "Microphone", index)}
                          </SelectItem>
                        ))}
                      </DeviceSelect>
                      <DeviceSelect
                        value={videoDeviceId}
                        disabled={!videoInputs.length}
                        onValueChange={setVideoDeviceId}
                        placeholder="Camera"
                        iconSrc="/icons/camera.svg"
                      >
                        {videoInputs.map((device, index) => (
                          <SelectItem
                            key={device.deviceId}
                            value={device.deviceId}
                          >
                            {getDeviceLabel(device, "Camera", index)}
                          </SelectItem>
                        ))}
                      </DeviceSelect>
                    </>
                  ) : (
                    <>
                      <DeviceSelectShell
                        placeholder="Microphone"
                        iconSrc="/icons/microphone.svg"
                      />
                      <DeviceSelectShell
                        placeholder="Camera"
                        iconSrc="/icons/camera.svg"
                      />
                    </>
                  )}
                </div>
              </section>

              <section className="mx-auto flex w-full max-w-sm flex-col items-stretch text-left">
                <div className="flex flex-col gap-4">
                  <label className="flex flex-col gap-2 font-sans text-base font-medium tracking-normal text-foreground">
                    <span>Meeting code</span>
                    <Input
                      aria-label="Meeting code"
                      autoComplete="off"
                      className="h-12 w-full rounded-full border border-foreground/25 bg-background px-4 font-sans text-base tracking-normal text-foreground placeholder:text-muted-foreground focus-visible:border-foreground focus-visible:ring-foreground/20 md:text-base"
                      maxLength={80}
                      placeholder="room-123"
                      value={roomName}
                      onChange={(event) => setRoomName(event.target.value)}
                    />
                  </label>
                  <label className="flex flex-col gap-2 font-sans text-base font-medium tracking-normal text-foreground">
                    <span>Name</span>
                    <Input
                      aria-label="Your name"
                      autoComplete="name"
                      className="h-12 w-full rounded-full border border-foreground/25 bg-background px-4 font-sans text-base tracking-normal text-foreground placeholder:text-muted-foreground focus-visible:border-foreground focus-visible:ring-foreground/20 md:text-base"
                      maxLength={80}
                      placeholder="Blossom"
                      value={participantName}
                      onChange={(event) =>
                        setParticipantName(event.target.value)
                      }
                    />
                  </label>
                </div>
                <LobbyPresence participants={lobbyParticipants} />
                <Button
                  type="submit"
                  size="lg"
                  className="mt-8 h-12 w-full rounded-full bg-foreground font-sans text-base font-medium tracking-normal text-background hover:bg-foreground/90"
                  disabled={joinState === "connecting"}
                >
                  {joinState === "connecting" ? (
                    <Spinner data-icon="inline-start" />
                  ) : null}
                  Join now
                </Button>
              </section>
            </form>
          )}
        </div>
      </div>
    </main>
  )
}

function LobbyPresence({
  participants,
}: {
  participants: ParticipantPresence[]
}) {
  if (participants.length === 0) {
    return (
      <p className="mt-5 font-sans text-base font-medium tracking-normal text-muted-foreground">
        No one else is here
      </p>
    )
  }

  return (
    <div className="mt-5 flex flex-wrap gap-2">
      {participants.map((participant) => (
        <Badge
          key={participant.identity}
          variant="secondary"
          className="max-w-full"
        >
          <span className="truncate">{participant.name}</span>
        </Badge>
      ))}
    </div>
  )
}

function BrandIcon({ src }: { src: string }) {
  return (
    <span
      aria-hidden="true"
      className="size-5 shrink-0 bg-current"
      style={{ mask: `url(${src}) center / contain no-repeat` }}
    />
  )
}

function DeviceSelect({
  value,
  onValueChange,
  placeholder,
  iconSrc,
  disabled,
  children,
}: {
  value: string
  onValueChange: (value: string) => void
  placeholder: string
  iconSrc: string
  disabled?: boolean
  children: React.ReactNode
}) {
  return (
    <Select value={value} onValueChange={onValueChange} disabled={disabled}>
      <SelectTrigger
        aria-label={placeholder}
        className="w-72 max-w-full disabled:opacity-100"
      >
        <BrandIcon src={iconSrc} />
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectContent>
        <SelectGroup>{children}</SelectGroup>
      </SelectContent>
    </Select>
  )
}

function DeviceSelectShell({
  placeholder,
  iconSrc,
}: {
  placeholder: string
  iconSrc: string
}) {
  return (
    <button
      type="button"
      tabIndex={-1}
      className="flex h-9 w-72 max-w-full items-center justify-between gap-1.5 rounded-full border border-foreground/25 bg-background px-3 py-2 text-sm text-muted-foreground"
      aria-hidden="true"
    >
      <BrandIcon src={iconSrc} />
      <span>{placeholder}</span>
      <ChevronDownIcon className="size-4" />
    </button>
  )
}

function ConnectedMeeting({
  room,
  participants,
  participantName,
  translationLanguage,
  micEnabled,
  cameraEnabled,
  audioInputs,
  audioOutputs,
  videoInputs,
  audioDeviceId,
  audioOutputDeviceId,
  videoDeviceId,
  onCopyRoomUrl,
  onLeaveRoom,
  onTranslationLanguageChange,
  onAudioDeviceChange,
  onAudioOutputDeviceChange,
  onToggleCamera,
  onToggleMicrophone,
  onVideoDeviceChange,
}: {
  room: Room
  participants: Participant[]
  participantName: string
  translationLanguage: string
  micEnabled: boolean
  cameraEnabled: boolean
  audioInputs: MediaDeviceInfo[]
  audioOutputs: MediaDeviceInfo[]
  videoInputs: MediaDeviceInfo[]
  audioDeviceId: string
  audioOutputDeviceId: string
  videoDeviceId: string
  onCopyRoomUrl: () => Promise<boolean>
  onLeaveRoom: () => void
  onTranslationLanguageChange: (language: string) => void
  onAudioDeviceChange: (deviceId: string) => void
  onAudioOutputDeviceChange: (deviceId: string) => void
  onToggleCamera: () => void
  onToggleMicrophone: () => void
  onVideoDeviceChange: (deviceId: string) => void
}) {
  const localParticipant = room.localParticipant
  const remoteParticipants = participants.filter(
    (participant) => participant !== localParticipant
  )
  const localName =
    localParticipant.name || participantName.trim() || DEFAULT_PARTICIPANT_NAME
  const visibleRemoteParticipants = remoteParticipants.slice(
    0,
    MAX_VISIBLE_PARTICIPANTS - 1
  )
  const meetingParticipants: MeetingTileModel[] = [
    {
      participant: localParticipant,
      label: localName,
      isLocal: true,
      highlighted: true,
      visualIndex: visibleRemoteParticipants.length,
    },
    ...visibleRemoteParticipants.map((participant, index) => ({
      participant,
      label: getParticipantLabel(participant, index + 1),
      isLocal: false,
      highlighted: false,
      visualIndex: index,
    })),
  ]
  const [copied, setCopied] = React.useState(false)

  React.useEffect(() => {
    if (!copied) return
    const timer = window.setTimeout(() => setCopied(false), 2000)
    return () => window.clearTimeout(timer)
  }, [copied])

  const [openMenu, setOpenMenu] = React.useState<MeetingMenu | null>(null)
  const translationSettingsOpen = openMenu === "translation"
  const [translationEnabled, setTranslationEnabled] = React.useState(false)
  const [captionsEnabled, setCaptionsEnabled] = React.useState(true)
  const [sourceTranscriptionEnabled, setSourceTranscriptionEnabled] =
    React.useState(false)
  const [translationMix, setTranslationMix] = React.useState(85)
  const [participantTranslations, setParticipantTranslations] = React.useState<
    Record<string, ParticipantTranslationSnapshot>
  >({})
  const localAudioLevel = useParticipantAudioLevel(localParticipant, micEnabled)
  const hasRemoteAudioTrack = visibleRemoteParticipants.some((participant) =>
    Boolean(getParticipantAudioMediaStreamTrack(participant))
  )
  const translatedVolume = translationEnabled ? translationMix / 100 : 0
  const sourceVolume = translationEnabled ? (100 - translationMix) / 100 : 1
  const translationStatus = getAggregateTranslationStatus(
    visibleRemoteParticipants.map(
      (participant) => participantTranslations[participant.identity]
    )
  )
  const translationError =
    visibleRemoteParticipants
      .map(
        (participant) => participantTranslations[participant.identity]?.error
      )
      .find(Boolean) ?? null

  const updateParticipantTranslation = React.useCallback(
    (nextTranslation: ParticipantTranslationSnapshot) => {
      setParticipantTranslations((current) => {
        const previous = current[nextTranslation.participantId]

        if (areParticipantTranslationsEqual(previous, nextTranslation)) {
          return current
        }

        return {
          ...current,
          [nextTranslation.participantId]: nextTranslation,
        }
      })
    },
    []
  )

  const removeParticipantTranslation = React.useCallback(
    (participantId: string) => {
      setParticipantTranslations((current) => {
        if (!current[participantId]) {
          return current
        }

        const nextTranslations = { ...current }
        delete nextTranslations[participantId]
        return nextTranslations
      })
    },
    []
  )

  function setMenuOpen(menu: MeetingMenu, open: boolean) {
    setOpenMenu((current) => (open ? menu : current === menu ? null : current))
  }

  return (
    <section className="flex min-h-0 flex-1 bg-background text-foreground">
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        <div
          className={cn(
            "grid min-h-0 flex-1 auto-rows-fr gap-3 overflow-auto p-3 md:p-4",
            getMeetingGridClassName(meetingParticipants.length)
          )}
        >
          {meetingParticipants.map((tile) => {
            const tileClassName = cn(
              "bg-zinc-900 text-white",
              getMeetingTileOrderClassName(tile.visualIndex),
              getMeetingTileClassName(
                tile.visualIndex,
                meetingParticipants.length
              )
            )

            if (tile.isLocal) {
              return (
                <MeetingTile
                  key={tile.participant.identity}
                  participant={tile.participant}
                  label={tile.label}
                  isLocal={tile.isLocal}
                  highlighted={tile.highlighted}
                  audioOutputDeviceId={audioOutputDeviceId}
                  tileClassName={tileClassName}
                />
              )
            }

            return (
              <TranslatedMeetingTile
                key={tile.participant.identity}
                tile={tile}
                audioOutputDeviceId={audioOutputDeviceId}
                captionsEnabled={captionsEnabled}
                language={translationLanguage}
                sourceTranscriptionEnabled={sourceTranscriptionEnabled}
                sourceTranscriptionVisible={sourceTranscriptionEnabled}
                sourceVolume={sourceVolume}
                tileClassName={tileClassName}
                translatedVolume={translatedVolume}
                translationEnabled={translationEnabled}
                onTranslationChange={updateParticipantTranslation}
                onTranslationRemove={removeParticipantTranslation}
              />
            )
          })}
        </div>

        <div className="shrink-0 px-3 pb-3 md:px-6 md:pb-5">
          <div className="grid grid-cols-[1fr_auto] items-center gap-2 md:grid-cols-[1fr_auto_1fr]">
            <div className="flex justify-start md:col-start-1 md:row-start-1">
              <QuickTranslationPicker
                open={openMenu === "language"}
                enabled={translationEnabled}
                language={translationLanguage}
                onOpenChange={(open) => setMenuOpen("language", open)}
                onSelectLanguage={(language) => {
                  onTranslationLanguageChange(language)
                  setTranslationEnabled(true)
                }}
                onSelectOff={() => {
                  setTranslationEnabled(false)
                }}
              />
            </div>

            <div className="col-span-2 row-start-1 flex items-center justify-center gap-2 md:col-span-1 md:col-start-2">
              <Popover
                open={translationSettingsOpen}
                onOpenChange={(open) => setMenuOpen("translation", open)}
              >
                <PopoverTrigger asChild>
                  <button
                    type="button"
                    aria-label={
                      translationSettingsOpen
                        ? "Close translation"
                        : "Open translation"
                    }
                    className={cn(
                      "grid size-11 place-items-center rounded-full",
                      translationSettingsOpen || translationEnabled
                        ? selectedCallButton
                        : callButton
                    )}
                  >
                    <BrandIcon src="/icons/ellipsis.svg" />
                  </button>
                </PopoverTrigger>
                <TranslationPanel
                  enabled={translationEnabled}
                  language={translationLanguage}
                  captionsEnabled={captionsEnabled}
                  sourceTranscriptionEnabled={sourceTranscriptionEnabled}
                  mix={translationMix}
                  status={translationStatus}
                  error={translationError}
                  hasRemoteAudioTrack={hasRemoteAudioTrack}
                  onCaptionsEnabledChange={setCaptionsEnabled}
                  onEnabledChange={setTranslationEnabled}
                  onLanguageChange={onTranslationLanguageChange}
                  onMixChange={setTranslationMix}
                  onSourceTranscriptionEnabledChange={
                    setSourceTranscriptionEnabled
                  }
                />
              </Popover>
              <InCallDeviceControl
                active={micEnabled}
                icon={
                  <BrandIcon
                    src={
                      micEnabled
                        ? "/icons/microphone.svg"
                        : "/icons/microphone-slash.svg"
                    }
                  />
                }
                audioLevel={localAudioLevel}
                menuOpen={openMenu === "audio"}
                menuLabel="Audio devices"
                toggleLabel={
                  micEnabled ? "Mute microphone" : "Unmute microphone"
                }
                onMenuOpenChange={(open) => setMenuOpen("audio", open)}
                onToggle={() => {
                  setOpenMenu(null)
                  onToggleMicrophone()
                }}
                menu={
                  <DeviceMenu
                    sections={[
                      {
                        label: "Microphone",
                        emptyLabel: "No microphones",
                        options: audioInputs.map((device, index) => ({
                          id: device.deviceId,
                          label: getDeviceLabel(device, "Microphone", index),
                          selected: device.deviceId === audioDeviceId,
                          onSelect: () => onAudioDeviceChange(device.deviceId),
                        })),
                      },
                      {
                        label: "Speakers",
                        emptyLabel: "Default speaker",
                        options:
                          audioOutputs.length > 0
                            ? audioOutputs.map((device, index) => ({
                                id: device.deviceId,
                                label: getDeviceLabel(device, "Speaker", index),
                                selected:
                                  device.deviceId === audioOutputDeviceId,
                                onSelect: () =>
                                  onAudioOutputDeviceChange(device.deviceId),
                              }))
                            : [
                                {
                                  id: "default",
                                  label: "Default speaker",
                                  selected: !audioOutputDeviceId,
                                  onSelect: () => onAudioOutputDeviceChange(""),
                                },
                              ],
                      },
                    ]}
                  />
                }
              />
              <InCallDeviceControl
                active={cameraEnabled}
                icon={
                  <BrandIcon
                    src={
                      cameraEnabled
                        ? "/icons/camera.svg"
                        : "/icons/video-slash.svg"
                    }
                  />
                }
                menuOpen={openMenu === "video"}
                menuLabel="Camera devices"
                toggleLabel={
                  cameraEnabled ? "Turn camera off" : "Turn camera on"
                }
                onMenuOpenChange={(open) => setMenuOpen("video", open)}
                onToggle={() => {
                  setOpenMenu(null)
                  onToggleCamera()
                }}
                menu={
                  <DeviceMenu
                    sections={[
                      {
                        label: "Camera",
                        emptyLabel: "No cameras",
                        options: videoInputs.map((device, index) => ({
                          id: device.deviceId,
                          label: getDeviceLabel(device, "Camera", index),
                          selected: device.deviceId === videoDeviceId,
                          onSelect: () => onVideoDeviceChange(device.deviceId),
                        })),
                      },
                    ]}
                  />
                }
              />
              <button
                type="button"
                aria-label="Leave"
                className={cn(
                  "grid h-11 w-16 place-items-center rounded-full",
                  mediaOff
                )}
                onClick={onLeaveRoom}
              >
                <PhoneOffIcon className="size-5" />
              </button>
            </div>

            <div className="flex justify-end md:col-start-3 md:row-start-1">
              <button
                type="button"
                aria-label={copied ? "Room link copied" : "Copy room link"}
                className={cn(
                  "grid size-11 place-items-center rounded-full",
                  callButton
                )}
                onClick={async () => setCopied(await onCopyRoomUrl())}
              >
                {copied ? (
                  <CheckIcon className="size-5" />
                ) : (
                  <CopyIcon className="size-5" />
                )}
              </button>
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}

function getParticipantLabel(participant: Participant, position: number) {
  return participant.name || participant.identity || `Participant ${position}`
}

function useParticipantAudioLevel(participant: Participant, enabled: boolean) {
  const [level, setLevel] = React.useState(0)

  React.useEffect(() => {
    if (!enabled) {
      return
    }

    let frame = 0
    let displayedLevel = 0

    function updateLevel() {
      const liveLevel = enabled ? participant.audioLevel : 0
      const amplifiedLevel =
        liveLevel > SPEAKING_LEVEL_FLOOR
          ? Math.min(1, liveLevel * 1.8 + 0.08)
          : 0
      const nextLevel =
        amplifiedLevel > displayedLevel
          ? amplifiedLevel
          : Math.max(0, displayedLevel * 0.82)

      if (Math.abs(nextLevel - displayedLevel) > 0.01) {
        displayedLevel = nextLevel
        setLevel(nextLevel)
      } else if (displayedLevel !== 0 && nextLevel < 0.02) {
        displayedLevel = 0
        setLevel(0)
      }

      frame = window.requestAnimationFrame(updateLevel)
    }

    updateLevel()

    return () => {
      window.cancelAnimationFrame(frame)
    }
  }, [enabled, participant])

  return enabled ? level : 0
}

function getMeetingGridClassName(participantCount: number) {
  if (participantCount <= 1) {
    return "grid-cols-1"
  }

  if (participantCount <= 4) {
    return "grid-cols-1 md:grid-cols-2"
  }

  return "grid-cols-1 sm:grid-cols-2 xl:grid-cols-6"
}

function getMeetingTileClassName(index: number, participantCount: number) {
  if (participantCount === 3 && index === 2) {
    return "md:col-span-2 md:mx-auto md:w-1/2"
  }

  if (participantCount >= 5) {
    return cn(
      "xl:col-span-2",
      participantCount === 5 && index === 3 && "xl:col-start-2"
    )
  }

  return undefined
}

function getMeetingTileOrderClassName(index: number) {
  switch (index) {
    case 0:
      return "order-1"
    case 1:
      return "order-2"
    case 2:
      return "order-3"
    case 3:
      return "order-4"
    case 4:
      return "order-5"
    default:
      return "order-6"
  }
}

function TranslatedMeetingTile({
  tile,
  audioOutputDeviceId,
  captionsEnabled,
  language,
  sourceTranscriptionEnabled,
  sourceTranscriptionVisible,
  sourceVolume,
  tileClassName,
  translatedVolume,
  translationEnabled,
  onTranslationChange,
  onTranslationRemove,
}: {
  tile: MeetingTileModel
  audioOutputDeviceId?: string
  captionsEnabled: boolean
  language: string
  sourceTranscriptionEnabled: boolean
  sourceTranscriptionVisible: boolean
  sourceVolume: number
  tileClassName?: string
  translatedVolume: number
  translationEnabled: boolean
  onTranslationChange: (translation: ParticipantTranslationSnapshot) => void
  onTranslationRemove: (participantId: string) => void
}) {
  const sourceTrack = getParticipantAudioMediaStreamTrack(tile.participant)
  const translationActive = Boolean(
    sourceTrack && (translationEnabled || sourceTranscriptionEnabled)
  )
  const translation = useRemoteTranslation({
    enabled: translationActive,
    sourceTrack,
    language,
    sourceTranscriptionEnabled,
    noiseReductionEnabled: false,
    audioOutputDeviceId,
    translatedVolume,
  })
  const participantId = tile.participant.identity

  React.useEffect(() => {
    onTranslationChange({
      participantId,
      participantName: tile.label,
      hasSourceTrack: Boolean(sourceTrack),
      status: sourceTrack ? translation.status : "idle",
      error: sourceTrack ? translation.error : null,
      sourceTranscript: sourceTrack ? translation.sourceTranscript : "",
      translatedTranscript: sourceTrack ? translation.translatedTranscript : "",
      sourceSubtitle: sourceTrack ? translation.sourceSubtitle : "",
      translatedSubtitle: sourceTrack ? translation.translatedSubtitle : "",
      hasOutputAudio: sourceTrack ? translation.hasOutputAudio : false,
    })
  }, [
    onTranslationChange,
    participantId,
    sourceTrack,
    tile.label,
    translation.error,
    translation.hasOutputAudio,
    translation.sourceSubtitle,
    translation.sourceTranscript,
    translation.status,
    translation.translatedSubtitle,
    translation.translatedTranscript,
  ])

  React.useEffect(() => {
    return () => {
      onTranslationRemove(participantId)
    }
  }, [onTranslationRemove, participantId])

  return (
    <MeetingTile
      participant={tile.participant}
      label={tile.label}
      isLocal={tile.isLocal}
      highlighted={tile.highlighted}
      audioOutputDeviceId={audioOutputDeviceId}
      sourceVolume={
        translationEnabled && sourceTrack && translation.hasOutputAudio
          ? sourceVolume
          : 1
      }
      sourceSubtitle={
        sourceTrack && captionsEnabled && sourceTranscriptionVisible
          ? translation.sourceSubtitle
          : ""
      }
      translatedSubtitle={
        sourceTrack && translationEnabled && captionsEnabled
          ? translation.translatedSubtitle
          : ""
      }
      tileClassName={tileClassName}
    />
  )
}

function MeetingTile({
  participant,
  label,
  isLocal,
  highlighted,
  audioOutputDeviceId,
  sourceVolume = 1,
  sourceSubtitle,
  translatedSubtitle,
  tileClassName,
}: {
  participant: Participant
  label: string
  isLocal?: boolean
  highlighted?: boolean
  audioOutputDeviceId?: string
  sourceVolume?: number
  sourceSubtitle?: string
  translatedSubtitle?: string
  tileClassName?: string
}) {
  const videoRef = React.useRef<HTMLVideoElement | null>(null)
  const audioRef = React.useRef<HTMLAudioElement | null>(null)

  const videoPublication = participant.getTrackPublication(Track.Source.Camera)
  const audioPublication = participant.getTrackPublication(
    Track.Source.Microphone
  )
  const videoTrack = videoPublication?.isMuted
    ? null
    : videoPublication?.videoTrack
  const audioTrack = audioPublication?.audioTrack

  React.useEffect(() => {
    const element = videoRef.current
    if (!element || !videoTrack) {
      return
    }

    videoTrack.attach(element)

    return () => {
      videoTrack.detach(element)
    }
  }, [videoTrack])

  React.useEffect(() => {
    const element = audioRef.current
    if (!element || !audioTrack || isLocal) {
      return
    }

    audioTrack.attach(element)

    return () => {
      audioTrack.detach(element)
    }
  }, [audioTrack, isLocal])

  React.useEffect(() => {
    if (audioRef.current) {
      audioRef.current.volume = sourceVolume
    }
  }, [sourceVolume])

  React.useEffect(() => {
    const element = audioRef.current

    if (!element?.setSinkId) {
      return
    }

    element.setSinkId(audioOutputDeviceId || "").catch(() => {})
  }, [audioOutputDeviceId])

  return (
    <div
      className={cn(
        "relative grid min-h-24 min-w-0 overflow-hidden rounded-2xl ring-1 ring-border",
        highlighted && "ring-2 ring-primary",
        tileClassName
      )}
    >
      {videoTrack ? (
        <video
          ref={videoRef}
          autoPlay
          muted={isLocal}
          playsInline
          className={cn("size-full object-contain", isLocal && "scale-x-[-1]")}
        />
      ) : (
        <div className="grid size-full place-items-center">
          <div className="grid size-16 place-items-center rounded-full bg-white/20 text-2xl font-medium">
            {getInitial(label)}
          </div>
        </div>
      )}
      {/* biome-ignore lint/a11y/useMediaCaption: Live captions are rendered below from Realtime transcript events. */}
      {!isLocal ? <audio ref={audioRef} autoPlay /> : null}
      {translatedSubtitle || sourceSubtitle ? (
        <div className="pointer-events-none absolute inset-x-5 bottom-14 flex flex-col items-center gap-1 text-center wrap-anywhere">
          {translatedSubtitle ? (
            <p className="max-w-3xl rounded-xl bg-black/70 px-3 py-2 text-base leading-snug font-medium text-white shadow-lg">
              {translatedSubtitle}
            </p>
          ) : null}
          {sourceSubtitle ? (
            <p className="max-w-2xl rounded-lg bg-black/70 px-2.5 py-1.5 text-xs leading-snug font-medium text-white">
              {sourceSubtitle}
            </p>
          ) : null}
        </div>
      ) : null}
      <div className="absolute start-3 bottom-3 flex max-w-[calc(100%-1.5rem)] items-center gap-2 rounded-lg bg-black/65 px-2 py-1 text-sm font-medium text-white">
        {!audioTrack || audioPublication?.isMuted ? (
          <MicOffIcon
            className="size-4 shrink-0"
            aria-label="Microphone muted"
          />
        ) : null}
        <span className="truncate">{label}</span>
      </div>
    </div>
  )
}

function TranslationPanel({
  enabled,
  language,
  captionsEnabled,
  sourceTranscriptionEnabled,
  mix,
  status,
  error,
  hasRemoteAudioTrack,
  onCaptionsEnabledChange,
  onEnabledChange,
  onLanguageChange,
  onMixChange,
  onSourceTranscriptionEnabledChange,
}: {
  enabled: boolean
  language: string
  captionsEnabled: boolean
  sourceTranscriptionEnabled: boolean
  mix: number
  status: "idle" | "connecting" | "connected" | "error"
  error: string | null
  hasRemoteAudioTrack: boolean
  onCaptionsEnabledChange: (enabled: boolean) => void
  onEnabledChange: (enabled: boolean) => void
  onLanguageChange: (language: string) => void
  onMixChange: (mix: number) => void
  onSourceTranscriptionEnabledChange: (enabled: boolean) => void
}) {
  return (
    <PopoverContent
      aria-label="Translation settings"
      side="top"
      sideOffset={10}
      collisionPadding={menuPadding}
      className="max-h-(--radix-popover-content-available-height) w-[min(28rem,calc(100vw-2rem))] overflow-y-auto rounded-2xl"
    >
      <div className="flex items-center justify-between gap-4">
        <span className="text-sm font-medium">Translation</span>
        <Switch
          checked={enabled}
          aria-label="Translation"
          onCheckedChange={onEnabledChange}
        />
      </div>

      <label className="flex items-center justify-between gap-4 text-sm font-medium">
        <span>Preferred Output language</span>
        <OutputLanguageSelect
          value={language}
          disabled={enabled && status === "connecting"}
          triggerClassName="w-36 shrink-0 sm:w-44"
          onValueChange={onLanguageChange}
        />
      </label>

      <div className="flex flex-col gap-2">
        <div className="flex items-center justify-between text-sm font-medium">
          <span>Audio mix</span>
          <span className="text-muted-foreground">{mix}%</span>
        </div>
        <Slider
          value={[mix]}
          min={0}
          max={100}
          step={5}
          aria-label="Translated audio mix"
          onValueChange={(value) => onMixChange(value[0] ?? mix)}
        />
        <div className="flex items-center justify-between text-xs font-medium text-muted-foreground">
          <span>Original {100 - mix}%</span>
          <span>Translated {mix}%</span>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <TranslationSwitch
          checked={captionsEnabled}
          label="Captions"
          onCheckedChange={onCaptionsEnabledChange}
        />
        <TranslationSwitch
          checked={sourceTranscriptionEnabled}
          label="Source text"
          onCheckedChange={onSourceTranscriptionEnabledChange}
        />
      </div>

      {!hasRemoteAudioTrack && (enabled || sourceTranscriptionEnabled) ? (
        <p role="status" className="text-muted-foreground">
          Waiting for remote audio
        </p>
      ) : null}

      {status === "connecting" ? (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Spinner data-icon="inline-start" />
          <span>Connecting</span>
        </div>
      ) : null}

      {error ? (
        <p role="alert" className="font-medium wrap-anywhere text-destructive">
          {error}
        </p>
      ) : null}
    </PopoverContent>
  )
}

function OutputLanguageSelect({
  value,
  disabled,
  triggerClassName,
  onValueChange,
}: {
  value: string
  disabled?: boolean
  triggerClassName?: string
  onValueChange: (language: string) => void
}) {
  const hasMounted = useMounted()
  const selectedLabel = getTranslationLanguageLabel(value)

  if (!hasMounted) {
    return (
      <button
        type="button"
        aria-disabled="true"
        aria-label="Preferred Output language"
        className={cn(
          "flex items-center justify-between gap-1.5 whitespace-nowrap",
          triggerClassName
        )}
      >
        <span className="truncate">{selectedLabel}</span>
        <ChevronDownIcon className="pointer-events-none size-4 shrink-0 text-muted-foreground" />
      </button>
    )
  }

  return (
    <Select value={value} disabled={disabled} onValueChange={onValueChange}>
      <SelectTrigger
        aria-label="Preferred Output language"
        className={triggerClassName}
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectGroup>
          {TRANSLATION_LANGUAGES.map((option) => (
            <SelectItem key={option.value} value={option.value}>
              {option.label}
            </SelectItem>
          ))}
        </SelectGroup>
      </SelectContent>
    </Select>
  )
}

function getTranslationLanguageLabel(value: string) {
  return (
    TRANSLATION_LANGUAGES.find((option) => option.value === value)?.label ||
    value
  )
}

async function copyTextToClipboard(text: string) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch {
    // Fall back below for browser surfaces that block Clipboard API writes.
  }

  const textarea = document.createElement("textarea")
  textarea.value = text
  textarea.setAttribute("readonly", "")
  textarea.style.position = "fixed"
  textarea.style.opacity = "0"
  textarea.style.pointerEvents = "none"
  document.body.appendChild(textarea)
  textarea.select()

  try {
    return document.execCommand("copy")
  } catch {
    return false
  } finally {
    textarea.remove()
  }
}

function TranslationSwitch({
  checked,
  label,
  onCheckedChange,
}: {
  checked: boolean
  label: string
  onCheckedChange: (checked: boolean) => void
}) {
  return (
    <label className="flex items-center justify-between gap-2 rounded-xl bg-muted px-3 py-2 text-sm font-medium">
      <span>{label}</span>
      <Switch
        size="sm"
        checked={checked}
        aria-label={label}
        onCheckedChange={onCheckedChange}
      />
    </label>
  )
}

function QuickTranslationPicker({
  open,
  enabled,
  language,
  onOpenChange,
  onSelectLanguage,
  onSelectOff,
}: {
  open: boolean
  enabled: boolean
  language: string
  onOpenChange: (open: boolean) => void
  onSelectLanguage: (language: string) => void
  onSelectOff: () => void
}) {
  const selectedLabel = enabled ? getTranslationLanguageLabel(language) : "Off"

  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={`Translation language, ${selectedLabel}`}
          aria-expanded={open}
          className={cn(
            "flex h-11 max-w-[13rem] items-center gap-2 rounded-full px-3 text-sm font-medium",
            enabled ? selectedCallButton : callButton
          )}
        >
          <LanguagesIcon className="size-4 shrink-0" />
          <span className="truncate">{selectedLabel}</span>
          <ChevronDownIcon
            className={cn(
              "size-4 shrink-0 transition-transform duration-200",
              open && "rotate-180"
            )}
          />
        </button>
      </PopoverTrigger>
      <PopoverContent
        aria-label="Translation language"
        side="top"
        align="start"
        sideOffset={10}
        collisionPadding={menuPadding}
        className="max-h-[min(28rem,var(--radix-popover-content-available-height))] w-56 overflow-y-auto rounded-2xl p-1.5"
      >
        <DeviceMenu
          sections={[
            {
              label: "Translation",
              emptyLabel: "No languages",
              options: [
                {
                  id: "off",
                  label: "Off",
                  selected: !enabled,
                  onSelect: onSelectOff,
                },
                ...TRANSLATION_LANGUAGES.map((option) => ({
                  id: option.value,
                  label: option.label,
                  selected: enabled && option.value === language,
                  onSelect: () => onSelectLanguage(option.value),
                })),
              ],
            },
          ]}
        />
      </PopoverContent>
    </Popover>
  )
}

function InCallDeviceControl({
  active,
  audioLevel = 0,
  icon,
  menu,
  menuLabel,
  menuOpen,
  toggleLabel,
  onMenuOpenChange,
  onToggle,
}: {
  active: boolean
  audioLevel?: number
  icon: React.ReactNode
  menu: React.ReactNode
  menuLabel: string
  menuOpen: boolean
  toggleLabel: string
  onMenuOpenChange: (open: boolean) => void
  onToggle: () => void
}) {
  return (
    <Popover open={menuOpen} onOpenChange={onMenuOpenChange}>
      <div
        className={cn(
          "flex h-11 overflow-hidden rounded-full",
          active ? "bg-muted text-foreground" : "bg-red-700 text-white"
        )}
      >
        <button
          type="button"
          aria-label={toggleLabel}
          data-audio-active={audioLevel > 0}
          className={cn(
            "relative grid size-11 place-items-center overflow-hidden rounded-s-full focus-visible:-outline-offset-2 focus-visible:outline-current",
            active ? "hover:bg-accent" : "hover:bg-red-800"
          )}
          onClick={onToggle}
        >
          {active ? (
            <span
              aria-hidden="true"
              className="pointer-events-none absolute inset-x-0 bottom-0 bg-primary/30 transition-transform duration-75 ease-out"
              style={{
                height: "100%",
                transform: `scaleY(${audioLevel})`,
                transformOrigin: "bottom",
              }}
            />
          ) : null}
          <span className="relative z-10 grid place-items-center">{icon}</span>
        </button>
        <PopoverTrigger asChild>
          <button
            type="button"
            aria-label={menuLabel}
            aria-expanded={menuOpen}
            className={cn(
              "grid h-11 w-9 place-items-center rounded-e-full border-s border-current/20 focus-visible:-outline-offset-2 focus-visible:outline-current",
              active
                ? "hover:bg-accent aria-expanded:bg-accent"
                : "hover:bg-red-800 aria-expanded:bg-red-800"
            )}
          >
            <ChevronDownIcon
              className={cn(
                "size-4 transition-transform duration-200",
                menuOpen && "rotate-180"
              )}
            />
          </button>
        </PopoverTrigger>
      </div>
      <PopoverContent
        aria-label={menuLabel}
        side="top"
        align="center"
        sideOffset={10}
        collisionPadding={menuPadding}
        className="max-h-[min(24rem,var(--radix-popover-content-available-height))] w-64 overflow-y-auto rounded-2xl p-1.5"
      >
        {menu}
      </PopoverContent>
    </Popover>
  )
}

function DeviceMenu({ sections }: { sections: DeviceMenuSection[] }) {
  return (
    <div
      role="menu"
      className="flex flex-col gap-1"
      onKeyDown={(event) => {
        if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return
        event.preventDefault()
        const items = Array.from(
          event.currentTarget.querySelectorAll<HTMLButtonElement>(
            "button:enabled"
          )
        )
        if (!(event.target instanceof HTMLButtonElement)) return
        const index = items.indexOf(event.target)
        const step = event.key === "ArrowDown" ? 1 : -1
        items[(index + step + items.length) % items.length]?.focus()
      }}
    >
      {sections.map((section, sectionIndex) => (
        <React.Fragment key={section.label}>
          <div className="flex flex-col gap-1">
            <div className="px-2.5 pt-1.5 pb-1 text-[11px] font-semibold text-muted-foreground uppercase">
              {section.label}
            </div>
            {section.options.length > 0 ? (
              section.options.map((option) => (
                <PopoverClose asChild key={option.id}>
                  <button
                    type="button"
                    role="menuitemradio"
                    aria-checked={option.selected}
                    disabled={option.disabled}
                    className="flex h-10 w-full items-center justify-between gap-3 rounded-xl px-3 text-left text-sm font-medium hover:bg-accent focus-visible:-outline-offset-2 disabled:opacity-50 aria-checked:bg-muted aria-checked:hover:bg-accent"
                    onClick={option.onSelect}
                  >
                    <span className="truncate">{option.label}</span>
                    {option.selected ? (
                      <CheckIcon className="size-4 shrink-0 text-primary" />
                    ) : null}
                  </button>
                </PopoverClose>
              ))
            ) : (
              <div className="flex h-10 items-center rounded-xl px-3 text-sm font-medium text-muted-foreground">
                {section.emptyLabel}
              </div>
            )}
          </div>
          {sectionIndex < sections.length - 1 ? (
            <Separator className="my-1" />
          ) : null}
        </React.Fragment>
      ))}
    </div>
  )
}

function getInitial(label: string) {
  return label.trim().charAt(0).toUpperCase() || "F"
}

function getParticipantAudioMediaStreamTrack(participant: Participant) {
  return (
    participant.getTrackPublication(Track.Source.Microphone)?.audioTrack
      ?.mediaStreamTrack ?? null
  )
}

function getAggregateTranslationStatus(
  translations: Array<ParticipantTranslationSnapshot | undefined>
): TranslationStatus {
  const activeTranslations = translations.filter(
    (translation): translation is ParticipantTranslationSnapshot =>
      Boolean(translation?.hasSourceTrack)
  )

  if (
    activeTranslations.some((translation) => translation.status === "error")
  ) {
    return "error"
  }

  if (
    activeTranslations.some(
      (translation) => translation.status === "connecting"
    )
  ) {
    return "connecting"
  }

  if (
    activeTranslations.some((translation) => translation.status === "connected")
  ) {
    return "connected"
  }

  return "idle"
}

function areParticipantTranslationsEqual(
  previous: ParticipantTranslationSnapshot | undefined,
  next: ParticipantTranslationSnapshot
) {
  return (
    previous?.participantId === next.participantId &&
    previous.participantName === next.participantName &&
    previous.hasSourceTrack === next.hasSourceTrack &&
    previous.status === next.status &&
    previous.error === next.error &&
    previous.sourceTranscript === next.sourceTranscript &&
    previous.translatedTranscript === next.translatedTranscript &&
    previous.sourceSubtitle === next.sourceSubtitle &&
    previous.translatedSubtitle === next.translatedSubtitle &&
    previous.hasOutputAudio === next.hasOutputAudio
  )
}

async function queryMediaPermission(name: MediaPermissionName) {
  if (!navigator.permissions?.query) {
    return null
  }

  try {
    return await navigator.permissions.query({
      name: name as PermissionName,
    })
  } catch {
    return null
  }
}

function stopMediaStream(stream: MediaStream | null) {
  for (const track of stream?.getTracks() ?? []) {
    track.stop()
  }
}
