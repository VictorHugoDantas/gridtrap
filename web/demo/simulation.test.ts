import { describe, expect, it } from "vitest";
import { INTENTS } from "../src/api/types";
import { parseLiveEvent } from "../src/live/liveEvent";
import { ORIGINS } from "./origins";
import { pick, SCENARIOS, Simulation } from "./simulation";

const NOW = Date.parse("2030-01-15T12:00:00Z");

function scenario(intent: string) {
  const found = SCENARIOS.find(({ activity }) => activity.intent === intent);
  if (found === undefined) {
    throw new Error(`sem cenário ${intent}`);
  }
  return found;
}

describe("gravação", () => {
  it("só usa intenções que o painel conhece", () => {
    for (const { activity } of SCENARIOS) {
      expect(INTENTS).toContain(activity.intent);
    }
  });

  it("usa redes e ASNs reservados, que não pertencem a ninguém", () => {
    for (const { network, asn } of ORIGINS) {
      expect(network).toMatch(/^198\.18\.\d+\.0\/24$/);
      expect(asn).toBeGreaterThanOrEqual(64_496);
      expect(asn).toBeLessThanOrEqual(64_511);
    }
  });
});

describe("Simulation", () => {
  it("gera eventos que passam na validação do feed", () => {
    const simulation = new Simulation(NOW);
    for (const recorded of SCENARIOS) {
      for (const event of simulation.attack(recorded, pick(ORIGINS, 0), NOW, 900)) {
        expect(parseLiveEvent(JSON.stringify(event))).toEqual(event);
      }
    }
  });

  it("espaça os eventos ao vivo e corrige a duração da sessão", () => {
    const simulation = new Simulation(NOW);
    const [opened, closed] = simulation.attack(scenario("port_scan"), pick(ORIGINS, 0), NOW, 900);
    expect(Date.parse(closed?.observed_at ?? "") - Date.parse(opened?.observed_at ?? "")).toBe(900);
    const timeline = simulation.session(opened?.session_id ?? "");
    expect(timeline?.events.at(-1)?.details.duration_ms).toBe(900);
  });

  it("liga as três sessões da manobra coordenada à mesma avaliação", () => {
    const simulation = new Simulation(NOW);
    const events = simulation.attack(scenario("disruption"), pick(ORIGINS, 0), NOW, 900);
    const sessions = [...new Set(events.map(({ session_id }) => session_id))];
    expect(sessions).toHaveLength(3);
    for (const id of sessions) {
      expect(simulation.session(id)?.activity).toMatchObject({
        status: "classified",
        intent: "disruption",
        sessions: 3,
        protocols: ["dnp3", "iec104", "modbus"],
      });
    }
  });

  it("mantém o resumo e o mapa coerentes com os eventos", () => {
    const simulation = new Simulation(NOW);
    const summary = simulation.summary(NOW);
    const total = (buckets: { events: number }[]) =>
      buckets.reduce((sum, { events }) => sum + events, 0);
    expect(summary.events).toBeGreaterThan(0);
    expect(total(summary.by_category)).toBe(summary.events);
    expect(total(summary.by_protocol)).toBe(summary.events);
    expect(total(simulation.sources(NOW).features.map((f) => f.properties))).toBe(summary.events);
    expect(summary.by_intent.at(0)?.key).toBe("port_scan");
  });

  it("não conta um evento antes da hora dele", () => {
    const simulation = new Simulation(NOW);
    const before = simulation.summary(NOW).events;
    const events = simulation.attack(scenario("port_scan"), pick(ORIGINS, 0), NOW, 900);
    expect(simulation.summary(NOW).events).toBe(before + 1);
    expect(simulation.summary(NOW + 900).events).toBe(before + events.length);
  });
});
