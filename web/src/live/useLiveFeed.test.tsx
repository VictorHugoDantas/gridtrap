// @vitest-environment jsdom
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FakeSocket, liveEvent } from "../testing/fixtures";
import { AttackStore } from "./attackStore";
import { liveFeedUrl, useLiveFeed } from "./useLiveFeed";

describe("useLiveFeed", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    FakeSocket.instances = [];
    vi.stubGlobal("WebSocket", FakeSocket);
  });
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it("monta a URL do feed na mesma origem da página", () => {
    expect(liveFeedUrl({ protocol: "https:", host: "gridtrap.example" })).toBe(
      "wss://gridtrap.example/api/v1/live",
    );
    expect(liveFeedUrl({ protocol: "http:", host: "localhost:5173" })).toBe(
      "ws://localhost:5173/api/v1/live",
    );
  });

  it("envia eventos para a store e expõe só o estado da conexão", () => {
    const store = new AttackStore(10, 100, 5);
    const { result } = renderHook(() => useLiveFeed(store, "ws://test/api/v1/live"));
    expect(result.current.status).toBe("connecting");

    act(() => {
      FakeSocket.latest().serverOpen();
    });
    expect(result.current.status).toBe("open");

    act(() => {
      FakeSocket.latest().serverSend(JSON.stringify(liveEvent()));
      vi.advanceTimersByTime(100);
    });
    expect(store.getUiSnapshot().received).toBe(1);
  });

  it("fecha o socket ao desmontar e não reconecta depois", () => {
    const store = new AttackStore(10, 100, 5);
    const { unmount } = renderHook(() => useLiveFeed(store, "ws://test/api/v1/live"));
    const socket = FakeSocket.latest();
    unmount();
    expect(socket.closedWith).toBe(1000);
    act(() => {
      vi.advanceTimersByTime(120_000);
    });
    expect(FakeSocket.instances).toHaveLength(1);
  });
});
