import { describe, expect, it } from "vitest";
import { parseLonLat } from "./config";

describe("parseLonLat", () => {
  const fallback: [number, number] = [0, 0];

  it("lê longitude e latitude nessa ordem", () => {
    expect(parseLonLat(" -47.88, -15.79 ", fallback)).toEqual([-47.88, -15.79]);
  });

  it.each([undefined, "", "1", "1,2,3", "a,b", "181,0", "0,91", "Infinity,0"])(
    "usa o padrão para %s",
    (value) => {
      expect(parseLonLat(value, fallback)).toBe(fallback);
    },
  );
});
