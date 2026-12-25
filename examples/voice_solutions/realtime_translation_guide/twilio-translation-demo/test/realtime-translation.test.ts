import { EventEmitter } from "node:events";
import { describe, expect, it, vi } from "vitest";
import {
  buildSessionUpdate,
  buildTranslationUrl,
  createRealtimeTranslationBridge,
} from "../src/realtime-translation.ts";

describe("Realtime Translation bridge", () => {
  it("selects the translation model in the direct server-side WebSocket URL", () => {
    expect(buildTranslationUrl("gpt-realtime-translate")).toBe(
      "wss://api.openai.com/v1/realtime/translations?model=gpt-realtime-translate",
    );
  });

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

  it("contains logger failures when closing a connecting bridge", async () => {
    const interrupted = new Error("closed before connecting");
    class ConnectingSocket extends EventEmitter {
      constructor() { super({ captureRejections: false }); }
      readyState = 0 as const;
      send() {}
      close() {
        process.nextTick(() => {
          this.emit("error", interrupted);
          this.emit("close");
        });
      }
    }
    const logger = {
      error: vi.fn(() => {
        throw new Error("logging failed");
      }),
      info: vi.fn().mockRejectedValue(new Error("async logging failed")),
    };
    const bridge = createRealtimeTranslationBridge({
      apiKey: "sk-test",
      sourceLabel: "caller-a",
      targetLanguage: "es",
      WebSocketImpl: ConnectingSocket,
      target: { sendTwilioMedia: vi.fn() },
      logger,
    });

    bridge.close();
    await new Promise((resolve) => setImmediate(resolve));
    expect(logger.error).toHaveBeenCalledWith("[translation:caller-a] websocket error", interrupted);
    expect(logger.info).toHaveBeenCalledWith("[translation:caller-a] closed");
  });

  it("opens Realtime and forwards translated audio to Twilio", () => {
    const sentToRealtime: { type: string; audio: string }[] = [];
    const sentToTwilio: string[] = [];
    class FakeWebSocket {
      static instances: FakeWebSocket[] = [];
      readonly readyState: 1;
      readonly listeners: Map<string, (data?: unknown) => void>;

      readonly url: string;
      readonly options: import("ws").ClientOptions;

      constructor(url: string, options: import("ws").ClientOptions) {
        this.url = url;
        this.options = options;
        this.readyState = FakeWebSocket.OPEN;
        this.listeners = new Map();
        FakeWebSocket.instances.push(this);
      }

      static readonly OPEN = 1;

      on(event: string, handler: (data: unknown) => void) {
        this.listeners.set(event, handler);
      }

      send(payload: string) {
        sentToRealtime.push(JSON.parse(payload));
      }

      emit(event: string, payload?: unknown) {
        this.listeners.get(event)?.(payload);
      }

      close() {}
    }

    const target = {
      streamSid: "MZ123",
      sendTwilioMedia: vi.fn((payload) => sentToTwilio.push(payload)),
    };
    const bridge = createRealtimeTranslationBridge({
      apiKey: "sk-test",
      sourceLabel: "caller-a",
      target,
      targetLanguage: "es",
      WebSocketImpl: FakeWebSocket,
    });

    const socket = FakeWebSocket.instances[0];
    expect(socket.url).toBe(
      "wss://api.openai.com/v1/realtime/translations?model=gpt-realtime-translate",
    );
    expect(socket.options.headers).toMatchObject({
      Authorization: "Bearer sk-test",
    });
    expect(Object.keys(socket.options.headers ?? {})).toEqual(["Authorization"]);

    socket.emit("open");
    expect(sentToRealtime[0]).toEqual(buildSessionUpdate("es"));

    bridge.sendTwilioMedia(Buffer.alloc(160, 0xff).toString("base64"));
    expect(sentToRealtime[1].type).toBe("session.input_audio_buffer.append");
    expect(Buffer.from(sentToRealtime[1].audio, "base64")).toHaveLength(960);
    expect(sentToTwilio).toHaveLength(0);

    socket.emit(
      "message",
      JSON.stringify({
        type: "session.output_audio.delta",
        delta: "AAAA",
      }),
    );
    expect(sentToTwilio).toHaveLength(1);
  });

  it("logs input and output transcript events with eval-friendly metadata", () => {
    const sentToRealtime: { type: string; audio: string }[] = [];
    class FakeWebSocket {
      static instances: FakeWebSocket[] = [];
      readonly readyState: 1;
      readonly listeners: Map<string, (data?: unknown) => void>;

      constructor() {
        this.readyState = FakeWebSocket.OPEN;
        this.listeners = new Map();
        FakeWebSocket.instances.push(this);
      }

      static readonly OPEN = 1;

      on(event: string, handler: (data: unknown) => void) {
        this.listeners.set(event, handler);
      }

      send(payload: string) {
        sentToRealtime.push(JSON.parse(payload));
      }

      emit(event: string, payload?: unknown) {
        this.listeners.get(event)?.(payload);
      }

      close() {}
    }

    const logger = {
      info: vi.fn(),
      warn: vi.fn(),
      error: vi.fn(),
    };
    createRealtimeTranslationBridge({
      apiKey: "sk-test",
      sourceLabel: "caller-a",
      target: { sendTwilioMedia: vi.fn() },
      targetLanguage: "de",
      WebSocketImpl: FakeWebSocket,
      logger,
    });

    const socket = FakeWebSocket.instances[0];
    socket.emit("open");
    socket.emit(
      "message",
      JSON.stringify({
        type: "conversation.item.input_audio_transcription.completed",
        item_id: "item-1",
        transcript: "hello there",
      }),
    );
    socket.emit(
      "message",
      JSON.stringify({
        type: "session.output_transcript.delta",
        response_id: "response-1",
        delta: "hallo",
      }),
    );

    expect(logger.info).toHaveBeenCalledWith(
      "[translation-transcript] " +
        JSON.stringify({
          callSid: "caller-a",
          direction: "input",
          phase: "completed",
          targetLanguage: "de",
          eventType: "conversation.item.input_audio_transcription.completed",
          itemId: "item-1",
          responseId: undefined,
          text: "hello there",
        }),
    );
    expect(logger.info).toHaveBeenCalledWith(
      "[translation-transcript] " +
        JSON.stringify({
          callSid: "caller-a",
          direction: "output",
          phase: "delta",
          targetLanguage: "de",
          eventType: "session.output_transcript.delta",
          itemId: undefined,
          responseId: "response-1",
          text: "hallo",
        }),
    );
  });
});
