import type { Project, ProjectStatus } from "@/types/project"

export function getProjectDisplayStatus(project: Project): ProjectStatus {
  if (project.latestJobStage === null) return "Queued"
  if (project.latestJobStage === "report_generated") return "Analyzed"
  return "Analyzing"
}
