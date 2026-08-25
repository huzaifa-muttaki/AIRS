import { ApiError } from "@/services/api/errors"
import { apiClient } from "@/services/api/client"
import type { Project, UploadProjectInput } from "@/types/project"
import type { ProjectProfile } from "@/types/projectProfile"

export const ProjectService = {
  async list(): Promise<Project[]> {
    return apiClient.get<Project[]>("/projects")
  },

  async getById(id: string): Promise<Project> {
    return apiClient.get<Project>(`/projects/${id}`)
  },

  /** `null` means detection hasn't produced a profile yet (it runs
   * async right after upload) — a normal, expected state, not an error. */
  async getProfile(id: string): Promise<ProjectProfile | null> {
    try {
      return await apiClient.get<ProjectProfile>(`/projects/${id}/profile`)
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) return null
      throw err
    }
  },

  async upload(input: UploadProjectInput): Promise<Project> {
    const formData = new FormData()
    formData.append("name", input.name)
    formData.append("source", input.source)
    // Wire field name is "sourceRef" — app/api/projects.py's `source_ref`
    // Form param declares `alias="sourceRef"`.
    formData.append("sourceRef", input.sourceRef)
    if (input.source === "zip" && input.file) {
      formData.append("file", input.file)
    }
    return apiClient.post<Project>("/projects", formData)
  },
}
