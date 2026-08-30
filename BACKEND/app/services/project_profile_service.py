from sqlalchemy.orm import Session

from app.models.project_component import ProjectComponent
from app.models.project_profile import ProjectProfile
from app.models.user import User
from app.services.project_service import ProjectNotFoundError, ProjectService


class ProjectProfileNotFoundError(Exception):
    """Raised both when the project itself doesn't exist/isn't owned by
    this user, and when detection genuinely hasn't produced a profile
    yet (it runs as an async worker task right after upload, so there's
    a real, expected window where no row exists yet). The API layer
    can't and shouldn't distinguish those from the caller's perspective."""


class ProjectProfileService:
    @staticmethod
    def get_for_project(db: Session, project_id: str, owner: User) -> ProjectProfile:
        try:
            project = ProjectService.get_owned(db, project_id, owner)
        except ProjectNotFoundError as exc:
            raise ProjectProfileNotFoundError(project_id) from exc

        profile = db.query(ProjectProfile).filter(ProjectProfile.project_id == project.id).first()
        if profile is None:
            raise ProjectProfileNotFoundError(project_id)
        return profile

    @staticmethod
    def upsert(db: Session, project_id: str, result) -> ProjectProfile:
        """`result` is a ProjectProfileDetector.detect() ProjectProfileResult.
        One profile per project: a re-upload/re-detection replaces the
        existing row in place rather than accumulating history, matching
        Project's own "latest run" denormalization convention."""
        profile = db.query(ProjectProfile).filter(ProjectProfile.project_id == project_id).first()
        if profile is None:
            profile = ProjectProfile(project_id=project_id)
            db.add(profile)

        profile.primary_language = result.primary_language
        profile.detected_languages = result.detected_languages
        profile.framework = result.framework
        profile.project_type = result.project_type
        profile.entry_point = result.entry_point
        profile.dependency_manifest = result.dependency_manifest
        profile.test_framework = result.test_framework
        profile.build_system = result.build_system
        profile.package_manager = result.package_manager
        profile.docker_detected = result.docker_detected
        profile.deployment_config_detected = result.deployment_config_detected
        profile.environment_variables_detected = result.environment_variables_detected
        profile.detection_confidence = result.detection_confidence
        profile.evidence = [
            {
                "property": item.property,
                "value": item.value,
                "confidence": item.confidence.value,
                "evidence": item.evidence,
            }
            for item in result.evidence
        ]
        profile.detector_version = result.detector_version

        profile.components.clear()
        for component in result.components:
            profile.components.append(
                ProjectComponent(
                    role=component.role,
                    root_path=component.root_path,
                    primary_language=component.primary_language,
                    detected_languages=component.detected_languages,
                    framework=component.framework,
                    project_type=component.project_type,
                    entry_point=component.entry_point,
                    dependency_manifest=component.dependency_manifest,
                    test_framework=component.test_framework,
                    build_system=component.build_system,
                    package_manager=component.package_manager,
                    start_command=component.start_command,
                )
            )

        db.commit()
        db.refresh(profile)
        return profile
