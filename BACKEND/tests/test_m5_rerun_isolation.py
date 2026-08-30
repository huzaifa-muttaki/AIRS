"""
M5 Part 7 / Part 8 — re-run and concurrent-analysis isolation.

The pipeline keys every artifact (AnalysisResult, Finding, ValidationReport,
ValidationMatrix, readiness score) on job_id, and each job gets a fresh
job_id. These tests lock in that a second run — or a concurrent run —
can never inherit or overwrite a first run's evidence, and that a
historical matrix is immutable once written.
"""

from datetime import datetime, timezone

from app.analysis.deployment.contracts import CheckResult
from app.analysis.deployment.evaluator import EvaluationResult
from app.analysis.deployment.readiness_score import compute_readiness_score
from app.models.enums import (
    CheckCategory,
    CheckStatus,
    DeploymentReadinessVerdict,
    JobStatus,
    PipelineStage,
    ProjectSource,
)
from app.models.project import Project
from app.models.project_file import ProjectFile
from app.models.user import User
from app.models.validation_job import ValidationJob
from app.services.deployment_validation_service import DeploymentValidationService

_NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _user(db, email="rerun@example.com"):
    u = User(email=email, hashed_password="x", name="R")
    db.add(u)
    db.flush()
    return u


def _project(db, owner):
    p = Project(name="p", owner_id=owner.id)
    db.add(p)
    db.flush()
    pf = ProjectFile(project_id=p.id, storage_key="k", original_filename="p.zip", size_bytes=1,
                     checksum_sha256="c", source=ProjectSource.ZIP, source_ref="p.zip")
    db.add(pf)
    db.flush()
    return p, pf


def _job(db, project, pf, owner):
    j = ValidationJob(project_id=project.id, project_file_id=pf.id, created_by=owner.id,
                      status=JobStatus.RUNNING, current_stage=PipelineStage.QUEUED, started_at=_NOW)
    db.add(j)
    db.flush()
    return j


def _check(cid, status, *, blocking=True, advisory=False, category=CheckCategory.BUILD):
    return CheckResult(cid, category, status, True, blocking and not advisory, "s", {}, _NOW, _NOW, 0,
                       advisory=advisory)


_HEALTHY = [
    _check("build.build", CheckStatus.PASS),
    _check("startup.startup", CheckStatus.PASS),
    _check("health.health_check", CheckStatus.PASS),
    _check("dependencies.install", CheckStatus.PASS, category=CheckCategory.DEPENDENCIES),
    _check("dependencies.vulnerabilities", CheckStatus.PASS, blocking=False, advisory=True,
           category=CheckCategory.DEPENDENCIES),
    _check("security.static", CheckStatus.PASS, blocking=False, category=CheckCategory.SECURITY),
    _check("tests.execution", CheckStatus.PASS, category=CheckCategory.TESTS),
]
_BROKEN = [
    _check("build.build", CheckStatus.FAIL),
    _check("startup.startup", CheckStatus.NOT_ASSESSED),
]


def test_second_run_does_not_inherit_first_runs_matrix_or_score(db_session):
    owner = _user(db_session)
    project, pf = _project(db_session, owner)

    job1 = _job(db_session, project, pf, owner)
    rs1 = compute_readiness_score(_HEALTHY, static_outcomes=["analyzed"], static_finding_density=0.0)
    DeploymentValidationService.persist(
        db_session, job1, _HEALTHY,
        EvaluationResult(DeploymentReadinessVerdict.READY, "all pass"), rs1,
    )

    job2 = _job(db_session, project, pf, owner)
    rs2 = compute_readiness_score(_BROKEN, static_outcomes=["analyzed"])
    DeploymentValidationService.persist(
        db_session, job2, _BROKEN,
        EvaluationResult(DeploymentReadinessVerdict.NOT_READY, "build.build failed"), rs2,
    )

    m1 = DeploymentValidationService.get_for_job(db_session, job1.id, owner)
    m2 = DeploymentValidationService.get_for_job(db_session, job2.id, owner)

    # job 1's matrix is untouched by job 2
    assert m1.verdict == DeploymentReadinessVerdict.READY
    assert m1.readiness_score == rs1.score
    assert {c.check_id for c in m1.checks} == {c.check_id for c in _HEALTHY}

    # job 2 has its own, different evidence — not job 1's
    assert m2.verdict == DeploymentReadinessVerdict.NOT_READY
    assert m2.readiness_score is None  # broken build -> low or None; here None (thin)
    assert {c.check_id for c in m2.checks} == {c.check_id for c in _BROKEN}
    assert m1.id != m2.id


def test_re_persisting_the_same_job_replaces_in_place_never_duplicates(db_session):
    owner = _user(db_session, "rep@example.com")
    project, pf = _project(db_session, owner)
    job = _job(db_session, project, pf, owner)

    DeploymentValidationService.persist(
        db_session, job, _BROKEN, EvaluationResult(DeploymentReadinessVerdict.NOT_READY, "x"), None
    )
    rs = compute_readiness_score(_HEALTHY, static_outcomes=["analyzed"], static_finding_density=0.0)
    DeploymentValidationService.persist(
        db_session, job, _HEALTHY, EvaluationResult(DeploymentReadinessVerdict.READY, "y"), rs
    )

    from app.models.deployment_validation import ValidationMatrix

    matrices = db_session.query(ValidationMatrix).filter(ValidationMatrix.job_id == job.id).all()
    assert len(matrices) == 1  # replaced, not appended
    assert matrices[0].verdict == DeploymentReadinessVerdict.READY
    assert len(matrices[0].checks) == len(_HEALTHY)  # old checks cleared


def test_two_projects_concurrent_persist_do_not_cross_contaminate(db_session):
    owner = _user(db_session, "conc@example.com")
    pa, pfa = _project(db_session, owner)
    pb, pfb = _project(db_session, owner)
    ja = _job(db_session, pa, pfa, owner)
    jb = _job(db_session, pb, pfb, owner)

    DeploymentValidationService.persist(
        db_session, ja, _HEALTHY, EvaluationResult(DeploymentReadinessVerdict.READY, "a"),
        compute_readiness_score(_HEALTHY, static_outcomes=["analyzed"], static_finding_density=0.0),
    )
    DeploymentValidationService.persist(
        db_session, jb, _BROKEN, EvaluationResult(DeploymentReadinessVerdict.NOT_READY, "b"), None
    )

    ma = DeploymentValidationService.get_for_job(db_session, ja.id, owner)
    mb = DeploymentValidationService.get_for_job(db_session, jb.id, owner)
    assert ma.project_id == pa.id and mb.project_id == pb.id
    assert ma.verdict == DeploymentReadinessVerdict.READY
    assert mb.verdict == DeploymentReadinessVerdict.NOT_READY
