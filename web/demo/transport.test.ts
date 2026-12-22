import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { LiveEvent, SessionTimeline } from "../src/api/types";
import { LiveFeedConnection } from "../src/live/feedConnection";
import { Simulation } from "./simulation";
import { ReplaySocket, respond } from "./transport";

const NOW = Date.parse("2030-01-15T12:00:00Z");

beforeEach(() => {
  vi.useFakeTimers({ now: NOW });
});

afterEach(() => {
  vi.useRealTimers();
});

function connect(simulation: Simulation) {
  const events: LiveEvent[] = [];
  const connection = new LiveFeedConnection({
    url: "ws://demonstracao",
    onEvent: (event) => events.push(event),
    onState: () => undefined,
    createSocket: () => new ReplaySocket(simulation) as unknown as WebSocket,
  });
  connection.start();
  return { connection, events };
}

describe("ReplaySocket", () => {
  it("entrega ao feed do painel eventos cujas sessões podem ser abertas", async () => {
    const simulation = new Simulation(NOW);
    const { connection, events } = connect(simulation);
    vi.advanceTimersByTime(60_000);
    connection.stop();

    expect(connection.invalidMessages).toBe(0);
    expect(events.length).toBeGreaterThan(30);
    for (const { session_id } of events) {
      const response = respond(simulation, `/api/v1/sessions/${session_id}`, Date.now());
      expect(response.status).toBe(200);
      expect(((await response.json()) as SessionTimeline).session_id).toBe(session_id);
    }
  });

  it("para de entregar depois de fechado", () => {
    const { connection, events } = connect(new Simulation(NOW));
    vi.advanceTimersByTime(5_000);
    connection.stop();
    const received = events.length;
    vi.advanceTimersByTime(30_000);
    expect(events).toHaveLength(received);
  });
});

describe("respond", () => {
  it("responde 404 para sessão ou rota desconhecida", () => {
    const simulation = new Simulation(NOW);
    expect(respond(simulation, "/api/v1/sessions/inexistente", NOW).status).toBe(404);
    expect(respond(simulation, "/api/v1/outra", NOW).status).toBe(404);
  });
});
