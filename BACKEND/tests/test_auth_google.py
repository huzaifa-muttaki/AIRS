"""
Google Sign-In. The only thing ever mocked is
`app.services.auth_service.google_id_token.verify_oauth2_token` — the
one call that would otherwise hit Google's servers. Real, unmocked
garbage tokens are used for the "invalid token" case since malformed-JWT
rejection happens locally (no network call), so it's safe to exercise
for real.
"""

import app.services.auth_service as auth_service_module


def _mock_verify(monkeypatch, claims=None, exc=None):
    def _fake_verify(token, request, audience):
        if exc is not None:
            raise exc
        return claims

    monkeypatch.setattr(auth_service_module.google_id_token, "verify_oauth2_token", _fake_verify)


def _configure_client_id(monkeypatch):
    monkeypatch.setattr(auth_service_module.settings, "google_client_id", "test-client-id.apps.googleusercontent.com")


def test_google_login_creates_new_user(client, monkeypatch):
    _configure_client_id(monkeypatch)
    _mock_verify(
        monkeypatch,
        claims={"email": "googleuser@example.com", "email_verified": True, "sub": "google-sub-1", "name": "Google User"},
    )

    response = client.post("/auth/google", json={"idToken": "fake-token"})
    assert response.status_code == 200
    body = response.json()
    assert "accessToken" in body
    assert "refreshToken" in body

    me = client.get("/auth/me", headers={"Authorization": f"Bearer {body['accessToken']}"})
    assert me.status_code == 200
    assert me.json()["email"] == "googleuser@example.com"
    assert me.json()["name"] == "Google User"


def test_google_login_links_existing_password_account(client, monkeypatch):
    register = client.post(
        "/auth/register", json={"email": "shared@example.com", "password": "supersecret123", "name": "Shared"}
    )
    password_user_id = register.json()["id"]

    _configure_client_id(monkeypatch)
    _mock_verify(
        monkeypatch,
        claims={"email": "shared@example.com", "email_verified": True, "sub": "google-sub-2", "name": "Shared"},
    )

    response = client.post("/auth/google", json={"idToken": "fake-token"})
    assert response.status_code == 200

    me = client.get("/auth/me", headers={"Authorization": f"Bearer {response.json()['accessToken']}"})
    assert me.json()["id"] == password_user_id  # linked, not duplicated


def test_google_login_rejects_unverified_email(client, monkeypatch):
    _configure_client_id(monkeypatch)
    _mock_verify(
        monkeypatch,
        claims={"email": "unverified@example.com", "email_verified": False, "sub": "google-sub-3", "name": "X"},
    )

    response = client.post("/auth/google", json={"idToken": "fake-token"})
    assert response.status_code == 401

    # Confirm no account was created/linked for this email.
    login_attempt = client.post("/auth/login", json={"email": "unverified@example.com", "password": "whatever123"})
    assert login_attempt.status_code == 401


def test_google_login_rejects_invalid_token(client, monkeypatch):
    _configure_client_id(monkeypatch)
    # Deliberately NOT mocked — a malformed token is rejected locally by
    # the google-auth library before any network call would happen.
    response = client.post("/auth/google", json={"idToken": "not-a-real-jwt"})
    assert response.status_code == 401


def test_google_login_requires_configured_client_id(client, monkeypatch):
    monkeypatch.setattr(auth_service_module.settings, "google_client_id", None)
    response = client.post("/auth/google", json={"idToken": "irrelevant"})
    assert response.status_code == 401


def test_password_login_rejected_for_google_only_account(client, monkeypatch):
    _configure_client_id(monkeypatch)
    _mock_verify(
        monkeypatch,
        claims={"email": "googleonly@example.com", "email_verified": True, "sub": "google-sub-4", "name": "Google Only"},
    )
    client.post("/auth/google", json={"idToken": "fake-token"})

    response = client.post("/auth/login", json={"email": "googleonly@example.com", "password": "anything123"})
    assert response.status_code == 401
