import { NotFoundError } from "@/services/api/errors"
import { historyStore } from "@/services/mock/history.mock"
import { portfolioReadinessTrend, reportsStore } from "@/services/mock/reports.mock"
import { mockDelay } from "@/services/mock/utils"
import type { TrendPoint } from "@/types/common"
import type { ValidationHistoryEntry, ValidationReport } from "@/types/report"

export const ReportService = {
  async getById(id: string): Promise<ValidationReport> {
    const report = reportsStore.getById(id)
    if (!report) throw new NotFoundError("ValidationReport", id)
    return mockDelay(report)
  },

  async getByProjectId(projectId: string): Promise<ValidationReport> {
    const report = reportsStore.getByProjectId(projectId)
    if (!report) throw new NotFoundError("ValidationReport for project", projectId)
    return mockDelay(report)
  },

  async listHistory(): Promise<ValidationHistoryEntry[]> {
    return mockDelay(historyStore.list())
  },

  async getReadinessTrend(): Promise<TrendPoint[]> {
    return mockDelay(portfolioReadinessTrend)
  },
}
