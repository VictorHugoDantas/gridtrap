import { describe, expect, it } from "vitest";
import { overviewZoom } from "./viewport";

describe("overviewZoom", () => {
  it("dimensiona o globo pela altura", () => {
    expect(overviewZoom("globe", 1000, 480)).toBeCloseTo(1.3, 6);
    expect(overviewZoom("globe", 1000, 960)).toBeCloseTo(2.3, 6);
  });

  it("encaixa o mundo em Mercator pela largura", () => {
    expect(overviewZoom("mercator", 1024, 800)).toBeCloseTo(1, 6);
    expect(overviewZoom("mercator", 2048, 800)).toBeCloseTo(2, 6);
  });

  it("fica entre 0 e 3", () => {
    expect(overviewZoom("mercator", 100, 100)).toBe(0);
    expect(overviewZoom("globe", 100, 100_000)).toBe(3);
  });
});
