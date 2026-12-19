import pytest
from flask import g

from rh import create_app
from rh.config import TestConfig
from rh.extensions import db
from rh.models import Admin


@pytest.fixture
def app():
    app = create_app(TestConfig)

    # Tests hold one app context open so they can query the database between
    # requests. Requests then share `g`, where Flask-Login caches the current
    # user; clear it so each test request loads its own user, as in production.
    @app.before_request
    def forget_cached_user():
        g.pop("_login_user", None)

    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def make_admin(name="Drew", discord_id="111111111111111111", **extra):
    admin = Admin(name=name, discord_id=discord_id, **extra)
    db.session.add(admin)
    db.session.commit()
    return admin


def log_in(client, admin):
    with client.session_transaction() as session:
        session["_user_id"] = str(admin.id)
        session["_fresh"] = True


@pytest.fixture
def owner(app):
    return make_admin(is_owner=True)


@pytest.fixture
def owner_client(client, owner):
    log_in(client, owner)
    return client
