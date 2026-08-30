<#
.SYNOPSIS
    Starts AIRS's local development stack in one command.

.DESCRIPTION
    Single source of truth for "how AIRS starts locally" - replaces the
    manual multi-terminal process in README.md (sections 4, 6, 7) with
    one script, so the correct worker queue subscription is never
    something a human has to remember to type.

    Starts, in order:
      1. Postgres + Redis (docker-compose.dev.yml), waiting for both to
         report healthy.
      2. The API (uvicorn), in its own window.
      2b. Celery Beat, in its own window - drives the sandbox janitor
         sweep AND the stalled-job watchdog (reconcile_stale_jobs_task),
         which force-fails a job whose worker died mid-run so the
         frontend never polls a frozen progress bar forever.
      3. The Celery worker, in its own window - subscribed to BOTH the
         default "celery" queue AND the dedicated "sandbox" queue
         (BACKEND_ARCHITECTURE.md section 7: sandbox_execution_task and
         runtime_analysis_task are deliberately routed to "sandbox",
         separate from the lightweight default-queue stages, for bounded
         concurrency - see app/worker/celery_app.py's task_routes). A
         worker started without "-Q celery,sandbox" silently never
         consumes sandbox-routed tasks; jobs then stall forever at
         Sandbox Execution while looking otherwise healthy. This script
         exists specifically so that can't happen by omission.

         Runs with "--pool=solo", confirmed necessary on this platform:
         Celery's default "prefork" pool relies on POSIX fork(), which
         native Windows Python does not have. billiard (Celery's fork
         emulation layer) starts without an immediate error, accepts
         connections, and even drains a few queued messages, but then
         silently stalls partway through a real backlog with no
         exception logged anywhere - which is exactly the failure mode
         that produced the original "stuck at Sandbox Execution" report,
         confirmed by direct A/B testing against this exact job. "solo"
         is Celery's own documented recommendation for Windows.

    Each process runs in its own PowerShell window (matching the
    existing "separate terminal" mental model from the README) so it's
    easy to see its logs and stop it individually. Closing this
    launcher script does not stop the spawned windows.

    4. Self-check: after the worker window is launched, this script
       tails the worker's own log for a few seconds and confirms its
       startup banner actually lists both "celery" and "sandbox" under
       [queues]. This exists because the queue-subscription bug has
       recurred once already NOT through this script or README (both
       were already correct) but through a stray, ad-hoc worker
       manually typed into a terminal without "-Q celery,sandbox" -
       which then ran silently, looking exactly as healthy as a correct
       worker until a real job stalled at Sandbox Execution. This
       script cannot prevent a human from typing a bad command in some
       other window, but it can refuse to let ITS OWN launch report
       success if the worker it just started isn't actually subscribed
       to both queues.

.EXAMPLE
    cd BACKEND
    .\start-dev.ps1
#>

$ErrorActionPreference = "Stop"
$backendRoot = $PSScriptRoot

function Wait-ContainerHealthy($name, $timeoutSeconds = 60) {
    $deadline = (Get-Date).AddSeconds($timeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $status = (& docker inspect -f "{{.State.Health.Status}}" $name 2>$null)
        if ($status -eq "healthy") { return $true }
        Start-Sleep -Seconds 2
    }
    return $false
}

Write-Host "==> Starting Postgres + Redis (docker-compose.dev.yml)..." -ForegroundColor Cyan
docker compose -f "$backendRoot\docker-compose.dev.yml" up -d

Write-Host "==> Waiting for Postgres + Redis to report healthy..." -ForegroundColor Cyan
$pgOk = Wait-ContainerHealthy "backend-postgres-1"
$redisOk = Wait-ContainerHealthy "backend-redis-1"
if (-not ($pgOk -and $redisOk)) {
    Write-Warning "Postgres/Redis did not report healthy within 60s - continuing anyway. Check: docker compose -f docker-compose.dev.yml ps"
} else {
    Write-Host "    Postgres and Redis are healthy." -ForegroundColor Green
}

Write-Host "==> Starting the API (uvicorn) in a new window..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$backendRoot'; Write-Host 'AIRS API - http://localhost:8000' -ForegroundColor Cyan; & '$backendRoot\.venv\Scripts\python.exe' -m uvicorn app.main:app --reload --port 8000"
)

