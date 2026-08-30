"""add project_components.start_command

Revision ID: c1d2e3f4a5b6
Revises: 7c9f1e2a3b4d
Create Date: 2026-08-29 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c1d2e3f4a5b6"
down_revision: Union[str, None] = "7c9f1e2a3b4d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("project_components", sa.Column("start_command", sa.String(length=1000), nullable=True))


def downgrade() -> None:
    op.drop_column("project_components", "start_command")
