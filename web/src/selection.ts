import type { SourceProperties } from "./api/types";

export type Selection =
  | { kind: "session"; sessionId: string }
  | { kind: "location"; location: Omit<SourceProperties, "max_severity"> & { severity: string } }
  | null;
