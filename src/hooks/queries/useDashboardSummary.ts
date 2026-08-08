import { useQuery } from "@tanstack/react-query"

import { queryKeys } from "@/config/queryKeys"
import { ProjectService } from "@/services/project.service"
import { ReportService } from "@/services/report.service"
import type { Severity } from "@/types/common"
import type { DashboardSummary, EngineeringSignals } from "@/types/report"

const SEVERITY_RANK: Record<Severity, number> = { critical: 0, high: 1, medium: 2, low: 3 }

const EMPTY_SIGNALS: EngineeringSignals = {
  deploymentConfidence: 0,
  validationStatus: "Not Ready",
  runtimeStability: 0,
  architectureHealth: 0,
  dependencyHealth: 0,
  securityScore: 0,
  maintainability: 0,
  resourceEfficiency: 0,
  technicalDebtScore: 0,
  criticalFindingsCount: 0,
  humanAttentionRequiredCount: 0,
}

/**
 * Aggregates the portfolio-level view the Dashboard renders. In a real
 * backend this composition likely moves server-side into a single
 * `/dashboard/summary` endpoint — this hook is the seam where that swap
 * happens without touching `Dashboard.tsx`.
 */
export function useDashboardSummary() {
  return useQuery({
    queryKey: queryKeys.dashboard.summary(),
    queryFn: async (): Promise<DashboardSummary> => {
      const [projects, readinessTrend] = await Promise.all([
        ProjectService.list(),
        ReportService.getReadinessTrend(),
      ])

      const primaryProject = projects.find((p) => p.latestReportId) ?? projects[0]
      const report = primaryProject?.latestReportId
        ? await ReportService.getByProjectId(primaryProject.id)
        : null

      const topFindings = [...(report?.recommendations ?? [])]
        .sort((a, b) => SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity])
        .slice(0, 3)

      return {
        primaryProjectId: primaryProject?.id ?? null,
        signals: report?.signals ?? EMPTY_SIGNALS,
        cloudCostRisk: report?.cloudCostRisk ?? "Low",
        cloudCostNote: "Over-provisioned sandbox containers detected in 2 of 5 projects",
        scoreDeltas: {
          securityScore: 3,
          runtimeStability: 2,
          architectureHealth: -1,
          maintainability: 5,
        },
        readinessTrend,
        systemTimeSeries: report?.runtimeAnalysis.timeSeries ?? [],
        recentProjects: projects,
        topFindings,
      }
    },
  })
}
