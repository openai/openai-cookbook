import { logSafely, type Logger } from "./logging.ts";

type Bridge = {
  sendTwilioMedia(payload: string): void;
  close(): void;
};

export type Caller = Bridge & {
  callSid: string;
  language: string;
  languageLabel: string;
  pairId?: string;
  bridgeToPeer?: Bridge;
};

type RoomOptions = {
  createBridge(options: { sourceLabel: string; target: Caller; targetLanguage: string }): Bridge;
  logger?: Logger;
  maxCallers?: number;
};

export class TranslationRoom {
  declare private readonly maxCallers: number;
  declare private readonly createBridge: RoomOptions["createBridge"];
  declare private readonly logger: Logger;
  declare private waiting: Caller[];
  declare private readonly callers: Map<string, Caller>;
  declare private readonly pairs: Map<string, { id: string; a: Caller; b: Caller }>;

  constructor({ createBridge, logger = console, maxCallers = Infinity }: RoomOptions) {
    this.maxCallers = maxCallers;
    this.createBridge = createBridge;
    this.logger = logger;
    this.waiting = [];
    this.callers = new Map();
    this.pairs = new Map();
  }

  get isFull() {
    return this.callers.size >= this.maxCallers;
  }

  addCaller(caller: Caller) {
    if (this.isFull || this.callers.has(caller.callSid)) {
      return false;
    }

    this.callers.set(caller.callSid, caller);

    const waitingCaller = this.waiting.find(
      (candidate) => candidate.callSid !== caller.callSid,
    );
    if (!waitingCaller) {
      this.waiting.push(caller);
      logSafely(this.logger, "info", `[room] ${caller.callSid} waiting in ${caller.language}`);
      return true;
    }

    this.waiting = this.waiting.filter(
      (candidate) => candidate.callSid !== waitingCaller.callSid,
    );
    this.#pairCallers(waitingCaller, caller);
    return true;
  }

  handleMedia(caller: Caller, payload: string) {
    if (this.callers.get(caller.callSid) === caller) {
      caller.bridgeToPeer?.sendTwilioMedia(payload);
    }
  }

  removeCaller(caller: Caller) {
    const { callSid } = caller;
    if (this.callers.get(callSid) !== caller) return;

    this.waiting = this.waiting.filter((waiting) => waiting !== caller);
    this.callers.delete(callSid);

    const pair = caller.pairId ? this.pairs.get(caller.pairId) : null;
    if (!pair) {
      return;
    }

    pair.a.bridgeToPeer?.close();
    pair.b.bridgeToPeer?.close();
    this.pairs.delete(pair.id);
    this.callers.delete(pair.a.callSid);
    this.callers.delete(pair.b.callSid);

    if (pair.a.callSid !== callSid) {
      pair.a.close?.();
    }
    if (pair.b.callSid !== callSid) {
      pair.b.close?.();
    }
  }

  status() {
    return {
      activeCallers: this.callers.size,
      activePairs: this.pairs.size,
      waiting: this.waiting.length,
    };
  }

  #pairCallers(a: Caller, b: Caller) {
    const id = `${a.callSid}:${b.callSid}`;
    let aBridge: Bridge | undefined;
    let bBridge: Bridge;
    try {
      aBridge = this.createBridge({
        sourceLabel: a.callSid,
        target: b,
        targetLanguage: b.language,
      });
      bBridge = this.createBridge({
        sourceLabel: b.callSid,
        target: a,
        targetLanguage: a.language,
      });
    } catch (error) {
      this.callers.delete(a.callSid);
      this.callers.delete(b.callSid);
      // A failed close must not prevent the remaining cleanup or mask setup failure.
      for (const resource of [aBridge, a, b]) {
        try {
          resource?.close?.();
        } catch (closeError) {
          logSafely(this.logger, "warn", "[room] cleanup failed", closeError);
        }
      }
      throw error;
    }

    a.pairId = id;
    b.pairId = id;
    a.bridgeToPeer = aBridge;
    b.bridgeToPeer = bBridge;

    const pair = { id, a, b };
    this.pairs.set(id, pair);
    logSafely(
      this.logger,
      "info",
      `[room] paired ${a.callSid} (${a.language}) <-> ${b.callSid} (${b.language})`,
    );
  }
}
