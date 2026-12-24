from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock

import pytest
from flask import g

from app import create_app, db
from app.models import StudentRecord
from app.routes import auth

ISSUER = "https://tenant.example/"
BASE = "https://advisor.example"


@pytest.fixture
def site(tmp_path, monkeypatch):
    app = create_app(dict(TESTING=True, SECRET_KEY="test", DATABASE=str(tmp_path / "auth.db"),
                          AUTH_MODE="auth0", AUTH0_DOMAIN="tenant.example",
                          AUTH0_CLIENT_ID="example", AUTH0_CLIENT_SECRET="test-only",
                          APP_BASE_URL=BASE, GROQ_API_KEY=""))
    client = app.extensions["auth0"]
    monkeypatch.setattr(client, "load_server_metadata", lambda: {
        "authorization_endpoint": ISSUER + "authorize", "issuer": ISSUER})
    return app


def enter(site, browser, sub="auth0|1", **changes):
    claims = dict(iss=ISSUER, sub=sub, email_verified=True, role="admin",
                  email="same@example.invalid", number="old") | changes
    site.extensions["auth0"].authorize_access_token = Mock(
        return_value={"userinfo": claims, "id_token": "mock"})
    return browser.get("/callback")


@pytest.mark.parametrize("value", [False, "true", 1, None])
def test_verification_required(site, value):
    browser = site.test_client()
    assert enter(site, browser, email_verified=value).status_code == 403
    assert browser.get("/record/upload").location == "/login"
    with site.app_context():
        assert not db.get_db().execute("SELECT * FROM users").fetchall()


def test_identity_and_ownership(site):
    first, other = site.test_client(), site.test_client()
    with site.app_context():
        with db.get_db() as conn:
            conn.execute("INSERT INTO users VALUES(1,'old','Old','admin','')")
    assert enter(site, first).location == "/start"
    assert first.get("/admin/data").status_code == 403
    assert first.get("/advisor/inbox").status_code == 403
    with first:
        first.get("/")
        assert g.user["role"] == "student" and g.user["number"] != "old"
        owner = g.user["id"]
        db.save_my_record(StudentRecord(courses=[], confirmed=True))
    assert enter(site, other, "auth0|2").location == "/start"
    with other:
        other.get("/record/review?user_id=" + str(owner))
        assert g.user["id"] != owner and db.load_my_record() is None
        other.post("/record/delete", data={"user_id": owner})
    assert enter(site, first, email="changed@example.invalid").location == "/start"
    with first:
        first.get("/")
        assert g.user["id"] == owner and db.load_my_record().confirmed
    with first.session_transaction() as session:
        session["email_verified"] = False
    assert first.get("/courses").location == "/login"


def test_authlib_redirect_state_and_logout(site):
    browser = site.test_client()
    for path in ["/authorize", "/signup"]:
        location = urlsplit(browser.get(path).location)
        assert location.hostname == "tenant.example"
        query = parse_qs(location.query)
        assert query["redirect_uri"] == [BASE + "/callback"]
        assert query["state"] and query["nonce"] and query["code_challenge"]
        if path == "/signup":
            assert query["screen_hint"] == ["signup"]
    assert browser.get("/callback?state=invalid&code=x").status_code == 400
    assert enter(site, browser, iss="https://wrong.example/").status_code == 403
    enter(site, browser)
    location = browser.post("/logout").location
    assert location.startswith(ISSUER + "v2/logout?")
    assert parse_qs(urlsplit(location).query)["returnTo"] == [BASE + "/"]
    assert browser.get("/courses").location == "/login"


def test_recovery(site, monkeypatch):
    post = Mock(side_effect=[Mock(status_code=200), Mock(status_code=400)])
    monkeypatch.setattr(auth.requests, "post", post)
    browser = site.test_client()
    assert browser.post("/forgot-password").status_code == 400
    pages = []
    for email in ("known@example.invalid", "unknown@example.invalid"):
        browser.get("/forgot-password")
        with browser.session_transaction() as state:
            nonce = state["reset_nonce"]
        pages.append(browser.post("/forgot-password", data=dict(nonce=nonce, email=email),
                                  follow_redirects=True).text)
        assert post.call_args.args == (ISSUER + "dbconnections/change_password",)
    assert pages[0] == pages[1] and "إذا كان البريد" in pages[0]


def test_no_password_fallback(site, tmp_path):
    browser = site.test_client()
    for path in ("/login", "/signup"):
        assert browser.post(path).status_code == 405
    with pytest.raises(ValueError):
        create_app(dict(APP_ENV="production", AUTH_MODE="local"))
    prod = create_app(dict(APP_ENV="production", AUTH_MODE="auth0", AUTH0_DOMAIN="",
                           DATABASE=str(tmp_path / "prod.db"), SECRET_KEY="test"))
    assert prod.config["SESSION_COOKIE_SECURE"] and prod.config["SESSION_COOKIE_HTTPONLY"]
    assert 'name="password"' not in prod.test_client().get("/login").text


def test_manual_binding_and_role_change(site):
    runner = site.test_cli_runner()
    with site.app_context():
        with db.get_db() as conn:
            conn.execute("INSERT INTO users VALUES(4,'old','Old','student','')")
    assert runner.invoke(args=["bind-identity", "auth0|4", "old"]).exit_code == 0
    assert runner.invoke(args=["bind-identity", "auth0|5", "old"]).exit_code != 0
    browser = site.test_client()
    enter(site, browser, "auth0|4")
    with browser.session_transaction() as state:
        assert state["user_id"] == 4
    assert browser.get("/admin/data").status_code == 403
    assert runner.invoke(args=["set-role", "auth0|4", "admin"]).exit_code == 0
    assert browser.get("/admin/data").status_code == 200
    assert runner.invoke(args=["set-role", "auth0|4", "student"]).exit_code == 0
    assert browser.get("/admin/data").status_code == 403
