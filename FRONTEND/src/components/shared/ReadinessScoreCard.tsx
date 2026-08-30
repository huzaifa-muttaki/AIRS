import { Gauge, CheckCircle2, HelpCircle, Ban } from "lucide-react"

import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"
import { Badge } from "@/components/ui/badge"
import { cn } from "@/lib/utils"
import type { ReadinessScore, ReadinessDimension } from "@/types/deploymentValidation"

const STATE_META: Record<
  ReadinessDimension["state"],
  { icon: typeof CheckCircle2; tone: string; label: string }
> = {
  measured: { icon: CheckCircle2, tone: "text-success", label: "measured" },
  insufficient_evidence: { icon: HelpCircle, tone: "text-warning", label: "not assessed" },
  not_applicable: { icon: Ban, tone: "text-muted-foreground", label: "n/a" },
}

function scoreTone(score: number): string {
  if (score >= 85) return "text-success"
  if (score >= 70) return "text-foreground"
  if (score >= 50) return "text-warning"
  return "text-danger"
}

function DimensionRow({ dim }: { dim: ReadinessDimension }) {
  const meta = STATE_META[dim.state]
  const Icon = meta.icon
  return (
    <div className="flex items-center gap-3 rounded-lg border border-border/60 bg-secondary/15 px-3 py-2.5">
      <Icon className={cn("size-4 shrink-0", meta.tone)} />
      <div className="flex flex-1 flex-col gap-0.5">
        <div className="flex items-center justify-between gap-2">
          <span className="text-sm font-medium text-foreground">{dim.label}</span>
          <span className={cn("font-mono text-sm tabular-nums", dim.value === null ? "text-muted-foreground" : "text-foreground")}>
            {dim.value === null ? meta.label : `${dim.value}`}
          </span>
        </div>
        <span className="text-xs text-muted-foreground">{dim.detail}</span>
      </div>
    </div>
  )
}

export function ReadinessScoreCard({
  readiness,
  legacyScore,
}: {
  readiness: ReadinessScore | null | undefined
  /** Shown for pre-Milestone-4 reports that have no `readiness` payload. */
  legacyScore?: number | null
}) {
  // Historical report, no language-neutral score computed.
  if (!readiness) {
    return (
      <Card>
        <CardHeader>
          <div className="flex items-center gap-2">
            <Gauge className="size-4 text-primary" />
            <CardTitle>Software Readiness Score</CardTitle>
          </div>
          <CardDescription>
            How much evidence AIRS has that this software is deployment-ready. It does not gate deployment —
            the verdict above does.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="text-sm text-muted-foreground">
            {legacyScore != null
              ? `Legacy weighted score: ${legacyScore}/100. This report predates the language-neutral readiness model.`
              : "Not computed for this report."}
          </div>
        </CardContent>
      </Card>
    )
  }

  const insufficient = readiness.state === "insufficient_evidence"

  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-3 space-y-0">
        <div className="flex flex-col gap-0.5">
          <div className="flex items-center gap-2">
            <Gauge className="size-4 text-primary" />
            <CardTitle>Software Readiness Score</CardTitle>
          </div>
          <CardDescription>
            How much evidence AIRS has that this software is deployment-ready, scored the same way across
            Python, JavaScript, TypeScript and Java. It does not gate deployment — the verdict above does.
          </CardDescription>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1 text-right">
          {insufficient ? (
            <span className="text-sm font-semibold text-muted-foreground">Insufficient evidence</span>
          ) : (
            <span className={cn("text-3xl font-semibold tabular-nums", scoreTone(readiness.score ?? 0))}>
              {readiness.score}
              <span className="text-base text-muted-foreground">/100</span>
            </span>
          )}
          <span className="text-xs text-muted-foreground">Evidence coverage: {readiness.evidenceCoverage}%</span>
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <p className="text-xs text-muted-foreground">{readiness.reason}</p>
        <div className="flex flex-col gap-2">
          {readiness.dimensions.map((d) => (
            <DimensionRow key={d.key} dim={d} />
          ))}
        </div>
        <div className="flex items-center gap-2 border-t border-border pt-3 text-xs text-muted-foreground">
          <Badge variant="outline" className="text-muted-foreground">
            {readiness.modelVersion}
          </Badge>
          <span>
            Not applicable dimensions are excluded entirely. &ldquo;Not assessed&rdquo; never counts as a
            pass — it lowers evidence coverage instead.
          </span>
        </div>
      </CardContent>
    </Card>
  )
}
