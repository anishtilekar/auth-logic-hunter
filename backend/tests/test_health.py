from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_meta_lists_targets_and_budget() -> None:
    from fastapi.testclient import TestClient

    from app.main import app

    body = TestClient(app).get("/meta").json()
    names = {t["name"] for t in body["targets"]}
    assert {"crapi", "seeded-race"} <= names
    assert body["budget_inr"] > 0
