"""
Tests the one-off rescore script against directly-seeded rows shaped
like the real Askverse report scored under the pre-fix (v1) rules — 100/
Production Ready from zero real coverage. Seeds state, not the pipeline;
SignalAggregator/apply_gates themselves are covered in
test_signal_aggregation.py.
"""

from datetime import datetime, timezone

import app.scripts.rescore_reports as rescore_module
from app.models.analysis_result import AnalysisResult
from app.models.enums import JobStatus, PipelineStage, ProjectSource, RiskLevel, ValidationVerdict
from app.models.project import Project
from app.models.project_file import ProjectFile
from app.models.user import User
from app.models.validation_job import ValidationJob
from app.models.validation_report import ValidationReport


def _seed_buggy_report(db):
    user = User(email="rescore@example.com", hashed_password="x", name="Rescore Test")
    db.add(user)
    db.commit()

    project = Project(owner_id=user.id, name="askverse-like")
    db.add(project)
    db.commit()

    project_file = ProjectFile(
        project_id=project.id,
        storage_key="k",
        original_filename="a.zip",
        size_bytes=1,
        source=ProjectSource.ZIP,
        source_ref="a.zip",
    )
    db.add(project_file)
    db.commit()

    job = ValidationJob(
        project_id=project.id, project_file_id=project_file.id, created_by=user.id, status=JobStatus.COMPLETED
    )
    db.add(job)
    db.commit()

    db.add(
        AnalysisResult(
            job_id=job.id, stage=PipelineStage.STATIC_ANALYSIS, tool_name="pylint", status="ok", raw_output={"files_scanned": 0}
        )
    )
    db.add(
        AnalysisResult(
            job_id=job.id,
            stage=PipelineStage.DEPENDENCY_VALIDATION,
            tool_name="osv",
            status="ok",
            raw_output={"total_dependencies": 0},
        )
    )
    db.commit()

    # The old, buggy report — exactly the Askverse shape under v1.
    report = ValidationReport(
        job_id=job.id,
        project_id=project.id,
        generated_at=datetime.now(timezone.utc),
        lines_analyzed=0,
        cloud_cost_risk=RiskLevel.LOW,
        score_delta_since_last_run=0,
        scoring_profile_version="v1",
        deployment_confidence=100,
        validation_status=ValidationVerdict.PRODUCTION_READY,
        security_score=100,
        architecture_health=100,
        maintainability=100,
        dependency_health=None,
        runtime_stability=None,
        resource_efficiency=None,
        technical_debt_score=100,
        critical_findings_count=0,
        human_attention_required_count=0,
    )
    db.add(report)
    db.commit()

    project.latest_report_id = report.id
    project.deployment_confidence = 100
    project.latest_validation_status = ValidationVerdict.PRODUCTION_READY
    db.add(project)
    db.commit()

    return project.id, report.id


def test_rescore_corrects_the_askverse_shaped_report(db_session, monkeypatch):
    from tests.conftest import TestingSessionLocal

    monkeypatch.setattr(rescore_module, "SessionLocal", TestingSessionLocal)
    project_id, report_id = _seed_buggy_report(db_session)

    count = rescore_module.rescore_all()
    assert count == 1

    db_session.expire_all()
    report = db_session.get(ValidationReport, report_id)
    assert report.deployment_confidence is None
    assert report.validation_status == ValidationVerdict.INSUFFICIENT_EVIDENCE
    assert report.security_score is None
    assert report.architecture_health is None
    assert report.maintainability is None
    assert report.scoring_profile_version == "v2"
    assert report.static_analysis_summary["coverage"] == "no_coverage"

    project = db_session.get(Project, project_id)
    assert project.deployment_confidence is None
    assert project.latest_validation_status == ValidationVerdict.INSUFFICIENT_EVIDENCE


def test_rescore_is_idempotent(db_session, monkeypatch):
    from tests.conftest import TestingSessionLocal

    monkeypatch.setattr(rescore_module, "SessionLocal", TestingSessionLocal)
    _seed_buggy_report(db_session)

    first = rescore_module.rescore_all()
    second = rescore_module.rescore_all()
    assert first == 1
    assert second == 0  # already at v2 — nothing left to rescore


def test_rescore_dry_run_changes_nothing(db_session, monkeypatch):
    from tests.conftest import TestingSessionLocal

    monkeypatch.setattr(rescore_module, "SessionLocal", TestingSessionLocal)
    project_id, report_id = _seed_buggy_report(db_session)

    rescore_module.rescore_all(dry_run=True)

    db_session.expire_all()
    report = db_session.get(ValidationReport, report_id)
    assert report.deployment_confidence == 100
    assert report.scoring_profile_version == "v1"
