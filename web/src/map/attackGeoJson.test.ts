import { describe, expect, it } from "vitest";
import type { ReceivedEvent } from "../live/attackStore";
import { liveEvent, sourceFeature } from "../testing/fixtures";
import { buildAttackCollection, MAX_ARCS } from "./attackGeoJson";
import type { LonLat } from "./geo";

const SENSOR: LonLat = [-46.63, -23.55];
const NOW = 1_000_000;
const TTL = 30_000;

function received(ageMs: number, overrides = {}): ReceivedEvent {
  return { event: liveEvent(overrides), receivedAt: NOW - ageMs };
}

function kinds(input: Parameters<typeof buildAttackCollection>[0]) {
  return buildAttackCollection(input).features.map((feature) => feature.properties.kind);
}

describe("buildAttackCollection", () => {
  it("põe histórico, arcos, pontos ao vivo e sensor numa única coleção", () => {
    const collection = buildAttackCollection({
      history: [sourceFeature(-43.2, -22.9, 120)],
      live: [received(0, { longitude: 2.35, latitude: 48.85 })],
      now: NOW,
      ttlMs: TTL,
      sensor: SENSOR,
    });
    expect(collection.features.map((f) => f.properties.kind)).toEqual([
      "history",
      "arc",
      "live",
      "sensor",
    ]);
    const arc = collection.features[1];
    expect(arc?.geometry.type).toBe("LineString");
    expect(collection.features[3]?.geometry).toEqual({ type: "Point", coordinates: SENSOR });
  });

  it("usa peso logarítmico no histórico", () => {
    const [history] = buildAttackCollection({
      history: [sourceFeature(0, 0, 10_000)],
      live: [],
      now: NOW,
      ttlMs: TTL,
      sensor: SENSOR,
    }).features;
    expect(history?.properties).toMatchObject({ kind: "history", weight: Math.log1p(10_000) });
  });

  it("calcula a idade para o esmaecimento e descarta o que passou do TTL", () => {
    const collection = buildAttackCollection({
      history: [],
      live: [received(15_000), received(TTL)],
      now: NOW,
      ttlMs: TTL,
      sensor: SENSOR,
    });
    const live = collection.features.filter((f) => f.properties.kind === "live");
    expect(live).toHaveLength(1);
    expect(live[0]?.properties).toMatchObject({ age: 0.5 });
  });

  it("ignora eventos sem coordenadas", () => {
    expect(
      kinds({
        history: [],
        live: [received(0, { longitude: null, latitude: null })],
        now: NOW,
        ttlMs: TTL,
        sensor: SENSOR,
      }),
    ).toEqual(["sensor"]);
  });

  it("limita a quantidade de arcos, mas não de pontos", () => {
    const live = Array.from({ length: MAX_ARCS + 30 }, (_, n) => received(n));
    const all = kinds({ history: [], live, now: NOW, ttlMs: TTL, sensor: SENSOR });
    expect(all.filter((k) => k === "arc")).toHaveLength(MAX_ARCS);
    expect(all.filter((k) => k === "live")).toHaveLength(MAX_ARCS + 30);
  });
});
