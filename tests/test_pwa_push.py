from types import SimpleNamespace

from pywebpush import WebPushException

from tests.conftest import BASE

H = {"origin": BASE}
SUB = {"endpoint": "https://push.example.test/abc", "keys": {"p256dh": "p", "auth": "a"}}


def test_manifest_and_sw(client):
    m = client.get("/manifest.webmanifest")
    assert m.headers["content-type"].startswith("application/manifest+json")
    data = m.json()
    assert data["display"] == "standalone"
    assert {i["sizes"] for i in data["icons"]} >= {"192x192", "512x512"}
    assert any(i.get("purpose") == "maskable" for i in data["icons"])
    assert data["share_target"]["params"]["url"] == "url"
    for icon in data["icons"]:
        assert client.get(icon["src"]).status_code == 200

    sw = client.get("/sw.js")
    assert sw.status_code == 200 and sw.headers["service-worker-allowed"] == "/"
    assert "addEventListener(\"push\"" in sw.text


def test_offline_page_and_health_are_public(client):
    assert client.get("/offline").status_code == 200
    assert client.get("/healthz").json()["ok"] is True


def test_security_headers(client):
    h = client.get("/login").headers
    assert "default-src 'self'" in h["content-security-policy"]
    assert h["strict-transport-security"].startswith("max-age=")


def test_push_subscribe_and_test_send(logged_in, monkeypatch):
    sent = []
    monkeypatch.setattr("app.push.webpush", lambda **kw: sent.append(kw))
    assert logged_in.post("/push/subscribe", json=SUB, headers=H).json() == {"ok": True}
    assert logged_in.get("/push/public-key").json()["key"] == "BPublicKeyForTests"
    r = logged_in.post("/push/test", headers=H)
    assert "Sent to 1 device" in r.text
    assert sent[0]["subscription_info"]["endpoint"] == SUB["endpoint"]
    assert sent[0]["vapid_claims"] == {"sub": "mailto:owner@example.test"}


def test_push_expired_subscription_removed(logged_in, monkeypatch):
    def gone(**kw):
        raise WebPushException("gone", response=SimpleNamespace(status_code=410))

    monkeypatch.setattr("app.push.webpush", gone)
    logged_in.post("/push/subscribe", json=SUB, headers=H)
    r = logged_in.post("/push/test", headers=H)
    assert "Removed 1 expired" in r.text
    assert "No devices subscribed" in logged_in.post("/push/test", headers=H).text


def test_push_subscribe_validates(logged_in):
    r = logged_in.post("/push/subscribe", json={"endpoint": "http://x", "keys": {}}, headers=H)
    assert r.status_code == 400
