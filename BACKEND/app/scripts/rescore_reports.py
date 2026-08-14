"""
One-off, manually-run correction pass for reports scored before the
minimum-coverage fix (see the Askverse false-100 defect: a project with
0 files scanned, 0 dependencies, and no Dockerfile scored 100/Production
Ready under scoring_profile_v1).

Never re-runs any analysis tool — it only re-runs SignalAggregator.compute()
and apply_gates() against each report's already-persisted AnalysisResult/
Finding rows, under the corrected logic + scoring_profile_v2. The
underlying evidence is immutable and untouched; only the derived
signals/verdict on the ValidationReport row (and, for a project's latest
report, the Project's denormalized fields) are overwritten.

Idempotent: only touches reports where scoring_profile_version != "v2",
so re-running is a no-op for anything already corrected. Not wired into
the pipeline, a migration, or any automatic startup path — run by hand:

    python -m app.scripts.rescore_reports [--dry-run]
"""

import argparse

from app.analysis.signals.aggregator import SignalAggregator, apply_gates
from app.analysis.signals.scoring_profile import load_scoring_profile
from app.db.session import SessionLocal
from app.models.enums import ValidationVerdict
from app.models.project import Project
from app.models.validation_report import ValidationReport
from app.services.project_service import ProjectService
from app.worker.tasks import _build_dependency_summary, _build_static_analysis_summary


def rescore_all(dry_run: bool = False) -> int:
    db = SessionLocal()
    rescored = 0
    try:
        profile = load_scoring_profile()
        reports = db.query(ValidationReport).filter(ValidationReport.scoring_profile_version != profile.version).all()

        for report in reports:
            raw = SignalAggregator().compute(db, report.job_id, profile)
            confidence, status = apply_gates(
                raw.deployment_confidence_pre_gates,
                raw.critical_findings_count,
                raw.runtime_stability,
                raw.deployment_confidence_coverage_ratio,
                profile,
            )

            before = (report.deployment_confidence, report.validation_status.value if report.validation_status else None)
            after = (confidence, status)
            print(f"report={report.id} job={report.job_id}: {before} -> {after}")

            if dry_run:
                rescored += 1
                continue

            report.deployment_confidence = confidence
            report.validation_status = ValidationVerdict(status) if status else None
            report.runtime_stability = raw.runtime_stability
            report.architecture_health = raw.architecture_health
            report.dependency_health = raw.dependency_health
            report.security_score = raw.security_score
            report.maintainability = raw.maintainability
            report.resource_efficiency = raw.resource_efficiency
            report.technical_debt_score = raw.technical_debt_score
            report.critical_findings_count = raw.critical_findings_count
            report.human_attention_required_count = raw.human_attention_required_count
            report.static_analysis_summary = _build_static_analysis_summary(db, report.job_id)
            report.dependency_summary = _build_dependency_summary(db, report.job_id)
            report.scoring_profile_version = profile.version
            # score_delta_since_last_run is deliberately left as originally
            # computed — recomputing it correctly would require reprocessing
            # every project's reports in chronological order against each
            # other's rescored values, out of scope for this correction pass.
            db.add(report)

            project = db.get(Project, report.project_id)
            if project is not None and project.latest_report_id == report.id:
                ProjectService.update_latest_run(
                    db,
                    project,
                    deployment_confidence=confidence,
                    validation_status=ValidationVerdict(status) if status else None,
                    cloud_cost_risk=report.cloud_cost_risk,
                )

            db.commit()
            rescored += 1

        return rescored
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Print what would change without writing anything.")
    args = parser.parse_args()

    count = rescore_all(dry_run=args.dry_run)
    verb = "Would rescore" if args.dry_run else "Rescored"
    print(f"{verb} {count} report(s).")
