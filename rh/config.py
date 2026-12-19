"""Configuration, read from environment variables (see .env.example)."""

import os


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY")

    # None means "use SQLite in the instance folder"; create_app fills it in.
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL") or None
    SQLALCHEMY_ENGINE_OPTIONS = {
        # PythonAnywhere's MySQL drops idle connections after 300 seconds.
        "pool_recycle": 280,
        "pool_pre_ping": True,
    }

    DEVOTIONALS_PER_PAGE = 10


class TestConfig(Config):
    TESTING = True
    SECRET_KEY = "test"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_ENGINE_OPTIONS = {}
