import { describe, expect, it, vi } from "vitest";
import { TranslationRoom, type Caller, type TranslationDirection } from "../src/room.ts";

const caller = (id: string, language: string): Caller => ({
  callSid: id,
  language,
  languageLabel: language,
  close: vi.fn(),
  sendTwilioMedia: vi.fn(),
});

describe("TranslationRoom", () => {
  it("waits for a second caller before pairing", () => {
    const room = new TranslationRoom({ createBridge: vi.fn() });
    room.addCaller(caller("CA1", "en"));
    expect(room.status().waiting).toBe(1);
    expect(room.status().activePairs).toBe(0);
  });

  it("ignores late audio and hangups after a call ID is reused", () => {
    const createBridge = () => ({ sendTwilioMedia: vi.fn(), close: vi.fn() });
    const room = new TranslationRoom({ createBridge, logger: {} });
    const old = caller("CA1", "en");
    const current = caller("CA1", "en");
    room.addCaller(old);
    room.removeCaller(old);
    room.addCaller(current);
    room.addCaller(caller("CA2", "es"));

    room.handleMedia(old, "late");
    room.removeCaller(old);
    expect(room.status().activePairs).toBe(1);
    room.handleMedia(current, "current");
    expect(current.bridgeToPeer?.sendTwilioMedia).toHaveBeenCalledExactlyOnceWith("current");
  });

  it("ignores late SDK errors after the same call IDs reconnect", () => {
    const createBridge = vi.fn((_options: TranslationDirection) => ({ close: vi.fn(), sendTwilioMedia: vi.fn() }));
    const room = new TranslationRoom({ createBridge, logger: {} });
    const a = caller("CA1", "en");
    room.addCaller(a);
    room.addCaller(caller("CA2", "es"));
    const { onFailure } = createBridge.mock.calls[0][0];
    room.removeCaller(a);
    room.addCaller(caller("CA1", "en"));
    room.addCaller(caller("CA2", "es"));

    onFailure(new Error("late connection failure"));
    expect(room.status()).toEqual({ activeCallers: 2, activePairs: 1, waiting: 0 });
  });

  it("keeps an active pair when another stream uses the same call ID", () => {
    const createBridge = vi.fn(() => ({ close: vi.fn(), sendTwilioMedia: vi.fn() }));
    const room = new TranslationRoom({ createBridge, logger: {} });
    const active = caller("CA1", "en");
    const duplicate = caller("CA1", "fr");
    room.addCaller(active);
    room.addCaller(caller("CA2", "es"));

    expect(room.addCaller(duplicate)).toBe(false);
    room.handleMedia(duplicate, "duplicate");
    room.removeCaller(duplicate);
    room.handleMedia(active, "current");
    expect(active.bridgeToPeer?.sendTwilioMedia).toHaveBeenCalledExactlyOnceWith("current");
    expect(createBridge).toHaveBeenCalledTimes(2);
    expect(room.status()).toEqual({ activeCallers: 2, activePairs: 1, waiting: 0 });
  });

  it.each([
    { failure: "first bridge", partial: false },
    { failure: "second bridge", partial: true },
    { failure: "second bridge and cleanup", partial: true, failClose: true },
    { failure: "second bridge, cleanup and throwing logger", partial: true, failClose: true, failLog: "throw" },
    { failure: "second bridge, cleanup and rejecting logger", partial: true, failClose: true, failLog: "reject" },
  ])("isolates a failure in the $failure from other calls", async ({ partial, failClose, failLog }) => {
    const createBridge = vi.fn((_options: unknown) => ({ close: vi.fn(), sendTwilioMedia: vi.fn() }));
    const logger = {
      warn: vi.fn(() => {
        if (failLog === "throw") throw new Error("warning failed");
        if (failLog === "reject") return Promise.reject(new Error("warning failed"));
      }),
    };
    const room = new TranslationRoom({ createBridge, logger, maxCallers: 4 });
    const active = caller("CA1", "en");
    const peer = caller("CA2", "es");
    room.addCaller(active);
    room.addCaller(peer);

    const firstBridge = { close: vi.fn(), sendTwilioMedia: vi.fn() };
    if (failClose) {
      firstBridge.close.mockImplementation(() => {
        throw new Error("close failed");
      });
    }
    if (partial) createBridge.mockReturnValueOnce(firstBridge);
    createBridge.mockImplementationOnce(() => {
      throw new Error("setup failed");
    });
    const a = caller("CA3", "en");
    const b = caller("CA4", "es");
    room.addCaller(a);
    expect(() => room.addCaller(b)).toThrow("setup failed");
    // Let rejected log writes surface before the test finishes.
    await new Promise((resolve) => setImmediate(resolve));
    expect(firstBridge.close).toHaveBeenCalledTimes(partial ? 1 : 0);
    expect(logger.warn).toHaveBeenCalledTimes(failClose ? 1 : 0);
    for (const participant of [a, b]) {
      expect(participant.close).toHaveBeenCalledTimes(1);
      expect(participant.pairId).toBeUndefined();
      expect(participant.bridgeToPeer).toBeUndefined();
    }
    expect(room.status()).toEqual({ activeCallers: 2, activePairs: 1, waiting: 0 });
    for (const participant of [active, peer]) {
      expect(participant.close).not.toHaveBeenCalled();
      expect(participant.bridgeToPeer?.close).not.toHaveBeenCalled();
    }

    expect(room.addCaller(caller("CA3", "en"))).toBe(true);
    expect(room.addCaller(caller("CA4", "es"))).toBe(true);
    expect(room.status()).toEqual({ activeCallers: 4, activePairs: 2, waiting: 0 });
  });

  it("creates one translation bridge per direction using the listener language", () => {
    const createBridge = vi.fn((_options: unknown) => ({ close: vi.fn(), sendTwilioMedia: vi.fn() }));
    const room = new TranslationRoom({ createBridge });
    room.addCaller(caller("CA1", "en"));
    room.addCaller(caller("CA2", "es"));

    expect(room.status().waiting).toBe(0);
    expect(room.status().activePairs).toBe(1);
    expect(createBridge).toHaveBeenCalledTimes(2);
    expect(createBridge.mock.calls[0][0]).toMatchObject({
      sourceLabel: "CA1",
      targetLanguage: "es",
    });
    expect(createBridge.mock.calls[1][0]).toMatchObject({
      sourceLabel: "CA2",
      targetLanguage: "en",
    });
  });
});
