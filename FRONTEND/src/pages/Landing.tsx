import { useRef } from "react"
import { useNavigate } from "react-router-dom"
import {
  ShieldCheck,
  ArrowRight,
  ScanSearch,
  GitBranch,
  Box,
  Activity,
  Layers,
  Gauge,
  Sparkles,
  CheckCircle2,
  GitFork,
} from "lucide-react"

import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { ScoreRing } from "@/components/shared/ScoreRing"
import { Reveal } from "@/components/motion/Reveal"
import { Stagger, StaggerItem } from "@/components/motion/Stagger"

const PIPELINE_STAGES = [
  {
    icon: ScanSearch,
    title: "Static Analysis",
    description: "Scans source for security issues, complexity, and code smells before anything runs.",
  },
  {
    icon: GitBranch,
    title: "Dependency Validation",
    description: "Resolves the dependency graph and flags outdated or vulnerable packages.",
  },
  {
    icon: Box,
    title: "Sandbox Execution",
    description: "Builds the project and deploys it to an isolated, disposable environment.",
  },
  {
    icon: Activity,
    title: "Runtime Monitoring",
    description: "Load-tests the running build while capturing CPU, memory, and latency.",
  },
  {
    icon: Layers,
    title: "Engineering Signal Aggregation",
    description: "Combines every category of finding into one weighted set of signals.",
  },
  {
    icon: Gauge,
    title: "Deployment Confidence",
    description: "A single, defensible score — computed from measured engineering signals, not a guess.",
  },
  {
    icon: Sparkles,
    title: "AI Explanation",
    description: "Plain-language explanations of what was found — the AI explains, it doesn't score.",
  },
]

const WORKFLOW_STEPS = [
  "Project",
  "Validation",
  "Engineering Signals",
  "Deployment Confidence",
  "Findings",
  "Recommended Action",
]

