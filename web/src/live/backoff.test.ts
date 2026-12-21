import { describe, expect, it } from "vitest";
import { backoffDelay } from "./backoff";

const policy = { baseMs: 1_000, maxMs: 30_000 };

describe("backoffDelay", () => {
  it("dobra o teto a cada tentativa", () => {
    const highest = [0, 1, 2, 3, 4].map((attempt) => backoffDelay(attempt, policy, () => 1));
    expect(highest).toEqual([1_000, 2_000, 4_000, 8_000, 16_000]);
  });

  it("nunca fica abaixo da metade do teto nem acima do máximo", () => {
    expect(backoffDelay(3, policy, () => 0)).toBe(4_000);
    expect(backoffDelay(50, policy, () => 1)).toBe(30_000);
    expect(backoffDelay(50, policy, () => 0)).toBe(15_000);
  });

  it("espalha clientes que caíram juntos", () => {
    const delays = new Set([0.1, 0.4, 0.7, 0.9].map((r) => backoffDelay(2, policy, () => r)));
    expect(delays.size).toBe(4);
  });

  it("trata tentativa negativa como a primeira", () => {
    expect(backoffDelay(-3, policy, () => 1)).toBe(1_000);
  });
});
