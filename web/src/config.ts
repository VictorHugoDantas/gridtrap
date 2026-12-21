import type { LonLat } from "./map/geo";

export function parseLonLat(value: string | undefined, fallback: LonLat): LonLat {
  if (value === undefined || value.trim() === "") {
    return fallback;
  }
  const parts = value.split(",").map((part) => Number(part.trim()));
  const [lon, lat] = parts;
  if (
    parts.length !== 2 ||
    lon === undefined ||
    lat === undefined ||
    !Number.isFinite(lon) ||
    !Number.isFinite(lat) ||
    Math.abs(lon) > 180 ||
    Math.abs(lat) > 90
  ) {
    return fallback;
  }
  return [lon, lat];
}

// Destino dos arcos no mapa. Precisão de cidade: o ponto não deve apontar o datacenter.
export const SENSOR_LOCATION = parseLonLat(import.meta.env.VITE_SENSOR_LONLAT, [-46.63, -23.55]);

export const LIVE_BUFFER_CAPACITY = 500;
export const LIVE_LIST_LENGTH = 25;
export const UI_REFRESH_MS = 500;
export const LIVE_TTL_MS = 30_000;
export const MAP_REFRESH_MS = 200;
export const HISTORY_REFRESH_MS = 60_000;
export const SUMMARY_REFRESH_MS = 30_000;
