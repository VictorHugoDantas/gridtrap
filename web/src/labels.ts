import type { ActivityAssessment, Category, Intent, Level, Severity } from "./api/types";

export const CATEGORY_LABELS: Record<Category, string> = {
  connection: "Conexão",
  fingerprint: "Identificação do equipamento",
  read: "Leitura",
  write: "Escrita",
  critical_command: "Comando crítico",
  invalid_function: "Função inválida",
  malformed: "Quadro malformado",
  rate_limited: "Limite de taxa",
};

export const SEVERITY_LABELS: Record<Severity, string> = {
  info: "Informativo",
  low: "Baixa",
  medium: "Média",
  high: "Alta",
  critical: "Crítica",
};

export const INTENT_LABELS: Record<Intent, string> = {
  port_scan: "Varredura de portas",
  non_ics_probe: "Varredura não industrial",
  identification: "Identificação",
  enumeration: "Mapeamento de pontos",
  manipulation: "Alteração de ajustes",
  disruption: "Manobra ou interrupção",
  tool_testing: "Ferramenta de varredura",
  unknown: "Indefinida",
};

const LEVEL_LABELS: Record<Level, string> = { low: "Baixa", medium: "Média", high: "Alta" };

// MITRE ATT&CK for ICS.
const TECHNIQUE_LABELS: Record<string, string> = {
  T0846: "Descoberta de sistema remoto",
  T0888: "Descoberta de informações do sistema remoto",
  T0861: "Identificação de pontos e tags",
  T0801: "Monitoração do estado do processo",
  T0855: "Mensagem de comando não autorizada",
  T0836: "Modificação de parâmetro",
  T0831: "Manipulação do controle",
  T0816: "Reinício ou desligamento do dispositivo",
  T0806: "Força bruta de E/S",
  T0814: "Negação de serviço",
};

const PROTOCOL_LABELS: Record<string, string> = {
  modbus: "Modbus/TCP",
  iec104: "IEC 104",
  dnp3: "DNP3",
};

export function protocolLabel(value: string): string {
  return Object.hasOwn(PROTOCOL_LABELS, value) ? (PROTOCOL_LABELS[value] ?? value) : value;
}

export function intentLabel(value: string): string {
  return Object.hasOwn(INTENT_LABELS, value) ? INTENT_LABELS[value as Intent] : value;
}

export function levelLabel(value: Level | null): string {
  return value === null ? "Não avaliada" : LEVEL_LABELS[value];
}

export function techniqueLabel(value: string): string {
  return Object.hasOwn(TECHNIQUE_LABELS, value) ? (TECHNIQUE_LABELS[value] ?? value) : value;
}

export function assessmentSource(activity: ActivityAssessment): string {
  switch (activity.source) {
    case "rules":
      return "Regras determinísticas";
    case "cache":
      return "Cache por assinatura de comandos";
    case "llm":
      return activity.model === null ? "Modelo de linguagem" : `Modelo ${activity.model}`;
    default:
      return "Ainda não avaliada";
  }
}

export function categoryLabel(value: string): string {
  return Object.hasOwn(CATEGORY_LABELS, value) ? CATEGORY_LABELS[value as Category] : value;
}

export function severityLabel(value: string): string {
  return Object.hasOwn(SEVERITY_LABELS, value) ? SEVERITY_LABELS[value as Severity] : value;
}

const timeFormat = new Intl.DateTimeFormat("pt-BR", { timeStyle: "medium" });
const dateTimeFormat = new Intl.DateTimeFormat("pt-BR", {
  dateStyle: "short",
  timeStyle: "medium",
});
const numberFormat = new Intl.NumberFormat("pt-BR");

export function formatTime(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "" : timeFormat.format(date);
}

export function formatDateTime(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "" : dateTimeFormat.format(date);
}

export function formatCount(value: number): string {
  return numberFormat.format(value);
}

export function describePlace(city: string | null, countryCode: string | null): string {
  if (city !== null && countryCode !== null) {
    return `${city}, ${countryCode}`;
  }
  return city ?? countryCode ?? "Sem geolocalização";
}
