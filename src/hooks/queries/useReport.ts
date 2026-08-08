import { useQuery } from "@tanstack/react-query"

import { queryKeys } from "@/config/queryKeys"
import { ReportService } from "@/services/report.service"

export function useReport(reportId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.reports.detail(reportId ?? ""),
    queryFn: () => ReportService.getById(reportId as string),
    enabled: Boolean(reportId),
  })
}

export function useReportByProject(projectId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.reports.byProject(projectId ?? ""),
    queryFn: () => ReportService.getByProjectId(projectId as string),
    enabled: Boolean(projectId),
  })
}
