import type { FeatureCollection, MultiLineString } from "geojson";
import type { StyleSpecification } from "maplibre-gl";
import { feature, mesh } from "topojson-client";
import type { GeometryCollection, Topology } from "topojson-specification";
import countries110m from "world-atlas/countries-110m.json";

type CountriesTopology = Topology<{ countries: GeometryCollection; land: GeometryCollection }>;

const topology = countries110m as unknown as CountriesTopology;

// Natural Earth 1:110m, empacotado no build. O mapa não busca tiles de terceiros: cada
// visitante carregaria um provedor externo, que veria o IP dele e o que ele está olhando.
export const land = feature(topology, topology.objects.land) as FeatureCollection;

// Só as fronteiras entre países (a !== b), sem o contorno da costa, que a camada de terra
// já desenha.
export const borders: MultiLineString = mesh(
  topology,
  topology.objects.countries,
  (a, b) => a !== b,
);

export const PALETTE = {
  ocean: "#0a1017",
  land: "#141d27",
  border: "#253445",
  coast: "#1f2c3a",
} as const;

export type ProjectionName = "mercator" | "globe";

export function baseStyle(projection: ProjectionName): StyleSpecification {
  return {
    version: 8,
    projection: { type: projection },
    sources: {
      land: { type: "geojson", data: land },
      borders: { type: "geojson", data: { type: "Feature", geometry: borders, properties: {} } },
    },
    layers: [
      { id: "ocean", type: "background", paint: { "background-color": PALETTE.ocean } },
      { id: "land", type: "fill", source: "land", paint: { "fill-color": PALETTE.land } },
      {
        id: "coast",
        type: "line",
        source: "land",
        paint: { "line-color": PALETTE.coast, "line-width": 0.6 },
      },
      {
        id: "borders",
        type: "line",
        source: "borders",
        paint: { "line-color": PALETTE.border, "line-width": 0.5 },
      },
    ],
  };
}
