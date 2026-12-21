// @vitest-environment jsdom
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, fetchSummary } from "./client";
import { usePolling } from "./usePolling";

describe("usePolling", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.spyOn(console, "warn").mockImplementation(() => undefined);
  });
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it("busca na montagem e repete no intervalo", async () => {
    let calls = 0;
    const fetcher = vi.fn(() => Promise.resolve(++calls));
    const { result } = renderHook(() => usePolling(fetcher, 1_000));
    await act(async () => {
      await Promise.resolve();
    });
    expect(result.current).toEqual({ data: 1, failed: false });

    await act(async () => {
      vi.advanceTimersByTime(1_000);
      await Promise.resolve();
    });
    expect(result.current.data).toBe(2);
  });

  it("mantém o último dado quando uma consulta falha", async () => {
    const fetcher = vi
      .fn<(signal: AbortSignal) => Promise<string>>()
      .mockResolvedValueOnce("ok")
      .mockRejectedValueOnce(new ApiError(503, "/api/v1/stats/summary"));
    const { result } = renderHook(() => usePolling(fetcher, 1_000));
    await act(async () => {
      await Promise.resolve();
    });
    await act(async () => {
      vi.advanceTimersByTime(1_000);
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(result.current).toEqual({ data: "ok", failed: true });
  });

  it("aborta a requisição pendente ao desmontar", () => {
    let captured: AbortSignal | undefined;
    const fetcher = vi.fn((signal: AbortSignal) => {
      captured = signal;
      return new Promise<never>(() => undefined);
    });
    const { unmount } = renderHook(() => usePolling(fetcher, 1_000));
    unmount();
    expect(captured?.aborted).toBe(true);
  });
});

describe("cliente da API", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("transforma status de erro em ApiError", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve(new Response(null, { status: 503 }))),
    );
    await expect(fetchSummary(new AbortController().signal)).rejects.toMatchObject({
      name: "ApiError",
      status: 503,
    });
  });
});
