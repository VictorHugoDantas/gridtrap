import type { ExpressionSpecification, LayerSpecification } from "maplibre-gl";
import { ATTACK_SOURCE_ID } from "./attackGeoJson";

export const SEVERITY_COLORS = {
  info: "#7d8b99",
  low: "#4ea3ff",
  medium: "#f2c14e",
  high: "#ff8c42",
  critical: "#ff3b5c",
} as const;

const severityColor: ExpressionSpecification = [
  "match",
  ["get", "severity"],
  "critical",
  SEVERITY_COLORS.critical,
  "high",
  SEVERITY_COLORS.high,
  "medium",
  SEVERITY_COLORS.medium,
  "low",
  SEVERITY_COLORS.low,
  SEVERITY_COLORS.info,
];

const fading: ExpressionSpecification = ["-", 1, ["get", "age"]];

function kind(value: string): ExpressionSpecification {
  return ["==", ["get", "kind"], value];
}

export const HISTORY_POINTS_LAYER = "history-points";
export const LIVE_POINTS_LAYER = "live-core";
export const INTERACTIVE_LAYERS = [HISTORY_POINTS_LAYER, LIVE_POINTS_LAYER];

export const ATTACK_LAYERS: LayerSpecification[] = [
  {
    id: "history-heat",
    type: "heatmap",
    source: ATTACK_SOURCE_ID,
    filter: kind("history"),
    maxzoom: 7,
    paint: {
      // weight = log1p(eventos): 7 corresponde a cerca de mil eventos no ponto.
      "heatmap-weight": ["interpolate", ["linear"], ["get", "weight"], 0, 0, 7, 1],
      "heatmap-intensity": ["interpolate", ["linear"], ["zoom"], 0, 1.6, 6, 3],
      "heatmap-radius": ["interpolate", ["linear"], ["zoom"], 0, 18, 6, 48],
      "heatmap-opacity": ["interpolate", ["linear"], ["zoom"], 4, 0.75, 7, 0],
      "heatmap-color": [
        "interpolate",
        ["linear"],
        ["heatmap-density"],
        0,
        "rgba(0, 0, 0, 0)",
        0.2,
        "rgba(78, 163, 255, 0.45)",
        0.5,
        "rgba(242, 193, 78, 0.65)",
        0.8,
        "rgba(255, 140, 66, 0.8)",
        1,
        "rgba(255, 59, 92, 0.9)",
      ],
    },
  },
  {
    id: HISTORY_POINTS_LAYER,
    type: "circle",
    source: ATTACK_SOURCE_ID,
    filter: kind("history"),
    paint: {
      "circle-color": severityColor,
      "circle-radius": [
        "interpolate",
        ["linear"],
        ["zoom"],
        0,
        ["interpolate", ["linear"], ["get", "weight"], 0, 1.5, 10, 6],
        8,
        ["interpolate", ["linear"], ["get", "weight"], 0, 4, 10, 18],
      ],
      "circle-opacity": ["interpolate", ["linear"], ["zoom"], 0, 0.35, 5, 0.85],
      "circle-stroke-color": "#0a1017",
      "circle-stroke-width": 0.5,
    },
  },
  {
    id: "arcs",
    type: "line",
    source: ATTACK_SOURCE_ID,
    filter: kind("arc"),
    layout: { "line-cap": "round", "line-join": "round" },
    paint: {
      "line-color": severityColor,
      "line-width": 1.4,
      "line-opacity": ["*", 0.8, fading],
    },
  },
  {
    id: "live-halo",
    type: "circle",
    source: ATTACK_SOURCE_ID,
    filter: kind("live"),
    paint: {
      "circle-color": severityColor,
      "circle-radius": ["interpolate", ["linear"], ["get", "age"], 0, 6, 1, 30],
      "circle-opacity": ["*", 0.35, fading],
      "circle-blur": 0.6,
    },
  },
  {
    id: LIVE_POINTS_LAYER,
    type: "circle",
    source: ATTACK_SOURCE_ID,
    filter: kind("live"),
    paint: {
      "circle-color": severityColor,
      "circle-radius": 4,
      "circle-opacity": fading,
      "circle-stroke-color": "#ffffff",
      "circle-stroke-width": ["*", 1, fading],
    },
  },
  {
    id: "sensor",
    type: "circle",
    source: ATTACK_SOURCE_ID,
    filter: kind("sensor"),
    paint: {
      "circle-color": "#0a1017",
      "circle-radius": 6,
      "circle-stroke-color": "#3ee6c1",
      "circle-stroke-width": 2,
    },
  },
];
