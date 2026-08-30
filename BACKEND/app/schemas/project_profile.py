"""Mirrors `src/types/projectProfile.ts`. See app/models/project_profile.py
for what "Project Understanding" means and why it's separate from
ValidationReportOut."""

from typing import Literal

from app.schemas.base import CamelModel

ProjectType = Literal[
    "web_application",
    "web_api",
    "cli_application",
    "background_worker",
    "library_package",
    "containerized_service",
    "full_stack",
    "unknown",
]

ComponentRole = Literal["frontend", "backend", "infrastructure", "library", "unknown"]

DetectionConfidence = Literal["high", "medium", "low"]


class EvidenceItemOut(CamelModel):
    property: str
    value: str | None
    confidence: DetectionConfidence
    evidence: list[str]


class ProjectComponentOut(CamelModel):
    id: str
    role: ComponentRole
    root_path: str
    primary_language: str | None
    detected_languages: list[str]
    framework: str | None
    project_type: ProjectType
    entry_point: str | None
    dependency_manifest: str | None
    test_framework: str | None
    build_system: str | None
    package_manager: str | None
    start_command: str | None


class ProjectProfileOut(CamelModel):
    project_id: str
    primary_language: str | None
    detected_languages: list[str]
    framework: str | None
    project_type: ProjectType
    entry_point: str | None
    dependency_manifest: str | None
    test_framework: str | None
    build_system: str | None
    package_manager: str | None
    docker_detected: bool
    deployment_config_detected: bool
    environment_variables_detected: bool
    detection_confidence: DetectionConfidence
    components: list[ProjectComponentOut]
    evidence: list[EvidenceItemOut]
    detector_version: str
    updated_at: str
