import { useNavigate } from "react-router-dom"
import { ChevronRight, GitBranch } from "lucide-react"

import { StatusBadge } from "@/components/shared/StatusBadge"
import { cn, formatRelativeDate } from "@/lib/utils"
import { getProjectDisplayStatus } from "@/lib/project"
import type { Project } from "@/types"

const READINESS_TONE = (value: number) =>
  value >= 85 ? "text-success" : value >= 70 ? "text-primary" : "text-warning"

export function ProjectTable({ projects }: { projects: Project[] }) {
  const navigate = useNavigate()

  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[720px] border-collapse text-sm">
        <thead>
          <tr className="border-b border-border text-left text-xs text-muted-foreground">
            <th className="px-5 py-3 font-medium">Project</th>
            <th className="px-5 py-3 font-medium">Status</th>
            <th className="px-5 py-3 font-medium">Readiness</th>
            <th className="px-5 py-3 font-medium">Last Analysis</th>
            <th className="px-5 py-3 font-medium"></th>
          </tr>
        </thead>
        <tbody>
          {projects.map((project) => {
            const status = getProjectDisplayStatus(project)
            return (
              <tr
                key={project.id}
                onClick={() => navigate(`/report?project=${project.id}`)}
                className="cursor-pointer border-b border-border/60 transition-colors last:border-b-0 hover:bg-secondary/30"
              >
                <td className="px-5 py-3.5">
                  <div className="flex items-center gap-3">
                    <div className="flex size-8 items-center justify-center rounded-md bg-secondary/70 text-muted-foreground">
                      <GitBranch className="size-3.5" />
                    </div>
                    <div className="flex flex-col">
                      <span className="font-medium text-foreground">{project.name}</span>
                      <span className="text-xs text-muted-foreground">
                        {project.techStack.slice(0, 3).join(" · ")}
                      </span>
                    </div>
                  </div>
                </td>
                <td className="px-5 py-3.5">
                  <StatusBadge status={status} />
                </td>
                <td className="px-5 py-3.5">
                  {project.deploymentConfidence !== null ? (
                    <div className="flex items-center gap-2">
                      <span
                        className={cn(
                          "font-semibold",
                          READINESS_TONE(project.deploymentConfidence)
                        )}
                      >
                        {project.deploymentConfidence}%
                      </span>
                      <span className="text-xs text-muted-foreground">
                        {project.latestValidationStatus}
                      </span>
                    </div>
                  ) : (
                    <span className="text-xs text-muted-foreground">—</span>
                  )}
                </td>
                <td className="px-5 py-3.5 text-muted-foreground">
                  {formatRelativeDate(project.lastValidatedAt)}
                </td>
                <td className="px-5 py-3.5 text-right">
                  <ChevronRight className="ml-auto size-4 text-muted-foreground" />
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
