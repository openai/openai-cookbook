import { once } from "node:events";
import { connect } from "node:net";
import { OpenAIRealtimeTranslationWS } from "openai/realtime/translations/ws";
import type { RealtimeTranslationClientEvent } from "openai/resources/realtime/realtime";
import { afterEach, describe, expect, it, onTestFinished, vi } from "vitest";
import { WebSocket, WebSocketServer } from "ws";
import { twilioMediaToRealtimeAudio } from "../src/audio.ts";
import { buildSessionUpdate, createRealtimeTranslationBridge } from "../src/realtime-translation.ts";
import { TranslationRoom } from "../src/room.ts";

// Exercise the SDK handshake and event parser, routing the socket only to loopback.
async function localTranslationServer() {
  vi.stubEnv("OPENAI_BASE_URL", undefined);
  const server = new WebSocketServer({ host: "127.0.0.1", port: 0 });
  onTestFinished(() => {
    for (const socket of server.clients) socket.terminate();
    server.close();
  });
  await once(server, "listening");
  const address = server.address();
  expect.assert(typeof address === "object" && address !== null);
  const events: RealtimeTranslationClientEvent[] = [];
  server.on("connection", (socket) => {
    socket.on("message", (data) => events.push(JSON.parse(data.toString())));
  });

  const create = OpenAIRealtimeTranslationWS.create;
  const local: typeof create = (client, props) => create(client, {
    ...props,
    options: { ...props.options, createConnection: () => connect(address.port, "127.0.0.1") },
  });
  const sessions = vi.spyOn(OpenAIRealtimeTranslationWS, "create").mockImplementation(local);
  return { server, events, sessions, local };
}

function startBridge() {
  const onFailure = vi.fn();
  const target = { sendTwilioMedia: vi.fn() };
  const logger = { info: vi.fn() };
  const bridge = createRealtimeTranslationBridge({
    apiKey: "sk-test",
    sourceLabel: "caller-a",
    targetLanguage: "es",
    target,
    logger,
    onFailure,
  });
  onTestFinished(() => bridge.close());
  return { bridge, logger, target, onFailure };
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
});

describe("Realtime Translation bridge", () => {
  it("builds the translation session payload", () => {
    expect(buildSessionUpdate("es")).toEqual({
      type: "session.update",
      session: {
        audio: {
          input: {
            transcription: { model: "gpt-realtime-whisper" },
            noise_reduction: { type: "near_field" },
          },
          output: { language: "es" },
        },
      },
    });
  });

  it("opens the SDK translation endpoint and sends buffered audio after session.update", async () => {
    const { server, events } = await localTranslationServer();
    const connected = once(server, "connection");
    const { bridge, target, onFailure } = startBridge();
    const frames = [0xff, 0x42].map((value) => Buffer.alloc(160, value).toString("base64"));
    for (const frame of frames) bridge.sendTwilioMedia(frame);

    const [socket, request] = await connected;
    expect(request.headers.host).toBe("api.openai.com");
    expect(request.url).toBe("/v1/realtime/translations?model=gpt-realtime-translate");
    expect(request.headers.authorization).toBe("Bearer sk-test");
    await vi.waitFor(() => expect(events).toHaveLength(3));
    bridge.sendTwilioMedia(frames[0]);
    await vi.waitFor(() => expect(events).toEqual([
      buildSessionUpdate("es"),
      ...[...frames, frames[0]].map((frame) => ({
        type: "session.input_audio_buffer.append",
        audio: twilioMediaToRealtimeAudio(frame),
      })),
    ]));
    expect.assert(events[1].type === "session.input_audio_buffer.append");
    expect(Buffer.from(events[1].audio, "base64")).toHaveLength(960);
    expect(target.sendTwilioMedia).not.toHaveBeenCalled();
    socket.send(JSON.stringify({ type: "session.output_audio.delta", event_id: "evt", delta: "AAAA" }));
    await vi.waitFor(() => expect(target.sendTwilioMedia).toHaveBeenCalledTimes(1));
    expect(onFailure).not.toHaveBeenCalled();
  });

  it("discards queued audio and closes a session created after hangup", async () => {
    const { sessions, events } = await localTranslationServer();
    const { bridge, onFailure } = startBridge();
    bridge.sendTwilioMedia("AA==");
    bridge.close();
    const session = await sessions.mock.results[0].value;
    await vi.waitFor(() => expect(session.socket.readyState).toBe(WebSocket.CLOSED));
    expect(events).toEqual([]);
    expect(onFailure).not.toHaveBeenCalled();
  });

  it("closes both callers and the other session if the second SDK connection rejects", async () => {
    const { sessions, local } = await localTranslationServer();
    const error = new Error("setup failed");
    sessions.mockImplementationOnce(local).mockRejectedValueOnce(error);
    const logger = { error: vi.fn(() => { throw new Error("logging failed"); }), info: vi.fn().mockRejectedValue(error) };
    const room = new TranslationRoom({
      logger,
      createBridge: (options) => createRealtimeTranslationBridge({ ...options, apiKey: "sk-test", logger }),
    });
    const callers = ["CA1", "CA2"].map((callSid) => ({
      callSid, language: "es", languageLabel: "Spanish", close: vi.fn(), sendTwilioMedia: vi.fn(),
    }));
    for (const caller of callers) room.addCaller(caller);
    const session = await sessions.mock.results[0].value;
    await vi.waitFor(() => expect(session.socket.readyState).toBe(WebSocket.CLOSED));
    expect(room.status()).toEqual({ activeCallers: 0, activePairs: 0, waiting: 0 });
    expect(logger.error).toHaveBeenCalledWith("[room] translation failed", error);
    for (const caller of callers) expect(caller.close).toHaveBeenCalledTimes(1);
  });

  it("reports a transport failure once after an established session disconnects", async () => {
    const { server, events } = await localTranslationServer();
    const { onFailure } = startBridge();
    await vi.waitFor(() => expect(events).toHaveLength(1));
    const [socket] = server.clients;
    socket.terminate();
    await vi.waitFor(() => expect(onFailure).toHaveBeenCalledTimes(1));
  });

  it("logs both legacy and current transcript events with evaluation metadata", async () => {
    const { server, events } = await localTranslationServer();
    const { logger } = startBridge();
    await vi.waitFor(() => expect(events).toHaveLength(1));
    const [socket] = server.clients;
    socket.send(JSON.stringify({
      type: "conversation.item.input_audio_transcription.completed",
      item_id: "item-1",
      transcript: "hello there",
    }));
    socket.send(JSON.stringify({
      type: "session.output_transcript.delta",
      response_id: "response-1",
      delta: "hola",
    }));
    await vi.waitFor(() => expect(logger.info).toHaveBeenCalledTimes(2));
    expect(logger.info).toHaveBeenCalledWith(`[translation-transcript] ${JSON.stringify({
      callSid: "caller-a", direction: "input", phase: "completed", targetLanguage: "es",
      eventType: "conversation.item.input_audio_transcription.completed", itemId: "item-1", text: "hello there",
    })}`);
    expect(logger.info).toHaveBeenCalledWith(`[translation-transcript] ${JSON.stringify({
      callSid: "caller-a", direction: "output", phase: "delta", targetLanguage: "es",
      eventType: "session.output_transcript.delta", responseId: "response-1", text: "hola",
    })}`);
  });
});
