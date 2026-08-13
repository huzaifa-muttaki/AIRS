"""
Shared SQLAlchemy declarative base. Every model in app/models imports
this, and alembic/env.py imports Base.metadata from here to autogenerate
migrations.
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
