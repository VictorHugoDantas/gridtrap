// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { StatsSummary } from "../api/types";
import { AttackStore } from "../live/attackStore";
import { Legend } from "./Legend";
import { StatusBar } from "./StatusBar";
import { SummaryPanel } from "./SummaryPanel";

afterEach(() => {
  cleanup();
});

const summary: StatsSummary = {
  since: "2030-01-14T12:00:00+00:00",
  until: "2030-01-15T12:00:00+00:00",
  events: 12_345,
  sources: 87,
  sessions: 140,
  by_category: [
    { key: "read", events: 9_000 },
    { key: "critical_command", events: 12 },
  ],
  by_severity: [],
  by_protocol: [
    { key: "modbus", events: 10_000 },
    { key: "dnp3", events: 2_345 },
  ],
  by_intent: [
    { key: "port_scan", activities: 90 },
    { key: "disruption", activities: 2 },
  ],
  top_countries: [{ key: "CN", events: 4_000 }],
  top_asns: [{ asn: 4134, as_org: "<b>Chinanet</b>", events: 3_000 }],
};

describe("SummaryPanel", () => {
  it("distingue carregamento de API fora do ar", () => {
    const { rerender } = render(<SummaryPanel summary={null} failed={false} />);
    expect(screen.getByText("Carregando.")).toBeTruthy();
    rerender(<SummaryPanel summary={null} failed />);
    expect(screen.getByText("API indisponível.")).toBeTruthy();
  });

  it("mostra totais, barras proporcionais e rankings como texto", () => {
    render(<SummaryPanel summary={summary} failed={false} />);
    expect(screen.getByText("12.345")).toBeTruthy();
    expect(screen.getByText("Comando crítico")).toBeTruthy();
    expect(screen.getByRole("list", { name: "Eventos por protocolo" }).textContent).toBe(
      "Modbus/TCP10.000DNP32.345",
    );
    expect(screen.getByRole("list", { name: "Atividades por intenção" }).textContent).toBe(
      "Varredura de portas90Manobra ou interrupção2",
    );
    expect(screen.getByText(/<b>Chinanet<\/b>/)).toBeTruthy();
    expect(document.querySelector("b")).toBeNull();
    const fills = [...document.querySelectorAll<HTMLElement>(".bar-fill")];
    const widths = fills.map((fill) => Number.parseFloat(fill.style.width));
    expect(widths[0]).toBe(100);
    expect(widths[1]).toBeCloseTo((100 * 12) / 9_000, 3);
  });

  it("indica ranking vazio", () => {
    render(
      <SummaryPanel summary={{ ...summary, top_countries: [], top_asns: [] }} failed={false} />,
    );
    expect(screen.getAllByText("Sem dados.")).toHaveLength(2);
  });
});

describe("StatusBar", () => {
  const store = new AttackStore(10, 100, 5);

  it.each([
    [{ status: "open" as const }, "Ao vivo"],
    [{ status: "connecting" as const }, "Conectando"],
    [{ status: "waiting" as const, retryInMs: 4_200, closeCode: 1006 }, "Reconectando em 5 s"],
    [{ status: "stopped" as const }, "Desconectado"],
  ])("descreve o estado %o", (feed, text) => {
    render(<StatusBar store={store} feed={feed} projection="globe" onToggleProjection={vi.fn()} />);
    expect(screen.getByRole("status").textContent).toBe(text);
  });

  it("alterna a projeção", () => {
    const onToggle = vi.fn();
    render(
      <StatusBar
        store={store}
        feed={{ status: "open" }}
        projection="mercator"
        onToggleProjection={onToggle}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Globo" }));
    expect(onToggle).toHaveBeenCalledOnce();
  });
});

describe("Legend", () => {
  it("lista as cinco severidades e o sensor", () => {
    render(<Legend />);
    expect(screen.getByLabelText("Legenda de severidade").textContent).toBe(
      "InformativoBaixaMédiaAltaCríticaSensor",
    );
  });
});
