import type { LucideIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { Progress } from "@/components/ui/progress"

type Tone = "primary" | "cyan" | "success" | "warning" | "destructive"

const TONE_BAR: Record<Tone, string> = {
  primary: "bg-primary",
  cyan: "bg-accent",
  success: "bg-success",
  warning: "bg-warning",
  destructive: "bg-destructive",
}

const TONE_ICON: Record<Tone, string> = {
  primary: "bg-primary/12 text-primary",
  cyan: "bg-accent/12 text-accent",
  success: "bg-success/12 text-success",
  warning: "bg-warning/12 text-warning",
  destructive: "bg-destructive/12 text-destructive",
}

function scoreTone(value: number): Tone {
  if (value >= 85) return "success"
  if (value >= 70) return "primary"
  if (value >= 50) return "warning"
  return "destructive"
}

export function ReportCard({
  label,
  value,
  icon: Icon,
  description,
}: {
  label: string
  value: number
  icon: LucideIcon
  description?: string
}) {
  const tone = scoreTone(value)

  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border/70 bg-secondary/20 p-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <div className={cn("flex size-8 items-center justify-center rounded-md", TONE_ICON[tone])}>
            <Icon className="size-4" />
          </div>
          <span className="text-sm font-medium text-foreground">{label}</span>
        </div>
        <span className="text-lg font-semibold text-foreground">{value}%</span>
      </div>
      <Progress value={value} indicatorClassName={TONE_BAR[tone]} />
      {description && <p className="text-xs text-muted-foreground">{description}</p>}
    </div>
  )
}
