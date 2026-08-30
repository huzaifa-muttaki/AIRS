import { useState } from "react"
import { AlertTriangle, ChevronDown, CheckCircle2, MinusCircle, ShieldQuestion, Wrench, XCircle } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { LoadingState } from "@/components/common/LoadingState"
import { cn } from "@/lib/utils"
import { getDeploymentRecommendations } from "@/lib/deploymentRecommendations"
import {
  CHECK_ID_LABELS,
  COMPONENT_ROLE_LABELS,
  DEPLOYMENT_VERDICT_DESCRIPTIONS,
  DEPLOYMENT_VERDICT_LABELS,
  type CheckStatus,
  type ValidationCheck,
  type ValidationMatrix,
} from "@/types/deploymentValidation"

const BLOCKING_EXPLANATION =
  "Blocking checks can prevent the project from being considered deployment ready when they fail."

/** durationMs is 0 for checks that never actually ran (NOT_APPLICABLE /
 * an instantaneous NOT_ASSESSED) — showing "0ms" there would look like a
 * real (very fast) measurement rather than "nothing was timed", so those
 * are hidden entirely rather than displayed as zero. */
function formatDuration(ms: number): string | null {
  if (!ms || ms <= 0) return null
  if (ms < 1000) return `${ms}ms`
  return `${(ms / 1000).toFixed(1)}s`
}

/** "Backend · Python" when both are known, falling back to the role
 * alone if language wasn't recorded for some reason — never fabricates
 * a language that wasn't actually detected. */
function componentLabel(check: ValidationCheck): string | null {
  if (!check.componentRole) return null
  const role = COMPONENT_ROLE_LABELS[check.componentRole]
  return check.componentLanguage ? `${role} · ${check.componentLanguage}` : role
}

const VERDICT_STYLES: Record<ValidationMatrix["verdict"], string> = {
  ready: "bg-success/15 text-success border-success/20",
  conditionally_ready: "bg-warning/15 text-warning border-warning/20",
  not_ready: "bg-destructive/15 text-destructive border-destructive/20",
  // Neutral, not red — this means "we don't know," not "this is bad."
  insufficient_evidence: "bg-secondary text-muted-foreground border-border",
}

const CHECK_STATUS_ICON: Record<CheckStatus, typeof CheckCircle2> = {
  pass: CheckCircle2,
  fail: XCircle,
  not_applicable: MinusCircle,
  not_assessed: AlertTriangle,
}

const CHECK_STATUS_STYLES: Record<CheckStatus, string> = {
  pass: "text-success",
  fail: "text-destructive",
  not_applicable: "text-muted-foreground",
  not_assessed: "text-warning",
}

const CHECK_STATUS_LABEL: Record<CheckStatus, string> = {
  pass: "PASS",
  fail: "FAIL",
  not_applicable: "NOT APPLICABLE",
  not_assessed: "NOT ASSESSED",
}

/** camelCase evidence key -> "Camel Case" label — evidence is a free-form
 * JSON object (app/analysis/deployment/contracts.py's CheckResult.evidence),
 * so this has to work for any key, not a fixed list. */
function formatEvidenceKey(key: string): string {
  const spaced = key.replace(/([A-Z])/g, " $1")
  return spaced.charAt(0).toUpperCase() + spaced.slice(1)
}

const LONG_TEXT_EVIDENCE_KEYS = new Set(["stderr", "stdout", "error", "logTail", "logsTail", "detail"])

/** Evidence values are free-form JSON — render arrays as comma lists and
 * small objects as "k: v" pairs rather than "[object Object]". */
function formatEvidenceValue(value: unknown): string {
  if (Array.isArray(value)) return value.length ? value.join(", ") : "—"
  if (value && typeof value === "object") {
    return Object.entries(value as Record<string, unknown>)
      .map(([k, v]) => `${formatEvidenceKey(k)}: ${String(v)}`)
      .join(" · ")
  }
  return String(value)
}

