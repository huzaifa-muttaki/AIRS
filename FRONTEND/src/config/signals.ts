import type { LucideIcon } from "lucide-react"
import {
  ShieldCheck,
  Activity,
  Layers,
  Wrench,
  Gauge,
  GitBranch,
  AlertOctagon,
  UserCheck,
  TrendingDown,
} from "lucide-react"

import type { EngineeringSignals } from "@/types/report"

export type SignalKey = keyof EngineeringSignals

export interface SignalDefinition {
  key: SignalKey
  label: string
  icon: LucideIcon
  tone: "primary" | "cyan" | "success" | "warning" | "destructive"
  format: (signals: EngineeringSignals) => string
}

/**
 * Metadata for every engineering signal the Dashboard is capable of
 * showing. A page picks the subset/order it renders (see
 * `Dashboard.tsx`) — this config exists so any current or future page
 * can add a signal tile by referencing a key here instead of duplicating
 * icon/tone/formatting decisions inline.
 */
export const SIGNAL_DEFINITIONS: Record<SignalKey, SignalDefinition> = {
  deploymentConfidence: {
    key: "deploymentConfidence",
    label: "Deployment Confidence",
    icon: Gauge,
    tone: "primary",
    format: (s) => `${s.deploymentConfidence}%`,
  },
  validationStatus: {
    key: "validationStatus",
    label: "Validation Status",
    icon: ShieldCheck,
    tone: "primary",
    format: (s) => s.validationStatus ?? "Not yet scored",
  },
  runtimeStability: {
    key: "runtimeStability",
    label: "Runtime Stability",
    icon: Activity,
    tone: "primary",
    format: (s) => `${s.runtimeStability}%`,
  },
  architectureHealth: {
    key: "architectureHealth",
    label: "Architecture Health",
    icon: Layers,
    tone: "cyan",
    format: (s) => `${s.architectureHealth}%`,
  },
  dependencyHealth: {
    key: "dependencyHealth",
    label: "Dependency Health",
    icon: GitBranch,
    tone: "cyan",
    format: (s) => `${s.dependencyHealth}%`,
  },
  securityScore: {
    key: "securityScore",
    label: "Security",
    icon: ShieldCheck,
    tone: "success",
    format: (s) => `${s.securityScore}%`,
  },
  maintainability: {
    key: "maintainability",
    label: "Maintainability",
    icon: Wrench,
    tone: "success",
    format: (s) => `${s.maintainability}%`,
  },
  resourceEfficiency: {
    key: "resourceEfficiency",
    label: "Resource Efficiency",
    icon: Gauge,
    tone: "cyan",
    format: (s) => `${s.resourceEfficiency}%`,
  },
  technicalDebtScore: {
    key: "technicalDebtScore",
    label: "Technical Debt",
    icon: TrendingDown,
    tone: "warning",
    format: (s) => `${s.technicalDebtScore}%`,
  },
  criticalFindingsCount: {
    key: "criticalFindingsCount",
    label: "Critical Findings",
    icon: AlertOctagon,
    tone: "destructive",
    format: (s) => `${s.criticalFindingsCount}`,
  },
  humanAttentionRequiredCount: {
    key: "humanAttentionRequiredCount",
    label: "Human Attention Required",
    icon: UserCheck,
    tone: "warning",
    format: (s) => `${s.humanAttentionRequiredCount}`,
  },
}
