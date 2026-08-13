import { useState } from "react"
import { useNavigate } from "react-router-dom"
import { Download, Search } from "lucide-react"

import { AppShell } from "@/components/layout/AppShell"
import { Card, CardContent } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Button } from "@/components/ui/button"
import { StatusBadge } from "@/components/shared/StatusBadge"
import { LoadingState } from "@/components/common/LoadingState"
import { ErrorState } from "@/components/common/ErrorState"
import { Reveal } from "@/components/motion/Reveal"
import { useValidationHistory } from "@/hooks/queries/useValidationHistory"

const READINESS_TONE = (value: number) =>
  value >= 85 ? "text-success" : value >= 70 ? "text-primary" : "text-warning"

export default function ProjectHistory() {
  const [query, setQuery] = useState("")
  const navigate = useNavigate()

  const { data: history, isPending, isError, error, refetch } = useValidationHistory()

  const filtered = (history ?? []).filter((entry) =>
    entry.projectName.toLowerCase().includes(query.toLowerCase())
  )

  return (
    <AppShell
      title="Project History"
      description="Every analysis run across all projects, most recent first"
      action={
        <Button variant="outline" size="sm">
          <Download /> Export CSV
        </Button>
      }
    >
      <Reveal>
      <Card>
        <div className="flex items-center justify-between gap-3 border-b border-border p-4">
          <div className="relative w-full max-w-xs">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter by project name…"
              className="bg-secondary/30 pl-9"
            />
          </div>
          <span className="text-xs text-muted-foreground">{filtered.length} analysis runs</span>
        </div>

        {isPending ? (
          <LoadingState label="Loading validation history…" />
        ) : isError ? (
          <ErrorState message={error.message} onRetry={() => refetch()} />
        ) : (
          <CardContent className="p-0">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[720px] border-collapse text-sm">
                <thead>
                  <tr className="border-b border-border text-left text-xs text-muted-foreground">
                    <th className="px-5 py-3 font-medium">Project</th>
                    <th className="px-5 py-3 font-medium">Date</th>
                    <th className="px-5 py-3 font-medium">Score</th>
                    <th className="px-5 py-3 font-medium">Recommendation</th>
                    <th className="px-5 py-3 font-medium">Risk</th>
                    <th className="px-5 py-3 font-medium">Engine</th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((entry) => (
                    <tr
                      key={entry.id}
                      onClick={() => navigate(`/report?project=${entry.projectId}`)}
                      className="cursor-pointer border-b border-border/60 transition-colors last:border-b-0 hover:bg-secondary/30"
                    >
                      <td className="px-5 py-3.5 font-medium text-foreground">
                        {entry.projectName}
                      </td>
                      <td className="px-5 py-3.5 text-muted-foreground">
                        {new Date(entry.date).toLocaleDateString("en-US", {
                          month: "short",
                          day: "numeric",
                          year: "numeric",
                        })}
                      </td>
                      <td className="px-5 py-3.5">
                        <span className={`font-semibold ${READINESS_TONE(entry.deploymentConfidence)}`}>
                          {entry.deploymentConfidence}%
                        </span>
                      </td>
                      <td className="px-5 py-3.5">
                        <StatusBadge status={entry.validationStatus} />
                      </td>
                      <td className="px-5 py-3.5">
                        <StatusBadge status={entry.cloudCostRisk} showDot={false} />
                      </td>
                      <td className="px-5 py-3.5 text-xs text-muted-foreground">
                        {entry.engineVersion}
                      </td>
                    </tr>
                  ))}

                  {filtered.length === 0 && (
                    <tr>
                      <td colSpan={6} className="px-5 py-10 text-center text-sm text-muted-foreground">
                        No analysis runs match "{query}"
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </CardContent>
        )}
      </Card>
      </Reveal>
    </AppShell>
  )
}
