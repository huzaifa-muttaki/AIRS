"""
Safe zip extraction — the first place in this codebase that opens the
contents of an uploaded archive (BACKEND_ARCHITECTURE.md §14 already
specifies these guards for the sandbox; this is where they're needed
first, for static analysis). Reusable by Phase 6's sandbox build step
later — nothing here is Phase 5-specific except the caller.

Guards enforced *during* extraction, not after: a zip-slip entry (one
whose resolved path would land outside `dest_dir`) or a zip bomb (too
many entries, or too much uncompressed data) both abort the extraction
immediately rather than writing anything unsafe to disk first.
"""

import io
import zipfile
from pathlib import Path

from app.core.config import get_settings

settings = get_settings()


class UnsafeArchiveError(Exception):
    """Raised for a zip-slip attempt or a zip bomb. Callers treat this as
    a finding-shaped outcome (nothing to scan), not an infrastructure
    failure — a bad upload is a property of the target project, not a
    reason to fail the whole job."""


def extract_safely(zip_bytes: bytes, dest_dir: Path) -> Path:
    """Extracts `zip_bytes` into `dest_dir` (which must already exist)
    and returns `dest_dir`. Raises UnsafeArchiveError without writing
    anything unsafe if the archive is malicious or malformed."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise UnsafeArchiveError(f"not a valid zip archive: {exc}") from exc

    infos = archive.infolist()
    if len(infos) > settings.max_archive_entries:
        raise UnsafeArchiveError(f"archive has {len(infos)} entries, exceeds the {settings.max_archive_entries} limit")

    total_uncompressed = sum(info.file_size for info in infos)
    if total_uncompressed > settings.max_archive_extracted_bytes:
        raise UnsafeArchiveError(
            f"archive would extract to {total_uncompressed} bytes, "
            f"exceeds the {settings.max_archive_extracted_bytes} limit"
        )

    dest_dir = dest_dir.resolve()
    for info in infos:
        target = (dest_dir / info.filename).resolve()
        if target != dest_dir and dest_dir not in target.parents:
            raise UnsafeArchiveError(f"zip-slip entry rejected: {info.filename!r}")

    archive.extractall(dest_dir)
    return dest_dir
