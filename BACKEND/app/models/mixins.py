"""Small shared column patterns, not a base class hierarchy — kept as
mixins so each model's field list (matching BACKEND_ARCHITECTURE.md §5)
stays easy to read against the architecture doc, one file per entity."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column


class UUIDPrimaryKeyMixin:
    """String(36) UUIDs (not the Postgres-native UUID type) so the same
    models work unchanged against SQLite in tests and Postgres in
    production — see BACKEND/ARCHITECTURE.md for why."""

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))


class CreatedAtMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
