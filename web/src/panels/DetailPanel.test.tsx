// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ActivityAssessment, SessionTimeline } from "../api/types";
import { DetailPanel } from "./DetailPanel";

const HOSTILE = "<script>window.__pwned=1</script>";

function assessment(overrides: Partial<ActivityAssessment> = {}): ActivityAssessment {
  return {
    status: "classified",
    source: "llm",
    intent: "disruption",
    sophistication: "high",
    confidence: "medium",
    techniques: ["T0855", "T0999"],
    summary: `Abriu o disjuntor 52. ${HOSTILE}`,
    model: "qwen3.5:4b",
    sessions: 2,
    requests: 5,
    protocols: ["modbus", "iec104"],
    max_severity: "critical",
    first_seen: "2030-01-15T12:00:00+00:00",
    last_seen: "2030-01-15T12:01:00+00:00",
    classified_at: "2030-01-15T12:20:00+00:00",
    ...overrides,
  };
}

function timeline(activity: ActivityAssessment | null = null): SessionTimeline {
  return {
    session_id: "abc123",
    sensor_id: "sensor-local",
    protocol: "modbus",
    src_network: "81.10.20.0/24",
    country_code: "BR",
    asn: 64500,
    as_org: HOSTILE,
    first_seen: "2030-01-15T12:00:00+00:00",
    last_seen: "2030-01-15T12:00:02+00:00",
    events: [
      {
        id: 1,
        observed_at: "2030-01-15T12:00:02+00:00",
        event_type: "request",
        category: "critical_command",
        severity: "critical",
        details: { breaker_command: "open", raw_hex: HOSTILE },
      },
    ],
    truncated: false,
    activity,
  };
}

function mockFetch(response: Response) {
  const fetchMock = vi.fn(() => Promise.resolve(response));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("DetailPanel", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("carrega a sessão e mostra o payload como texto", async () => {
    const fetchMock = mockFetch(Response.json(timeline()));
    render(<DetailPanel selection={{ kind: "session", sessionId: "abc123" }} onClose={vi.fn()} />);

    await waitFor(() => screen.getByText("Comando crítico"));
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/sessions/abc123", expect.anything());
    expect(document.querySelector("script")).toBeNull();
    expect(screen.getByText(/breaker_command/).textContent).toContain(HOSTILE);
  });

  it("mostra a avaliação da atividade com o resumo do modelo como texto", async () => {
    mockFetch(Response.json(timeline(assessment())));
    render(<DetailPanel selection={{ kind: "session", sessionId: "abc123" }} onClose={vi.fn()} />);

    await waitFor(() => screen.getByText("Manobra ou interrupção"));
    expect(screen.getByText(/Abriu o disjuntor 52/).textContent).toContain(HOSTILE);
    expect(document.querySelector("script")).toBeNull();
    const techniques = screen.getByRole("list", { name: "Técnicas MITRE ATT&CK for ICS" });
    expect(techniques.textContent).toContain("T0855 Mensagem de comando não autorizada");
    expect(techniques.textContent).toContain("T0999 T0999");
    expect(screen.getByText("2 sessões, Modbus/TCP, IEC 104")).toBeTruthy();
    expect(screen.getByText("Modelo qwen3.5:4b")).toBeTruthy();
  });

  it.each([
    [
      assessment({ status: "pending", source: null, intent: null, summary: null }),
      "Avaliação pendente.",
    ],
    [
      assessment({ status: "failed", source: null, intent: null, summary: null }),
      "Sem avaliação: a resposta do modelo não passou na validação.",
    ],
  ])("indica avaliação ainda não disponível", async (activity, text) => {
    mockFetch(Response.json(timeline(activity)));
    render(<DetailPanel selection={{ kind: "session", sessionId: "abc123" }} onClose={vi.fn()} />);
    await waitFor(() => screen.getByText(text));
    expect(screen.getByText("Ainda não avaliada")).toBeTruthy();
  });

  it("omite a avaliação quando a sessão ainda não foi agrupada", async () => {
    mockFetch(Response.json(timeline()));
    render(<DetailPanel selection={{ kind: "session", sessionId: "abc123" }} onClose={vi.fn()} />);
    await waitFor(() => screen.getByText("Comando crítico"));
    expect(screen.queryByText("Avaliação da atividade")).toBeNull();
  });

  it("codifica o identificador da sessão na URL", async () => {
    const fetchMock = mockFetch(new Response(null, { status: 404 }));
    render(<DetailPanel selection={{ kind: "session", sessionId: "a/../b" }} onClose={vi.fn()} />);
    await waitFor(() => screen.getByText(/Sessão ainda não gravada/));
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/sessions/a%2F..%2Fb", expect.anything());
  });

  it("mostra o resumo de um local do mapa sem chamar a API", () => {
    const fetchMock = mockFetch(Response.json({}));
    render(
      <DetailPanel
        selection={{
          kind: "location",
          location: {
            events: 1234,
            sources: 7,
            severity: "high",
            city: "Recife",
            country_code: "BR",
            last_seen: "2030-01-15T12:00:00+00:00",
          },
        }}
        onClose={vi.fn()}
      />,
    );
    expect(screen.getByText("Recife, BR")).toBeTruthy();
    expect(screen.getByText("1.234")).toBeTruthy();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("fecha com Escape e com o botão", () => {
    mockFetch(Response.json(timeline()));
    const onClose = vi.fn();
    render(<DetailPanel selection={{ kind: "session", sessionId: "abc123" }} onClose={onClose} />);
    fireEvent.keyDown(window, { key: "Escape" });
    fireEvent.click(screen.getByRole("button", { name: "Fechar" }));
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});
