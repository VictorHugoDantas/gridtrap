import {
  SEVERITIES,
  type ActivityAssessment,
  type Category,
  type CountBucket,
  type Intent,
  type LiveEvent,
  type SessionTimeline,
  type Severity,
  type SourceFeatureCollection,
  type StatsSummary,
} from "../src/api/types";
import { ORIGINS, type Origin } from "./origins";
import recording from "./recording.json";

interface RecordedEvent {
  offset_ms: number;
  event_type: string;
  category: Category;
  severity: Severity;
  details: Record<string, unknown>;
}

type RecordedAssessment = Pick<
  ActivityAssessment,
  | "source"
  | "sophistication"
  | "confidence"
  | "techniques"
  | "summary"
  | "model"
  | "max_severity"
  | "requests"
> & { intent: Intent };

export interface Scenario {
  activity: RecordedAssessment;
  sessions: { protocol: string; events: RecordedEvent[] }[];
}

interface SimulatedSession {
  origin: Origin;
  timeline: SessionTimeline;
}

// Sessões que o sensor registrou e o classificador avaliou, geradas por
// sensor/scripts/simulate_attack.py e por clientes de teste.
export const SCENARIOS = recording as unknown as readonly Scenario[];

const DAY_MS = 24 * 60 * 60 * 1000;
const HISTORY_ATTACKS = 160;
const TOP_LIMIT = 5;

// Proporção do histórico: num honeypot exposto, varredura é a maioria e comando é raro.
const HISTORY_WEIGHTS: Partial<Record<Intent, number>> = {
  port_scan: 45,
  non_ics_probe: 25,
  identification: 15,
  enumeration: 9,
  manipulation: 4,
  disruption: 2,
};

export class Simulation {
  private readonly sessions = new Map<string, SimulatedSession>();
  private readonly activities: { startedAt: number; intent: Intent }[] = [];
  private readonly random = seededRandom(13_800);
  private nextEventId = 1;

  constructor(now: number) {
    for (let i = 0; i < HISTORY_ATTACKS; i += 1) {
      this.attack(this.pickScenario(), this.pickOrigin(), now - this.random() * DAY_MS);
    }
  }

  /**
   * Registra um ataque e devolve os eventos na ordem em que chegam ao feed. `paceMs` espaça
   * os eventos: gravado, o ataque inteiro dura menos de dois segundos, rápido demais para
   * acompanhar na tela.
   */
  attack(scenario: Scenario, origin: Origin, startedAt: number, paceMs?: number): LiveEvent[] {
    const { activity } = scenario;
    this.activities.push({ startedAt, intent: activity.intent });

    const feed: LiveEvent[] = [];
    let step = 0;
    const timelines = scenario.sessions.map(({ protocol, events }): SessionTimeline => {
      const sessionId = this.sessionId();
      const firstStep = step;
      const timelineEvents = events.map((event) => {
        const offset = paceMs === undefined ? event.offset_ms : step * paceMs;
        const observedAt = new Date(startedAt + offset).toISOString();
        const id = this.nextEventId;
        this.nextEventId += 1;
        step += 1;
        feed.push(liveEvent(event, id, observedAt, protocol, sessionId, origin));
        return {
          id,
          observed_at: observedAt,
          event_type: event.event_type,
          category: event.category,
          severity: event.severity,
          details:
            paceMs !== undefined && "duration_ms" in event.details
              ? { ...event.details, duration_ms: (step - 1 - firstStep) * paceMs }
              : event.details,
        };
      });
      return {
        session_id: sessionId,
        sensor_id: "demonstracao",
        protocol,
        src_network: origin.network,
        country_code: origin.country,
        asn: origin.asn,
        as_org: origin.asOrg,
        first_seen: timelineEvents.at(0)?.observed_at ?? "",
        last_seen: timelineEvents.at(-1)?.observed_at ?? "",
        events: timelineEvents,
        truncated: false,
        activity: null,
      };
    });

    const firstSeen = timelines.at(0)?.first_seen ?? "";
    const lastSeen = timelines.at(-1)?.last_seen ?? "";
    for (const timeline of timelines) {
      this.sessions.set(timeline.session_id, {
        origin,
        // No sistema a avaliação só sai depois de 15 minutos de silêncio da origem; aqui ela
        // já vem pronta, para quem abre a sessão não encontrar o painel vazio.
        timeline: {
          ...timeline,
          activity: {
            ...activity,
            status: "classified",
            sessions: timelines.length,
            protocols: [...new Set(timelines.map((t) => t.protocol))].sort(),
            first_seen: firstSeen,
            last_seen: lastSeen,
            classified_at: lastSeen,
          },
        },
      });
    }
    return feed;
  }

  session(sessionId: string): SessionTimeline | null {
    return this.sessions.get(sessionId)?.timeline ?? null;
  }

