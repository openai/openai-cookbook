import Fastify, { type FastifyReply, type FastifyRequest } from "fastify";
import formBody from "@fastify/formbody";
import websocket from "@fastify/websocket";
import { fileURLToPath } from "node:url";
import { languageLabelForCode } from "./languages.ts";
import { logSafely, type Logger } from "./logging.ts";
import {
  DEFAULT_TRANSLATION_MODEL,
  createRealtimeTranslationBridge,
} from "./realtime-translation.ts";
import { TranslationRoom } from "./room.ts";
import {
  busyTwiml,
  chooseLanguageTwiml,
  incomingCallTwiml,
  rejectedCallerTwiml,
} from "./twiml.ts";
import {
  isAllowedCaller,
  maxActiveCallers,
  twilioConfig,
  validateTwilioRequest,
} from "./security.ts";

export function buildApp(env = process.env, logger: Logger = console) {
  const twilio = twilioConfig(env);
  const app = Fastify({ logger: false });
  const room = new TranslationRoom({
    logger,
    maxCallers: maxActiveCallers(env),
    createBridge: (options) =>
      createRealtimeTranslationBridge({
        ...options,
        apiKey: env.OPENAI_API_KEY,
        model: env.OPENAI_TRANSLATION_MODEL ?? DEFAULT_TRANSLATION_MODEL,
        logger,
      }),
  });

  app.register(formBody);
  app.register(websocket);

  app.get("/", async () => ({
    ok: true,
    service: "twilio-realtime-translation-demo",
    status: room.status(),
  }));

  app.get("/status", async () => room.status());

  async function authorizeTwilio(request: FastifyRequest, reply: FastifyReply) {
    if (!validateTwilioRequest(request, twilio)) {
      return reply.code(403).send("Invalid Twilio signature");
    }

    const body = request.body as { From?: string } | undefined;
    if (!request.ws && !isAllowedCaller(body?.From, env.ALLOWED_CALLER_NUMBERS)) {
      return reply.type("text/xml").send(rejectedCallerTwiml());
    }
  }

  const webhook = { preValidation: authorizeTwilio };
  app.post("/incoming-call", webhook, async (_request, reply) => {
    reply.type("text/xml").send(incomingCallTwiml());
  });

  app.post<{
    Body: Record<string, string>;
    Querystring: { attempt?: string };
  }>("/choose-language", webhook, async (request, reply) => {
    if (room.isFull) {
      reply.type("text/xml").send(busyTwiml());
      return;
    }

    const body = request.body ?? {};
    const speechResult =
      typeof body.SpeechResult === "string" ? body.SpeechResult : undefined;
    const callSid = body.CallSid;
    if (typeof callSid !== "string" || !callSid.trim()) {
      return reply.code(400).send("Missing CallSid");
    }

    reply.type("text/xml").send(
      chooseLanguageTwiml({
        speechResult,
        host: twilio.host,
        callSid,
        attempt: request.query?.attempt,
      }),
    );
  });

  app.register(async (scopedApp) => {
    const stream = { websocket: true as const, preValidation: authorizeTwilio };
    scopedApp.get("/media-stream", stream, (socket) => {
      let caller: ReturnType<typeof createCaller> | undefined;

      function leaveRoom() {
        if (caller) room.removeCaller(caller);
        caller = undefined;
      }

      socket.on("message", (raw) => {
        const message = parseTwilioMessage(raw, logger);
        if (!message || socket.readyState !== 1) {
          return;
        }

        if (message.event === "start") {
          const { callSid, streamSid, customParameters } = message.start ?? {};
          const custom = customParameters ?? {};
          if (
            caller ||
            typeof callSid !== "string" ||
            !callSid.trim() ||
            typeof streamSid !== "string" ||
            !streamSid.trim() ||
            (custom.callSid !== undefined && custom.callSid !== callSid)
          ) {
            leaveRoom();
            socket.close(1008, "Invalid start event");
            return;
          }

          const language = custom.language ?? "es";
          caller = createCaller({
            callSid,
            language,
            languageLabel: custom.languageLabel ?? languageLabelForCode(language),
            logger,
            socket,
            streamSid,
          });
          try {
            if (room.addCaller(caller)) return;
          } catch (error) {
            leaveRoom();
            logSafely(logger, "error", "[twilio] failed to pair callers", error);
            return;
          }
          socket.close(1008, "Call unavailable");
          return;
        }

        if (message.event === "media" && caller && message.media?.payload) {
          room.handleMedia(caller, message.media.payload);
        }

        if (message.event === "stop" && caller) {
          leaveRoom();
          socket.close();
        }
      });

      socket.on("close", leaveRoom);
    });
  });

  return app;
}

function createCaller({
  callSid,
  language,
  languageLabel,
  logger,
  socket,
  streamSid,
}: {
  callSid: string;
  language: string;
  languageLabel: string;
  logger: Logger;
  socket: import("ws").WebSocket;
  streamSid: string;
}) {
  return {
    callSid,
    language,
    languageLabel,
    streamSid,
    close() {
      try {
        socket.close();
      } catch (error) {
        logSafely(logger, "warn", `[twilio:${callSid}] failed to close socket`, error);
      }
    },
    sendTwilioMedia(payload: string) {
      if (!payload || socket.readyState !== 1) {
        return;
      }
      socket.send(
        JSON.stringify({
          event: "media",
          streamSid,
          media: { payload },
        }),
      );
    },
  };
}

function parseTwilioMessage(raw: unknown, logger: Logger) {
  try {
    const text = Buffer.isBuffer(raw) ? raw.toString("utf8") : String(raw);
    return JSON.parse(text);
  } catch (error) {
    logSafely(logger, "warn", "[twilio] failed to parse message", error);
    return null;
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  try {
    process.loadEnvFile();
  } catch (error) {
    if (!(error instanceof Error && "code" in error && error.code === "ENOENT")) throw error;
  }
  const port = Number.parseInt(process.env.PORT ?? "5050", 10);
  const app = buildApp();

  app.listen({ host: "0.0.0.0", port }, (error, address) => {
    if (error) {
      console.error(error);
      process.exit(1);
    }
    console.log(`Twilio Realtime Translation demo listening at ${address}`);
  });
}
