import type { LiveEvent, SourceFeature } from "../api/types";

export function liveEvent(overrides: Partial<LiveEvent> = {}): LiveEvent {
  return {
    schema_version: 1,
    id: "1796760054373-3",
    observed_at: "2030-01-15T12:00:00+00:00",
    sensor_id: "sensor-local",
    protocol: "modbus",
    session_id: "eaa2b9126ee743c6",
    event_type: "request",
    category: "critical_command",
    severity: "critical",
    src_network: "81.10.20.0/24",
    country_code: "BR",
    city: "São Paulo",
    asn: 64500,
    as_org: "Exemplo Telecom",
    longitude: -46.6361,
    latitude: -23.5475,
    function_name: "write_single_coil",
    ...overrides,
  };
}

export function sourceFeature(lon: number, lat: number, events: number): SourceFeature {
  return {
    type: "Feature",
    geometry: { type: "Point", coordinates: [lon, lat] },
    properties: {
      events,
      sources: 1,
      country_code: "BR",
      city: "São Paulo",
      max_severity: "high",
      last_seen: "2030-01-15T12:00:00+00:00",
    },
  };
}

/** WebSocket controlado pelo teste: o teste decide quando abre, chega mensagem e fecha. */
export class FakeSocket {
  static instances: FakeSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((message: { data: unknown }) => void) | null = null;
  onclose: ((close: { code: number }) => void) | null = null;
  onerror: (() => void) | null = null;
  closedWith: number | null = null;

  constructor(readonly url: string) {
    FakeSocket.instances.push(this);
  }

  static latest(): FakeSocket {
    const socket = FakeSocket.instances.at(-1);
    if (socket === undefined) {
      throw new Error("nenhum socket criado");
    }
    return socket;
  }

  close(code = 1000): void {
    this.closedWith = code;
  }

  serverOpen(): void {
    this.onopen?.();
  }

  serverSend(data: unknown): void {
    this.onmessage?.({ data });
  }

  serverClose(code: number): void {
    this.onclose?.({ code });
  }
}