export default function Landing() {
  const navigate = useNavigate()
  const howItWorksRef = useRef<HTMLDivElement>(null)

  function scrollToHowItWorks() {
    howItWorksRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })
  }

  return (
    <div className="min-h-svh bg-background">
      {/* Public nav */}
      <header className="sticky top-0 z-30 border-b border-border bg-background/80 backdrop-blur-md">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-6">
          <div className="flex items-center gap-2.5">
            <div className="flex size-8 items-center justify-center rounded-lg bg-secondary text-foreground">
              <ShieldCheck className="size-4.5" />
            </div>
            <span className="text-sm font-semibold tracking-tight text-foreground">AIRS</span>
          </div>
          <nav className="hidden items-center gap-8 sm:flex">
            <button
              onClick={scrollToHowItWorks}
              className="text-sm text-muted-foreground transition-colors hover:text-foreground"
            >
              How it Works
            </button>
          </nav>
          <Button variant="outline" size="sm" onClick={() => navigate("/login")}>
            Sign In
          </Button>
        </div>
      </header>

      {/* Hero */}
      <section className="relative overflow-hidden border-b border-border">
        <div className="absolute inset-0 bg-grid-fade" />
        <div className="relative mx-auto grid max-w-6xl gap-12 px-6 py-20 lg:grid-cols-2 lg:items-center lg:py-28">
          <Reveal>
            <div className="flex flex-col gap-6">
              <Badge variant="outline" className="w-fit text-muted-foreground">
                Production Readiness Validation Platform
              </Badge>
              <h1 className="text-4xl font-semibold tracking-tight text-foreground sm:text-5xl">
                AI can write software fast.
                <br />
                Deployment still has to be earned.
              </h1>
              <p className="max-w-md text-base leading-relaxed text-muted-foreground">
                AIRS validates AI-assisted software the way a senior engineer would — static
                analysis, sandboxed execution, and runtime monitoring, aggregated into one
                Deployment Confidence score before it reaches production.
              </p>
              <div className="flex flex-wrap items-center gap-3 pt-2">
                <Button size="lg" onClick={() => navigate("/login")}>
                  Analyze Your Project <ArrowRight className="size-4" />
                </Button>
                <Button size="lg" variant="outline" onClick={scrollToHowItWorks}>
                  See How AIRS Works
                </Button>
              </div>
              <div className="flex items-center gap-2 pt-4 text-xs text-muted-foreground">
                <CheckCircle2 className="size-3.5" />
                Built for Python, JavaScript/TypeScript, Java, and Docker-based services
              </div>
            </div>
          </Reveal>

          <Reveal delay={0.1}>
            <div className="rounded-2xl border border-border bg-card shadow-2xl">
              <div className="flex items-center gap-1.5 border-b border-border px-4 py-3">
                <span className="size-2.5 rounded-full bg-muted" />
                <span className="size-2.5 rounded-full bg-muted" />
                <span className="size-2.5 rounded-full bg-muted" />
                <span className="ml-2 text-xs text-muted-foreground">
                  inventory-api · validation report
                </span>
              </div>
              <div className="flex flex-col gap-5 p-6">
                <div className="flex items-center justify-between">
                  <div className="flex flex-col gap-1">
                    <span className="text-xs text-muted-foreground">Deployment Confidence</span>
                    <span className="text-3xl font-semibold text-foreground">84</span>
                  </div>
                  <ScoreRing value={84} size={64} strokeWidth={5} tone="primary">
                    <CheckCircle2 className="size-5 text-primary" />
                  </ScoreRing>
                </div>
                <Badge variant="outline" className="w-fit text-primary border-primary/25 bg-primary/8">
                  Ready for Staging
                </Badge>
                <div className="grid grid-cols-2 gap-3 border-t border-border pt-4">
                  {[
                    { label: "Security", value: 90 },
                    { label: "Runtime Stability", value: 81 },
                    { label: "Architecture Health", value: 78 },
                    { label: "Maintainability", value: 87 },
                  ].map((s) => (
                    <div key={s.label} className="flex flex-col gap-1">
                      <span className="text-xs text-muted-foreground">{s.label}</span>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-secondary">
                        <div className="h-full rounded-full bg-foreground/70" style={{ width: `${s.value}%` }} />
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </Reveal>
        </div>
      </section>

      {/* Pipeline */}
      <section ref={howItWorksRef} className="mx-auto max-w-6xl px-6 py-20">
        <Reveal>
          <div className="mx-auto max-w-2xl text-center">
            <h2 className="text-3xl font-semibold tracking-tight text-foreground">
              Comprehensive validation. One confidence score.
            </h2>
            <p className="mt-3 text-muted-foreground">
              AIRS runs every AI-assisted project through the same seven-stage pipeline, then
              rolls the results into a single number you can defend to your team.
            </p>
          </div>
        </Reveal>

        <Stagger className="mt-12 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {PIPELINE_STAGES.map((stage) => (
            <StaggerItem key={stage.title}>
              <div className="flex h-full flex-col gap-3 rounded-xl border border-border bg-card p-5">
                <div className="flex size-9 items-center justify-center rounded-lg bg-secondary text-foreground">
                  <stage.icon className="size-4.5" />
                </div>
                <h3 className="text-sm font-semibold text-foreground">{stage.title}</h3>
                <p className="text-sm leading-relaxed text-muted-foreground">{stage.description}</p>
              </div>
            </StaggerItem>
          ))}
        </Stagger>
      </section>

      {/* Workflow story */}
      <section className="border-y border-border bg-card/40">
        <div className="mx-auto max-w-6xl px-6 py-20">
          <Reveal>
            <div className="mx-auto max-w-2xl text-center">
              <h2 className="text-3xl font-semibold tracking-tight text-foreground">
                One question, answered clearly.
              </h2>
              <p className="mt-3 text-muted-foreground">
                Every project moves through the same path — from upload to a decision you can
                act on.
              </p>
            </div>
          </Reveal>

          <Reveal delay={0.1}>
            <div className="mt-12 flex flex-col items-stretch gap-2 sm:flex-row sm:items-center sm:justify-between">
              {WORKFLOW_STEPS.map((step, i) => (
                <div key={step} className="flex flex-1 items-center gap-2">
                  <div className="flex flex-1 items-center gap-3 rounded-lg border border-border bg-card px-4 py-3">
                    <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-secondary text-xs font-medium text-foreground">
                      {i + 1}
                    </span>
                    <span className="text-sm font-medium text-foreground">{step}</span>
                  </div>
                  {i < WORKFLOW_STEPS.length - 1 && (
                    <ArrowRight className="hidden size-4 shrink-0 text-muted-foreground sm:block" />
                  )}
                </div>
              ))}
            </div>
          </Reveal>
        </div>
      </section>

      {/* Closing CTA */}
      <Reveal as="section" className="mx-auto max-w-6xl px-6 py-20">
        <div className="flex flex-col items-center gap-5 rounded-2xl border border-border bg-card px-6 py-16 text-center">
          <h2 className="text-3xl font-semibold tracking-tight text-foreground">
            Ready to validate your project?
          </h2>
          <p className="max-w-md text-muted-foreground">
            Upload a repository and get a Deployment Confidence score in minutes — no credit
            card required.
          </p>
          <Button size="lg" onClick={() => navigate("/login")}>
            Get Started Free <ArrowRight className="size-4" />
          </Button>
        </div>
      </Reveal>

      {/* Footer */}
      <footer className="border-t border-border">
        <div className="mx-auto flex max-w-6xl flex-col items-center justify-between gap-4 px-6 py-8 sm:flex-row">
          <div className="flex items-center gap-2 text-sm text-muted-foreground">
            <ShieldCheck className="size-4" />
            AIRS — Production Readiness Validation Platform
          </div>
          <div className="flex items-center gap-4 text-muted-foreground">
            <GitFork className="size-4" />
            <span className="text-xs">© 2026 AIRS. All rights reserved.</span>
          </div>
        </div>
      </footer>
    </div>
  )
}
