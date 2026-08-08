import { NotFoundError } from "@/services/api/errors"
import { validationJobsStore } from "@/services/mock/validationJobs.mock"
import { mockDelay } from "@/services/mock/utils"
import type { Project } from "@/types/project"
import type { ValidationJob } from "@/types/validation"

export const AnalysisService = {
  async start(project: Project): Promise<ValidationJob> {
    const job = validationJobsStore.start(project.id, project.name)
    return mockDelay(job, 600)
  },

  async getJob(jobId: string): Promise<ValidationJob> {
    const job = validationJobsStore.getById(jobId)
    if (!job) throw new NotFoundError("ValidationJob", jobId)
    // Kept short: this is polled every few seconds while a job is running.
    return mockDelay(job, 150)
  },
}
