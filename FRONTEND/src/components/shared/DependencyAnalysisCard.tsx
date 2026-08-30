import { Boxes, CheckCircle2, AlertTriangle, HelpCircle, Ban, XCircle, ShieldAlert } from "lucide-react"

import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"
import { Badge } from "@/components/ui/badge"
import { cn } from "@/lib/utils"
import type { DependencyEcosystem, DependencyOutcome, DependencySummary } from "@/types/report"

const OUTCOME: Record<
  DependencyOutcome,
  { label: string; icon: typeof CheckCircle2; tone: string; blurb: string }
> = {
  analyzed: {
    label: "Analyzed",
    icon: CheckCircle2,
    tone: "bg-success/12 text-success",
    blurb: "The vulnerability scanner ran and queried every resolved dependency.",
  },
  no_dependencies: {
    label: "No dependencies",
    icon: Ban,
    tone: "bg-secondary text-muted-foreground",
    blurb: "A manifest is present but declares no third-party dependencies.",
  },
  not_detected: {
    label: "Not detected",
    icon: Ban,
    tone: "bg-secondary text-muted-foreground",
    blurb: "No dependency manifest was found for this component.",
  },
  unavailable: {
    label: "Unavailable",
    icon: HelpCircle,
    tone: "bg-warning/12 text-warning",
    blurb:
      "AIRS could not reach the vulnerability database or could not resolve concrete versions. This is not a pass — the dependencies were not checked.",
  },
  error: {
    label: "Error",
    icon: XCircle,
    tone: "bg-warning/12 text-warning",
    blurb: "A manifest or lockfile was present but could not be parsed.",
  },
  insufficient_evidence: {
    label: "Insufficient evidence",
    icon: HelpCircle,
    tone: "bg-secondary text-muted-foreground",
    blurb:
      "Dependencies are declared with version ranges only. AIRS needs a lockfile to resolve exact versions to scan — it could not assess these.",
  },
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-col">
      <span className="text-muted-foreground">{label}</span>
      <span className="font-semibold text-foreground">{value}</span>
    </div>
  )
}

function EcosystemBlock({ eco }: { eco: DependencyEcosystem }) {
  const meta = OUTCOME[eco.outcome] ?? OUTCOME.error
  const Icon = meta.icon
  const analyzed = eco.outcome === "analyzed"
  const sev = eco.severityCounts ?? {}
  const sevOrder: Array<[string, string]> = [
    ["critical", "text-danger"],
    ["high", "text-danger"],
    ["medium", "text-warning"],
    ["low", "text-muted-foreground"],
  ]
  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border/70 bg-secondary/15 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <div className={cn("flex size-8 items-center justify-center rounded-lg", meta.tone)}>
            <Icon className="size-4" />
          </div>
          <span className="text-sm font-semibold text-foreground">
            {eco.ecosystem ?? "Dependencies"}
            {eco.componentLanguage ? ` · ${eco.componentLanguage}` : ""}
            {eco.componentRole ? ` (${eco.componentRole})` : ""}
          </span>
        </div>
        <Badge variant="outline" className={cn("capitalize", meta.tone)}>
          {meta.label}
        </Badge>
      </div>

      <p className="text-xs text-muted-foreground">{meta.blurb}</p>

      {analyzed && (
        <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
          <Metric label="Dependencies" value={eco.packageCount.toLocaleString()} />
          <Metric label="Vulnerable" value={eco.vulnerable.toLocaleString()} />
          <Metric label="Scanner" value={eco.scanner} />
          <Metric
            label="Source"
            value={eco.lockfileUsed ? "lockfile / resolved graph" : eco.sourceFile ?? "manifest"}
          />
        </div>
      )}

      {analyzed && eco.vulnerable > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <ShieldAlert className="size-3.5 text-danger" />
          {sevOrder
            .filter(([k]) => (sev[k] ?? 0) > 0)
            .map(([k, tone]) => (
              <span key={k} className={cn("font-medium capitalize", tone)}>
                {sev[k]} {k}
              </span>
            ))}
        </div>
      )}

      {!analyzed && eco.detail && (
        <p className="text-xs text-muted-foreground/80">{eco.detail}</p>
      )}
      {eco.sourceFile && (
        <p className="font-mono text-[11px] text-muted-foreground/70">{eco.sourceFile}</p>
      )}
    </div>
  )
}

export function DependencyAnalysisCard({ summary }: { summary: DependencySummary | null }) {
  const ecosystems = summary?.ecosystems ?? []
  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2">
          <Boxes className="size-4 text-primary" />
          <CardTitle>Dependency Analysis</CardTitle>
        </div>
        <CardDescription>
          What dependencies the project declares, and whether AIRS could check them for known
          vulnerabilities. Advisory evidence — it does not by itself decide the deployment verdict.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {ecosystems.length === 0 ? (
          <div className="rounded-lg border border-border/70 bg-secondary/15 p-4 text-xs text-muted-foreground">
            Dependency analysis did not run for this project, or found no manifest for a supported
            ecosystem (Python / npm / Maven). AIRS is showing this state rather than a misleading
            empty result.
          </div>
        ) : (
          ecosystems.map((eco, i) => (
            <EcosystemBlock key={`${eco.ecosystem}-${eco.componentLanguage}-${i}`} eco={eco} />
          ))
        )}
        {ecosystems.some((e) => e.outcome === "analyzed") && (
          <div className="flex items-center gap-2 text-xs">
            <AlertTriangle className="size-3.5 text-warning" />
            <span className="text-muted-foreground">
              &ldquo;Analyzed, no vulnerabilities&rdquo; means the scanner ran and found nothing —
              distinct from &ldquo;unavailable&rdquo;, where the check did not happen.
            </span>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