  sources(now: number): SourceFeatureCollection {
    const byOrigin = new Map<Origin, { events: number; max: Severity; lastSeen: string }>();
    for (const { origin, event } of this.eventsBetween(now - DAY_MS, now)) {
      const current = byOrigin.get(origin) ?? { events: 0, max: "info", lastSeen: "" };
      byOrigin.set(origin, {
        events: current.events + 1,
        max: rank(event.severity) > rank(current.max) ? event.severity : current.max,
        lastSeen: event.observed_at > current.lastSeen ? event.observed_at : current.lastSeen,
      });
    }
    return {
      type: "FeatureCollection",
      features: [...byOrigin].map(([origin, { events, max, lastSeen }]) => ({
        type: "Feature",
        geometry: { type: "Point", coordinates: [origin.longitude, origin.latitude] },
        properties: {
          events,
          sources: 1,
          country_code: origin.country,
          city: origin.city,
          max_severity: max,
          last_seen: lastSeen,
        },
      })),
    };
  }

  summary(now: number): StatsSummary {
    const since = now - DAY_MS;
    const seen = this.eventsBetween(since, now);
    const count = (key: (item: (typeof seen)[number]) => string): CountBucket[] =>
      countBy(seen, key).map(([bucket, events]) => ({ key: bucket, events }));
    const recentActivities = this.activities.filter(
      ({ startedAt }) => startedAt >= since && startedAt <= now,
    );
    return {
      since: new Date(since).toISOString(),
      until: new Date(now).toISOString(),
      events: seen.length,
      sources: new Set(seen.map(({ origin }) => origin)).size,
      sessions: new Set(seen.map(({ sessionId }) => sessionId)).size,
      by_category: count(({ event }) => event.category),
      by_severity: count(({ event }) => event.severity),
      by_protocol: count(({ protocol }) => protocol),
      by_intent: countBy(recentActivities, ({ intent }) => intent).map(([key, activities]) => ({
        key,
        activities,
      })),
      top_countries: count(({ origin }) => origin.country).slice(0, TOP_LIMIT),
      top_asns: countBy(seen, ({ origin }) => origin)
        .slice(0, TOP_LIMIT)
        .map(([origin, events]) => ({ asn: origin.asn, as_org: origin.asOrg, events })),
    };
  }

  private eventsBetween(since: number, until: number) {
    return [...this.sessions.values()].flatMap(({ origin, timeline }) =>
      timeline.events
        .filter(({ observed_at }) => {
          const at = Date.parse(observed_at);
          return at >= since && at <= until;
        })
        .map((event) => ({
          origin,
          event,
          protocol: timeline.protocol,
          sessionId: timeline.session_id,
        })),
    );
  }

  private pickOrigin(): Origin {
    return pick(ORIGINS, Math.floor(this.random() * ORIGINS.length));
  }

  private pickScenario(): Scenario {
    const weight = ({ activity }: Scenario) => HISTORY_WEIGHTS[activity.intent] ?? 0;
    let target = this.random() * SCENARIOS.reduce((sum, scenario) => sum + weight(scenario), 0);
    for (const scenario of SCENARIOS) {
      target -= weight(scenario);
      if (target < 0) {
        return scenario;
      }
    }
    return pick(SCENARIOS, 0);
  }

  private sessionId(): string {
    const half = () =>
      Math.floor(this.random() * 2 ** 32)
        .toString(16)
        .padStart(8, "0");
    return half() + half();
  }
}

function liveEvent(
  event: RecordedEvent,
  id: number,
  observedAt: string,
  protocol: string,
  sessionId: string,
  origin: Origin,
): LiveEvent {
  const functionName = event.details.function_name;
  return {
    schema_version: 1,
    id: String(id),
    observed_at: observedAt,
    sensor_id: "demonstracao",
    protocol,
    session_id: sessionId,
    event_type: event.event_type,
    category: event.category,
    severity: event.severity,
    src_network: origin.network,
    country_code: origin.country,
    city: origin.city,
    asn: origin.asn,
    as_org: origin.asOrg,
    longitude: origin.longitude,
    latitude: origin.latitude,
    function_name: typeof functionName === "string" ? functionName : null,
  };
}

function countBy<T, K>(items: readonly T[], key: (item: T) => K): [K, number][] {
  const counts = new Map<K, number>();
  for (const item of items) {
    const bucket = key(item);
    counts.set(bucket, (counts.get(bucket) ?? 0) + 1);
  }
  return [...counts].sort(([, a], [, b]) => b - a);
}

function rank(severity: Severity): number {
  return SEVERITIES.indexOf(severity);
}

/** Item na posição `index`, dando a volta no fim da lista. */
export function pick<T>(items: readonly T[], index: number): T {
  const item = items[index % items.length];
  if (item === undefined) {
    throw new Error("lista vazia");
  }
  return item;
}

/** Mulberry32: o histórico precisa ser igual a cada visita, e Math.random não aceita semente. */
function seededRandom(seed: number): () => number {
  let state = seed;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let mixed = Math.imul(state ^ (state >>> 15), 1 | state);
    mixed = (mixed + Math.imul(mixed ^ (mixed >>> 7), 61 | mixed)) ^ mixed;
    return ((mixed ^ (mixed >>> 14)) >>> 0) / 2 ** 32;
  };
}
