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
npm start
```

The lockfile uses pnpm. After installation, `npm start` starts the Next.js
development server on the loopback interface. To test the production server,
run `pnpm build` followed by `npm run start:production`.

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

After installation, `pnpm verify` runs the same tests, lint checks, and type
checks as CI. The `typecheck` script uses TypeScript 7 via the `typescript7`
alias. Next.js and the ESLint parser still use TypeScript 5.9 for compiler
API compatibility. Run verification and the production build from the demo directory.

```bash
pnpm verify
pnpm build
```

The OpenAI translation payload tests cover the translation client secret request,
the translation WebRTC call endpoint, `session.audio.output.language`, optional
input transcription, and optional near-field noise reduction.
