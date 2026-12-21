import { CATEGORIES, SEVERITIES, type LiveEvent } from "../api/types";

const MAX_MESSAGE_LENGTH = 16_384;
const CATEGORY_SET: ReadonlySet<string> = new Set(CATEGORIES);
const SEVERITY_SET: ReadonlySet<string> = new Set(SEVERITIES);

type Fields = Record<string, unknown>;

function isText(value: unknown, maxLength: number): value is string {
  return typeof value === "string" && value.length <= maxLength;
}

function isOptionalText(value: unknown, maxLength: number): value is string | null {
  return value === null || isText(value, maxLength);
}

function isCoordinate(value: unknown, bound: number): value is number | null {
  return value === null || (typeof value === "number" && Math.abs(value) <= bound);
}

/**
 * Valida a mensagem do feed antes de ela entrar no buffer. A API já filtra, mas o front não
 * confia no transporte: um proxy mal configurado ou uma versão diferente da API não pode
 * derrubar o mapa com um campo inesperado.
 */
export function parseLiveEvent(raw: unknown): LiveEvent | null {
  if (typeof raw !== "string" || raw.length > MAX_MESSAGE_LENGTH) {
    return null;
  }
  let data: unknown;
  try {
    data = JSON.parse(raw);
  } catch {
    return null;
  }
  if (typeof data !== "object" || data === null || Array.isArray(data)) {
    return null;
  }
  const f = data as Fields;
  const { longitude, latitude } = f;
  const valid =
    f.schema_version === 1 &&
    isText(f.id, 64) &&
    isText(f.observed_at, 64) &&
    !Number.isNaN(Date.parse(f.observed_at)) &&
    isText(f.sensor_id, 64) &&
    isText(f.protocol, 16) &&
    isText(f.session_id, 64) &&
    isText(f.event_type, 32) &&
    typeof f.category === "string" &&
    CATEGORY_SET.has(f.category) &&
    typeof f.severity === "string" &&
    SEVERITY_SET.has(f.severity) &&
    isText(f.src_network, 64) &&
    isOptionalText(f.country_code, 2) &&
    isOptionalText(f.city, 128) &&
    (f.asn === null || (Number.isInteger(f.asn) && (f.asn as number) >= 0)) &&
    isOptionalText(f.as_org, 256) &&
    isCoordinate(longitude, 180) &&
    isCoordinate(latitude, 90) &&
    (longitude === null) === (latitude === null) &&
    isOptionalText(f.function_name, 64);
  return valid ? (data as LiveEvent) : null;
}
