import type { Project, ProjectStatus } from "@/types/project"

export function getProjectDisplayStatus(project: Project): ProjectStatus {
  if (project.latestJobStage === null) return "Queued"
  // ValidationJobService.complete_job() sets current_stage to COMPLETED
  // (not REPORT_GENERATED) before persisting it onto Project.latestJobStage
  // — see app/services/validation_job_service.py.
  if (project.latestJobStage === "completed") return "Analyzed"
  return "Analyzing"
}
