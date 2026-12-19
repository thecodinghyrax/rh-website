"""Configuration, read from environment variables (see .env.example)."""

import os
from datetime import timedelta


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
    # Scripture references link to Bible Gateway in this translation.
    BIBLE_VERSION = os.environ.get("BIBLE_VERSION", "NIV")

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

    # Public address of the site, used when a link is built outside a web
    # request (e.g. `flask admin login-link`).
    SITE_URL = os.environ.get("SITE_URL", "http://127.0.0.1:5000").rstrip("/")

    # Cookies only over HTTPS. Turned off automatically under `flask --debug run`.
    SESSION_COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "1") == "1"
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_DURATION = timedelta(days=30)
    WTF_CSRF_TIME_LIMIT = None  # tokens last for the session; long edit sessions shouldn't fail

    # Discord login. Create an application at https://discord.com/developers/applications
    DISCORD_CLIENT_ID = os.environ.get("DISCORD_CLIENT_ID")
    DISCORD_CLIENT_SECRET = os.environ.get("DISCORD_CLIENT_SECRET")

    # Azure Blob Storage for devotional audio (browser uploads straight to Azure).
    AZURE_STORAGE_CONNECTION_STRING = os.environ.get("AZURE_STORAGE_CONNECTION_STRING")
    AZURE_AUDIO_CONTAINER = os.environ.get("AZURE_AUDIO_CONTAINER", "devotionals")
    MAX_AUDIO_MB = 300

    # Gallery images (resized on the server, stored in Azure next to the audio).
    AZURE_IMAGE_CONTAINER = os.environ.get("AZURE_IMAGE_CONTAINER", "images")
    MAX_CONTENT_LENGTH = 30 * 1024 * 1024  # largest request the site accepts (image uploads)

    # Raider.IO guild progression. Bump the expansion when a new one launches
    # (Midnight is 11); the widget also checks the previous expansion.
    RAIDERIO_EXPANSION_ID = int(os.environ.get("RAIDERIO_EXPANSION_ID", "11"))
    RAIDERIO_CACHE_SECONDS = 3600
    RAIDERIO_TIMEOUT = 4


class TestConfig(Config):
    TESTING = True
    SECRET_KEY = "test"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_ENGINE_OPTIONS = {}
    WTF_CSRF_ENABLED = False  # tests that check CSRF turn it back on
    RAIDERIO_TIMEOUT = 0.01
    SITE_URL = "http://localhost"
    DISCORD_CLIENT_ID = "test-client"
    DISCORD_CLIENT_SECRET = "test-secret"
    # A well-formed but fake account; SAS tokens are signed locally, no network.
    AZURE_STORAGE_CONNECTION_STRING = (
        "DefaultEndpointsProtocol=https;AccountName=testaccount;"
        "AccountKey=dGVzdGtleXRlc3RrZXl0ZXN0a2V5dGVzdGtleQ==;EndpointSuffix=core.windows.net"
    )
