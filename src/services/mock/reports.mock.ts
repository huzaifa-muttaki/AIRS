import type { TimeSeriesPoint, TrendPoint } from "@/types/common"
import type { ValidationReport } from "@/types/report"

export const portfolioReadinessTrend: TrendPoint[] = [
  { date: "Feb", readiness: 61, security: 68, stability: 58 },
  { date: "Mar", readiness: 66, security: 71, stability: 63 },
  { date: "Apr", readiness: 70, security: 75, stability: 68 },
  { date: "May", readiness: 74, security: 79, stability: 72 },
  { date: "Jun", readiness: 79, security: 85, stability: 76 },
  { date: "Jul", readiness: 84, security: 90, stability: 81 },
]

const inventoryApiTimeSeries: TimeSeriesPoint[] = [
  { time: "00:00", cpu: 22, memory: 41, responseTime: 118, requests: 320 },
  { time: "02:00", cpu: 18, memory: 39, responseTime: 109, requests: 210 },
  { time: "04:00", cpu: 16, memory: 38, responseTime: 104, requests: 180 },
  { time: "06:00", cpu: 24, memory: 42, responseTime: 121, requests: 340 },
  { time: "08:00", cpu: 39, memory: 51, responseTime: 138, requests: 690 },
  { time: "10:00", cpu: 52, memory: 58, responseTime: 152, requests: 980 },
  { time: "12:00", cpu: 61, memory: 64, responseTime: 167, requests: 1240 },
  { time: "14:00", cpu: 58, memory: 62, responseTime: 159, requests: 1180 },
  { time: "16:00", cpu: 64, memory: 67, responseTime: 174, requests: 1310 },
  { time: "18:00", cpu: 49, memory: 55, responseTime: 143, requests: 890 },
  { time: "20:00", cpu: 37, memory: 48, responseTime: 129, requests: 610 },
  { time: "22:00", cpu: 28, memory: 44, responseTime: 122, requests: 410 },
]

