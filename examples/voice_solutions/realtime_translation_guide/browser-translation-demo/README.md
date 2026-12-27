# Translate browser tab audio with the Realtime API

Play an English recording in one Chrome tab and hear Spanish speech with
live captions in another. The [local server](src/server.ts) creates a
short-lived client secret. The [React app](src/public/App.tsx) sends the
selected tab's audio to OpenAI over WebRTC. The API key stays on the server.

See the [Realtime translation guide](https://developers.openai.com/api/docs/guides/realtime-translation)
for the session settings and the [Cookbook walkthrough](../../realtime_translation_guide.mdx)
for other ways to connect audio.

## Run locally

Use desktop Chrome and Node.js 22, 24, or 26 with npm. On Node.js 22,
Vite requires 22.12.0 or later. Install the dependencies from the repository root.

```bash
cd examples/voice_solutions/realtime_translation_guide/browser-translation-demo
npm install
```

Set `OPENAI_API_KEY` in your shell or in a private `.env` file in this folder.
Use [.env.example](.env.example) as a template. Shell variables take precedence.
The server also looks in the parent folder for missing settings. Keep your
key out of browser code and variables prefixed with `VITE_`.

```bash
npm start
```

Vite builds both pages into `dist/`. Node runs the TypeScript server
directly. During development, use `npm run dev` for Vite's dev server and
React Fast Refresh. Both commands use the same local `/session` handler.

The [Dockerfile](Dockerfile) defaults to Node.js 26. To build with Node.js
22 or 24, pass `--build-arg NODE_VERSION=22` or `--build-arg NODE_VERSION=24`
to `docker build`.

Keep the server on its default loopback address. The demo has no user
authentication or spending limits. Live translation and transcription use
your API account. Only share audio you have permission to send.

1. Open the printed URL (by default `http://127.0.0.1:5173`).
2. Follow **English sample** and select **Play looping audio file**.
3. Return to the demo, leave **Spanish** selected and click **Choose tab to start translating**.
4. Select the **Translation Source Audio** tab, enable tab audio and share.
5. Listen for Spanish speech and look for Spanish captions describing the
   browser's audio test. Click **Stop** to end translation. Stop playback in
   the sample tab separately. Press Ctrl+C in the terminal to stop the server.

The demo starts a session only after Chrome confirms a live tab with audio.
If you select a window or screen, choose a tab instead and enable tab audio.
The mix starts at 85% translation and 15% original audio.
Browsers that keep playing the source tab separately can make the original
sound louder than the slider suggests.

## How the SDK connects

- The [server](src/session.ts) calls `client.realtime.translations.clientSecrets.create()`
  and returns only the short-lived secret.
- The [browser](src/public/realtime.ts) uses `OpenAIRealtimeWebRTC` to negotiate
  the connection and receive transcript events. Its `exchangeSdp` callback
  uses the SDK's `client.post()` for the translation call endpoint. The browser
  client uses only the short-lived secret.
- The [React hook](src/public/useTranslation.ts) manages the controls, captions
  and cleanup. [Browser media APIs](src/public/media.ts) handle the tab picker,
  input meter and local audio mix.

## Verify changes

Run the same checks as CI from the demo folder without an API key.

```bash
npm ci --ignore-scripts
npm run verify
npm run setup:browser
npm run test:browser
```

`npm run verify` runs strict type checks, Biome, a Vite production
build and the Node.js tests. The setup command installs Playwright's
headless Chromium build. The browser tests play the recording, simulate
the tab picker and use a local WebRTC peer to check captions, audio
mixing and cleanup. They also cover recording retries, denied permission,
window and screen selections, missing audio, cancellation and session errors.
[CI](../../../../.github/workflows/validate-browser-translation.yml) runs
the full suite on all three supported Node.js versions.

To start one **paid** WebSocket translation session, run the next command.

```bash
npm run smoke
```

The [live test](scripts/smoke-realtime.ts) uses `OpenAIRealtimeTranslationWS`
to send the bundled English recording once. It checks that the session
acknowledges the target language, returns audio above a silence threshold
and produces caption text before it closes. Look for `"ok":true` and positive counts for `activeSamples` and
`captionLetters`. Use the browser steps above to judge the translation and
check WebRTC playback.

The defaults are `gpt-realtime-translate` for speech and
`gpt-realtime-whisper` for input transcription. You can set
`OPENAI_TRANSLATION_MODEL` and `OPENAI_INPUT_TRANSCRIPTION_MODEL` to
compatible replacements. For the English recording, choose a non-English
target. Speech that's already in the target language can produce silence.
The smoke test defaults to Spanish. Set `SMOKE_TARGET_LANGUAGE` to another
supported code such as `fr` for French. You can still choose English in the
browser for a tab playing another language.

The smoke test uses the bundled recording every time. Unset `SMOKE_PHRASE`
if you used custom phrases in an earlier version.