Write-Host "==> Starting the Celery worker (queues: celery, sandbox; pool=solo) in a new window..." -ForegroundColor Cyan
$workerLog = "$backendRoot\storage\celery_worker.log"
New-Item -ItemType Directory -Force -Path "$backendRoot\storage" | Out-Null
Remove-Item -Force -ErrorAction SilentlyContinue $workerLog
Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$backendRoot'; Write-Host 'AIRS Celery worker - queues: celery, sandbox (pool=solo)' -ForegroundColor Cyan; & '$backendRoot\.venv\Scripts\python.exe' -m celery -A app.worker.celery_app worker -Q celery,sandbox --pool=solo --loglevel=info 2>&1 | Tee-Object -FilePath '$workerLog'"
)

Write-Host "==> Starting Celery Beat (janitor sweep + stalled-job watchdog) in a new window..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$backendRoot'; Write-Host 'AIRS Celery beat - sandbox janitor + stalled-job watchdog' -ForegroundColor Cyan; & '$backendRoot\.venv\Scripts\python.exe' -m celery -A app.worker.celery_app beat --loglevel=info"
)

Write-Host "==> Verifying the worker actually subscribed to both queues..." -ForegroundColor Cyan
$sawCelery = $false
$sawSandbox = $false
$deadline = (Get-Date).AddSeconds(20)
while ((Get-Date) -lt $deadline -and -not ($sawCelery -and $sawSandbox)) {
    Start-Sleep -Seconds 1
    if (Test-Path $workerLog) {
        $lines = Get-Content $workerLog -ErrorAction SilentlyContinue
        if ($lines -match '\.>\s*celery\b')  { $sawCelery = $true }
        if ($lines -match '\.>\s*sandbox\b') { $sawSandbox = $true }
    }
}

if ($sawCelery -and $sawSandbox) {
    Write-Host "    Confirmed from the worker's own startup banner: consuming celery AND sandbox." -ForegroundColor Green
} else {
    Write-Host ""
    Write-Host "    WARNING: could not confirm both queues from the worker's [queues] banner within 20s." -ForegroundColor Red
    Write-Host "    celery seen: $sawCelery   sandbox seen: $sawSandbox" -ForegroundColor Red
    Write-Host "    Check the worker window and '$workerLog' before trusting sandbox jobs will progress." -ForegroundColor Red
    Write-Host "    Do NOT start a second worker to compensate - close the misbehaving one and re-run this script." -ForegroundColor Red
}

Write-Host ""
Write-Host "AIRS dev stack is starting:" -ForegroundColor Green
Write-Host "  API    -> http://localhost:8000  (docs: http://localhost:8000/docs)"
Write-Host "  Worker -> consuming queues: celery, sandbox (pool=solo)"
Write-Host "  Beat   -> sandbox janitor + stalled-job watchdog"
Write-Host ""
Write-Host "Three new PowerShell windows were opened for the API, the worker, and beat." -ForegroundColor Yellow
Write-Host "Close them (or Ctrl+C inside) to stop those processes. This launcher window can be closed safely." -ForegroundColor Yellow
Write-Host ""
Write-Host "IMPORTANT: this script is the ONLY supported way to start the worker locally." -ForegroundColor Yellow
Write-Host "If you ever type 'celery -A app.worker.celery_app worker ...' by hand in another" -ForegroundColor Yellow
Write-Host "terminal, it is very easy to forget '-Q celery,sandbox' - that worker will run," -ForegroundColor Yellow
Write-Host "look perfectly healthy, and silently never process Sandbox Execution. If you need" -ForegroundColor Yellow
Write-Host "a worker, close any ad-hoc one and re-run .\start-dev.ps1 instead." -ForegroundColor Yellow
