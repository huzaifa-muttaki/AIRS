import { NotFoundError } from "@/services/api/errors"
import { projectsStore } from "@/services/mock/projects.mock"
import { mockDelay } from "@/services/mock/utils"
import type { Project, UploadProjectInput } from "@/types/project"

/**
 * Every method here currently delegates to `services/mock/projects.mock`.
 * Swapping to the real backend means replacing each method body with an
 * `apiClient` call — the signatures below are the contract callers rely
 * on and shouldn't need to change.
 */
export const ProjectService = {
  async list(): Promise<Project[]> {
    return mockDelay(projectsStore.list())
  },

  async getById(id: string): Promise<Project> {
    const project = projectsStore.getById(id)
    if (!project) throw new NotFoundError("Project", id)
    return mockDelay(project)
  },

  async upload(input: UploadProjectInput): Promise<Project> {
    return mockDelay(projectsStore.create(input), 900)
  },
}
