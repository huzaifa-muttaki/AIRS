import { ApiError } from "@/services/api/errors"
import { apiClient } from "@/services/api/client"
import type { ValidationMatrix } from "@/types/deploymentValidation"

export const DeploymentValidationService = {
  /** `null` means deployment validation hasn't produced a matrix yet
   * (it's dispatched async right after report generation) — a normal,
   * expected state, not an error. */
  async getByJobId(jobId: string): Promise<ValidationMatrix | null> {
    try {
      return await apiClient.get<ValidationMatrix>(`/validation/${jobId}/deployment-readiness`)
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) return null
      throw err
    }
  },

  async getLatestForProject(projectId: string): Promise<ValidationMatrix | null> {
    try {
      return await apiClient.get<ValidationMatrix>(`/projects/${projectId}/deployment-readiness/latest`)
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) return null
      throw err
    }
  },
}
