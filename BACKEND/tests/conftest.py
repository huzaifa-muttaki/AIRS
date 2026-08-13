"""
Test fixtures. Uses an in-memory SQLite database, not PostgreSQL — this
sandboxed development environment has no local Postgres instance
available (see BACKEND/README.md). SQLite is close enough to prove the
ORM layer, service layer, and API layer are wired correctly; it is not a
substitute for running the real migration against real Postgres before
deploying (also documented in BACKEND/README.md).
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 — registers every model on Base.metadata
from app.db.base import Base
from app.db.session import get_db
from app.main import app

TEST_DATABASE_URL = "sqlite:///:memory:"

engine = create_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


@pytest.fixture()
def db_session():
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client(db_session):
    def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def register_user(client):
    """Returns a function that registers + logs in a user, returning
    (auth_headers, user_json)."""

    def _do(email: str = "test@example.com", password: str = "supersecret123", name: str = "Test User"):
        r = client.post("/auth/register", json={"email": email, "password": password, "name": name})
        assert r.status_code == 201, r.text
        user = r.json()

        r = client.post("/auth/login", json={"email": email, "password": password})
        assert r.status_code == 200, r.text
        token = r.json()["accessToken"]

        return {"Authorization": f"Bearer {token}"}, user

    return _do
