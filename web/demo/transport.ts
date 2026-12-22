import type { Intent, LiveEvent } from "../src/api/types";
import { ORIGINS } from "./origins";
import { pick, SCENARIOS, type Simulation } from "./simulation";

const API_PREFIX = "/api/v1/";
const EVENT_PACE_MS = 900;
const PAUSE_BETWEEN_ATTACKS_MS = 1500;

// Começa pelo ataque mais completo e alterna com varreduras, para o visitante ver os dois
// extremos no primeiro minuto.
const LIVE_ORDER: readonly Intent[] = [
  "port_scan",
  "disruption",
  "identification",
  "non_ics_probe",
  "manipulation",
  "port_scan",
  "enumeration",
];

export function respond(simulation: Simulation, path: string, now: number): Response {
  const resource = path.slice(API_PREFIX.length);
  if (resource === "map/sources") {
    return Response.json(simulation.sources(now));
  }
  if (resource === "stats/summary") {
    return Response.json(simulation.summary(now));
  }
  const sessionId = /^sessions\/([^/]+)$/.exec(resource)?.[1];
  const timeline = sessionId === undefined ? null : simulation.session(sessionId);
  return timeline === null
    ? Response.json({ detail: "não encontrado" }, { status: 404 })
    : Response.json(timeline);
}

/** Ocupa o lugar do WebSocket da API: abre sozinho e entrega os eventos dos ataques em laço. */
export class ReplaySocket {
  onopen: (() => void) | null = null;
  onmessage: ((message: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  private timer: ReturnType<typeof setTimeout>;
  private queue: LiveEvent[] = [];
  private attacks = 0;

  constructor(private readonly simulation: Simulation) {
    this.timer = setTimeout(() => {
      this.onopen?.();
      this.deliver();
    }, 0);
  }

  close(): void {
    clearTimeout(this.timer);
  }

  private deliver(): void {
    if (this.queue.length === 0) {
      this.queue = this.nextAttack();
    }
    const event = this.queue.shift();
    if (event !== undefined) {
      this.onmessage?.({ data: JSON.stringify(event) });
    }
    this.timer = setTimeout(
      () => {
        this.deliver();
      },
      this.queue.length === 0 ? PAUSE_BETWEEN_ATTACKS_MS : EVENT_PACE_MS,
    );
  }

  private nextAttack(): LiveEvent[] {
    const intent = pick(LIVE_ORDER, this.attacks);
    const origin = pick(ORIGINS, this.attacks);
    this.attacks += 1;
    const scenario = SCENARIOS.find(({ activity }) => activity.intent === intent);
    if (scenario === undefined) {
      throw new Error(`gravação sem o cenário ${intent}`);
    }
    return this.simulation.attack(scenario, origin, Date.now(), EVENT_PACE_MS);
  }
}

/**
 * Troca só o transporte. O painel é o mesmo do sistema, sem saber que está numa demonstração.
 */
export function installTransport(simulation: Simulation): void {
  const originalFetch = window.fetch.bind(window);
  window.fetch = (input, init) =>
    typeof input === "string" && input.startsWith(API_PREFIX)
      ? Promise.resolve(respond(simulation, input, Date.now()))
      : originalFetch(input, init);
  window.WebSocket = class extends ReplaySocket {
    constructor() {
      super(simulation);
    }
  } as unknown as typeof WebSocket;
}
