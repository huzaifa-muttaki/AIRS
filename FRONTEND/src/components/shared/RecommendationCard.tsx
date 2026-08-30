import { AlertTriangle, ShieldAlert, Info, TrendingDown, FileCode2 } from "lucide-react"

import { cn } from "@/lib/utils"
import { Badge } from "@/components/ui/badge"
import type { Recommendation } from "@/types"

const SEVERITY_CONFIG = {
  critical: {
    icon: ShieldAlert,
    badge: "bg-destructive/15 text-destructive border-destructive/20",
    iconWrap: "bg-destructive/12 text-destructive",
  },
  high: {
    icon: AlertTriangle,
    badge: "bg-warning/15 text-warning border-warning/20",
    iconWrap: "bg-warning/12 text-warning",
  },
  medium: {
    icon: TrendingDown,
    badge: "bg-primary/15 text-primary border-primary/20",
    iconWrap: "bg-primary/12 text-primary",
  },
  low: {
    icon: Info,
    badge: "bg-muted text-muted-foreground border-border",
    iconWrap: "bg-secondary text-muted-foreground",
  },
} as const

export function RecommendationCard({ recommendation }: { recommendation: Recommendation }) {
  const config = SEVERITY_CONFIG[recommendation.severity]
  const Icon = config.icon

  return (
    <div className="group flex gap-3.5 rounded-lg border border-border/70 bg-secondary/20 p-4 transition-colors hover:border-border hover:bg-secondary/35">
      <div className={cn("flex size-9 shrink-0 items-center justify-center rounded-lg", config.iconWrap)}>
        <Icon className="size-4.5" />
      </div>
      <div className="flex flex-1 flex-col gap-1.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-sm font-semibold text-foreground">{recommendation.title}</h4>
          <div className="flex items-center gap-1.5">
            <Badge variant="outline" className={cn("capitalize", config.badge)}>
              {recommendation.severity}
            </Badge>
            {recommendation.rawSeverity &&
              recommendation.rawSeverity.toLowerCase() !== recommendation.severity && (
                <Badge variant="outline" className="text-muted-foreground" title="The analyzer's own severity label">
                  {recommendation.rawSeverity}
                </Badge>
              )}
            <Badge variant="outline" className="text-muted-foreground">
              {recommendation.category}
            </Badge>
          </div>
        </div>
        <p className="text-sm leading-relaxed text-muted-foreground">
          {recommendation.description}
        </p>
        {(recommendation.filePath || recommendation.source || recommendation.ruleId) && (
          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
            {recommendation.filePath && (
              <span className="inline-flex items-center gap-1 font-mono text-foreground/80">
                <FileCode2 className="size-3.5" />
                {recommendation.filePath}
                {recommendation.lineNumber ? `:${recommendation.lineNumber}` : ""}
                {recommendation.lineNumber && recommendation.columnNumber ? `:${recommendation.columnNumber}` : ""}
              </span>
            )}
            {recommendation.source && <span>via {recommendation.source}</span>}
            {recommendation.ruleId &&
              (recommendation.referenceUrl ? (
                <a
                  href={recommendation.referenceUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="font-mono underline decoration-dotted underline-offset-2 hover:text-foreground"
                >
                  {recommendation.ruleId}
                </a>
              ) : (
                <span className="font-mono">{recommendation.ruleId}</span>
              ))}
          </div>
        )}
      </div>
    </div>
  )
}
