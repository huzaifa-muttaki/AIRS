import { FileSearch, CheckCircle2, AlertTriangle, HelpCircle, Ban, XCircle } from "lucide-react"

import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"
import { Badge } from "@/components/ui/badge"
import { cn } from "@/lib/utils"
import type {
  StaticAnalysisLanguage,
  StaticAnalysisOutcome,
  StaticAnalysisSummary,
} from "@/types/report"

const OUTCOME: Record<
  StaticAnalysisOutcome,
  { label: string; icon: typeof CheckCircle2; tone: string; blurb: string }
> = {
  analyzed: {
    label: "Analyzed",
    icon: CheckCircle2,
    tone: "bg-success/12 text-success",
    blurb: "Static analysis ran successfully over the source.",
  },
  partial: {
    label: "Partially analyzed",
    icon: AlertTriangle,
    tone: "bg-warning/12 text-warning",
    blurb: "Some analyzers ran; others were unavailable or errored. Evidence is incomplete.",
  },
  not_applicable: {
    label: "Not applicable",
    icon: Ban,
    tone: "bg-secondary text-muted-foreground",
    blurb: "No source files of this language were found to analyze.",
  },
  insufficient_evidence: {
    label: "Insufficient evidence",
    icon: HelpCircle,
    tone: "bg-secondary text-muted-foreground",
    blurb:
      "Source files exist, but every applicable analyzer was unavailable or failed. AIRS could not assess this — it is not a pass.",
  },
  unsupported: {
    label: "Unsupported",
    icon: XCircle,
    tone: "bg-secondary text-muted-foreground",
    blurb: "AIRS does not currently have a static analyzer for this technology stack.",
  },
}

const TOOL_STATUS_LABEL: Record<string, string> = {
  ok: "ran",
  error: "errored",
  unavailable: "unavailable",
  not_applicable: "n/a",
  insufficient_evidence: "no evidence",
  unsupported: "unsupported",
}

function LanguageBlock({ lang }: { lang: StaticAnalysisLanguage }) {
  const meta = OUTCOME[lang.outcome]
  const Icon = meta.icon
  const analyzed = lang.outcome === "analyzed" || lang.outcome === "partial"
  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border/70 bg-secondary/15 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <div className={cn("flex size-8 items-center justify-center rounded-lg", meta.tone)}>
            <Icon className="size-4" />
          </div>
          <span className="text-sm font-semibold text-foreground">
            {lang.language ?? "Unknown"} Static Analysis
          </span>
        </div>
        <Badge variant="outline" className={cn("capitalize", meta.tone)}>
          {meta.label}
        </Badge>
      </div>

      <p className="text-xs text-muted-foreground">{meta.blurb}</p>

      {analyzed && (
        <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
          <Metric label="Files analyzed" value={lang.filesAnalyzed.toLocaleString()} />
          <Metric label="Lines analyzed" value={lang.linesAnalyzed.toLocaleString()} />
          <Metric
            label="Findings"
            value={lang.tools.reduce((n, t) => n + (t.findingCount ?? 0), 0).toLocaleString()}
          />
          <Metric label="Tools run" value={`${lang.tools.filter((t) => t.status === "ok").length}/${lang.tools.length}`} />
        </div>
      )}

      {lang.tools.length > 0 && (
        <div className="flex flex-col gap-1.5">
          {lang.tools.map((t) => (
            <div key={t.name} className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs">
              <span className="font-mono text-foreground/80">{t.name}</span>
              <Badge
                variant="outline"
                className={cn(
                  "text-[10px]",
                  t.status === "ok"
                    ? "text-success"
                    : t.status === "not_applicable"
                      ? "text-muted-foreground"
                      : "text-warning",
                )}
              >
                {TOOL_STATUS_LABEL[t.status] ?? t.status}
              </Badge>
              {t.configLabel && <span className="text-muted-foreground">· {t.configLabel}</span>}
              {t.status === "ok" && <span className="text-muted-foreground">· {t.findingCount} finding(s)</span>}
              {t.error && t.status !== "ok" && t.status !== "not_applicable" && (
                <span className="text-muted-foreground/80">· {t.error}</span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-col">
      <span className="text-muted-foreground">{label}</span>
      <span className="font-semibold text-foreground">{value}</span>
    </div>
  )
}

export function StaticAnalysisCard({ summary }: { summary: StaticAnalysisSummary | null }) {
  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2">
          <FileSearch className="size-4 text-primary" />
          <CardTitle>Static Analysis</CardTitle>
        </div>
        <CardDescription>
          Code-quality and correctness evidence, per language. This is a signal — it does not by itself
          decide the deployment verdict.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {!summary || summary.languages.length === 0 ? (
          <div className="rounded-lg border border-border/70 bg-secondary/15 p-4 text-xs text-muted-foreground">
            Static analysis did not run for this project, or found no analyzable source. AIRS is showing this
            state rather than a misleading empty result.
          </div>
        ) : (
          summary.languages.map((lang) => <LanguageBlock key={`${lang.language}-${lang.outcome}`} lang={lang} />)
        )}
      </CardContent>
    </Card>
  )
}
