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
 * The engineering signals surfaced on the Dashboard. All nine fields are
 * always present on every report so any current or future page can read
 * any signal without a schema check — components decide which subset to
 * render, the data model doesn't gate that.
 */
export interface EngineeringSignals {
  deploymentConfidence: number
  validationStatus: ValidationVerdict
  runtimeStability: number
  architectureHealth: number
  dependencyHealth: number
  securityScore: number
  maintainability: number
  resourceEfficiency: number
  technicalDebtScore: number
  criticalFindingsCount: number
  humanAttentionRequiredCount: number
}

export interface StaticAnalysisSummary {
  filesScanned: number
  criticalFindings: number
  highFindings: number
  mediumFindings: number
  lowFindings: number
}

export interface DependencySummary {
  totalDependencies: number
  outdated: number
  vulnerable: number
  unmaintained: number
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
  staticAnalysis: StaticAnalysisSummary
  dependencies: DependencySummary
  runtimeAnalysis: RuntimeAnalysisSummary

  recommendations: Recommendation[]
  aiExplanation: string
}

/**
 * Portfolio-level aggregate for the Dashboard. In this mock it's derived
 * from the primary project's latest report; a real backend will likely
 * expose this as its own `/dashboard/summary` endpoint that aggregates
 * across all projects server-side.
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
