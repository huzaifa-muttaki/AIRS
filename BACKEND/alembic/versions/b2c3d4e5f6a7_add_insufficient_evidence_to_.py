"""add insufficient evidence to validationverdict

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-08-15 04:15:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'b2c3d4e5f6a7'
down_revision: Union[str, None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Postgres enum labels here are the Python enum MEMBER NAMES
    # (PRODUCTION_READY, READY_FOR_STAGING, ...), not their .value
    # strings — matches the existing 4 labels exactly, confirmed against
    # the initial migration's literal sa.Enum(...) list.
    op.execute("ALTER TYPE validationverdict ADD VALUE IF NOT EXISTS 'INSUFFICIENT_EVIDENCE'")


def downgrade() -> None:
    # Postgres has no DROP VALUE for enum types — removing a value
    # requires rebuilding the type (rename old, create new, migrate
    # column, drop old), which risks data loss if any row already uses
    # it. Deliberately not implemented: downgrading past this migration
    # requires a manual decision about what to do with any
    # "Insufficient Evidence" rows that exist by then.
    raise NotImplementedError(
        "Cannot automatically remove 'INSUFFICIENT_EVIDENCE' from the validationverdict enum. "
        "Postgres has no DROP VALUE — this would require rebuilding the enum type by hand."
    )
