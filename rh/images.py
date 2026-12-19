"""Gallery image processing and storage.

Uploads are resized on the server (screenshots are often 4K PNGs) into a
full-size JPEG (max 2000 px) and a thumbnail (max 600 px), then stored in
Azure Blob Storage. Without Azure settings (local development) they're saved
under instance/uploads instead.
"""

import io
import os
import secrets
from dataclasses import dataclass

from azure.core.exceptions import ResourceExistsError
from azure.storage.blob import BlobServiceClient, ContentSettings, PublicAccess
from flask import current_app, url_for
from PIL import Image, ImageOps, UnidentifiedImageError

from .storage import get_account

FULL_SIZE = (2000, 2000)
THUMB_SIZE = (600, 600)
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "GIF", "BMP"}
Image.MAX_IMAGE_PIXELS = 60_000_000  # refuse absurdly large images (decompression bombs)


class ImageError(ValueError):
    pass


@dataclass
class ProcessedImage:
    full: bytes
    thumb: bytes
    width: int
    height: int


def _jpeg(img, size, quality):
    copy = img.copy()
    copy.thumbnail(size, Image.LANCZOS)
    buf = io.BytesIO()
    copy.save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
    return buf.getvalue(), copy.size


def process_image(stream):
    try:
        img = Image.open(stream)
        if img.format not in ALLOWED_FORMATS:
            raise ImageError(f"{img.format or 'That'} images aren't supported. Use JPG, PNG or WebP.")
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ImageError("That file isn't an image we can read.") from exc
    img = ImageOps.exif_transpose(img)  # phone photos: honour the rotation flag
    if img.mode != "RGB":
        background = Image.new("RGB", img.size, (18, 20, 26))  # site background behind transparency
        background.paste(img.convert("RGBA"), mask=img.convert("RGBA").split()[-1])
        img = background
    full, (width, height) = _jpeg(img, FULL_SIZE, 85)
    thumb, _ = _jpeg(img, THUMB_SIZE, 80)
    return ProcessedImage(full, thumb, width, height)


def _azure_container():
    account = get_account()
    service = BlobServiceClient(account_url=account.blob_endpoint, credential={"account_name": account.name,
                                                                                 "account_key": account.key})
    container = service.get_container_client(current_app.config["AZURE_IMAGE_CONTAINER"])
    try:
        container.create_container(public_access=PublicAccess.Blob)
    except ResourceExistsError:
        pass
    return container


def _store(name, data, container=None):
    if container is not None:
        blob = container.upload_blob(
            name, data, overwrite=False,
            content_settings=ContentSettings(content_type="image/jpeg", cache_control="public, max-age=31536000"),
        )
        return blob.url
    folder = os.path.join(current_app.instance_path, "uploads")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), "wb") as fh:
        fh.write(data)
    return url_for("public.uploaded_file", name=name)


def save_image(processed):
    """Store both sizes; returns (full_url, thumb_url). Names are random, so nothing is overwritten."""
    base = secrets.token_hex(8)
    container = _azure_container() if get_account() else None
    return _store(f"{base}.jpg", processed.full, container), _store(f"{base}-thumb.jpg", processed.thumb, container)
