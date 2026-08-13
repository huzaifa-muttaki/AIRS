import { useRef, useState, type DragEvent } from "react"
import { useNavigate } from "react-router-dom"
import {
  UploadCloud,
  GitFork,
  FileArchive,
  ArrowRight,
  X,
  CheckCircle2,
} from "lucide-react"

import { AppShell } from "@/components/layout/AppShell"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"
import { Badge } from "@/components/ui/badge"
import { LoadingState } from "@/components/common/LoadingState"
import { ErrorState } from "@/components/common/ErrorState"
import { Reveal } from "@/components/motion/Reveal"
import { cn } from "@/lib/utils"
import { useUploadProject } from "@/hooks/queries/useProjects"
import { useStartValidation } from "@/hooks/queries/useValidationJob"

const SUPPORTED_TECH = [
  { name: "Python", detail: "3.9 – 3.12" },
  { name: "FastAPI", detail: "0.100+" },
  { name: "Docker", detail: "Compose & Dockerfile" },
]

/** Transient, client-side detail about the file the user picked — not part of the persisted Project record. */
interface SelectedSource {
  label: string
  sizeLabel: string
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export default function UploadProject() {
  const navigate = useNavigate()
  const inputRef = useRef<HTMLInputElement>(null)
  const [isDragging, setIsDragging] = useState(false)
  const [selectedSource, setSelectedSource] = useState<SelectedSource | null>(null)
  const [showGithubInput, setShowGithubInput] = useState(false)
  const [githubUrl, setGithubUrl] = useState("")

  const uploadMutation = useUploadProject()
  const startValidationMutation = useStartValidation()

  function uploadZip(file: File) {
    setSelectedSource({ label: file.name, sizeLabel: formatFileSize(file.size) })
    uploadMutation.mutate({
      name: file.name.replace(/\.zip$/i, ""),
      source: "zip",
      sourceRef: file.name,
      file,
    })
  }

  function uploadGithub(url: string) {
    const trimmed = url.trim()
    if (!trimmed) return
    const name = trimmed.replace(/\/+$/, "").split("/").pop() || trimmed
    setSelectedSource({ label: trimmed, sizeLabel: "—" })
    uploadMutation.mutate({ name, source: "github", sourceRef: trimmed })
  }

  function handleDrop(e: DragEvent) {
    e.preventDefault()
    setIsDragging(false)
    const file = e.dataTransfer.files?.[0]
    if (file) uploadZip(file)
  }

  function handleStartAnalysis() {
    if (!uploadMutation.data) return
    startValidationMutation.mutate(uploadMutation.data, {
      onSuccess: (job) => navigate(`/analysis/${job.id}`),
    })
  }

  const project = uploadMutation.data

  return (
    <AppShell
      title="Upload Project"
      description="Add a new project to begin production readiness analysis"
    >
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
                  : "border-border bg-secondary/10 hover:border-primary/50 hover:bg-secondary/20"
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
                <p className="text-base font-medium text-foreground">
                  Drag and drop your project archive
                </p>
                <p className="text-sm text-muted-foreground">
                  or click to browse — supports .zip archives up to 500MB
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
                  onClick={(e) => {
                    e.stopPropagation()
                    setShowGithubInput((v) => !v)
                  }}
                >
                  <GitFork /> Import GitHub Repository
                </Button>
              </div>

              {showGithubInput && (
                <div
                  className="flex w-full max-w-md items-center gap-2 pt-2"
                  onClick={(e) => e.stopPropagation()}
                >
                  <input
                    type="text"
                    value={githubUrl}
                    onChange={(e) => setGithubUrl(e.target.value)}
                    placeholder="github.com/org/repo"
                    className="h-9 flex-1 rounded-md border border-border bg-background px-3 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                  />
                  <Button
                    size="sm"
                    onClick={() => uploadGithub(githubUrl)}
                    disabled={!githubUrl.trim()}
                  >
                    Import
                  </Button>
                </div>
              )}
            </div>

            {uploadMutation.isPending && <LoadingState label="Uploading project…" />}
            {uploadMutation.isError && (
              <ErrorState
                message={uploadMutation.error.message}
                onRetry={() => uploadMutation.reset()}
              />
            )}

            <Card>
              <CardHeader>
                <CardTitle>Supported Technologies</CardTitle>
                <CardDescription>
                  AIRS currently analyzes the following stacks with full engine support
                </CardDescription>
              </CardHeader>
              <CardContent className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                {SUPPORTED_TECH.map((tech) => (
                  <div
                    key={tech.name}
                    className="flex flex-col gap-1 rounded-lg border border-border/70 bg-secondary/20 px-4 py-3"
                  >
                    <span className="text-sm font-semibold text-foreground">{tech.name}</span>
                    <span className="text-xs text-muted-foreground">{tech.detail}</span>
                  </div>
                ))}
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
                    {selectedSource?.label}
                  </span>
                </div>
                <div className="flex flex-col gap-0.5 rounded-lg bg-secondary/20 px-3.5 py-3">
                  <span className="text-xs text-muted-foreground">Framework</span>
                  <span className="text-sm font-semibold text-foreground">{project.framework}</span>
                </div>
                <div className="flex flex-col gap-0.5 rounded-lg bg-secondary/20 px-3.5 py-3">
                  <span className="text-xs text-muted-foreground">Lines of Code</span>
                  <span className="text-sm font-semibold text-foreground">
                    {project.linesOfCode.toLocaleString()}
                  </span>
                </div>
                <div className="flex flex-col gap-0.5 rounded-lg bg-secondary/20 px-3.5 py-3">
                  <span className="text-xs text-muted-foreground">Language</span>
                  <span className="text-sm font-semibold text-foreground">{project.language}</span>
                </div>
              </div>

              <div className="flex flex-col gap-2">
                <span className="text-xs font-medium text-muted-foreground">
                  Detected Technologies
                </span>
                <div className="flex flex-wrap gap-2">
                  {project.techStack.map((tech) => (
                    <Badge key={tech} variant="secondary">
                      {tech}
                    </Badge>
                  ))}
                </div>
              </div>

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
