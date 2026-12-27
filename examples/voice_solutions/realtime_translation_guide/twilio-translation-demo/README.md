# Translate a two-person call with Twilio

This is a server-side demo for two-person phone translation with Twilio Media Streams and `gpt-realtime-translate`.

Each caller dials the same Twilio number and says which language they want to hear. The server pairs the calls and opens one Realtime Translation session in each direction.

```txt
Caller A audio -> Realtime Translation -> Caller B hears B's selected language
Caller B audio -> Realtime Translation -> Caller A hears A's selected language
```

## How the server handles audio

Twilio Media Streams are already server-side WebSocket connections. The server receives `audio/x-mulaw` 8 kHz audio from Twilio, converts it to 24 kHz PCM16 for Realtime Translation, converts translated 24 kHz PCM16 output back to 8 kHz mulaw, and sends it back to Twilio as `media` messages.

## Install and test offline

This demo requires Node.js 26. From the Cookbook root, install the locked dependencies with npm and run the same TypeScript 7 checks, lint, and tests as CI. The tests connect the OpenAI SDK to a local WebSocket server. You need no API key or Twilio account.

```bash
cd examples/voice_solutions/realtime_translation_guide/twilio-translation-demo
npm ci --ignore-scripts
npm run verify
```

Stay in this directory for the remaining commands.

## Test live translation without a phone number

Export `OPENAI_API_KEY` in your shell, then run the following command. It opens two billable `gpt-realtime-translate` sessions. The test reads the key from the environment and ignores the demo's `.env` file.

```bash
npm run test:live
```

The test simulates two callers on your machine. It signs local Twilio requests and sends the same [fictional restaurant booking](../../../audio/duplex_voice_agent_evaluation/walk_harness/data/audio/restaurant_003.wav) to both translation sessions. It checks for speech on both streams, Spanish and French words in the translated transcripts, and an empty room after hangup. Expect `Both callers received audio and the room is empty.` Translations vary, so a different phrasing can fail the word check.

This test uses no microphone or public tunnel. To check Twilio's actual phone service, follow the steps below.

## Connect a Twilio number

Copy `.env.example` to `.env` and set the following values. Use test numbers you control. The demo logs transcripts and call identifiers, so use fictional conversations with consenting testers. Twilio and OpenAI charges apply.

```bash
OPENAI_API_KEY=your-openai-api-key
PUBLIC_URL=https://your-public-host.example.com
PORT=5050
OPENAI_TRANSLATION_MODEL=gpt-realtime-translate
TWILIO_AUTH_TOKEN=your-twilio-auth-token
ALLOWED_CALLER_NUMBERS=+15551234567,+15557654321
MAX_ACTIVE_CALLERS=4
```

Use the public HTTPS origin for `PUBLIC_URL`. Omit the path, query string, and fragment. The server checks `PUBLIC_URL` and `TWILIO_AUTH_TOKEN` before it starts. It verifies Twilio signatures on both POST routes and the WebSocket upgrade. The demo no longer supports `SKIP_TWILIO_SIGNATURE_VALIDATION`.

Start the server.

```bash
npm start
```

Configure the Twilio number's Voice webhook to send a POST request to this URL.

```txt
POST https://your-public-host.example.com/incoming-call
```

For local testing, expose port `5050` through a public HTTPS/WSS tunnel or deploy this server somewhere Twilio can reach over port 443.

## Public deployment notes

Twilio must be able to reach the same public HTTPS/WSS origin for `/incoming-call`, `/choose-language`, and `/media-stream`. Use a stable public deployment for repeatable demos.

Store `OPENAI_API_KEY` and `TWILIO_AUTH_TOKEN` as deployment secrets. If your tunnel URL changes, update `PUBLIC_URL` and the Twilio webhook URL, then restart the server.

Set `ALLOWED_CALLER_NUMBERS` to your test phones. The demo pairs each caller with the next person in the queue. An empty list permits any number to call through Twilio and incur charges. The server checks `MAX_ACTIVE_CALLERS` when callers choose a language and again when their streams start. Set spending limits with your providers separately.

## Known limitation

This demo only sends audio back to a caller when the Realtime Translation session emits translated audio. It does not pass the speaker's original Twilio audio through as a fallback. If the speaker is already using the listener's selected language, or if no translated audio is emitted for a short stretch, the listener may hear silence rather than the original speech.

Adding original-audio fallback requires a server-side playout/mixing layer that buffers Twilio media frames, decides when translated audio should take priority, and optionally mixes original audio under translated output. That is intentionally out of scope for this demo.

## Call Flow

1. Caller dials your Twilio number.
2. Twilio requests `/incoming-call`.
3. The server returns TwiML with `<Gather input="speech">` so the caller can say an output language.
4. Twilio posts the recognized speech to `/choose-language`. If the speech is missing, unclear, or names an unsupported language, the server reprompts instead of defaulting to a language.
5. The server returns `<Connect><Stream>` with custom parameters for the call SID and selected output language.
6. Twilio opens `/media-stream`.
7. The server pairs the caller with the next waiting caller.
8. The server streams each caller's audio through a separate Realtime Translation session and plays translated audio to the other caller.

## Notes

- The [translation bridge](src/realtime-translation.ts) uses the OpenAI Node SDK's `OpenAIRealtimeTranslationWS.create()` for each direction. The SDK uses `ws` for the connection. The Twilio streams also use `ws`.
- The bridge sends `session.update` before queued audio. If a connection fails or a caller hangs up during setup, the room closes both sides of the call.
- Input and output transcripts are emitted as JSON log lines prefixed with `[translation-transcript]`. Each line includes `callSid`, `direction`, `targetLanguage`, `phase`, `eventType`, and `text` so eval tooling can compare input speech against translated output.
- Twilio two-way Media Streams receive only the inbound track and allow the server to send audio back to the call.
- The demo keeps call state in memory. Use durable state if you deploy beyond local demos.
