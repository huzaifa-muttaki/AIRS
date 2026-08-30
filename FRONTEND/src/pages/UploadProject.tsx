import { useRef, useState, type DragEvent } from "react"
import { useNavigate } from "react-router-dom"
import { UploadCloud, GitFork, FileArchive, ArrowRight, X, CheckCircle2, Loader2 } from "lucide-react"

import { AppShell } from "@/components/layout/AppShell"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"
import { Badge } from "@/components/ui/badge"
import { LoadingState } from "@/components/common/LoadingState"
import { ErrorState } from "@/components/common/ErrorState"
import { Reveal } from "@/components/motion/Reveal"
import { cn } from "@/lib/utils"
import { useUploadProject } from "@/hooks/queries/useProjects"
import { useProjectProfile } from "@/hooks/queries/useProjectProfile"
import { useStartValidation } from "@/hooks/queries/useValidationJob"
import { PROJECT_TYPE_LABELS } from "@/types/projectProfile"

/**
 * Language adapters AIRS actually runs deployment checks with — one row
 * per entry in the backend's adapter registry
 * (BACKEND/app/analysis/deployment/adapters.py `_ADAPTERS`).
 */
const SUPPORTED_TECH = [
  { name: "Python", detail: "3.12 (sandbox runtime)" },
  { name: "JavaScript", detail: "Node.js 20" },
  { name: "TypeScript", detail: "Node.js 20" },
  { name: "Java", detail: "Maven · JDK 21" },
  { name: "Static Web", detail: "HTML / CSS / JavaScript" },
]

