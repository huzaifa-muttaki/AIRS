import type { ReactNode } from "react"

import { cn } from "@/lib/utils"

const TONE_COLORS: Record<string, string> = {
  primary: "var(--color-primary)",
  cyan: "var(--color-accent)",
  success: "var(--color-success)",
  warning: "var(--color-warning)",
  destructive: "var(--color-destructive)",
}

export function ScoreRing({
  value,
  size = 56,
  strokeWidth = 5,
  tone = "primary",
  className,
  children,
}: {
  /** `null` renders an empty ring — the score was never measured, not zero. */
  value: number | null
  size?: number
  strokeWidth?: number
  tone?: keyof typeof TONE_COLORS
  className?: string
  children?: ReactNode
}) {
  const radius = (size - strokeWidth) / 2
  const circumference = 2 * Math.PI * radius
  const offset = value === null ? circumference : circumference - (Math.min(value, 100) / 100) * circumference

  return (
    <div
      className={cn("relative shrink-0", className)}
      style={{ width: size, height: size }}
    >
      <svg width={size} height={size} className="-rotate-90">
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke="var(--color-secondary)"
          strokeWidth={strokeWidth}
        />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke={TONE_COLORS[tone]}
          strokeWidth={strokeWidth}
          strokeDasharray={circumference}
          strokeDashoffset={offset}
          strokeLinecap="round"
          className="transition-[stroke-dashoffset] duration-700 ease-out"
        />
      </svg>
      <div className="absolute inset-0 flex items-center justify-center">
        {children}
      </div>
    </div>
  )
}
