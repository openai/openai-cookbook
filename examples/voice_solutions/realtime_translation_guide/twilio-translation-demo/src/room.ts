import { logSafely, type Logger } from "./logging.ts";

type Bridge = {
  sendTwilioMedia(payload: string): void;
  close(): void;
};

export type CallerInfo = {
  callSid: string;
  language: string;
  languageLabel: string;
};

export type Caller = Bridge & CallerInfo & {
  pairId?: string;
  bridgeToPeer?: Bridge;
};

type Pair = { id: string; a: Caller; b: Caller };

export type TranslationDirection = {
  sourceLabel: string;
  target: Pick<Caller, "sendTwilioMedia">;
  targetLanguage: string;
  onFailure(error: unknown): void;
};

type RoomOptions = {
  createBridge(options: TranslationDirection): Bridge;
  logger?: Logger;
  maxCallers?: number;
};

export class TranslationRoom {
  declare private readonly maxCallers: number;
  declare private readonly createBridge: RoomOptions["createBridge"];
  declare private readonly logger: Logger;
  declare private waiting: Caller[];
  declare private readonly callers: Map<string, Caller>;
  declare private readonly pairs: Map<string, Pair>;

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
    if (pair) this.#endPair(pair, caller);
  }

  #endPair({ id, a, b }: Pair, departed?: Caller) {
    // Detach the pair before closing sockets, which can trigger more callbacks.
    this.pairs.delete(id);
    this.callers.delete(a.callSid);
    this.callers.delete(b.callSid);
    this.#close(a.bridgeToPeer, b.bridgeToPeer);
    if (a !== departed) this.#close(a);
    if (b !== departed) this.#close(b);
  }

  #close(...resources: (Pick<Bridge, "close"> | undefined)[]) {
    for (const resource of resources) {
      try {
        resource?.close();
      } catch (error) {
        logSafely(this.logger, "warn", "[room] cleanup failed", error);
      }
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
    const pair = { id, a, b };
    const onFailure = (error: unknown) => {
      // A late SDK failure must not disconnect a new pair with the same call IDs.
      if (this.pairs.get(id) !== pair) return;
      this.#endPair(pair);
      logSafely(this.logger, "error", "[room] translation failed", error);
    };
    let aBridge: Bridge | undefined;
    let bBridge: Bridge;
    try {
      aBridge = this.createBridge({
        onFailure,
        sourceLabel: a.callSid,
        target: b,
        targetLanguage: b.language,
      });
      bBridge = this.createBridge({
        onFailure,
        sourceLabel: b.callSid,
        target: a,
        targetLanguage: a.language,
      });
    } catch (error) {
      this.callers.delete(a.callSid);
      this.callers.delete(b.callSid);
      this.#close(aBridge, a, b);
      throw error;
    }

    a.pairId = id;
    b.pairId = id;
    a.bridgeToPeer = aBridge;
    b.bridgeToPeer = bBridge;

    this.pairs.set(id, pair);
    logSafely(
      this.logger,
      "info",
      `[room] paired ${a.callSid} (${a.language}) <-> ${b.callSid} (${b.language})`,
    );
  }
}