/** Transient, client-side detail about the file the user picked. */
interface SelectedSource {
  label: string
  sizeLabel: string
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

const MAX_UPLOAD_MB = 500

export default function UploadProject() {
  const navigate = useNavigate()
  const inputRef = useRef<HTMLInputElement>(null)
  const [isDragging, setIsDragging] = useState(false)
  const [selectedSource, setSelectedSource] = useState<SelectedSource | null>(null)
  const [clientError, setClientError] = useState<string | null>(null)

  const uploadMutation = useUploadProject()
  const startValidationMutation = useStartValidation()
  const project = uploadMutation.data
  const { data: profile, isTimedOut: profileTimedOut } = useProjectProfile(project?.id)

  function uploadZip(file: File) {
    setClientError(null)
    if (!file.name.toLowerCase().endsWith(".zip")) {
      setClientError("That doesn't look like a .zip archive. AIRS analyses a zipped copy of your project.")
      return
    }
    if (file.size > MAX_UPLOAD_MB * 1024 * 1024) {
      setClientError(`That archive is ${formatFileSize(file.size)} — the limit is ${MAX_UPLOAD_MB} MB.`)
      return
    }
    setSelectedSource({ label: file.name, sizeLabel: formatFileSize(file.size) })
    uploadMutation.mutate({
      name: file.name.replace(/\.zip$/i, ""),
      source: "zip",
      sourceRef: file.name,
      file,
    })
  }

  function handleDrop(e: DragEvent) {
    e.preventDefault()
    setIsDragging(false)
    const file = e.dataTransfer.files?.[0]
    if (file) uploadZip(file)
  }

  function handleStartAnalysis() {
    if (!project) return
    startValidationMutation.mutate(project, {
      onSuccess: (job) => navigate(`/analysis/${job.id}`),
    })
  }

  const primaryComponent = profile?.components?.[0]

  return (
    <AppShell title="Upload Project" description="Add a new project to begin deployment readiness analysis">
      <Reveal className="mx-auto flex max-w-3xl flex-col gap-6">
        {!project ? (
          <>
            <div
              onDragOver={(e) => {
                e.preventDefault()
                setIsDragging(true)
              }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={handleDrop}
              onClick={() => inputRef.current?.click()}
              className={cn(
                "flex cursor-pointer flex-col items-center justify-center gap-4 rounded-2xl border-2 border-dashed px-8 py-16 text-center transition-colors",
                isDragging
                  ? "border-primary bg-primary/5"
                  : "border-border bg-secondary/10 hover:border-primary/50 hover:bg-secondary/20",
              )}
            >
              <input
                ref={inputRef}
                type="file"
                accept=".zip"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0]
                  if (file) uploadZip(file)
                }}
              />
              <div className="flex size-16 items-center justify-center rounded-2xl bg-primary/10 text-primary">
                <UploadCloud className="size-7" />
              </div>
              <div className="flex flex-col gap-1">
                <p className="text-base font-medium text-foreground">Drag and drop your project archive</p>
                <p className="text-sm text-muted-foreground">
                  or click to browse — supports .zip archives up to {MAX_UPLOAD_MB}MB
                </p>
              </div>
              <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
                <Button
                  onClick={(e) => {
                    e.stopPropagation()
                    inputRef.current?.click()
                  }}
                >
                  <FileArchive /> Upload ZIP
                </Button>
                <Button
                  variant="outline"
                  disabled
                  title="GitHub import isn't available yet"
                  onClick={(e) => e.stopPropagation()}
                >
                  <GitFork /> Import GitHub Repository
                  <Badge variant="outline" className="ml-1.5 text-[10px] text-muted-foreground">
                    Soon
                  </Badge>
                </Button>
              </div>
              <p className="text-xs text-muted-foreground/70">
                GitHub import is coming soon — for now, upload a zipped copy of your project so AIRS can analyse
                the real source.
              </p>
            </div>

            {clientError && <ErrorState message={clientError} onRetry={() => setClientError(null)} />}
            {uploadMutation.isPending && <LoadingState label="Uploading project…" />}
            {uploadMutation.isError && (
              <ErrorState message={uploadMutation.error.message} onRetry={() => uploadMutation.reset()} />
            )}

            <Card>
              <CardHeader>
                <CardTitle>Supported Technologies</CardTitle>
                <CardDescription>
                  AIRS detects the language(s) in your project and runs the matching deployment checks —
                  including multi-component projects (e.g. a Java backend with a React frontend)
                </CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-4">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  {SUPPORTED_TECH.map((tech) => (
                    <div
                      key={tech.name}
                      className="flex flex-col gap-1 rounded-lg border border-border/70 bg-secondary/20 px-4 py-3"
                    >
                      <span className="text-sm font-semibold text-foreground">{tech.name}</span>
                      <span className="text-xs text-muted-foreground">{tech.detail}</span>
                    </div>
                  ))}
                </div>
                <div className="flex items-center justify-between gap-3 rounded-lg border border-border/70 bg-secondary/20 px-4 py-3">
                  <div className="flex flex-col gap-1">
                    <span className="text-sm font-semibold text-foreground">Docker</span>
                    <span className="text-xs text-muted-foreground">
                      Single-container Dockerfile builds (docker-compose projects are detected but not yet
                      built)
                    </span>
                  </div>
                  <Badge variant="outline" className="shrink-0 text-[10px] text-muted-foreground">
                    Project-wide
                  </Badge>
                </div>
              </CardContent>
            </Card>
          </>
        ) : (
          <Card>
            <CardHeader className="flex-row items-start justify-between space-y-0">
              <div className="flex items-center gap-3">
                <div className="flex size-11 items-center justify-center rounded-xl bg-success/12 text-success">
                  <CheckCircle2 className="size-5.5" />
                </div>
                <div className="flex flex-col gap-0.5">
                  <CardTitle className="text-base">{project.name}</CardTitle>
                  <CardDescription>Upload complete — ready for analysis</CardDescription>
                </div>
              </div>
              <button
                onClick={() => {
                  uploadMutation.reset()
                  setSelectedSource(null)
                }}
                className="rounded-md p-1.5 text-muted-foreground transition-colors hover:bg-secondary/50 hover:text-foreground"
              >
                <X className="size-4" />
              </button>
            </CardHeader>
            <CardContent className="flex flex-col gap-5">
              <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                <div className="flex flex-col gap-0.5 rounded-lg bg-secondary/20 px-3.5 py-3">
                  <span className="text-xs text-muted-foreground">Source</span>
                  <span className="truncate text-sm font-semibold text-foreground">
                    {selectedSource?.label ?? "—"}
                  </span>
                </div>
                <div className="flex flex-col gap-0.5 rounded-lg bg-secondary/20 px-3.5 py-3">
                  <span className="text-xs text-muted-foreground">Size</span>
                  <span className="text-sm font-semibold text-foreground">{selectedSource?.sizeLabel ?? "—"}</span>
                </div>
                <div className="flex flex-col gap-0.5 rounded-lg bg-secondary/20 px-3.5 py-3">
                  <span className="text-xs text-muted-foreground">Language</span>
                  <span className="text-sm font-semibold text-foreground">
                    {profile
                      ? (profile.primaryLanguage ?? (profile.components.length > 1 ? "Multiple" : "Not detected"))
                      : profileTimedOut
                        ? "Not detected"
                        : "Detecting…"}
                  </span>
                </div>
                <div className="flex flex-col gap-0.5 rounded-lg bg-secondary/20 px-3.5 py-3">
                  <span className="text-xs text-muted-foreground">Project type</span>
                  <span className="text-sm font-semibold text-foreground">
                    {profile ? PROJECT_TYPE_LABELS[profile.projectType] : profileTimedOut ? "Unknown" : "Detecting…"}
                  </span>
                </div>
              </div>

              {profile ? (
                <div className="flex flex-col gap-3">
                  <div className="flex flex-col gap-2">
                    <span className="text-xs font-medium text-muted-foreground">What AIRS detected</span>
                    <div className="flex flex-wrap gap-2">
                      {profile.framework && <Badge variant="secondary">{profile.framework}</Badge>}
                      {primaryComponent?.dependencyManifest && (
                        <Badge variant="secondary">{primaryComponent.dependencyManifest}</Badge>
                      )}
                      {primaryComponent?.testFramework && (
                        <Badge variant="secondary">{primaryComponent.testFramework}</Badge>
                      )}
                      {profile.dockerDetected && <Badge variant="secondary">Dockerfile</Badge>}
                      {profile.components.length > 1 && (
                        <Badge variant="secondary">{profile.components.length} components</Badge>
                      )}
                      {!profile.framework &&
                        !primaryComponent?.dependencyManifest &&
                        !primaryComponent?.testFramework &&
                        !profile.dockerDetected && (
                          <span className="text-xs italic text-muted-foreground/60">
                            No framework, manifest, tests or Dockerfile detected
                          </span>
                        )}
                    </div>
                  </div>
                  <div className="flex flex-col gap-1 border-t border-border/60 pt-3">
                    <span className="text-xs font-medium text-muted-foreground">Start command AIRS will run</span>
                    <span className="font-mono text-xs text-foreground">
                      {primaryComponent?.startCommand ?? (
                        <span className="italic text-muted-foreground/60">
                          Not confidently detected — AIRS won't start this project as a service
                        </span>
                      )}
                    </span>
                  </div>
                </div>
              ) : (
                !profileTimedOut && (
                  <div className="flex items-center gap-2 text-xs text-muted-foreground">
                    <Loader2 className="size-3.5 animate-spin" /> Detecting project structure…
                  </div>
                )
              )}

              {startValidationMutation.isError && (
                <ErrorState
                  title="Couldn't start validation"
                  message={startValidationMutation.error.message}
                  onRetry={handleStartAnalysis}
                />
              )}

              <Button
                size="lg"
                className="w-full"
                onClick={handleStartAnalysis}
                disabled={startValidationMutation.isPending}
              >
                {startValidationMutation.isPending ? "Starting…" : "Start Analysis"}
                {!startValidationMutation.isPending && <ArrowRight className="size-4" />}
              </Button>
            </CardContent>
          </Card>
        )}
      </Reveal>
    </AppShell>
  )
}
