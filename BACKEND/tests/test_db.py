"""Explicit "database connection works" + "password hashing" checks,
independent of the API layer."""

from app.core.security import hash_password, verify_password
from app.models.user import User


def test_database_connection_and_user_creation(db_session):
    user = User(email="db-test@example.com", hashed_password=hash_password("irrelevant123"), name="DB Test")
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    assert user.id is not None
    assert user.created_at is not None

    fetched = db_session.get(User, user.id)
    assert fetched is not None
    assert fetched.email == "db-test@example.com"


def test_password_hashing_never_stores_plaintext():
    hashed = hash_password("correct horse battery staple")
    assert hashed != "correct horse battery staple"
    assert hashed.startswith("$2b$") or hashed.startswith("$2a$")  # bcrypt format


def test_password_verification():
    hashed = hash_password("correct horse battery staple")
    assert verify_password("correct horse battery staple", hashed) is True
    assert verify_password("wrong password", hashed) is False