function EvidencePanel({ evidence }: { evidence: Record<string, unknown> }) {
  const entries = Object.entries(evidence).filter(
    ([, value]) =>
      value !== null &&
      value !== undefined &&
      value !== "" &&
      !(Array.isArray(value) && value.length === 0)
  )
  if (entries.length === 0) {
    return <p className="text-xs italic text-muted-foreground/60">No evidence was recorded for this check.</p>
  }

  return (
    <div className="flex flex-col gap-2.5 rounded-lg border border-border/70 bg-secondary/20 p-3">
      {entries.map(([key, value]) => (
        <div key={key} className="flex flex-col gap-1">
          <span className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
            {formatEvidenceKey(key)}
          </span>
          {LONG_TEXT_EVIDENCE_KEYS.has(key) ? (
            <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-md bg-background/60 p-2 font-mono text-[11px] text-foreground">
              {String(value)}
            </pre>
          ) : (
            <span className="font-mono text-xs text-foreground">{formatEvidenceValue(value)}</span>
          )}
        </div>
      ))}
    </div>
  )
}

function CheckRow({ check }: { check: ValidationCheck }) {
  const [expanded, setExpanded] = useState(false)
  const Icon = CHECK_STATUS_ICON[check.status]
  const hasEvidence = Object.keys(check.evidence ?? {}).length > 0
  const scopeLabel = componentLabel(check)
  const duration = formatDuration(check.durationMs)

  return (
    <div className="py-3 first:pt-0 last:pb-0">
      <button
        type="button"
        onClick={() => hasEvidence && setExpanded((v) => !v)}
        disabled={!hasEvidence}
        className={cn(
          "-mx-2 flex w-full items-start gap-3 rounded-lg px-2 text-left transition-colors duration-150",
          hasEvidence && "cursor-pointer hover:bg-secondary/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        )}
      >
        <Icon className={cn("mt-0.5 size-4.5 shrink-0", CHECK_STATUS_STYLES[check.status])} />
        <div className="flex flex-1 flex-col gap-0.5">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-medium text-foreground">
              {CHECK_ID_LABELS[check.checkId] ?? check.checkId}
            </span>
            {scopeLabel ? (
              <Badge variant="outline" className="border-border text-[10px] text-muted-foreground">
                {scopeLabel}
              </Badge>
            ) : (
              // No component scope — a project-wide check (Docker,
              // security, environment config). Deliberately lighter than
              // the role badge above: this is context, not a category.
              <span className="text-[10px] text-muted-foreground/70">Project-wide</span>
            )}
            <span className={cn("text-xs font-semibold tracking-wide", CHECK_STATUS_STYLES[check.status])}>
              {CHECK_STATUS_LABEL[check.status]}
            </span>
            {check.applicable && check.advisory && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <Badge variant="outline" className="border-border text-[10px] text-muted-foreground">
                    Advisory
                  </Badge>
                </TooltipTrigger>
                <TooltipContent className="max-w-64">
                  Real evidence worth noting, but its state never changes the deployment verdict.
                </TooltipContent>
              </Tooltip>
            )}
            {check.applicable && !check.advisory && (
              <Tooltip>
                {/* asChild: apply the trigger's hover/focus behavior
                    directly onto the Badge's own <span> rather than
                    wrapping it in Radix's default <button> — this whole
                    row is already a <button> (the evidence-toggle), and
                    nesting an interactive element inside it would be
                    invalid HTML. */}
                <TooltipTrigger asChild>
                  <Badge
                    variant="outline"
                    className={cn(
                      "text-[10px]",
                      check.blocking
                        ? "border-destructive/20 bg-destructive/10 text-destructive"
                        : "border-border text-muted-foreground"
                    )}
                  >
                    {check.blocking ? "Blocking" : "Non-blocking"}
                  </Badge>
                </TooltipTrigger>
                <TooltipContent className="max-w-64">{BLOCKING_EXPLANATION}</TooltipContent>
              </Tooltip>
            )}
            {duration && <span className="text-[10px] text-muted-foreground">{duration}</span>}
          </div>
          <span className="text-xs text-muted-foreground">{check.summary}</span>
        </div>
        {hasEvidence && (
          <ChevronDown
            className={cn("mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform", expanded && "rotate-180")}
          />
        )}
      </button>
      {expanded && hasEvidence && (
        <div className="mt-2.5 pl-7.5">
          <EvidencePanel evidence={check.evidence} />
        </div>
      )}
    </div>
  )
}

/**
 * The Deployment Validation Engine's (Phase 2) result — the
 * authoritative answer to "can this project actually be deployed,"
 * evidence-based and deliberately separate from the Phase 9 Software
 * Readiness Score above it on this page. Never collapsed into a
 * percentage: NOT_ASSESSED/NOT_APPLICABLE are never silently treated
 * as PASS. See app/analysis/deployment/evaluator.py.
 */
export function DeploymentReadinessCard({ matrix }: { matrix: ValidationMatrix }) {
  const sortedChecks = [...matrix.checks].sort((a, b) => Number(b.applicable) - Number(a.applicable))
  const recommendations = getDeploymentRecommendations(matrix.checks)

  return (
    <Card className="border-primary/15">
      <CardHeader className="flex-row items-center justify-between gap-3 space-y-0">
        <div className="flex flex-col gap-0.5">
          <div className="flex items-center gap-2">
            <ShieldQuestion className="size-4 text-primary" />
            <CardTitle>Deployment Readiness</CardTitle>
          </div>
          <CardDescription>
            Every check AIRS actually ran, and the evidence behind it. NOT ASSESSED and NOT APPLICABLE are
            never silently treated as passing.
          </CardDescription>
        </div>
        <Badge
          variant="outline"
          className={cn("shrink-0 px-3 py-1 text-sm font-semibold", VERDICT_STYLES[matrix.verdict])}
        >
          {DEPLOYMENT_VERDICT_LABELS[matrix.verdict]}
        </Badge>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        <div className="rounded-lg border border-border/70 bg-secondary/20 p-3">
          <p className="text-xs text-muted-foreground">{DEPLOYMENT_VERDICT_DESCRIPTIONS[matrix.verdict]}</p>
          <p className="mt-1.5 text-xs font-medium text-foreground">{matrix.verdictReason}</p>
        </div>

        <div className="flex flex-col divide-y divide-border">
          {sortedChecks.map((check) => (
            // checkId alone is not unique for a multi-component project
            // (the same check runs once per component) — componentId
            // disambiguates; "project" covers the project-wide checks,
            // which never repeat within one matrix.
            <CheckRow key={`${check.checkId}-${check.componentId ?? "project"}`} check={check} />
          ))}
        </div>

        {recommendations.length > 0 && (
          <div className="flex flex-col gap-2.5 border-t border-border pt-4">
            <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              <Wrench className="size-3.5" /> Recommended next steps
            </div>
            {recommendations.map((rec) => (
              <div
                key={`${rec.checkId}-${rec.componentId ?? "project"}`}
                className="flex items-start gap-2.5 rounded-lg bg-secondary/20 p-3"
              >
                <span
                  className={cn(
                    "mt-0.5 size-1.5 shrink-0 rounded-full",
                    rec.blocking ? "bg-destructive" : "bg-warning"
                  )}
                />
                <div className="flex flex-col gap-0.5">
                  <span className="text-xs font-medium text-foreground">{rec.label}</span>
                  <span className="text-xs text-muted-foreground">{rec.text}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  )
}

/** Explicit "still running" state — deployment validation is dispatched
 * asynchronously after the main report finishes and can take anywhere
 * from seconds to ~2 minutes (real dependency installs/builds/tests).
 * Shown deliberately instead of letting the card silently appear later
 * with no explanation. */
export function DeploymentReadinessPending() {
  return (
    <Card className="border-primary/15">
      <CardHeader>
        <div className="flex items-center gap-2">
          <ShieldQuestion className="size-4 text-primary" />
          <CardTitle>Deployment Readiness</CardTitle>
        </div>
        <CardDescription>
          Can this project actually be deployed, based on real evidence AIRS collects? This is still being
          determined.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <LoadingState label="Running deployment validation — installing dependencies, building, and testing can take a couple of minutes…" />
      </CardContent>
    </Card>
  )
}
