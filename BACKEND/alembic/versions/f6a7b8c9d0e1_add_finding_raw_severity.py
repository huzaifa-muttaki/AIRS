"""add findings.raw_severity

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-08-31 18:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Milestone 2: the analyzer's own severity label, verbatim (CVSS
    # vector/score, "MODERATE", …) — keeps the normalization to
    # findings.severity auditable and never loses the original.
    op.add_column("findings", sa.Column("raw_severity", sa.String(length=120), nullable=True))


def downgrade() -> None:
    op.drop_column("findings", "raw_severity")
