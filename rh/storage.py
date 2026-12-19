"""Azure Blob Storage for devotional audio.

The browser uploads MP3s straight to Azure, so large files never pass through
PythonAnywhere. The server only signs a short-lived URL (a SAS token) that
allows creating one new, uniquely named file in the audio container.
"""

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from azure.storage.blob import BlobSasPermissions, generate_blob_sas
from flask import current_app

UPLOAD_WINDOW = timedelta(minutes=30)


@dataclass(frozen=True)
class StorageAccount:
    name: str
    key: str
    blob_endpoint: str  # e.g. https://renewedhope.blob.core.windows.net


def parse_connection_string(conn_str):
    parts = dict(p.split("=", 1) for p in conn_str.split(";") if "=" in p)
    try:
        name, key = parts["AccountName"], parts["AccountKey"]
    except KeyError:
        raise ValueError("connection string needs AccountName and AccountKey") from None
    endpoint = parts.get("BlobEndpoint") or (
        f"{parts.get('DefaultEndpointsProtocol', 'https')}://{name}.blob.{parts.get('EndpointSuffix', 'core.windows.net')}"
    )
    return StorageAccount(name=name, key=key, blob_endpoint=endpoint.rstrip("/"))


def get_account():
    conn_str = current_app.config.get("AZURE_STORAGE_CONNECTION_STRING")
    return parse_connection_string(conn_str) if conn_str else None


def uploads_enabled():
    return get_account() is not None


def container_url():
    account = get_account()
    return f"{account.blob_endpoint}/{current_app.config['AZURE_AUDIO_CONTAINER']}"


def audio_blob_name(day):
    """2026-12-21-devotional-3f9a1c.mp3: dated, and never overwrites an existing file."""
    return f"{day.isoformat()}-devotional-{secrets.token_hex(3)}.mp3"


@dataclass(frozen=True)
class UploadTarget:
    blob_name: str
    upload_url: str  # PUT the file here (includes the SAS token)
    public_url: str  # where listeners stream it from
    expires_at: datetime


def audio_upload_target(day, now=None):
    account = get_account()
    if account is None:
        raise RuntimeError("Azure storage is not configured")
    container = current_app.config["AZURE_AUDIO_CONTAINER"]
    blob_name = audio_blob_name(day)
    expires_at = (now or datetime.now(timezone.utc)) + UPLOAD_WINDOW
    sas = generate_blob_sas(
        account_name=account.name,
        container_name=container,
        blob_name=blob_name,
        account_key=account.key,
        # Create only: the token can't overwrite or read other files.
        permission=BlobSasPermissions(create=True),
        expiry=expires_at,
    )
    public_url = f"{account.blob_endpoint}/{container}/{quote(blob_name)}"
    return UploadTarget(blob_name, f"{public_url}?{sas}", public_url, expires_at)


def is_our_audio_url(url):
    return uploads_enabled() and url.startswith(container_url() + "/")
