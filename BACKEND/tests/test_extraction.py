"""
Zip-slip / zip-bomb guards — the first place in this codebase that opens
an uploaded archive's contents (BACKEND_ARCHITECTURE.md §14).
"""

import io
import tempfile
import zipfile
from pathlib import Path

import pytest

from app.analysis.extraction import UnsafeArchiveError, extract_safely
from app.core.config import get_settings

settings = get_settings()


def _zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


def test_normal_zip_extracts_correctly():
    zip_bytes = _zip_bytes({"main.py": b"print('hi')\n", "pkg/util.py": b"x = 1\n"})
    with tempfile.TemporaryDirectory() as tmp:
        dest = extract_safely(zip_bytes, Path(tmp))
        assert (dest / "main.py").read_bytes() == b"print('hi')\n"
        assert (dest / "pkg" / "util.py").read_bytes() == b"x = 1\n"


def test_zip_slip_entry_is_rejected():
    zip_bytes = _zip_bytes({"../../evil.txt": b"pwned"})
    with tempfile.TemporaryDirectory() as tmp:
        with pytest.raises(UnsafeArchiveError):
            extract_safely(zip_bytes, Path(tmp))


def test_git_dir_and_dotenv_are_skipped_not_extracted():
    """M5 P2/P3: `.git/` is bloat; a bare `.env` holds secret VALUES AIRS
    must never write to disk. Real source is still extracted."""
    zip_bytes = _zip_bytes({
        "app.py": b"x = 1\n",
        ".env": b"SECRET_KEY=super-secret-prod-value\nDATABASE_URL=postgres://u:p@h/db\n",
        ".env.example": b"SECRET_KEY=\nDATABASE_URL=\n",
        ".git/config": b"[core]\n",
        ".git/objects/ab/cdef": b"blob",
    })
    with tempfile.TemporaryDirectory() as tmp:
        dest = extract_safely(zip_bytes, Path(tmp))
        assert (dest / "app.py").exists()
        assert (dest / ".env.example").exists()  # the template IS kept (names only)
        assert not (dest / ".env").exists()
        assert not (dest / ".git").exists()


def test_symlink_entry_is_rejected():
    """M5 P2: a symlink entry pointing outside the tree is a zip-slip in
    disguise — a host-side analyzer following it could read arbitrary
    files. Rejected during extraction, nothing written."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        info = zipfile.ZipInfo("link_to_secrets")
        info.external_attr = (0o120777 << 16)  # S_IFLNK | 0777
        zf.writestr(info, "/etc/passwd")
        zf.writestr("real.py", b"x = 1\n")
    with tempfile.TemporaryDirectory() as tmp:
        with pytest.raises(UnsafeArchiveError, match="symlink"):
            extract_safely(buf.getvalue(), Path(tmp))
        assert not (Path(tmp) / "real.py").exists()  # aborted before writing anything


def test_too_many_entries_rejected(monkeypatch):
    import app.analysis.extraction as extraction_module

    monkeypatch.setattr(extraction_module.settings, "max_archive_entries", 2)
    zip_bytes = _zip_bytes({"a.py": b"1", "b.py": b"2", "c.py": b"3"})
    with tempfile.TemporaryDirectory() as tmp:
        with pytest.raises(UnsafeArchiveError):
            extract_safely(zip_bytes, Path(tmp))


def test_oversized_archive_rejected(monkeypatch):
    import app.analysis.extraction as extraction_module

    monkeypatch.setattr(extraction_module.settings, "max_archive_extracted_bytes", 10)
    zip_bytes = _zip_bytes({"big.py": b"x" * 1000})
    with tempfile.TemporaryDirectory() as tmp:
        with pytest.raises(UnsafeArchiveError):
            extract_safely(zip_bytes, Path(tmp))


def test_bad_zip_bytes_rejected():
    with tempfile.TemporaryDirectory() as tmp:
        with pytest.raises(UnsafeArchiveError):
            extract_safely(b"not a zip file", Path(tmp))
