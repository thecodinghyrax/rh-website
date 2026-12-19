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

    # Podcast feed (/devotionals/feed.xml)
    PODCAST_TITLE = "Renewed Hope Devotionals"
    PODCAST_DESCRIPTION = (
        "Weekly devotionals from Renewed Hope, a Christian World of Warcraft community. "
        "Recorded live in our Discord every Monday at 8:30 PM Central."
    )
    PODCAST_AUTHOR = "Renewed Hope"
    # Apple Podcasts wants an owner email and square artwork (1400-3000 px).
    # Both are optional; set them before submitting the feed to directories.
    PODCAST_OWNER_EMAIL = os.environ.get("PODCAST_OWNER_EMAIL")
    PODCAST_IMAGE_URL = os.environ.get("PODCAST_IMAGE_URL")
    # Devotionals are recorded Monday evenings; used for each episode's time.
    DEVOTIONAL_START = (20, 30)

    # PythonAnywhere terminates HTTPS in front of the app; trust its
    # X-Forwarded-* headers so generated links use https://.
    BEHIND_PROXY = os.environ.get("BEHIND_PROXY", "1") == "1"


class TestConfig(Config):
    TESTING = True
    SECRET_KEY = "test"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_ENGINE_OPTIONS = {}
