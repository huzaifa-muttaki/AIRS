"""add validation_matrices.readiness_score + readiness_detail

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-08-31 22:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "a7b8c9d0e1f2"
down_revision: Union[str, None] = "f6a7b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Milestone 4: the language-neutral Software Readiness Score, computed
    # by app/analysis/deployment/readiness_score.py from the matrix's own
    # checks. Lives on the matrix (not ValidationReport) so the report
    # stays immutable and the score sits with the evidence it's derived
    # from. Nullable — historical matrices predate it and legitimately
    # carry NULL (the frontend falls back to the legacy signal score).
    op.add_column("validation_matrices", sa.Column("readiness_score", sa.Integer(), nullable=True))
    op.add_column("validation_matrices", sa.Column("readiness_detail", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("validation_matrices", "readiness_detail")
    op.drop_column("validation_matrices", "readiness_score")
