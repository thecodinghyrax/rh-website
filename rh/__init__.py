"""Renewed Hope guild website."""

import os
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import Flask, render_template
from werkzeug.middleware.proxy_fix import ProxyFix

from .config import Config
from .extensions import db, migrate

SITE_TIMEZONE = ZoneInfo("America/Chicago")


def local_today():
    """Today's date where the guild is (Central time), not the server's UTC."""
    return datetime.now(SITE_TIMEZONE).date()


def create_app(config_class=Config):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_class)

    if not app.config.get("SQLALCHEMY_DATABASE_URI"):
        os.makedirs(app.instance_path, exist_ok=True)
        app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(app.instance_path, "rh.db")

    if not app.config.get("SECRET_KEY"):
        if app.debug or app.testing:
            app.config["SECRET_KEY"] = "dev-only-not-secret"
        else:
            raise RuntimeError("SECRET_KEY is not set. Copy .env.example to .env and fill it in.")

    if app.config.get("BEHIND_PROXY"):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    migrate.init_app(app, db)

    from . import models  # noqa: F401  (register models with Alembic)
    from .cli import register_cli
    from .public import bp as public_bp
    from .search import highlight

    app.register_blueprint(public_bp)
    register_cli(app)
    app.add_template_filter(highlight)

    @app.errorhandler(404)
    def not_found(error):
        return render_template("errors/404.html"), 404

    @app.context_processor
    def inject_globals():
        return {"current_year": local_today().year}

    return app
