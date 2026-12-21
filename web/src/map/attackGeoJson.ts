import type { Feature, FeatureCollection, LineString, Point } from "geojson";
import type { Severity, SourceFeature } from "../api/types";
import type { ReceivedEvent } from "../live/attackStore";
import { greatCircle, type LonLat } from "./geo";

export const ATTACK_SOURCE_ID = "attacks";
export const MAX_ARCS = 120;

export type AttackFeatureProperties =
  | {
      kind: "history";
      severity: Severity;
      events: number;
      sources: number;
      weight: number;
      city: string | null;
      country_code: string | null;
      last_seen: string;
    }
  | { kind: "live"; severity: Severity; age: number; session_id: string }
  | { kind: "arc"; severity: Severity; age: number }
  | { kind: "sensor" };

export type AttackFeature = Feature<Point | LineString, AttackFeatureProperties>;

export interface AttackCollectionInput {
  history: readonly SourceFeature[];
  live: readonly ReceivedEvent[];
  now: number;
  ttlMs: number;
  sensor: LonLat;
}

/**
 * Tudo o que o mapa desenha sobre ataques sai desta única FeatureCollection, publicada num
 * único GeoJSON source. As camadas (heatmap, círculos, linhas) filtram por `kind`. Um
 * setData por ciclo atualiza tudo de uma vez, e nenhum ataque vira elemento DOM.
 */
export function buildAttackCollection(
  input: AttackCollectionInput,
): FeatureCollection<Point | LineString, AttackFeatureProperties> {
  const features: AttackFeature[] = [];

  for (const source of input.history) {
    const { properties } = source;
    features.push({
      type: "Feature",
      geometry: { type: "Point", coordinates: source.geometry.coordinates },
      properties: {
        kind: "history",
        severity: properties.max_severity,
        events: properties.events,
        sources: properties.sources,
        // Escala logarítmica: uma cidade com 10 mil eventos não pode apagar todas as outras
        // do heatmap.
        weight: Math.log1p(properties.events),
        city: properties.city,
        country_code: properties.country_code,
        last_seen: properties.last_seen,
      },
    });
  }

  let arcs = 0;
  const points: AttackFeature[] = [];
  for (const { event, receivedAt } of input.live) {
    if (event.longitude === null || event.latitude === null) {
      continue;
    }
    const age = Math.min(1, Math.max(0, (input.now - receivedAt) / input.ttlMs));
    if (age >= 1) {
      continue;
    }
    const origin: LonLat = [event.longitude, event.latitude];
    if (arcs < MAX_ARCS) {
      features.push({
        type: "Feature",
        geometry: { type: "LineString", coordinates: greatCircle(origin, input.sensor) },
        properties: { kind: "arc", severity: event.severity, age },
      });
      arcs += 1;
    }
    points.push({
      type: "Feature",
      geometry: { type: "Point", coordinates: origin },
      properties: { kind: "live", severity: event.severity, age, session_id: event.session_id },
    });
  }
  features.push(...points);

  features.push({
    type: "Feature",
    geometry: { type: "Point", coordinates: input.sensor },
    properties: { kind: "sensor" },
  });

  return { type: "FeatureCollection", features };
}
