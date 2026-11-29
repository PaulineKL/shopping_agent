import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

BASE = "https://shop.example.test"


@pytest.fixture
def settings(tmp_path):
    return Settings(
        base_url=BASE,
        owner_email="owner@example.test",
        data_dir=tmp_path,
        vapid_public_key="BPublicKeyForTests",
        vapid_private_key="private",
        vapid_subject="mailto:owner@example.test",
    )


@pytest.fixture
def app(settings):
    return create_app(settings)


@pytest.fixture
def client(app):
    # Same origin as BASE_URL so the CSRF guard and Secure cookies behave like production.
    with TestClient(app, base_url=BASE) as c:
        yield c


@pytest.fixture
def captured_links(monkeypatch):
    links = []
    monkeypatch.setattr("app.auth.send_magic_link", lambda s, to, link: links.append(link) or True)
    return links


@pytest.fixture
def logged_in(client, captured_links):
    client.post("/auth/magic", data={"email": "owner@example.test"}, headers={"origin": BASE})
    token = captured_links[-1].rsplit("/", 1)[1]
    r = client.post(f"/auth/magic/{token}", headers={"origin": BASE}, follow_redirects=False)
    assert r.status_code == 303
    return client
