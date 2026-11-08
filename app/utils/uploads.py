import io
import os
import uuid

from PIL import Image, ImageOps

from app.extensions import db
from app.models.stored_file import StoredFile

# Cap decompression so a tiny crafted upload cannot expand into multi-GB bitmaps.
Image.MAX_IMAGE_PIXELS = 40_000_000

ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
_UPLOAD_SIZE_FALLBACK = 2 * 1024 * 1024


def upload_size_hint(file_storage) -> int:
    """Best-effort byte size of an incoming upload for quota checks."""
    length = getattr(file_storage, "content_length", None)
    if length:
        return int(length)
    try:
        stream = file_storage.stream
        pos = stream.tell()
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(pos)
        return int(size) if size else _UPLOAD_SIZE_FALLBACK
    except Exception:
        return _UPLOAD_SIZE_FALLBACK

# Passed to Image.open() so Pillow only parses these formats, regardless of what
# the uploaded filename claims — Image.open() otherwise sniffs file *content* and
# will happily decode an unrelated format (e.g. PSD) hidden behind a .jpg name.
ALLOWED_IMAGE_FORMATS = ["JPEG", "PNG", "WEBP"]
MAX_DIMENSION = 1600
THUMBNAIL_SIZE = (400, 400)
LOGO_MAX_DIMENSION = 600


def allowed_file(filename):
    return bool(filename) and "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def _image_to_jpeg_bytes(img, quality):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def save_garment_photo(file_storage, garment_id=None, upload_folder=None, order_id=None):
    """Save an uploaded garment photo (EXIF-transposed, capped) plus a thumbnail
    as StoredFile rows. Returns (full_file, thumb_file).

    ``garment_id``, ``upload_folder``, and ``order_id`` are accepted for
    backward-compatible call sites / tests but unused — files live in the DB.
    """
    with Image.open(file_storage.stream, formats=ALLOWED_IMAGE_FORMATS) as img:
        img = ImageOps.exif_transpose(img)
        img = img.convert("RGB")

        full = img.copy()
        full.thumbnail((MAX_DIMENSION, MAX_DIMENSION))
        full_bytes = _image_to_jpeg_bytes(full, 88)

        thumb = img.copy()
        thumb.thumbnail(THUMBNAIL_SIZE)
        thumb_bytes = _image_to_jpeg_bytes(thumb, 82)

    unique = uuid.uuid4().hex
    full_file = StoredFile.from_bytes(
        full_bytes, "image/jpeg", original_name=f"{unique}.jpg"
    )
    thumb_file = StoredFile.from_bytes(
        thumb_bytes, "image/jpeg", original_name=f"{unique}_thumb.jpg"
    )
    db.session.add(full_file)
    db.session.add(thumb_file)
    db.session.flush()
    from app.saas.limits import adjust_tenant_storage

    adjust_tenant_storage(full_file.size_bytes + thumb_file.size_bytes)
    return full_file, thumb_file


def delete_garment_photo_files(photo, upload_folder=None):
    """Delete a GarmentPhoto and its StoredFile blobs.

    Deletes the photo row first so FK constraints stay happy, then the files.
    Callers must not ``db.session.delete(photo)`` again afterward.
    """
    from app.saas.limits import adjust_tenant_storage

    full = photo.file
    thumb = photo.thumbnail_file
    freed = (full.size_bytes if full else 0) + (thumb.size_bytes if thumb else 0)
    db.session.delete(photo)
    db.session.flush()
    for stored in (full, thumb):
        if stored is not None:
            db.session.delete(stored)
    if freed:
        adjust_tenant_storage(-freed)


def save_logo(file_storage, upload_folder=None):
    """Save the shop logo as a StoredFile, keeping the original format so a PNG
    logo's transparency survives for letterhead use. Returns the StoredFile.
    """
    ext = file_storage.filename.rsplit(".", 1)[1].lower()
    content_type = {
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "webp": "image/webp",
    }.get(ext, "application/octet-stream")

    with Image.open(file_storage.stream, formats=ALLOWED_IMAGE_FORMATS) as img:
        img = ImageOps.exif_transpose(img)
        if img.mode not in ("RGB", "RGBA", "P"):
            img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
        img.thumbnail((LOGO_MAX_DIMENSION, LOGO_MAX_DIMENSION))
        buf = io.BytesIO()
        format_name = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "webp": "WEBP"}.get(
            ext, "PNG"
        )
        save_kwargs = {"format": format_name}
        if ext in ("jpg", "jpeg"):
            save_kwargs["quality"] = 90
        img.save(buf, **save_kwargs)
        payload = buf.getvalue()

    stored = StoredFile.from_bytes(
        payload, content_type, original_name=f"logo.{ext}"
    )
    db.session.add(stored)
    db.session.flush()
    from app.saas.limits import adjust_tenant_storage

    adjust_tenant_storage(stored.size_bytes)
    return stored
