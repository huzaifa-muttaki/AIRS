from sqlalchemy.orm import Session

from app.models.enums import ProjectSource
from app.models.project_file import ProjectFile
from app.models.user import User
from app.services.project_service import ProjectService
from app.services.storage import storage_backend


class UploadService:
    """Accepts an archive or a GitHub reference, stores it, and records a
    `ProjectFile` snapshot. Does NOT clone a GitHub repo's contents, run
    language/framework detection, or start validation — those belong to
    later phases (Upload/File Service split in BACKEND_ARCHITECTURE.md
    §3: "API process triggers it; heavy detection work runs as a worker
    task", which doesn't exist yet)."""

    @staticmethod
    def upload_zip(db: Session, *, owner: User, name: str, filename: str, content: bytes) -> ProjectFile:
        project = ProjectService.create(db, owner=owner, name=name)

        storage_key, checksum, size_bytes = storage_backend.save(project.id, filename, content)

        project_file = ProjectFile(
            project_id=project.id,
            storage_key=storage_key,
            original_filename=filename,
            size_bytes=size_bytes,
            checksum_sha256=checksum,
            source=ProjectSource.ZIP,
            source_ref=filename,
        )
        db.add(project_file)
        db.commit()
        db.refresh(project_file)
        return project_file

    @staticmethod
    def register_github_source(db: Session, *, owner: User, name: str, source_ref: str) -> ProjectFile:
        project = ProjectService.create(db, owner=owner, name=name, repository=source_ref)

        project_file = ProjectFile(
            project_id=project.id,
            storage_key="",  # nothing stored yet — no clone performed in this phase
            original_filename=None,
            size_bytes=0,
            checksum_sha256=None,
            source=ProjectSource.GITHUB,
            source_ref=source_ref,
        )
        db.add(project_file)
        db.commit()
        db.refresh(project_file)
        return project_file
