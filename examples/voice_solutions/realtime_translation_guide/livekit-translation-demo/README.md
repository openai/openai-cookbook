# LiveKit Realtime Translation Demo

Local Next.js 16 demo for a LiveKit video room with per-listener OpenAI
Realtime Translation. LiveKit carries browser-to-browser camera and microphone
media. Each browser translates subscribed remote microphone tracks through an
OpenAI WebRTC connection and keeps captions/transcripts in local React state.

## Setup

Use Node.js 24 and enable pnpm with `corepack enable pnpm`. Corepack reads
the pnpm version from `package.json`.

Create `.env` in this demo folder with test credentials. Keep this demo on
localhost and keep the credentials out of version control.

```bash
LIVEKIT_API_KEY=
LIVEKIT_API_SECRET=
LIVEKIT_URL=
OPENAI_API_KEY=
OPENAI_TRANSLATION_MODEL=gpt-realtime-translate
```

`OPENAI_TRANSLATION_MODEL` is optional and defaults to
`gpt-realtime-translate`.

## Run

Run these commands from the Cookbook repository root.

```bash
cd examples/voice_solutions/realtime_translation_guide/livekit-translation-demo
pnpm install --frozen-lockfile --ignore-scripts
pnpm dev --hostname 127.0.0.1
```

Open the local URL printed by Next.js. Use the same meeting code in two browser
windows to join the same LiveKit room.

## Validation

After installation, `pnpm verify` runs the same tests, lint checks, and type
checks as CI. Run it and the production build from the demo directory.

```bash
pnpm verify
pnpm build
```

The OpenAI translation payload tests cover the translation client secret request,
the translation WebRTC call endpoint, `session.audio.output.language`, optional
input transcription, and optional near-field noise reduction.
