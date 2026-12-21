// Espelho de api/src/gridtrap_api/schemas.py. Os nomes seguem o JSON da API.

export const SEVERITIES = ["info", "low", "medium", "high", "critical"] as const;
export type Severity = (typeof SEVERITIES)[number];

export const CATEGORIES = [
  "connection",
  "fingerprint",
  "read",
  "write",
  "critical_command",
  "invalid_function",
  "malformed",
  "rate_limited",
] as const;
export type Category = (typeof CATEGORIES)[number];

export interface LiveEvent {
  schema_version: 1;
  id: string;
  observed_at: string;
  sensor_id: string;
  protocol: string;
  session_id: string;
  event_type: string;
  category: Category;
  severity: Severity;
  src_network: string;
  country_code: string | null;
  city: string | null;
  asn: number | null;
  as_org: string | null;
  longitude: number | null;
  latitude: number | null;
  function_name: string | null;
}

export interface SourceProperties {
  events: number;
  sources: number;
  country_code: string | null;
  city: string | null;
  max_severity: Severity;
  last_seen: string;
}

export interface SourceFeature {
  type: "Feature";
  geometry: { type: "Point"; coordinates: [number, number] };
  properties: SourceProperties;
}

export interface SourceFeatureCollection {
  type: "FeatureCollection";
  features: SourceFeature[];
}

export const INTENTS = [
  "port_scan",
  "non_ics_probe",
  "identification",
  "enumeration",
  "manipulation",
  "disruption",
  "tool_testing",
  "unknown",
] as const;
export type Intent = (typeof INTENTS)[number];
export type Level = "low" | "medium" | "high";

export interface CountBucket {
  key: string;
  events: number;
}

export interface AsnBucket {
  asn: number;
  as_org: string | null;
  events: number;
}

export interface ActivityBucket {
  key: string;
  activities: number;
}

export interface StatsSummary {
  since: string;
  until: string;
  events: number;
  sources: number;
  sessions: number;
  by_category: CountBucket[];
  by_severity: CountBucket[];
  by_protocol: CountBucket[];
  by_intent: ActivityBucket[];
  top_countries: CountBucket[];
  top_asns: AsnBucket[];
}

export interface SessionEvent {
  id: number;
  observed_at: string;
  event_type: string;
  category: Category;
  severity: Severity;
  details: Record<string, unknown>;
}

// `summary` pode ter sido escrito pelo modelo a partir de dados do atacante: só texto.
export interface ActivityAssessment {
  status: "pending" | "classified" | "failed";
  source: "rules" | "cache" | "llm" | null;
  intent: Intent | null;
  sophistication: Level | null;
  confidence: Level | null;
  techniques: string[];
  summary: string | null;
  model: string | null;
  sessions: number;
  requests: number;
  protocols: string[];
  max_severity: Severity;
  first_seen: string;
  last_seen: string;
  classified_at: string | null;
}

export interface SessionTimeline {
  session_id: string;
  sensor_id: string;
  protocol: string;
  src_network: string;
  country_code: string | null;
  asn: number | null;
  as_org: string | null;
  first_seen: string;
  last_seen: string;
  events: SessionEvent[];
  truncated: boolean;
  activity: ActivityAssessment | null;
}
