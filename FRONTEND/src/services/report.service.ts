import { apiClient } from "@/services/api/client"
import type { ValidationHistoryEntry, ValidationReport } from "@/types/report"

export const ReportService = {
  async getById(id: string): Promise<ValidationReport> {
    return apiClient.get<ValidationReport>(`/reports/${id}`)
  },

  async getByProjectId(projectId: string): Promise<ValidationReport> {
    return apiClient.get<ValidationReport>(`/projects/${projectId}/reports/latest`)
  },

  async listHistory(): Promise<ValidationHistoryEntry[]> {
    return apiClient.get<ValidationHistoryEntry[]>("/validation")
  },
}
