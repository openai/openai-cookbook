# LiveKit Realtime Translation Demo

Local Next.js 16 demo for a LiveKit video room with per-listener OpenAI
Realtime Translation. LiveKit carries browser-to-browser camera and microphone
media. Each browser translates subscribed remote microphone tracks through an
OpenAI WebRTC connection and keeps captions/transcripts in local React state.

## Setup

Use Node.js 26. From the Cookbook repository root, install the locked
dependencies with pnpm and build the app. You can do this without credentials.

```bash
cd examples/voice_solutions/realtime_translation_guide/livekit-translation-demo
npx --yes pnpm@10.34.10 install --frozen-lockfile --ignore-scripts
npm run build
```

For a live call, copy `.env.example` to `.env` in this directory. Set
`LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `LIVEKIT_URL`, and `OPENAI_API_KEY`.
`OPENAI_TRANSLATION_MODEL` defaults to `gpt-realtime-translate`. Keep the
credentials on the server and out of version control. LiveKit and OpenAI
usage charges may apply.

## Run

Start the production build on localhost with `npm start`. For development,
use `npm run dev -- --hostname 127.0.0.1` instead and rebuild before the next
production run.

1. Open the local URL in two browser windows. The demo requests camera and
   microphone access. Turn off any devices you don't want to share and keep
   the speaker's microphone on.
2. Use the same meeting code and different names. Select **Join now** in
   each window.
3. In the listener's window, open the **Off** menu and select **Spanish**.
   Select the ellipsis button (**Open translation**). Wait for **Connecting**
   to clear and check for errors before speaking.
4. Say a short English phrase into the speaker's microphone. Check that the
   listener gets Spanish captions and translated audio. If you spoke while
   connecting, repeat the phrase. Use headphones to avoid feedback.

## Validation

From the demo directory, `npm run verify` runs the React render and translation
config tests, Biome lint checks, Next.js type generation, and strict TypeScript 7
checks. Run `npm run lint` to check the TypeScript files with Biome alone.

The OpenAI translation payload tests cover the translation client secret request,
the translation WebRTC call endpoint, `session.audio.output.language`, optional
input transcription, and optional near-field noise reduction.

After building the app, run the offline browser test with an installed copy of
Google Chrome. It starts its own local server and simulates device errors and
LiveKit signaling to check theme contrast, joining, translation controls, and
leaving. It needs no credentials or physical devices.

```bash
CHROME_CHANNEL=chrome npm run test:browser
```
