import { describe, expect, it } from "vitest";
import { RingBuffer } from "./ringBuffer";

describe("RingBuffer", () => {
  it("devolve do mais novo para o mais antigo", () => {
    const buffer = new RingBuffer<number>(5);
    for (const n of [1, 2, 3]) {
      buffer.push(n);
    }
    expect(buffer.newest()).toEqual([3, 2, 1]);
    expect(buffer.newest(2)).toEqual([3, 2]);
    expect(buffer.size).toBe(3);
  });

  it("sobrescreve o mais antigo quando cheio e não cresce", () => {
    const buffer = new RingBuffer<number>(3);
    for (let n = 1; n <= 10; n += 1) {
      buffer.push(n);
    }
    expect(buffer.size).toBe(3);
    expect(buffer.newest()).toEqual([10, 9, 8]);
    expect(buffer.evicted).toBe(7);
  });

  it("aceita limites fora da faixa", () => {
    const buffer = new RingBuffer<string>(2);
    buffer.push("a");
    expect(buffer.newest(99)).toEqual(["a"]);
    expect(buffer.newest(-1)).toEqual([]);
  });

  it.each([0, -1, 1.5, Number.NaN])("recusa capacidade %s", (capacity) => {
    expect(() => new RingBuffer(capacity)).toThrow(RangeError);
  });
});
