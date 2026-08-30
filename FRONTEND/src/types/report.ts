import type {
  Recommendation,
  RiskLevel,
  TimeSeriesPoint,
  TrendPoint,
  ValidationVerdict,
} from "@/types/common"
import type { DeploymentReadinessVerdict } from "@/types/deploymentValidation"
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

/** Per-language static-analysis evidence state. Mirrors
 * app/analysis/static/outcomes.py::StaticAnalysisOutcome. */
export type StaticAnalysisOutcome =
  | "analyzed"
  | "partial"
  | "not_applicable"
  | "insufficient_evidence"
  | "unsupported"

export type StaticCoverageStatus = "measured" | "partial" | "no_coverage" | "unsupported"

export interface StaticAnalysisTool {
  name: string
  status: "ok" | "error" | "unavailable" | "not_applicable" | string
  configLabel: string | null
  findingCount: number
  error: string | null
}

export interface StaticAnalysisLanguage {
  language: string | null
  outcome: StaticAnalysisOutcome
  coverage: StaticCoverageStatus
  filesAnalyzed: number
  linesAnalyzed: number
  tools: StaticAnalysisTool[]
}

export interface StaticAnalysisSummary {
  filesScanned: number
  criticalFindings: number
  highFindings: number
  mediumFindings: number
  lowFindings: number
  coverage: StaticCoverageStatus
  languages: StaticAnalysisLanguage[]
}

/** Per-ecosystem dependency evidence state. Mirrors
 * app/analysis/dependencies/base.py::DependencyAnalysisOutcome. */
export type DependencyOutcome =
  | "analyzed"
  | "no_dependencies"
  | "not_detected"
  | "unavailable"
  | "error"
  | "insufficient_evidence"

export interface DependencyEcosystem {
  ecosystem: string | null
  outcome: DependencyOutcome
  scanner: string
  scannerStatus: string
  sourceFile: string | null
  lockfileUsed: boolean
  packageCount: number
  vulnerable: number
  severityCounts: Record<string, number>
  detail: string
  componentRole?: string | null
  componentLanguage?: string | null
}

export interface DependencySummary {
  totalDependencies: number
  outdated: number
  vulnerable: number
  unmaintained: number
  coverage: CoverageStatus
  /** One entry per detected manifest/ecosystem. Empty for a legacy
   * report predating per-ecosystem dependency evidence. */
  ecosystems: DependencyEcosystem[]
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
 * `GET /dashboard/summary` call. `readinessTrend` is populated from the
 * primary project's real report history; `systemTimeSeries` from its
 * most recent load test — both are empty (and the charts hidden) when
 * there's nothing real to show, never fabricated.
 */
export interface DashboardSummary {
  primaryProjectId: string | null
  /** Evidence-based verdict for the primary project's latest run. */
  primaryProjectVerdict: DeploymentReadinessVerdict | null
  primaryProjectVerdictReason: string | null
  signals: EngineeringSignals
  cloudCostRisk: RiskLevel
  cloudCostNote: string
  scoreDeltas: Partial<Record<keyof EngineeringSignals, number>>
  readinessTrend: TrendPoint[]
  systemTimeSeries: TimeSeriesPoint[]
  recentProjects: Project[]
  topFindings: Recommendation[]
}

export type HistoryJobStatus = "running" | "completed" | "failed" | "cancelled"

export interface ValidationHistoryEntry {
  id: string
  projectId: string
  projectName: string
  reportId: string | null
  date: string
  /** The evidence-based Deployment Validation verdict — the headline.
   * null when no matrix was produced for this run. */
  deploymentVerdict: DeploymentReadinessVerdict | null
  /** Null when the run produced no numeric score (Insufficient Evidence,
   * failed before scoring, or still running) — never coerced to 0. */
  deploymentConfidence: number | null
  validationStatus: ValidationVerdict | null
  jobStatus: HistoryJobStatus
  cloudCostRisk: RiskLevel
  engineVersion: string
}
