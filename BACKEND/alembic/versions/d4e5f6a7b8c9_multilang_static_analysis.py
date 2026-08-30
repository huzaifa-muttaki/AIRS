"""multi-language static analysis: finding columns, analysis_result.language, finding categories

Revision ID: d4e5f6a7b8c9
Revises: c1d2e3f4a5b6
Create Date: 2026-08-31 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, None] = "c1d2e3f4a5b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("findings", sa.Column("column_number", sa.Integer(), nullable=True))
    op.add_column("findings", sa.Column("reference_url", sa.String(length=500), nullable=True))
    op.add_column("analysis_results", sa.Column("language", sa.String(length=50), nullable=True))

    # New FindingCategory members — Postgres enum labels are the Python
    # enum MEMBER NAMES (SECURITY, ARCHITECTURE, ...), matching the
    # initial migration's literal sa.Enum(...) list.
    op.execute("ALTER TYPE findingcategory ADD VALUE IF NOT EXISTS 'STYLE'")
    op.execute("ALTER TYPE findingcategory ADD VALUE IF NOT EXISTS 'CORRECTNESS'")


def downgrade() -> None:
    op.drop_column("analysis_results", "language")
    op.drop_column("findings", "reference_url")
    op.drop_column("findings", "column_number")
    # Postgres has no DROP VALUE for enum types — removing 'STYLE' /
    # 'CORRECTNESS' would require rebuilding findingcategory by hand and
    # deciding what to do with any rows already using them.
    raise NotImplementedError(
        "Cannot automatically remove 'STYLE'/'CORRECTNESS' from the findingcategory enum."
    )
