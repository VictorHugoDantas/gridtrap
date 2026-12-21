import { describe, expect, it } from "vitest";
import { liveEvent } from "../testing/fixtures";
import { parseLiveEvent } from "./liveEvent";

const encode = (overrides: Record<string, unknown> = {}) =>
  JSON.stringify({ ...liveEvent(), ...overrides });

describe("parseLiveEvent", () => {
  it("aceita a mensagem publicada pela API", () => {
    expect(parseLiveEvent(encode())).toEqual(liveEvent());
  });

  it("aceita evento sem geolocalização", () => {
    const event = parseLiveEvent(
      encode({ longitude: null, latitude: null, city: null, country_code: null }),
    );
    expect(event?.longitude).toBeNull();
  });

  it.each([
    ["JSON inválido", "{"],
    ["array", "[]"],
    ["null", "null"],
    ["binário", new ArrayBuffer(4)],
    ["mensagem gigante", encode({ city: "x".repeat(20_000) })],
    ["versão desconhecida", encode({ schema_version: 2 })],
    ["categoria desconhecida", encode({ category: "drop_table" })],
    ["severidade desconhecida", encode({ severity: "apocalyptic" })],
    ["data inválida", encode({ observed_at: "ontem" })],
    ["longitude fora da faixa", encode({ longitude: 200 })],
    ["latitude como texto", encode({ latitude: "-23.5" })],
    ["só uma coordenada", encode({ latitude: null })],
    ["ASN negativo", encode({ asn: -1 })],
    ["país com três letras", encode({ country_code: "BRA" })],
    ["sessão ausente", encode({ session_id: undefined })],
    ["função longa demais", encode({ function_name: "f".repeat(65) })],
  ])("recusa %s", (_, raw) => {
    expect(parseLiveEvent(raw)).toBeNull();
  });
});
