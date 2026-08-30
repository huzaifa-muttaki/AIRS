import { apiClient } from "@/services/api/client"
import type { Project } from "@/types/project"
import type { ValidationJob } from "@/types/validation"

export const AnalysisService = {
  async start(project: Project): Promise<ValidationJob> {
    return apiClient.post<ValidationJob>(`/projects/${project.id}/validation`)
  },

  async getJob(jobId: string): Promise<ValidationJob> {
    return apiClient.get<ValidationJob>(`/validation/${jobId}`)
  },

  async cancel(jobId: string): Promise<ValidationJob> {
    return apiClient.post<ValidationJob>(`/validation/${jobId}/cancel`)
  },
}
