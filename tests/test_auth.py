from tests.conftest import BASE

H = {"origin": BASE}


def test_pages_require_login(client):
    r = client.get("/", headers={"accept": "text/html"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert client.post("/push/test", headers=H).status_code == 401


def test_magic_link_flow_and_cookie_flags(client, captured_links):
    r = client.post("/auth/magic", data={"email": "Owner@Example.test "}, headers=H)
    assert r.status_code == 200 and "sign-in link" in r.text
    assert len(captured_links) == 1 and captured_links[0].startswith(BASE + "/auth/magic/")
    token = captured_links[0].rsplit("/", 1)[1]

    # GET does not consume (mail scanners prefetch links).
    assert "Confirm sign in" in client.get(f"/auth/magic/{token}").text
    assert "Confirm sign in" in client.get(f"/auth/magic/{token}").text

    r = client.post(f"/auth/magic/{token}", headers=H, follow_redirects=False)
    assert r.status_code == 303
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("__Host-sa_session=")
    for flag in ("HttpOnly", "Secure", "SameSite=lax", "Path=/"):
        assert flag.lower() in cookie.lower()

    assert client.get("/").status_code == 200

    # Single use.
    r = client.post(f"/auth/magic/{token}", headers=H, follow_redirects=False)
    assert r.headers["location"] == "/login?expired=1"


def test_unknown_email_gets_same_answer_and_no_link(client, captured_links):
    r = client.post("/auth/magic", data={"email": "someone@else.test"}, headers=H)
    assert r.status_code == 200 and "sign-in link" in r.text
    assert captured_links == []


def test_login_rate_limit(client, captured_links):
    codes = [client.post("/auth/magic", data={"email": "x@y.test"}, headers=H).status_code for _ in range(7)]
    assert codes[:5] == [200] * 5 and codes[5:] == [429, 429]


def test_cross_site_post_blocked(logged_in):
    r = logged_in.post("/logout", headers={"origin": "https://evil.test"}, follow_redirects=False)
    assert r.status_code == 403
    r = logged_in.post("/logout", headers={"sec-fetch-site": "cross-site"}, follow_redirects=False)
    assert r.status_code == 403


def test_logout(logged_in):
    r = logged_in.post("/logout", headers=H, follow_redirects=False)
    assert r.status_code == 303
    assert logged_in.get("/", headers={"accept": "text/html"}, follow_redirects=False).status_code == 303


def test_passkey_options(logged_in):
    r = logged_in.post("/auth/passkey/register/options", headers=H)
    data = r.json()
    assert data["options"]["rp"]["id"] == "shop.example.test"
    assert data["options"]["authenticatorSelection"]["residentKey"] == "required"
    r = logged_in.post("/auth/passkey/login/options", headers=H)
    assert r.json()["options"]["rpId"] == "shop.example.test"


def test_passkey_register_requires_login(client):
    assert client.post("/auth/passkey/register/options", headers=H).status_code == 401


def test_passkey_login_unknown_credential(client):
    cid = client.post("/auth/passkey/login/options", headers=H).json()["challenge_id"]
    r = client.post("/auth/passkey/login/verify", json={"challenge_id": cid, "credential": {"id": "nope"}}, headers=H)
    assert r.status_code == 400
    # Challenge is single use.
    r = client.post("/auth/passkey/login/verify", json={"challenge_id": cid, "credential": {"id": "nope"}}, headers=H)
    assert r.status_code == 400 and "expired" in r.json()["detail"]
