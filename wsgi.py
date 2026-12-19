"""WSGI entry point. PythonAnywhere's WSGI file imports `application` from here."""

import os

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from rh import create_app  # noqa: E402  (load .env before reading config)

application = app = create_app()
