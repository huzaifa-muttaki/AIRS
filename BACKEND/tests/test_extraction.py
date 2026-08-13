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