const reports: Record<string, ValidationReport> = {
  "report-inventory-api-1": {
    id: "report-inventory-api-1",
    projectId: "proj-inventory-api",
    jobId: "job-inventory-api-1",
    generatedAt: "2026-07-24T14:32:00Z",
    linesAnalyzed: 12480,
    cloudCostRisk: "Medium",
    scoreDeltaSinceLastRun: 6,
    signals: {
      deploymentConfidence: 84,
      validationStatus: "Ready for Staging",
      runtimeStability: 81,
      architectureHealth: 78,
      dependencyHealth: 86,
      securityScore: 90,
      maintainability: 87,
      resourceEfficiency: 80,
      technicalDebtScore: 74,
      criticalFindingsCount: 1,
      humanAttentionRequiredCount: 3,
    },
    staticAnalysis: {
      filesScanned: 212,
      criticalFindings: 1,
      highFindings: 2,
      mediumFindings: 11,
      lowFindings: 19,
    },
    dependencies: {
      totalDependencies: 47,
      outdated: 6,
      vulnerable: 1,
      unmaintained: 2,
    },
    runtimeAnalysis: {
      cpuUsagePercent: 58,
      memoryUsagePercent: 64,
      p95ResponseTimeMs: 142,
      apiSuccessRatePercent: 99.4,
      errorRatePercent: 0.6,
      timeSeries: inventoryApiTimeSeries,
    },
    recommendations: [
      {
        id: "rec-1",
        title: "Reduce API response latency",
        description:
          "The /orders/search endpoint averages 340ms under load, driven by an unindexed filter on order_status. Add a composite index and enable query result caching.",
        severity: "high",
        category: "Runtime Stability",
        effort: "Small",
      },
      {
        id: "rec-2",
        title: "Improve database indexing",
        description:
          "12 frequently-run queries were flagged performing full table scans on tables exceeding 500K rows. Missing indexes account for an estimated 38% of total query time.",
        severity: "high",
        category: "Architecture Health",
        effort: "Medium",
      },
      {
        id: "rec-3",
        title: "Refactor authentication module",
        description:
          "JWT validation logic is duplicated across 6 route handlers with inconsistent expiry checks. Consolidate into shared middleware to close a session-fixation edge case.",
        severity: "critical",
        category: "Security",
        effort: "Medium",
      },
      {
        id: "rec-4",
        title: "Improve exception handling",
        description:
          "23% of sandboxed test runs surfaced unhandled exceptions in background workers, causing silent job failures. Wrap task execution with structured error boundaries and retries.",
        severity: "medium",
        category: "Maintainability",
        effort: "Small",
      },
      {
        id: "rec-5",
        title: "Right-size container memory limits",
        description:
          "Sandbox profiling shows containers provisioned at 4GB peaking at 1.6GB usage. Reducing limits to 2GB would cut projected cloud spend by roughly 19% with no latency impact.",
        severity: "low",
        category: "Resource Efficiency",
        effort: "Small",
      },
    ],
    aiExplanation:
      "This build shows strong security posture, with all critical injection and secrets checks passing cleanly during static analysis. Runtime profiling under simulated load (1,200 req/s sustained) revealed a latency ceiling driven by the /orders/search endpoint, where a missing composite index causes a full table scan once the orders table exceeds roughly 400K rows. Architecture scoring was pulled down by tight coupling between the billing and notification modules, which limits independent scaling. Addressing the two high-severity recommendations below would move this project from Ready for Staging to Production Ready.",
  },

  "report-student-erp-1": {
    id: "report-student-erp-1",
    projectId: "proj-student-erp",
    jobId: "job-student-erp-1",
    generatedAt: "2026-07-23T09:10:00Z",
    linesAnalyzed: 34210,
    cloudCostRisk: "Low",
    scoreDeltaSinceLastRun: 9,
    signals: {
      deploymentConfidence: 78,
      validationStatus: "Needs Improvement",
      runtimeStability: 76,
      architectureHealth: 71,
      dependencyHealth: 68,
      securityScore: 74,
      maintainability: 82,
      resourceEfficiency: 79,
      technicalDebtScore: 65,
      criticalFindingsCount: 2,
      humanAttentionRequiredCount: 5,
    },
    staticAnalysis: {
      filesScanned: 486,
      criticalFindings: 2,
      highFindings: 5,
      mediumFindings: 18,
      lowFindings: 27,
    },
    dependencies: {
      totalDependencies: 63,
      outdated: 14,
      vulnerable: 3,
      unmaintained: 4,
    },
    runtimeAnalysis: {
      cpuUsagePercent: 61,
      memoryUsagePercent: 69,
      p95ResponseTimeMs: 188,
      apiSuccessRatePercent: 98.1,
      errorRatePercent: 1.9,
      timeSeries: inventoryApiTimeSeries.map((p) => ({
        ...p,
        cpu: Math.min(100, p.cpu + 6),
        memory: Math.min(100, p.memory + 8),
        responseTime: p.responseTime + 32,
      })),
    },
    recommendations: [
      {
        id: "rec-erp-1",
        title: "Rotate hardcoded database credentials",
        description:
          "Static analysis found database credentials committed in a settings module read at import time. Move to environment-based secrets before staging deployment.",
        severity: "critical",
        category: "Security",
        effort: "Small",
      },
      {
        id: "rec-erp-2",
        title: "Break up the enrollment monolith module",
        description:
          "The enrollment module spans 4,100 lines with 30+ responsibilities, making isolated testing and independent scaling difficult.",
        severity: "high",
        category: "Architecture Health",
        effort: "Large",
      },
    ],
    aiExplanation:
      "Static analysis flagged two critical findings, most notably hardcoded database credentials in a settings module — this alone caps the deployment confidence score regardless of other signals. Runtime profiling was otherwise stable under moderate load, though response times degrade past 800 concurrent sessions during enrollment windows. Architecture health is held back by a large, low-cohesion enrollment module that several other findings trace back to.",
  },

  "report-ecommerce-1": {
    id: "report-ecommerce-1",
    projectId: "proj-ecommerce",
    jobId: "job-ecommerce-1",
    generatedAt: "2026-07-22T18:45:00Z",
    linesAnalyzed: 58620,
    cloudCostRisk: "Medium",
    scoreDeltaSinceLastRun: 6,
    signals: {
      deploymentConfidence: 91,
      validationStatus: "Production Ready",
      runtimeStability: 92,
      architectureHealth: 89,
      dependencyHealth: 94,
      securityScore: 93,
      maintainability: 88,
      resourceEfficiency: 90,
      technicalDebtScore: 88,
      criticalFindingsCount: 0,
      humanAttentionRequiredCount: 1,
    },
    staticAnalysis: {
      filesScanned: 918,
      criticalFindings: 0,
      highFindings: 1,
      mediumFindings: 6,
      lowFindings: 14,
    },
    dependencies: {
      totalDependencies: 89,
      outdated: 5,
      vulnerable: 0,
      unmaintained: 1,
    },
    runtimeAnalysis: {
      cpuUsagePercent: 47,
      memoryUsagePercent: 53,
      p95ResponseTimeMs: 98,
      apiSuccessRatePercent: 99.8,
      errorRatePercent: 0.2,
      timeSeries: inventoryApiTimeSeries.map((p) => ({
        ...p,
        cpu: Math.max(10, p.cpu - 10),
        memory: Math.max(15, p.memory - 8),
        responseTime: Math.max(60, p.responseTime - 40),
      })),
    },
    recommendations: [
      {
        id: "rec-ec-1",
        title: "Archive unused feature-flag branches",
        description:
          "9 feature flags tied to shipped experiments remain in the codebase, adding avoidable branching complexity to the checkout flow.",
        severity: "low",
        category: "Maintainability",
        effort: "Small",
      },
    ],
    aiExplanation:
      "This build clears all thresholds for production deployment. Security and dependency checks passed with no critical or vulnerable packages, and sandbox load testing sustained 1,200 req/s with sub-100ms p95 latency. The single open recommendation is stylistic cleanup rather than a deployment blocker.",
  },
}

export const reportsStore = {
  getById(id: string): ValidationReport | undefined {
    return reports[id]
  },

  getByProjectId(projectId: string): ValidationReport | undefined {
    return Object.values(reports).find((r) => r.projectId === projectId)
  },

  save(report: ValidationReport): void {
    reports[report.id] = report
  },

  list(): ValidationReport[] {
    return Object.values(reports)
  },
}
