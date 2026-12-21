import { describe, expect, it } from "vitest";
import type { ActivityAssessment } from "./api/types";
import {
  assessmentSource,
  categoryLabel,
  describePlace,
  formatTime,
  intentLabel,
  levelLabel,
  protocolLabel,
  severityLabel,
  techniqueLabel,
} from "./labels";

describe("labels", () => {
  it("traduz categorias e severidades conhecidas e mantém as desconhecidas", () => {
    expect(categoryLabel("critical_command")).toBe("Comando crítico");
    expect(categoryLabel("nova_categoria")).toBe("nova_categoria");
    expect(severityLabel("high")).toBe("Alta");
    expect(severityLabel("toString")).toBe("toString");
  });

  it("nomeia os protocolos do sensor", () => {
    expect(protocolLabel("iec104")).toBe("IEC 104");
    expect(protocolLabel("dnp3")).toBe("DNP3");
    expect(protocolLabel("s7comm")).toBe("s7comm");
    expect(protocolLabel("constructor")).toBe("constructor");
  });

  it("descreve o local com o que estiver disponível", () => {
    expect(describePlace("Recife", "BR")).toBe("Recife, BR");
    expect(describePlace(null, "BR")).toBe("BR");
    expect(describePlace(null, null)).toBe("Sem geolocalização");
  });

  it("não quebra com data inválida", () => {
    expect(formatTime("não é data")).toBe("");
  });
});

describe("avaliação de atividade", () => {
  const base = { model: "qwen3.5:4b" } as const;

  it("descreve a fonte da avaliação", () => {
    expect(assessmentSource({ ...base, source: "rules" } as ActivityAssessment)).toBe(
      "Regras determinísticas",
    );
    expect(assessmentSource({ ...base, source: "cache" } as ActivityAssessment)).toBe(
      "Cache por assinatura de comandos",
    );
    expect(
      assessmentSource({ ...base, source: "llm", model: null } as unknown as ActivityAssessment),
    ).toBe("Modelo de linguagem");
  });

  it("não confunde chaves do protótipo com rótulos", () => {
    expect(intentLabel("toString")).toBe("toString");
    expect(techniqueLabel("constructor")).toBe("constructor");
    expect(levelLabel(null)).toBe("Não avaliada");
  });
});
