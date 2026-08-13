import { Radar, RadarChart, PolarGrid, PolarAngleAxis, PolarRadiusAxis, ResponsiveContainer } from "recharts"

import type { EngineeringSignals } from "@/types/report"

const RADAR_SIGNALS: { key: keyof EngineeringSignals; label: string }[] = [
  { key: "securityScore", label: "Security" },
  { key: "runtimeStability", label: "Runtime" },
  { key: "dependencyHealth", label: "Dependencies" },
  { key: "architectureHealth", label: "Architecture" },
  { key: "maintainability", label: "Maintainability" },
]

/** A calmer alternative to a grid of colored percentage cards — reusable anywhere a report's signals need a single-glance shape. */
export function SignalRadar({ signals }: { signals: EngineeringSignals }) {
  const data = RADAR_SIGNALS.map((s) => ({
    signal: s.label,
    // A null (never-measured) signal renders as a dip to center — the
    // only reasonable degradation without adding dedicated "not
    // measured" UI to a radar chart.
    value: (signals[s.key] as number | null) ?? 0,
  }))

  return (
    <ResponsiveContainer width="100%" height="100%">
      <RadarChart data={data} outerRadius="62%">
        <PolarGrid stroke="var(--color-border)" />
        <PolarAngleAxis
          dataKey="signal"
          tick={{ fill: "var(--color-muted-foreground)", fontSize: 11 }}
        />
        <PolarRadiusAxis domain={[0, 100]} tick={false} axisLine={false} />
        <Radar
          dataKey="value"
          stroke="var(--color-foreground)"
          strokeWidth={2}
          fill="var(--color-foreground)"
          fillOpacity={0.14}
        />
      </RadarChart>
    </ResponsiveContainer>
  )
}
