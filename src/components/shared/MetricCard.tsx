import type { LucideIcon } from "lucide-react"
import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react"

import { cn } from "@/lib/utils"
import { Card } from "@/components/ui/card"
import { ScoreRing } from "@/components/shared/ScoreRing"

type Tone = "primary" | "cyan" | "success" | "warning" | "destructive"

const TONE_ICON_BG: Record<Tone, string> = {
  primary: "bg-primary/12 text-primary",
  cyan: "bg-accent/12 text-accent",
  success: "bg-success/12 text-success",
  warning: "bg-warning/12 text-warning",
  destructive: "bg-destructive/12 text-destructive",
}

interface MetricCardProps {
  label: string
  value: string
  icon: LucideIcon
  tone?: Tone
  caption?: string
  trend?: { value: string; direction: "up" | "down" | "neutral" }
  ringValue?: number
  className?: string
}

export function MetricCard({
  label,
  value,
  icon: Icon,
  tone = "primary",
  caption,
  trend,
  ringValue,
  className,
}: MetricCardProps) {
  const TrendIcon =
    trend?.direction === "up"
      ? ArrowUpRight
      : trend?.direction === "down"
        ? ArrowDownRight
        : Minus

  const trendColor =
    trend?.direction === "up"
      ? "text-success"
      : trend?.direction === "down"
        ? "text-destructive"
        : "text-muted-foreground"

  return (
    <Card className={cn("p-5 hover:border-border/80 transition-colors", className)}>
      <div className="flex items-start justify-between">
        <div className="flex flex-col gap-1">
          <span className="text-xs font-medium text-muted-foreground">{label}</span>
          <span className="text-2xl font-semibold tracking-tight text-foreground">
            {value}
          </span>
        </div>
        {ringValue !== undefined ? (
          <ScoreRing value={ringValue} size={48} strokeWidth={4} tone={tone}>
            <span className="text-[11px] font-semibold text-foreground">
              {ringValue}
            </span>
          </ScoreRing>
        ) : (
          <div
            className={cn(
              "flex size-9 items-center justify-center rounded-lg",
              TONE_ICON_BG[tone]
            )}
          >
            <Icon className="size-4.5" />
          </div>
        )}
      </div>

      {(trend || caption) && (
        <div className="mt-3 flex items-center gap-1.5 text-xs">
          {trend && (
            <span className={cn("flex items-center gap-0.5 font-medium", trendColor)}>
              <TrendIcon className="size-3.5" />
              {trend.value}
            </span>
          )}
          {caption && <span className="text-muted-foreground">{caption}</span>}
        </div>
      )}
    </Card>
  )
}
