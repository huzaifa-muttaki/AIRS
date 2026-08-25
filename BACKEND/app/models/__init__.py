"""
Importing this package registers every model on `Base.metadata` — this
is what alembic/env.py imports to autogenerate migrations, and it's why
every model module must be imported here even if nothing else in the app
imports it directly.
"""

from app.models.ai_explanation import AIExplanation
from app.models.analysis_result import AnalysisResult
from app.models.audit_log import AuditLog
from app.models.deployment_validation import ValidationCheck, ValidationMatrix
from app.models.finding import Finding
from app.models.project import Project
from app.models.project_component import ProjectComponent
from app.models.project_file import ProjectFile
from app.models.project_profile import ProjectProfile
from app.models.user import User
from app.models.validation_job import ValidationJob, ValidationStage
from app.models.validation_report import ValidationReport

__all__ = [
    "AIExplanation",
    "AnalysisResult",
    "AuditLog",
    "Finding",
    "Project",
    "ProjectComponent",
    "ProjectFile",
    "ProjectProfile",
    "User",
    "ValidationCheck",
    "ValidationJob",
    "ValidationMatrix",
    "ValidationStage",
    "ValidationReport",
]
