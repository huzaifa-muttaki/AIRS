import { apiClient } from "@/services/api/client"
import type { Project, UploadProjectInput } from "@/types/project"

export const ProjectService = {
  async list(): Promise<Project[]> {
    return apiClient.get<Project[]>("/projects")
  },

  async getById(id: string): Promise<Project> {
    return apiClient.get<Project>(`/projects/${id}`)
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
