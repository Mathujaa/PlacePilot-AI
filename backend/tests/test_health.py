from app import create_app


def test_health_endpoint(tmp_path):
    db_url = f"sqlite:///{tmp_path / 'health.db'}"
    app = create_app(database_url=db_url)
    client = app.test_client()

    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.get_json()
    assert data["status"] == "ok"
    assert data["service"] == "PlacePilot AI Backend"
    assert data["phase"] == 4
