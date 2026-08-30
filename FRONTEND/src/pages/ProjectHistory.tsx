import { useState } from "react"
import { useNavigate } from "react-router-dom"
import { Download, Search } from "lucide-react"

import { AppShell } from "@/components/layout/AppShell"
import { Card, CardContent } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { StatusBadge } from "@/components/shared/StatusBadge"
import { LoadingState } from "@/components/common/LoadingState"
import { ErrorState } from "@/components/common/ErrorState"
import { EmptyState } from "@/components/common/EmptyState"
import { Reveal } from "@/components/motion/Reveal"
import { useValidationHistory } from "@/hooks/queries/useValidationHistory"
import { DEPLOYMENT_VERDICT_LABELS } from "@/types/deploymentValidation"
import type { HistoryJobStatus, ValidationHistoryEntry } from "@/types/report"

const READINESS_TONE = (value: number) =>
  value >= 85 ? "text-success" : value >= 70 ? "text-primary" : "text-warning"

const JOB_STATUS_STYLES: Record<HistoryJobStatus, string> = {
  running: "bg-primary/15 text-primary border-primary/20",
  completed: "bg-success/15 text-success border-success/20",
  failed: "bg-destructive/15 text-destructive border-destructive/20",
  cancelled: "bg-secondary text-muted-foreground border-border",
}

function toCsv(rows: ValidationHistoryEntry[]): string {
  const header = [
    "Project",
    "Date",
    "Job status",
    "Deployment verdict",
    "Readiness score",
    "Score verdict",
    "Cloud cost risk",
    "Engine",
  ]
  const escape = (v: string) => (/[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v)
  const lines = rows.map((r) =>
    [
      r.projectName,
      new Date(r.date).toISOString(),
      r.jobStatus,
      r.deploymentVerdict ? DEPLOYMENT_VERDICT_LABELS[r.deploymentVerdict] : "",
      r.deploymentConfidence === null ? "" : String(r.deploymentConfidence),
      r.validationStatus ?? "",
      r.cloudCostRisk,
      r.engineVersion,
    ]
      .map((v) => escape(String(v)))
      .join(","),
  )
  return [header.join(","), ...lines].join("\n")
}

export default function ProjectHistory() {
  const [query, setQuery] = useState("")
  const navigate = useNavigate()

  const { data: history, isPending, isError, error, refetch } = useValidationHistory()

  const filtered = (history ?? []).filter((entry) =>
    entry.projectName.toLowerCase().includes(query.toLowerCase()),
  )

  function exportCsv() {
    const blob = new Blob([toCsv(filtered)], { type: "text/csv;charset=utf-8" })
    const url = URL.createObjectURL(blob)
    const a = document.createElement("a")
    a.href = url
    a.download = `airs-history-${new Date().toISOString().slice(0, 10)}.csv`
    a.click()
    URL.revokeObjectURL(url)
  }

  function openRun(entry: ValidationHistoryEntry) {
    if (entry.jobStatus === "running") {
      navigate(`/analysis/${entry.id}`)
    } else if (entry.reportId) {
      navigate(`/report?project=${entry.projectId}`)
    }
  }

  return (
    <AppShell
      title="Project History"
      description="Every analysis run across all projects, most recent first"
      action={
        <Button variant="outline" size="sm" onClick={exportCsv} disabled={filtered.length === 0}>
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
          ) : history && history.length === 0 ? (
            <EmptyState
              title="No analyses yet"
              description="Upload a project and run your first analysis to see it here."
            />
          ) : (
            <CardContent className="p-0">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[760px] border-collapse text-sm">
                  <thead>
                    <tr className="border-b border-border text-left text-xs text-muted-foreground">
                      <th className="px-5 py-3 font-medium">Project</th>
                      <th className="px-5 py-3 font-medium">Date</th>
                      <th className="px-5 py-3 font-medium">Status</th>
                      <th className="px-5 py-3 font-medium">Deployment verdict</th>
                      <th className="px-5 py-3 font-medium">Readiness score</th>
                      <th className="px-5 py-3 font-medium">Risk</th>
                      <th className="px-5 py-3 font-medium">Engine</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.map((entry) => {
                      const clickable = entry.jobStatus === "running" || Boolean(entry.reportId)
                      return (
                        <tr
                          key={entry.id}
                          onClick={() => openRun(entry)}
                          className={
                            "border-b border-border/60 transition-colors last:border-b-0 " +
                            (clickable ? "cursor-pointer hover:bg-secondary/30" : "")
                          }
                        >
                          <td className="px-5 py-3.5 font-medium text-foreground">{entry.projectName}</td>
                          <td className="px-5 py-3.5 text-muted-foreground">
                            {new Date(entry.date).toLocaleDateString("en-US", {
                              month: "short",
                              day: "numeric",
                              year: "numeric",
                            })}
                          </td>
                          <td className="px-5 py-3.5">
                            <Badge variant="outline" className={`capitalize ${JOB_STATUS_STYLES[entry.jobStatus]}`}>
                              {entry.jobStatus}
                            </Badge>
                          </td>
                          <td className="px-5 py-3.5">
                            {entry.deploymentVerdict ? (
                              <StatusBadge status={DEPLOYMENT_VERDICT_LABELS[entry.deploymentVerdict]} />
                            ) : (
                              <span className="text-xs text-muted-foreground">
                                {entry.jobStatus === "running" ? "In progress" : "—"}
                              </span>
                            )}
                          </td>
                          <td className="px-5 py-3.5">
                            {entry.deploymentConfidence === null ? (
                              <span className="text-xs text-muted-foreground">n/a</span>
                            ) : (
                              <span className={`font-semibold ${READINESS_TONE(entry.deploymentConfidence)}`}>
                                {entry.deploymentConfidence}/100
                              </span>
                            )}
                          </td>
                          <td className="px-5 py-3.5">
                            <StatusBadge status={entry.cloudCostRisk} showDot={false} />
                          </td>
                          <td className="px-5 py-3.5 text-xs text-muted-foreground">{entry.engineVersion}</td>
                        </tr>
                      )
                    })}

                    {filtered.length === 0 && history && history.length > 0 && (
                      <tr>
                        <td colSpan={7} className="px-5 py-10 text-center text-sm text-muted-foreground">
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
