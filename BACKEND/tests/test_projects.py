import io


def test_create_project_from_github_source(client, register_user):
    headers, _ = register_user()
    response = client.post(
        "/projects",
        headers=headers,
        data={"name": "Inventory API", "source": "github", "sourceRef": "github.com/example/inventory-api"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["name"] == "Inventory API"
    assert body["repository"] == "github.com/example/inventory-api"
    assert body["deploymentConfidence"] is None  # nothing fabricated
    assert body["latestJobId"] is None


def test_create_project_from_zip_upload(client, register_user):
    headers, _ = register_user()
    fake_zip = io.BytesIO(b"PK\x03\x04 fake zip content for a test")
    response = client.post(
        "/projects",
        headers=headers,
        data={"name": "Uploaded Project"},
        files={"file": ("project.zip", fake_zip, "application/zip")},
    )
    assert response.status_code == 201, response.text
    assert response.json()["name"] == "Uploaded Project"


def test_create_project_without_file_or_github_source_rejected(client, register_user):
    headers, _ = register_user()
    response = client.post("/projects", headers=headers, data={"name": "Nothing Provided"})
    assert response.status_code == 422


def test_create_project_requires_auth(client):
    response = client.post("/projects", data={"name": "X", "source": "github", "sourceRef": "y"})
    assert response.status_code == 401


def test_list_projects_returns_only_owned(client, register_user):
    headers_a, _ = register_user(email="owner-a@example.com")
    headers_b, _ = register_user(email="owner-b@example.com")

    client.post(
        "/projects", headers=headers_a, data={"name": "A's Project", "source": "github", "sourceRef": "a/repo"}
    )
    client.post(
        "/projects", headers=headers_b, data={"name": "B's Project", "source": "github", "sourceRef": "b/repo"}
    )

    response_a = client.get("/projects", headers=headers_a)
    names_a = [p["name"] for p in response_a.json()]
    assert names_a == ["A's Project"]

    response_b = client.get("/projects", headers=headers_b)
    names_b = [p["name"] for p in response_b.json()]
    assert names_b == ["B's Project"]


def test_get_project_by_id(client, register_user):
    headers, _ = register_user()
    created = client.post(
        "/projects", headers=headers, data={"name": "Fetch Me", "source": "github", "sourceRef": "x/y"}
    ).json()

    response = client.get(f"/projects/{created['id']}", headers=headers)
    assert response.status_code == 200
    assert response.json()["id"] == created["id"]


def test_get_nonexistent_project_returns_404(client, register_user):
    headers, _ = register_user()
    response = client.get("/projects/does-not-exist", headers=headers)
    assert response.status_code == 404


def test_project_ownership_is_enforced(client, register_user):
    headers_a, _ = register_user(email="owner-a2@example.com")
    headers_b, _ = register_user(email="owner-b2@example.com")

    created = client.post(
        "/projects", headers=headers_a, data={"name": "Private", "source": "github", "sourceRef": "a/repo"}
    ).json()

    # Owner can see it.
    assert client.get(f"/projects/{created['id']}", headers=headers_a).status_code == 200

    # A different user gets 404, not 403 — existence isn't leaked.
    response = client.get(f"/projects/{created['id']}", headers=headers_b)
    assert response.status_code == 404
