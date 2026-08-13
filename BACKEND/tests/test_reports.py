def test_get_nonexistent_report_returns_404(client, register_user):
    headers, _ = register_user()
    response = client.get("/reports/does-not-exist", headers=headers)
    assert response.status_code == 404


def test_project_with_no_completed_report_returns_404(client, register_user):
    headers, _ = register_user()
    project = client.post(
        "/projects", headers=headers, data={"name": "No Report Yet", "source": "github", "sourceRef": "x/y"}
    ).json()

    response = client.get(f"/projects/{project['id']}/reports/latest", headers=headers)
    assert response.status_code == 404
