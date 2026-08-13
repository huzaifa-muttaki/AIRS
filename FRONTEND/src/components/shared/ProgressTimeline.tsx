import { Check, Loader2, Clock, X } from "lucide-react"

import { cn } from "@/lib/utils"

/**
 * Presentation-only shape — deliberately not the `ValidationJob`/
 * `StageEvent` domain types, so this component stays reusable for any
 * step-based timeline. Callers (e.g. `AnalysisProgress`) map their data
 * into this shape.
 */
export interface TimelineStep {
  id: string
  title: string
  description: string
  status: "completed" | "running" | "waiting" | "failed"
  duration?: string
  detail?: string
}

const STATUS_CONFIG = {
  completed: {
    icon: Check,
    ring: "border-success bg-success/15 text-success",
    line: "bg-success",
    label: "Completed",
    labelClass: "text-success",
  },
  running: {
    icon: Loader2,
    ring: "border-primary bg-primary/15 text-primary",
    line: "bg-border",
    label: "Running",
    labelClass: "text-primary",
  },
  waiting: {
    icon: Clock,
    ring: "border-border bg-secondary text-muted-foreground",
    line: "bg-border",
    label: "Waiting",
    labelClass: "text-muted-foreground",
  },
  failed: {
    icon: X,
    ring: "border-destructive bg-destructive/15 text-destructive",
    line: "bg-border",
    label: "Failed",
    labelClass: "text-destructive",
  },
} as const

export function ProgressTimeline({ steps }: { steps: TimelineStep[] }) {
  return (
    <ol className="flex flex-col">
      {steps.map((step, index) => {
        const config = STATUS_CONFIG[step.status]
        const Icon = config.icon
        const isLast = index === steps.length - 1

        return (
          <li key={step.id} className="relative flex gap-4 pb-8 last:pb-0">
            {!isLast && (
              <span
                className={cn(
                  "absolute left-[19px] top-10 h-[calc(100%-2.5rem)] w-px",
                  config.line
                )}
              />
            )}
            <div
              className={cn(
                "z-10 flex size-10 shrink-0 items-center justify-center rounded-full border-2",
                config.ring
              )}
            >
              <Icon className={cn("size-4.5", step.status === "running" && "animate-spin")} />
            </div>
            <div className="flex flex-1 flex-col gap-1 pt-1.5">
              <div className="flex items-center justify-between gap-3">
                <h3 className="text-sm font-semibold text-foreground">{step.title}</h3>
                <div className="flex items-center gap-2">
                  {step.duration && (
                    <span className="text-xs text-muted-foreground">{step.duration}</span>
                  )}
                  <span className={cn("text-xs font-medium", config.labelClass)}>
                    {config.label}
                  </span>
                </div>
              </div>
              <p className="text-sm text-muted-foreground">{step.description}</p>
              {step.detail && (
                <p className="mt-1 rounded-md bg-secondary/40 px-3 py-2 font-mono text-xs text-muted-foreground">
                  {step.detail}
                </p>
              )}
            </div>
          </li>
        )
      })}
    </ol>
  )
}
