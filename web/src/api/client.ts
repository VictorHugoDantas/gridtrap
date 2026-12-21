import type { SessionTimeline, SourceFeatureCollection, StatsSummary } from "./types";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    path: string,
  ) {
    super(`GET ${path} respondeu ${status}`);
    this.name = "ApiError";
  }
}

async function getJson<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal, headers: { Accept: "application/json" } });
  if (!response.ok) {
    throw new ApiError(response.status, path);
  }
  return (await response.json()) as T;
}

export function fetchAttackSources(signal: AbortSignal): Promise<SourceFeatureCollection> {
  return getJson("/api/v1/map/sources", signal);
}

export function fetchSummary(signal: AbortSignal): Promise<StatsSummary> {
  return getJson("/api/v1/stats/summary", signal);
}

export function fetchSession(sessionId: string, signal: AbortSignal): Promise<SessionTimeline> {
  return getJson(`/api/v1/sessions/${encodeURIComponent(sessionId)}`, signal);
}
