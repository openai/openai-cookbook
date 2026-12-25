export function buildDisplayMediaOptions(supportedConstraints: MediaTrackSupportedConstraints & { suppressLocalAudioPlayback?: boolean } = {}) {
  const audio: MediaTrackConstraints & { suppressLocalAudioPlayback?: boolean } = {
    echoCancellation: false,
    noiseSuppression: false,
    autoGainControl: false,
  };

  if (supportedConstraints.suppressLocalAudioPlayback) {
    audio.suppressLocalAudioPlayback = true;
  }

  return {
    preferCurrentTab: false,
    selfBrowserSurface: "exclude",
    surfaceSwitching: "include",
    systemAudio: "include",
    video: {
      displaySurface: "browser",
    },
    audio,
  } as const;
}
