"""
Minimal storage backend so `POST /projects` (zip branch) is genuinely
functional in Phase 2, without pulling in boto3/S3 for a capability
this phase doesn't need to prove. Swapping to S3/MinIO
(BACKEND_ARCHITECTURE.md §2) means adding a second class with the same
two-method shape — nothing above this layer changes.
"""

import hashlib
from pathlib import Path

STORAGE_ROOT = Path(__file__).resolve().parent.parent.parent / "storage"


class LocalFileStorage:
    def save(self, project_id: str, filename: str, content: bytes) -> tuple[str, str, int]:
        """Returns (storage_key, checksum_sha256, size_bytes)."""
        project_dir = STORAGE_ROOT / project_id
        project_dir.mkdir(parents=True, exist_ok=True)
        checksum = hashlib.sha256(content).hexdigest()
        safe_name = filename.replace("/", "_").replace("\\", "_")
        storage_key = f"{project_id}/{checksum}_{safe_name}"
        (STORAGE_ROOT / storage_key).write_bytes(content)
        return storage_key, checksum, len(content)

    def load(self, storage_key: str) -> bytes:
        return (STORAGE_ROOT / storage_key).read_bytes()


storage_backend = LocalFileStorage()
