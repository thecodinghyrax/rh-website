from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from rh import auth
from rh.extensions import db
from rh.models import Admin

from .conftest import log_in, make_admin


def test_admin_pages_require_login(client):
    for path in ["/admin/", "/admin/devotionals", "/admin/announcements", "/admin/admins", "/admin/devotionals/new"]:
        response = client.get(path)
        assert response.status_code == 302, path
        assert "/admin/login" in response.headers["Location"]


def test_admin_posts_require_login(client):
    assert client.post("/admin/devotionals/upload-url", json={}).status_code == 302


def test_login_page_offers_discord(client):
    html = client.get("/admin/login").get_data(as_text=True)
    assert "Log in with Discord" in html


def test_login_page_without_discord(app, client):
    app.config["DISCORD_CLIENT_ID"] = None
    html = client.get("/admin/login").get_data(as_text=True)
    assert "isn't set up yet" in html
    assert client.get("/admin/login/discord").status_code == 404


def start_discord_login(client, next_url=None):
    client.get("/admin/login" + (f"?next={next_url}" if next_url else ""))
    response = client.get("/admin/login/discord")
    assert response.status_code == 302
    location = urlsplit(response.headers["Location"])
    assert location.netloc == "discord.com"
    query = parse_qs(location.query)
    assert query["scope"] == ["identify"]
    assert query["redirect_uri"] == ["http://localhost/admin/login/discord/callback"]
    return query["state"][0]


@pytest.fixture
def fake_discord(monkeypatch):
    """Replace the two Discord API calls; returns the user Discord will report."""
    user = {"id": "111111111111111111", "username": "drew", "global_name": "Drew C", "avatar": "abc"}
    monkeypatch.setattr(auth, "exchange_code", lambda code: "token-for-" + code)
    monkeypatch.setattr(auth, "fetch_discord_user", lambda token: user)
    return user


def test_discord_login_for_listed_admin(client, owner, fake_discord):
    state = start_discord_login(client, next_url="/admin/announcements")
    response = client.get(f"/admin/login/discord/callback?code=xyz&state={state}")
    assert response.status_code == 302
    assert response.headers["Location"] == "/admin/announcements"

    assert client.get("/admin/").status_code == 200
    admin = db.session.get(Admin, owner.id)
    assert admin.name == "Drew C"  # refreshed from Discord
    assert admin.avatar_url.endswith("/111111111111111111/abc.png?size=64")
    assert admin.last_login_at is not None


def test_discord_login_refuses_strangers_and_shows_their_id(client, owner, fake_discord):
    fake_discord["id"] = "999999999999999999"
    state = start_discord_login(client)
    response = client.get(f"/admin/login/discord/callback?code=xyz&state={state}")
    assert response.status_code == 403
    assert "999999999999999999" in response.get_data(as_text=True)
    assert client.get("/admin/").status_code == 302


def test_discord_login_refuses_deactivated_admin(client, fake_discord):
    make_admin(is_active=False)
    state = start_discord_login(client)
    assert client.get(f"/admin/login/discord/callback?code=xyz&state={state}").status_code == 403


def test_discord_callback_rejects_bad_state(client, owner, fake_discord):
    start_discord_login(client)
    response = client.get("/admin/login/discord/callback?code=xyz&state=forged")
    assert response.status_code == 302 and response.headers["Location"].endswith("/admin/login")
    assert client.get("/admin/").status_code == 302


def test_discord_callback_handles_cancel_and_outage(client, owner, monkeypatch):
    state = start_discord_login(client)
    assert client.get(f"/admin/login/discord/callback?error=access_denied&state={state}").status_code == 302

    def boom(code):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(auth, "exchange_code", boom)
    state = start_discord_login(client)
    response = client.get(f"/admin/login/discord/callback?code=x&state={state}", follow_redirects=True)
    assert "couldn&#39;t reach Discord" in response.get_data(as_text=True)


@pytest.mark.parametrize("target", ["https://evil.example/", "//evil.example/", "javascript:alert(1)"])
def test_next_cannot_leave_the_site(client, owner, fake_discord, target):
    state = start_discord_login(client, next_url=target)
    response = client.get(f"/admin/login/discord/callback?code=xyz&state={state}")
    assert response.headers["Location"] == "/admin/"


def test_cli_login_link_works_once(app, client, owner):
    result = app.test_cli_runner().invoke(args=["admin", "login-link", "drew"])
    assert result.exit_code == 0, result.output
    link = result.output.strip()
    assert link.startswith("http://localhost/admin/login/link/")
    path = urlsplit(link).path

    assert client.get(path).status_code == 302
    assert client.get("/admin/").status_code == 200

    other = app.test_client()
    response = other.get(path, follow_redirects=True)
    assert "already been used" in response.get_data(as_text=True)
    assert other.get("/admin/").status_code == 302


def test_login_link_expires(app, client, owner, monkeypatch):
    with app.test_request_context():
        link = auth.make_login_link(owner)
    monkeypatch.setattr(auth, "LOGIN_LINK_MAX_AGE", -1)
    response = client.get(urlsplit(link).path, follow_redirects=True)
    assert "expired" in response.get_data(as_text=True)


def test_tampered_login_link_is_404(client, owner):
    assert client.get("/admin/login/link/not-a-real-token").status_code == 404


def test_deactivating_ends_existing_sessions(client, owner):
    other = make_admin(name="Robert", discord_id="222222222222222222")
    log_in(client, other)
    assert client.get("/admin/").status_code == 200
    other.is_active = False
    db.session.commit()
    assert client.get("/admin/").status_code == 302


def test_logout_requires_post(owner_client):
    assert owner_client.get("/admin/logout").status_code == 405
    owner_client.post("/admin/logout")
    assert owner_client.get("/admin/").status_code == 302


def test_csrf_blocks_forged_posts(app, owner_client):
    app.config["WTF_CSRF_ENABLED"] = True
    response = owner_client.post("/admin/announcements/new", data={"title": "Forged"})
    assert response.status_code == 400
    response = owner_client.post("/admin/devotionals/upload-url", json={"date": "2026-12-21", "size": 10})
    assert response.status_code == 400


def test_admin_cli_add_and_list(app):
    runner = app.test_cli_runner()
    result = runner.invoke(args=["admin", "add", "123456789012345678", "Robert"])
    assert result.exit_code == 0 and "Added Robert" in result.output
    assert runner.invoke(args=["admin", "add", "123456789012345678", "Again"]).exit_code != 0
    assert runner.invoke(args=["admin", "add", "12ab", "Bad"]).exit_code != 0
    assert "Robert" in runner.invoke(args=["admin", "list"]).output
    assert runner.invoke(args=["admin", "login-link", "nobody"]).exit_code != 0
