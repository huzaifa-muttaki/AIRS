import { cn } from "@/lib/utils"
import { Badge } from "@/components/ui/badge"
import type { ProjectStatus, RiskLevel, ValidationVerdict } from "@/types"

type StatusInput = ValidationVerdict | RiskLevel | ProjectStatus | string

const STATUS_STYLES: Record<string, string> = {
  // Weighted-score verdict (ValidationVerdict)
  "Production Ready": "bg-success/15 text-success border-success/20",
  "Ready for Staging": "bg-primary/15 text-primary border-primary/20",
  "Needs Improvement": "bg-warning/15 text-warning border-warning/20",
  "Not Ready": "bg-destructive/15 text-destructive border-destructive/20",
  // Neutral, not red — this means "we don't know," not "this is bad."
  "Insufficient Evidence": "bg-secondary text-muted-foreground border-border",
  // Evidence-based Deployment Readiness verdict (DEPLOYMENT_VERDICT_LABELS)
  Ready: "bg-success/15 text-success border-success/20",
  "Conditionally Ready": "bg-warning/15 text-warning border-warning/20",

  Low: "bg-success/15 text-success border-success/20",
  Medium: "bg-warning/15 text-warning border-warning/20",
  High: "bg-destructive/15 text-destructive border-destructive/20",
  Critical: "bg-destructive/20 text-destructive border-destructive/30",

  Analyzed: "bg-success/15 text-success border-success/20",
  Analyzing: "bg-primary/15 text-primary border-primary/20",
  Queued: "bg-secondary text-muted-foreground border-border",
  Failed: "bg-destructive/15 text-destructive border-destructive/20",
}

const DOT_STYLES: Record<string, string> = {
  "Production Ready": "bg-success",
  "Ready for Staging": "bg-primary",
  "Needs Improvement": "bg-warning",
  "Not Ready": "bg-destructive",
  "Insufficient Evidence": "bg-muted-foreground",
  Ready: "bg-success",
  "Conditionally Ready": "bg-warning",
  Low: "bg-success",
  Medium: "bg-warning",
  High: "bg-destructive",
  Critical: "bg-destructive",
  Analyzed: "bg-success",
  Analyzing: "bg-primary animate-pulse",
  Queued: "bg-muted-foreground",
  Failed: "bg-destructive",
}

export function StatusBadge({
  status,
  showDot = true,
  className,
}: {
  status: StatusInput
  showDot?: boolean
  className?: string
}) {
  return (
    <Badge
      variant="outline"
      className={cn(
        "font-medium",
        STATUS_STYLES[status] ?? "bg-secondary text-secondary-foreground border-border",
        className
      )}
    >
      {showDot && (
        <span
          className={cn(
            "size-1.5 rounded-full",
            DOT_STYLES[status] ?? "bg-muted-foreground"
          )}
        />
      )}
      {status}
    </Badge>
  )
}
