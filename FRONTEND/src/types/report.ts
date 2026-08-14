import type {
  Recommendation,
  RiskLevel,
  TimeSeriesPoint,
  TrendPoint,
  ValidationVerdict,
} from "@/types/common"
import type { Project } from "@/types/project"

export type { ValidationVerdict }

/**
 * The engineering signals surfaced on the Dashboard. Matches
 * `EngineeringSignalsOut` (`app/schemas/report.py`) exactly: 9 of the 11
 * fields are `null` whenever the stage that would produce them never
 * ran (e.g. a GitHub-source job with nothing to scan) — an honest gap,
 * never a fabricated 0. Only the two counts are always non-null.
 */
export interface EngineeringSignals {
  deploymentConfidence: number | null
  validationStatus: ValidationVerdict | null
  runtimeStability: number | null
  architectureHealth: number | null
  dependencyHealth: number | null
  securityScore: number | null
  maintainability: number | null
  resourceEfficiency: number | null
  technicalDebtScore: number | null
  criticalFindingsCount: number
  humanAttentionRequiredCount: number
}

/** "no_coverage" means the stage ran but had nothing usable to analyze
 * (e.g. an unsupported tech stack, or every tool failed) — distinct
 * from a real "measured" scan. See app/analysis/signals/aggregator.py's
 * static_coverage_status(). */
export type CoverageStatus = "measured" | "no_coverage"

export interface StaticAnalysisSummary {
  filesScanned: number
  criticalFindings: number
  highFindings: number
  mediumFindings: number
  lowFindings: number
  coverage: CoverageStatus
}

export interface DependencySummary {
  totalDependencies: number
  outdated: number
  vulnerable: number
  unmaintained: number
  coverage: CoverageStatus
}

export interface RuntimeAnalysisSummary {
  cpuUsagePercent: number
  memoryUsagePercent: number
  p95ResponseTimeMs: number
  apiSuccessRatePercent: number
  errorRatePercent: number
  timeSeries: TimeSeriesPoint[]
}

export interface ValidationReport {
  id: string
  projectId: string
  jobId: string
  generatedAt: string
  linesAnalyzed: number
  cloudCostRisk: RiskLevel
  scoreDeltaSinceLastRun: number

  signals: EngineeringSignals
  staticAnalysis: StaticAnalysisSummary | null
  dependencies: DependencySummary | null
  runtimeAnalysis: RuntimeAnalysisSummary | null

  recommendations: Recommendation[]
  aiExplanation: string | null
}

/**
 * Portfolio-level aggregate for the Dashboard — matches
 * `DashboardSummaryOut` (`app/schemas/report.py`), served by a single
 * `GET /dashboard/summary` call. `readinessTrend`/`systemTimeSeries`
 * are honestly empty arrays today — no phase computes historical trend
 * data yet, never fabricated.
 */
export interface DashboardSummary {
  primaryProjectId: string | null
  signals: EngineeringSignals
  cloudCostRisk: RiskLevel
  cloudCostNote: string
  scoreDeltas: Partial<Record<keyof EngineeringSignals, number>>
  readinessTrend: TrendPoint[]
  systemTimeSeries: TimeSeriesPoint[]
  recentProjects: Project[]
  topFindings: Recommendation[]
}

export interface ValidationHistoryEntry {
  id: string
  projectId: string
  projectName: string
  reportId: string | null
  date: string
  deploymentConfidence: number
  validationStatus: ValidationVerdict
  cloudCostRisk: RiskLevel
  engineVersion: string
}
