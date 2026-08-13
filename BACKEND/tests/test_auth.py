def test_register_creates_user(client):
    response = client.post(
        "/auth/register",
        json={"email": "new@example.com", "password": "supersecret123", "name": "New Person"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "new@example.com"
    assert body["name"] == "New Person"
    assert body["initials"] == "NP"
    assert "password" not in body
    assert "hashedPassword" not in body


def test_register_duplicate_email_rejected(client):
    payload = {"email": "dupe@example.com", "password": "supersecret123", "name": "Dupe"}
    first = client.post("/auth/register", json=payload)
    assert first.status_code == 201

    second = client.post("/auth/register", json=payload)
    assert second.status_code == 409


def test_login_success(client):
    client.post(
        "/auth/register", json={"email": "login@example.com", "password": "supersecret123", "name": "Login Test"}
    )
    response = client.post("/auth/login", json={"email": "login@example.com", "password": "supersecret123"})
    assert response.status_code == 200
    body = response.json()
    assert "accessToken" in body
    assert "refreshToken" in body
    assert body["tokenType"] == "bearer"


def test_login_wrong_password_rejected(client):
    client.post(
        "/auth/register", json={"email": "wrongpw@example.com", "password": "supersecret123", "name": "X"}
    )
    response = client.post("/auth/login", json={"email": "wrongpw@example.com", "password": "not-it"})
    assert response.status_code == 401


def test_login_unknown_email_rejected(client):
    response = client.post("/auth/login", json={"email": "nobody@example.com", "password": "whatever123"})
    assert response.status_code == 401


def test_me_requires_authentication(client):
    response = client.get("/auth/me")
    assert response.status_code == 401


def test_me_rejects_garbage_token(client):
    response = client.get("/auth/me", headers={"Authorization": "Bearer not-a-real-token"})
    assert response.status_code == 401


def test_me_returns_current_user(client, register_user):
    headers, user = register_user()
    response = client.get("/auth/me", headers=headers)
    assert response.status_code == 200
    assert response.json()["id"] == user["id"]
    assert response.json()["email"] == user["email"]


def test_logout_revokes_the_access_token(client, register_user):
    headers, _ = register_user()

    # Works before logout.
    assert client.get("/auth/me", headers=headers).status_code == 200

    logout_response = client.post("/auth/logout", headers=headers)
    assert logout_response.status_code == 204

    # Same token is now rejected.
    assert client.get("/auth/me", headers=headers).status_code == 401


def test_refresh_issues_a_new_token_pair(client):
    client.post(
        "/auth/register", json={"email": "refresh@example.com", "password": "supersecret123", "name": "R"}
    )
    login = client.post("/auth/login", json={"email": "refresh@example.com", "password": "supersecret123"})
    refresh_token = login.json()["refreshToken"]

    response = client.post("/auth/refresh", json={"refreshToken": refresh_token})
    assert response.status_code == 200
    body = response.json()
    assert "accessToken" in body
    assert "refreshToken" in body
