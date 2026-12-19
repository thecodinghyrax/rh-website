"""Admin login: "Log in with Discord", plus one-time links from the command line.

Only Discord accounts on the Admin allowlist get in. The command-line link
(`flask admin login-link`) needs shell access to the server, so it works as
first-time setup and as a way back in if Discord login ever breaks.
"""

import hmac
import secrets
from urllib.parse import urlencode, urlsplit

import requests
from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user, login_user, logout_user
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from .extensions import db, login_manager
from .models import Admin

bp = Blueprint("auth", __name__, url_prefix="/admin")

DISCORD_AUTHORIZE_URL = "https://discord.com/oauth2/authorize"
DISCORD_TOKEN_URL = "https://discord.com/api/oauth2/token"
DISCORD_ME_URL = "https://discord.com/api/users/@me"
LOGIN_LINK_MAX_AGE = 600  # seconds


@login_manager.user_loader
def load_admin(admin_id):
    admin = db.session.get(Admin, int(admin_id))
    return admin if admin and admin.is_active else None


def discord_enabled():
    cfg = current_app.config
    return bool(cfg.get("DISCORD_CLIENT_ID") and cfg.get("DISCORD_CLIENT_SECRET"))


def safe_next(target):
    """Only follow `next` to a path on this site, never to another host."""
    if target and target.startswith("/") and not target.startswith("//") and not urlsplit(target).netloc:
        return target
    return url_for("admin.dashboard")


def finish_login(admin):
    admin.record_login()
    db.session.commit()
    login_user(admin, remember=True)
    flash(f"Welcome back, {admin.name}!", "success")
    return redirect(safe_next(session.pop("login_next", None)))


@bp.route("/login")
def login():
    if current_user.is_authenticated:
        return redirect(url_for("admin.dashboard"))
    session["login_next"] = request.args.get("next")
    return render_template("admin/login.html", discord_enabled=discord_enabled())


def discord_callback_url():
    return url_for("auth.discord_callback", _external=True)


@bp.route("/login/discord")
def discord_start():
    if not discord_enabled():
        abort(404)
    state = secrets.token_urlsafe(24)
    session["oauth_state"] = state
    query = urlencode({
        "client_id": current_app.config["DISCORD_CLIENT_ID"],
        "redirect_uri": discord_callback_url(),
        "response_type": "code",
        "scope": "identify",
        "state": state,
        "prompt": "none",
    })
    return redirect(f"{DISCORD_AUTHORIZE_URL}?{query}")


# The two network calls to Discord, kept separate so tests can replace them.
def exchange_code(code):
    response = requests.post(
        DISCORD_TOKEN_URL,
        data={"grant_type": "authorization_code", "code": code, "redirect_uri": discord_callback_url()},
        auth=(current_app.config["DISCORD_CLIENT_ID"], current_app.config["DISCORD_CLIENT_SECRET"]),
        timeout=10,
    )
    response.raise_for_status()
    return response.json()["access_token"]


def fetch_discord_user(access_token):
    response = requests.get(DISCORD_ME_URL, headers={"Authorization": f"Bearer {access_token}"}, timeout=10)
    response.raise_for_status()
    return response.json()


def avatar_url(user):
    if user.get("avatar"):
        return f"https://cdn.discordapp.com/avatars/{user['id']}/{user['avatar']}.png?size=64"
    return None


@bp.route("/login/discord/callback")
def discord_callback():
    if not discord_enabled():
        abort(404)
    expected = session.pop("oauth_state", None)
    if not expected or not hmac.compare_digest(expected, request.args.get("state", "")):
        flash("That login attempt expired. Please try again.", "error")
        return redirect(url_for("auth.login"))
    if request.args.get("error") or not request.args.get("code"):
        flash("Discord login was cancelled.", "info")
        return redirect(url_for("auth.login"))

    try:
        user = fetch_discord_user(exchange_code(request.args["code"]))
    except (requests.RequestException, KeyError, ValueError):
        current_app.logger.exception("Discord login failed")
        flash("We couldn't reach Discord. Please try again in a minute.", "error")
        return redirect(url_for("auth.login"))

    admin = db.session.scalars(db.select(Admin).where(Admin.discord_id == str(user["id"]))).first()
    if admin is None or not admin.is_active:
        current_app.logger.warning("Discord login refused for %s (%s)", user.get("username"), user["id"])
        return render_template("admin/not_allowed.html", discord_user=user), 403

    admin.name = user.get("global_name") or user.get("username") or admin.name
    admin.avatar_url = avatar_url(user)
    return finish_login(admin)


def _link_serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="admin-login-link")


def make_login_link(admin):
    """A link that logs `admin` in once, within LOGIN_LINK_MAX_AGE seconds."""
    token = _link_serializer().dumps({"id": admin.id, "nonce": admin.login_nonce})
    # Works from the command line too, where there's no web request to build URLs from.
    with current_app.test_request_context(base_url=current_app.config["SITE_URL"]):
        return url_for("auth.login_link", token=token, _external=True)


@bp.route("/login/link/<token>")
def login_link(token):
    try:
        data = _link_serializer().loads(token, max_age=LOGIN_LINK_MAX_AGE)
    except SignatureExpired:
        flash("That login link has expired. Make a new one with `flask admin login-link`.", "error")
        return redirect(url_for("auth.login"))
    except BadSignature:
        abort(404)
    admin = db.session.get(Admin, data.get("id"))
    if admin is None or not admin.is_active or not hmac.compare_digest(admin.login_nonce, data.get("nonce", "")):
        flash("That login link has already been used.", "error")
        return redirect(url_for("auth.login"))
    return finish_login(admin)


@bp.route("/logout", methods=["POST"])
def logout():
    logout_user()
    flash("You're logged out.", "info")
    return redirect(url_for("public.home"))
