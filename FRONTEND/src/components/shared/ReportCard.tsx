import type { LucideIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { Progress } from "@/components/ui/progress"

/**
 * Color communicates state, not decoration: a healthy score renders as a
 * plain neutral bar. Only scores that actually need attention pick up
 * warning/destructive color — see the design direction's "don't turn
 * every metric into a trading indicator" rule.
 */
function scoreBarClass(value: number): string {
  if (value < 50) return "bg-destructive"
  if (value < 70) return "bg-warning"
  return "bg-foreground/70"
}

export function ReportCard({
  label,
  value,
  icon: Icon,
  description,
}: {
  label: string
  /** `null` means the underlying stage never ran — shown as "—", not 0%. */
  value: number | null
  icon: LucideIcon
  description?: string
}) {
  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border/70 bg-secondary/20 p-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <div className="flex size-8 items-center justify-center rounded-md bg-secondary text-foreground">
            <Icon className="size-4" />
          </div>
          <span className="text-sm font-medium text-foreground">{label}</span>
        </div>
        <span className="text-lg font-semibold text-foreground">{value === null ? "—" : `${value}%`}</span>
      </div>
      <Progress value={value ?? 0} indicatorClassName={cn(value === null ? "bg-muted" : scoreBarClass(value))} />
      {description && <p className="text-xs text-muted-foreground">{description}</p>}
    </div>
  )
}
