"""add project components

Revision ID: 7c9f1e2a3b4d
Revises: 5b5a3c97c0b3
Create Date: 2026-08-25 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '7c9f1e2a3b4d'
down_revision: Union[str, None] = '5b5a3c97c0b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Postgres enum labels here are the Python enum MEMBER NAMES, not
    # their .value strings — matches the existing labels' convention
    # (see b2c3d4e5f6a7). ProjectType.FULL_STACK is now storable on
    # both project_profiles.project_type and the new
    # project_components.project_type, which share this one type.
    op.execute("ALTER TYPE projecttype ADD VALUE IF NOT EXISTS 'FULL_STACK'")

    op.create_table('project_components',
    sa.Column('profile_id', sa.String(length=36), nullable=False),
    sa.Column('role', sa.Enum('FRONTEND', 'BACKEND', 'INFRASTRUCTURE', 'LIBRARY', 'UNKNOWN', name='componentrole'), nullable=False),
    sa.Column('root_path', sa.String(length=500), nullable=False),
    sa.Column('primary_language', sa.String(length=50), nullable=True),
    sa.Column('detected_languages', sa.JSON(), nullable=False),
    sa.Column('framework', sa.String(length=100), nullable=True),
    sa.Column('project_type', postgresql.ENUM('WEB_APPLICATION', 'WEB_API', 'CLI_APPLICATION', 'BACKGROUND_WORKER', 'LIBRARY_PACKAGE', 'CONTAINERIZED_SERVICE', 'FULL_STACK', 'UNKNOWN', name='projecttype', create_type=False), nullable=False),
    sa.Column('entry_point', sa.String(length=500), nullable=True),
    sa.Column('dependency_manifest', sa.String(length=500), nullable=True),
    sa.Column('test_framework', sa.String(length=100), nullable=True),
    sa.Column('build_system', sa.String(length=100), nullable=True),
    sa.Column('package_manager', sa.String(length=50), nullable=True),
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.ForeignKeyConstraint(['profile_id'], ['project_profiles.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_project_components_profile_id'), 'project_components', ['profile_id'], unique=False)

    op.add_column('validation_checks', sa.Column('component_id', sa.String(length=36), nullable=True))
    op.add_column('validation_checks', sa.Column('component_role', postgresql.ENUM('FRONTEND', 'BACKEND', 'INFRASTRUCTURE', 'LIBRARY', 'UNKNOWN', name='componentrole', create_type=False), nullable=True))
    op.add_column('validation_checks', sa.Column('component_language', sa.String(length=50), nullable=True))
    op.create_foreign_key(
        'fk_validation_checks_component_id_project_components',
        'validation_checks', 'project_components', ['component_id'], ['id'],
    )


def downgrade() -> None:
    # Postgres has no DROP VALUE for enum types — ProjectType.FULL_STACK
    # stays in the projecttype enum even after downgrade, same
    # limitation as b2c3d4e5f6a7's INSUFFICIENT_EVIDENCE addition.
    op.drop_constraint(
        'fk_validation_checks_component_id_project_components', 'validation_checks', type_='foreignkey'
    )
    op.drop_column('validation_checks', 'component_language')
    op.drop_column('validation_checks', 'component_role')
    op.drop_column('validation_checks', 'component_id')

    op.drop_index(op.f('ix_project_components_profile_id'), table_name='project_components')
    op.drop_table('project_components')

    sa.Enum(name='componentrole').drop(op.get_bind(), checkfirst=True)
