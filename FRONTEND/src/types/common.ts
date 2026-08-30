export type RiskLevel = "Low" | "Medium" | "High" | "Critical"

export type Severity = "critical" | "high" | "medium" | "low"

export type Effort = "Small" | "Medium" | "Large"

/**
 * Lives here (not in report.ts) so `Project` can denormalize its latest
 * verdict for list views without creating a project<->report import
 * cycle. "Insufficient Evidence" means a report exists but too little
 * real evidence was gathered to judge it at all — distinct from `null`
 * ("no report yet"). See apply_gates()'s minimum-coverage gate in
 * app/analysis/signals/aggregator.py.
 */
export type ValidationVerdict =
  | "Production Ready"
  | "Ready for Staging"
  | "Needs Improvement"
  | "Not Ready"
  | "Insufficient Evidence"

/**
 * Every service method resolves to the payload directly (never the
 * envelope) — this type documents the wire shape a real FastAPI backend
 * will use once `services/api/client.ts` replaces the mock layer.
 */
export interface ApiEnvelope<T> {
  data: T
  meta?: Record<string, unknown>
}

export interface PaginatedResult<T> {
  items: T[]
  total: number
}

export interface Recommendation {
  id: string
  title: string
  description: string
  severity: Severity
  category: string
  effort: Effort
  /** Evidence linkage — null when the finding isn't tied to a file. */
  source?: string | null
  ruleId?: string | null
  filePath?: string | null
  lineNumber?: number | null
  columnNumber?: number | null
  referenceUrl?: string | null
  /** The analyzer's own severity label, verbatim (CVSS vector, "MODERATE", …). */
  rawSeverity?: string | null
}

export interface TimeSeriesPoint {
  time: string
  cpu: number
  memory: number
  responseTime: number
  requests: number
}

export interface TrendPoint {
  date: string
  readiness: number
  security: number
  stability: number
}
