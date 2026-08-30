import { useEffect, useRef, useState } from "react"
import { useQuery } from "@tanstack/react-query"

import { queryKeys } from "@/config/queryKeys"
import { DeploymentValidationService } from "@/services/deploymentValidation.service"
import type { ValidationMatrix } from "@/types/deploymentValidation"

/** Deployment validation runs a real dependency install, a real build and
 * a real startup probe inside a sandbox. For a large project that
 * legitimately takes several minutes — CoreCampus took ~249s (npm
 * install alone was 141s). The backend allows the task up to ~15
 * minutes and *always* persists a matrix when it finishes (success,
 * failure, or "couldn't run"), so the frontend's job is simply to keep
 * polling until that matrix exists or the genuine overall ceiling is
 * reached. It must never give up at 2 minutes, and never fabricate a
 * verdict on timeout. */
const FAST_POLL_MS = 3000
const SLOW_POLL_MS = 15000
/** How long to poll fast before backing off. A typical run finishes well
 * inside this; past it we're in "taking longer than usual" territory. */
const FAST_PHASE_MS = 2 * 60 * 1000
/** Overall ceiling — matches the backend heavy-stage hard timeout (900s)
 * plus margin. Only past this, with still no matrix, do we surface a
 * genuine "did not finish" state. */
const OVERALL_CEILING_MS = 15 * 60 * 1000
/** How often the hook re-renders itself while waiting, so the
 * time-derived states (isSlow / hasGivenUp) flip on schedule even
 * between polls. */
const TICK_MS = 5000

export interface DeploymentReadinessResult {
  /** The real, backend-computed verdict — or null while it doesn't exist
   * yet. The frontend never derives or overrides this. */
  matrix: ValidationMatrix | null
  /** Deployment validation is genuinely still in progress: keep showing a
   * waiting state, the verdict is coming. */
  isValidating: boolean
  /** Still validating, but past a typical run's duration — the UI should
   * say "this is taking longer than usual" rather than stay silent. */
  isSlow: boolean
  /** Past the overall ceiling with no matrix ever arriving — genuinely
   * gave up. Only here does the UI offer "re-run analysis". */
  hasGivenUp: boolean
}

/** Polls the deployment-validation matrix for a specific job (tied to the
 * report being shown, not "latest for project" — those can drift apart
 * after a re-run). Stops the moment a matrix comes back, or after the
 * genuine overall ceiling with nothing. */
export function useDeploymentReadinessByJob(jobId: string | undefined): DeploymentReadinessResult {
  // Elapsed time is measured from when polling for *this* job began, not
  // from first mount — jobId is often undefined for a render or two while
  // the report loads.
  const timer = useRef<{ jobId: string | undefined; startedAt: number }>({
    jobId: undefined,
    startedAt: Date.now(),
  })
  if (timer.current.jobId !== jobId) {
    timer.current = { jobId, startedAt: Date.now() }
  }

  const query = useQuery({
    queryKey: queryKeys.deploymentReadiness.byJob(jobId ?? ""),
    queryFn: () => DeploymentValidationService.getByJobId(jobId as string),
    enabled: Boolean(jobId),
    refetchInterval: (q) => {
      if (q.state.data) return false // matrix arrived — stop polling
      const elapsed = Date.now() - timer.current.startedAt
      if (elapsed >= OVERALL_CEILING_MS) return false // genuine timeout — stop
      return elapsed >= FAST_PHASE_MS ? SLOW_POLL_MS : FAST_POLL_MS
    },
  })

  const matrix = query.data ?? null
  const elapsed = Date.now() - timer.current.startedAt
  const hasGivenUp = Boolean(jobId) && !matrix && elapsed >= OVERALL_CEILING_MS
  const isValidating = Boolean(jobId) && !matrix && !hasGivenUp
  const isSlow = isValidating && elapsed >= FAST_PHASE_MS

  // Re-render on a timer while validating so isSlow / hasGivenUp flip on
  // schedule, not only when a poll happens to land.
  const [, forceTick] = useState(0)
  useEffect(() => {
    if (!isValidating) return
    const id = setInterval(() => forceTick((n) => n + 1), TICK_MS)
    return () => clearInterval(id)
  }, [isValidating])

  return { matrix, isValidating, isSlow, hasGivenUp }
}
