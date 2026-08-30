"""add validation_checks.advisory

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-08-31 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Milestone 1 / C-4: an advisory check is real, shown evidence whose
    # status never downgrades the deployment verdict (e.g.
    # configuration.environment). Existing rows are non-advisory.
    op.add_column(
        "validation_checks",
        sa.Column("advisory", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("validation_checks", "advisory")
