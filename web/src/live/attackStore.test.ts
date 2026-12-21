import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { liveEvent } from "../testing/fixtures";
import { AttackStore } from "./attackStore";

describe("AttackStore", () => {
  let clock = 0;
  const now = () => clock;

  beforeEach(() => {
    vi.useFakeTimers();
    clock = 1_000_000;
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("agrupa uma rajada num único aviso para o React", () => {
    const store = new AttackStore(100, 500, 10, now);
    const uiListener = vi.fn();
    store.subscribeUi(uiListener);

    for (let n = 0; n < 50; n += 1) {
      store.push(liveEvent({ id: `e-${n}` }));
    }
    expect(uiListener).not.toHaveBeenCalled();
    vi.advanceTimersByTime(500);

    expect(uiListener).toHaveBeenCalledTimes(1);
    const snapshot = store.getUiSnapshot();
    expect(snapshot.received).toBe(50);
    expect(snapshot.recent).toHaveLength(10);
    expect(snapshot.recent[0]?.event.id).toBe("e-49");
  });

  it("mantém o mesmo snapshot entre avisos", () => {
    const store = new AttackStore(10, 500, 5, now);
    const first = store.getUiSnapshot();
    expect(store.getUiSnapshot()).toBe(first);
    store.push(liveEvent());
    expect(store.getUiSnapshot()).toBe(first);
    vi.advanceTimersByTime(500);
    expect(store.getUiSnapshot()).not.toBe(first);
  });

  it("avisa o mapa a cada evento, sem esperar o throttle", () => {
    const store = new AttackStore(10, 500, 5, now);
    const mapListener = vi.fn();
    const unsubscribe = store.subscribeMap(mapListener);
    store.push(liveEvent());
    store.push(liveEvent());
    expect(mapListener).toHaveBeenCalledTimes(2);
    unsubscribe();
    store.push(liveEvent());
    expect(mapListener).toHaveBeenCalledTimes(2);
  });

  it("devolve só os eventos dentro da janela, do mais novo ao mais antigo", () => {
    const store = new AttackStore(10, 500, 5, now);
    store.push(liveEvent({ id: "velho" }));
    clock += 40_000;
    store.push(liveEvent({ id: "novo" }));
    expect(store.receivedSince(clock - 30_000).map((item) => item.event.id)).toEqual(["novo"]);
  });

  it("limita a memória e contabiliza o descarte", () => {
    const store = new AttackStore(3, 100, 3, now);
    for (let n = 0; n < 8; n += 1) {
      store.push(liveEvent({ id: `e-${n}` }));
    }
    vi.advanceTimersByTime(100);
    expect(store.getUiSnapshot().evicted).toBe(5);
    expect(store.receivedSince(0)).toHaveLength(3);
  });

  it("dispose cancela o aviso pendente", () => {
    const store = new AttackStore(10, 500, 5, now);
    const uiListener = vi.fn();
    store.subscribeUi(uiListener);
    store.push(liveEvent());
    store.dispose();
    vi.advanceTimersByTime(1_000);
    expect(uiListener).not.toHaveBeenCalled();
  });
});
