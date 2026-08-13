"""
Engine/session construction. `create_engine` is lazy — no connection is
attempted until a session actually executes a query — so the API process
can start and serve /health even if the database is temporarily
unreachable. Per-request sessions are provided via `get_db`, a FastAPI
dependency.
"""

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

settings = get_settings()

engine = create_engine(settings.database_url, pool_pre_ping=True, future=True)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
