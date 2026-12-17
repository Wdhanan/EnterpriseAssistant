from fastapi.testclient import TestClient
import base64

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


def test_demo_authentication_rejects_and_accepts_basic_credentials(
    monkeypatch,
) -> None:
    import knowledge_ai.main as main_module
    from knowledge_ai.config import Settings

    authenticated_settings = Settings(
        database_url="sqlite:///:memory:",
        document_storage_dir=main_module.settings.document_storage_dir,
        app_auth_username="demo",
        app_auth_password="long-random-password",
    )
    monkeypatch.setattr(main_module, "settings", authenticated_settings)

    with TestClient(main_module.app) as client:
        unauthorized = client.get("/")
        credentials = base64.b64encode(
            b"demo:long-random-password"
        ).decode("ascii")
        authorized = client.get(
            "/",
            headers={"Authorization": f"Basic {credentials}"},
        )

    assert unauthorized.status_code == 401
    assert unauthorized.headers["www-authenticate"].startswith("Basic")
    assert authorized.status_code == 200
