import { useState, type FormEvent } from "react"
import { Link, useNavigate } from "react-router-dom"
import { ShieldCheck, Mail, Lock, User, ArrowRight, Cpu, Activity, CheckCircle2 } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { ScoreRing } from "@/components/shared/ScoreRing"
import { GoogleSignInButton } from "@/components/auth/GoogleSignInButton"
import { useAuth } from "@/context/AuthContext"

export default function Register() {
  const navigate = useNavigate()
  const { register, loginWithGoogle } = useAuth()
  const [name, setName] = useState("")
  const [email, setEmail] = useState("")
  const [password, setPassword] = useState("")
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    setLoading(true)
    setError(null)
    try {
      await register(name, email, password)
      navigate("/dashboard")
    } catch (err) {
      setError(err instanceof Error ? err.message : "Registration failed")
    } finally {
      setLoading(false)
    }
  }

  // POST /auth/google signs in *or* signs up in one step (see
  // app/api/auth.py::google_login / AuthService.authenticate_google) —
  // there's no separate "register with Google" endpoint to call, so this
  // is the exact same handler Login.tsx uses, not a second implementation.
  async function handleGoogleCredential(idToken: string) {
    setError(null)
    try {
      await loginWithGoogle(idToken)
      navigate("/dashboard")
    } catch (err) {
      setError(err instanceof Error ? err.message : "Google sign-in failed")
    }
  }

  return (
    <div className="grid min-h-svh lg:grid-cols-2">
      {/* Left — form */}
      <div className="relative flex flex-col justify-between px-8 py-10 sm:px-16">
        <div className="flex items-center gap-2.5">
          <div className="flex size-9 items-center justify-center rounded-lg bg-primary/15 text-primary glow-primary">
            <ShieldCheck className="size-5" />
          </div>
          <div className="flex flex-col leading-none">
            <span className="text-sm font-semibold tracking-tight text-foreground">AIRS</span>
            <span className="text-[11px] text-muted-foreground">Reliability System</span>
          </div>
        </div>

        <div className="mx-auto flex w-full max-w-sm flex-col gap-8">
          <div className="flex flex-col gap-2">
            <h1 className="text-2xl font-semibold tracking-tight text-foreground">
              Create your account
            </h1>
            <p className="text-sm text-muted-foreground">
              Start validating production readiness across your AI-assisted projects.
            </p>
          </div>

          <div className="flex flex-col gap-5">
            <GoogleSignInButton onCredential={handleGoogleCredential} />

            <div className="flex items-center gap-3">
              <div className="h-px flex-1 bg-border" />
              <span className="text-xs text-muted-foreground">or continue with email</span>
              <div className="h-px flex-1 bg-border" />
            </div>
          </div>

          <form onSubmit={handleSubmit} className="flex flex-col gap-5">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="name">Name</Label>
              <div className="relative">
                <User className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  id="name"
                  type="text"
                  placeholder="Jane Doe"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className="pl-9"
                  required
                />
              </div>
            </div>

            <div className="flex flex-col gap-1.5">
              <Label htmlFor="email">Email</Label>
              <div className="relative">
                <Mail className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  id="email"
                  type="email"
                  placeholder="you@company.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="pl-9"
                  required
                />
              </div>
            </div>

            <div className="flex flex-col gap-1.5">
              <Label htmlFor="password">Password</Label>
              <div className="relative">
                <Lock className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  id="password"
                  type="password"
                  placeholder="At least 8 characters"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="pl-9"
                  minLength={8}
                  required
                />
              </div>
            </div>

            {error && <p className="text-sm text-destructive">{error}</p>}

            <Button type="submit" size="lg" className="w-full" disabled={loading}>
              {loading ? "Creating account…" : "Create Account"}
              {!loading && <ArrowRight className="size-4" />}
            </Button>
          </form>

          <p className="text-center text-xs text-muted-foreground">
            Already have an account?{" "}
            <Link to="/login" className="font-medium text-primary hover:underline">
              Sign in
            </Link>
          </p>
        </div>

        <p className="text-xs text-muted-foreground">
          © 2026 AIRS — Production Readiness Assessment Framework
        </p>
      </div>

      {/* Right — illustration */}
      <div className="relative hidden overflow-hidden border-l border-border bg-[#0a0d16] lg:flex lg:flex-col lg:justify-center lg:px-16">
        <div className="absolute inset-0 bg-grid-fade" />
        <div
          className="absolute -top-24 right-0 size-105 rounded-full opacity-30 blur-3xl"
          style={{ background: "radial-gradient(circle, var(--color-primary), transparent 70%)" }}
        />
        <div
          className="absolute bottom-0 left-0 size-90 rounded-full opacity-20 blur-3xl"
          style={{ background: "radial-gradient(circle, var(--color-accent), transparent 70%)" }}
        />

        <div className="relative z-10 flex flex-col gap-8">
          <div className="flex flex-col gap-3">
            <h2 className="max-w-md text-3xl font-semibold leading-tight tracking-tight text-foreground">
              Know if your AI-assisted code is ready for production.
            </h2>
            <p className="max-w-sm text-sm text-muted-foreground">
              AIRS combines static analysis, sandboxed execution, and runtime profiling into a
              single production readiness score.
            </p>
          </div>

          <div className="card-gradient flex flex-col gap-5 rounded-xl border border-border p-5 shadow-2xl">
            <div className="flex items-center justify-between">
              <div className="flex flex-col">
                <span className="text-xs text-muted-foreground">Deployment Confidence</span>
                <span className="text-2xl font-semibold text-foreground">84%</span>
              </div>
              <ScoreRing value={84} size={56} strokeWidth={5} tone="primary">
                <CheckCircle2 className="size-5 text-primary" />
              </ScoreRing>
            </div>

            <div className="grid grid-cols-2 gap-3">
              {[
                { label: "Security", value: 90, tone: "success" as const },
                { label: "Runtime Stability", value: 81, tone: "primary" as const },
                { label: "Architecture", value: 78, tone: "cyan" as const },
                { label: "Maintainability", value: 87, tone: "success" as const },
              ].map((item) => (
                <div
                  key={item.label}
                  className="flex items-center gap-2 rounded-lg bg-secondary/30 px-3 py-2"
                >
                  <ScoreRing value={item.value} size={28} strokeWidth={3} tone={item.tone} />
                  <div className="flex flex-col leading-tight">
                    <span className="text-xs font-medium text-foreground">{item.value}%</span>
                    <span className="text-[10px] text-muted-foreground">{item.label}</span>
                  </div>
                </div>
              ))}
            </div>

            <div className="flex items-center gap-2 rounded-lg border border-primary/20 bg-primary/10 px-3 py-2.5">
              <Activity className="size-4 text-primary" />
              <span className="text-xs text-foreground">
                Sandbox profiling detected stable throughput under 1.2k req/s
              </span>
            </div>
          </div>

          <div className="flex items-center gap-6 text-xs text-muted-foreground">
            <div className="flex items-center gap-1.5">
              <Cpu className="size-3.5" /> Static Analysis
            </div>
            <div className="flex items-center gap-1.5">
              <Activity className="size-3.5" /> Runtime Profiling
            </div>
            <div className="flex items-center gap-1.5">
              <ShieldCheck className="size-3.5" /> Security Scan
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
