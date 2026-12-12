from fastapi.testclient import TestClient

from knowledge_ai.main import app


def test_frontend_and_static_assets_are_served() -> None:
    with TestClient(app) as client:
        page = client.get("/")
        stylesheet = client.get("/static/styles.css")
        script = client.get("/static/app.js")

    assert page.status_code == 200
    assert "Finde Wissen" in page.text
    assert stylesheet.status_code == 200
    assert "text/css" in stylesheet.headers["content-type"]
    assert script.status_code == 200
    javascript_media_type = script.headers["content-type"].split(";", 1)[0]
    assert javascript_media_type in {"application/javascript", "text/javascript"}
