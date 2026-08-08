import { PIPELINE_STAGES, PIPELINE_STAGE_ORDER } from "@/config/pipeline"
import { projectsStore } from "@/services/mock/projects.mock"
import { reportsStore } from "@/services/mock/reports.mock"
import type { ValidationReport } from "@/types/report"
import type { PipelineStage, StageEvent, ValidationJob } from "@/types/validation"

const jobs = new Map<string, ValidationJob>()

function seedCompletedJob(
  id: string,
  projectId: string,
  projectName: string,
  reportId: string,
  startedAt: string
) {
  const stages: StageEvent[] = PIPELINE_STAGES.map((def) => ({
    stage: def.stage,
    status: "completed",
    startedAt,
    completedAt: startedAt,
  }))
  jobs.set(id, {
    id,
    projectId,
    projectName,
    currentStage: "report_generated",
    outcome: "passed",
    stages,
    startedAt,
    completedAt: startedAt,
    reportId,
  })
}

// Demo projects ship with an already-completed run so Reports/History have data on first load.
seedCompletedJob(
  "job-inventory-api-1",
  "proj-inventory-api",
  "Inventory API",
  "report-inventory-api-1",
  "2026-07-24T14:20:00Z"
)
seedCompletedJob(
  "job-student-erp-1",
  "proj-student-erp",
  "Student ERP",
  "report-student-erp-1",
  "2026-07-23T08:55:00Z"
)
seedCompletedJob(
  "job-ecommerce-1",
  "proj-ecommerce",
  "E-Commerce Platform",
  "report-ecommerce-1",
  "2026-07-22T18:30:00Z"
)

function buildInitialStages(): StageEvent[] {
  return PIPELINE_STAGES.map((def, i) => ({
    stage: def.stage,
    status: i === 0 ? "in_progress" : "pending",
    startedAt: i === 0 ? new Date().toISOString() : undefined,
  }))
}

function cumulativeDurations(): number[] {
  let total = 0
  return PIPELINE_STAGES.map((def) => (total += def.mockDurationMs))
}

/**
 * SIGNAL AGGREGATION BOUNDARY.
 *
 * This is where per-category engineering signals (static analysis,
 * dependency, runtime, security, maintainability, architecture) combine
 * into the report's `EngineeringSignals` block — deploymentConfidence
 * included. Today it just clones a reference report; a real backend
 * replaces the body of this one function with the actual scoring engine.
 * Nothing outside `aggregateEngineeringSignals` should ever compute or
 * shape a signal value — that keeps this the single place the engine
 * plugs into.
 */
function aggregateEngineeringSignals(job: ValidationJob): ValidationReport {
  const template = reportsStore.getById("report-inventory-api-1")!
  return {
    ...template,
    id: `report-${job.projectId}-${Date.now()}`,
    projectId: job.projectId,
    jobId: job.id,
    generatedAt: new Date().toISOString(),
  }
}

/**
 * Simulates a backend advancing a running job over time: derives which
 * stage should be "current" from elapsed time against each stage's
 * configured mock duration, and generates the report once the pipeline
 * completes. This is the only place that fabricates progress — swapping
 * to a real backend means deleting this function and `getById` becomes a
 * plain fetch.
 */
function advance(job: ValidationJob): ValidationJob {
  if (job.currentStage === "report_generated") return job

  const elapsed = Date.now() - new Date(job.startedAt).getTime()
  const thresholds = cumulativeDurations()
  const doneCount = thresholds.filter((t) => elapsed >= t).length

  job.stages = job.stages.map((s, i) => {
    if (i < doneCount) {
      return { ...s, status: "completed", completedAt: s.completedAt ?? new Date().toISOString() }
    }
    if (i === doneCount) {
      return { ...s, status: "in_progress", startedAt: s.startedAt ?? new Date().toISOString() }
    }
    return s
  })

  if (doneCount >= PIPELINE_STAGES.length) {
    job.currentStage = "report_generated"
    job.outcome = "passed"
    job.completedAt = new Date().toISOString()

    if (!job.reportId) {
      const report = aggregateEngineeringSignals(job)
      reportsStore.save(report)
      job.reportId = report.id
      projectsStore.update(job.projectId, {
        latestJobId: job.id,
        latestJobStage: job.currentStage,
        latestReportId: report.id,
        deploymentConfidence: report.signals.deploymentConfidence,
        latestValidationStatus: report.signals.validationStatus,
        cloudCostRisk: report.cloudCostRisk,
        lastValidatedAt: report.generatedAt,
      })
    }
  } else {
    job.currentStage = PIPELINE_STAGE_ORDER[doneCount] as PipelineStage
    projectsStore.update(job.projectId, { latestJobId: job.id, latestJobStage: job.currentStage })
  }

  return job
}

export const validationJobsStore = {
  start(projectId: string, projectName: string): ValidationJob {
    const id = `job-${projectId}-${Date.now()}`
    const job: ValidationJob = {
      id,
      projectId,
      projectName,
      currentStage: PIPELINE_STAGE_ORDER[0] as PipelineStage,
      outcome: null,
      stages: buildInitialStages(),
      startedAt: new Date().toISOString(),
      completedAt: null,
      reportId: null,
    }
    jobs.set(id, job)
    projectsStore.update(projectId, { latestJobId: id, latestJobStage: job.currentStage })
    return job
  },

  getById(id: string): ValidationJob | undefined {
    const job = jobs.get(id)
    if (!job) return undefined
    return advance(job)
  },
}
