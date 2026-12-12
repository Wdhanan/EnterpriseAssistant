from fastapi.testclient import TestClient

from knowledge_ai.main import app

client = TestClient(app)


def test_health_returns_ok() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_metrics_exposes_http_requests_without_tracking_scrapes() -> None:
    client.get("/health")

    response = client.get("/metrics")

    assert response.status_code == 200
    assert "knowledge_ai_http_requests_total" in response.text
    assert 'route="/health"' in response.text
    assert 'route="/metrics"' not in response.text
