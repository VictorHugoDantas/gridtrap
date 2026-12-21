import { describe, expect, it } from "vitest";
import { greatCircle, unwrapLongitudes, type LonLat } from "./geo";

const SAO_PAULO: LonLat = [-46.63, -23.55];
const TOKYO: LonLat = [139.69, 35.68];
const LISBON: LonLat = [-9.14, 38.72];

function maxJump(points: LonLat[]): number {
  let jump = 0;
  for (let i = 1; i < points.length; i += 1) {
    jump = Math.max(jump, Math.abs((points[i]?.[0] ?? 0) - (points[i - 1]?.[0] ?? 0)));
  }
  return jump;
}

describe("greatCircle", () => {
  it("começa e termina nos pontos dados", () => {
    const arc = greatCircle(LISBON, SAO_PAULO, 32);
    expect(arc).toHaveLength(33);
    expect(arc[0]).toEqual(LISBON);
    expect(arc[32]?.[0]).toBeCloseTo(SAO_PAULO[0], 6);
    expect(arc[32]?.[1]).toBeCloseTo(SAO_PAULO[1], 6);
  });

  it("segue o equador entre dois pontos do equador", () => {
    const arc = greatCircle([0, 0], [90, 0], 4);
    expect(arc.map(([, lat]) => Math.abs(lat))).toEqual([0, 0, 0, 0, 0]);
    expect(arc[2]?.[0]).toBeCloseTo(45, 9);
  });

  it("curva em direção ao polo entre pontos da mesma latitude", () => {
    const arc = greatCircle([-60, 45], [60, 45], 2);
    expect(arc[1]?.[0]).toBeCloseTo(0, 9);
    expect(arc[1]?.[1]).toBeGreaterThan(45);
  });

  it("cruza o antimeridiano sem saltar o mapa inteiro", () => {
    const arc = greatCircle(TOKYO, SAO_PAULO);
    expect(maxJump(arc)).toBeLessThan(20);
    const last = arc.at(-1);
    expect(last?.[0]).toBeCloseTo(SAO_PAULO[0] + 360, 6);
  });

  it("devolve um segmento simples para pontos coincidentes ou antípodas", () => {
    expect(greatCircle(SAO_PAULO, SAO_PAULO)).toEqual([SAO_PAULO, SAO_PAULO]);
    expect(greatCircle([0, 0], [180, 0])).toHaveLength(2);
  });
});

describe("unwrapLongitudes", () => {
  it("torna as longitudes contínuas", () => {
    expect(
      unwrapLongitudes([
        [170, 0],
        [179, 0],
        [-179, 0],
        [-170, 0],
      ]),
    ).toEqual([
      [170, 0],
      [179, 0],
      [181, 0],
      [190, 0],
    ]);
  });
});
