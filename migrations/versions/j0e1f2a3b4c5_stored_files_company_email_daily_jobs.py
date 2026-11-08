"""stored_files table; garment photos + logo as FKs; company_email; daily jobs marker

Revision ID: j0e1f2a3b4c5
Revises: i9d0e1f2a3b4
Create Date: 2026-11-08 08:00:00.000000

"""

import hashlib
import os
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "j0e1f2a3b4c5"
down_revision = "i9d0e1f2a3b4"
branch_labels = None
depends_on = None


def _read_file_bytes(upload_folder, relative_path):
    if not relative_path or not upload_folder:
        return None
    abs_path = os.path.join(upload_folder, relative_path)
    if not os.path.isfile(abs_path):
        return None
    with open(abs_path, "rb") as handle:
        return handle.read()


def _content_type_for(path):
    ext = os.path.splitext(path or "")[1].lower()
    return {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
    }.get(ext, "application/octet-stream")


def _insert_stored_file(conn, stored_files, data, content_type, original_name):
    payload = data or b""
    now = datetime.now(timezone.utc)
    result = conn.execute(
        stored_files.insert().values(
            content_type=content_type,
            size_bytes=len(payload),
            sha256=hashlib.sha256(payload).hexdigest(),
            original_name=original_name,
            data=payload,
            created_at=now,
            updated_at=now,
        )
    )
    return result.inserted_primary_key[0]


def upgrade():
    op.create_table(
        "stored_files",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("content_type", sa.String(length=128), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("original_name", sa.String(length=255), nullable=True),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.add_column(sa.Column("company_email", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("logo_file_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("last_daily_jobs_date", sa.String(length=10), nullable=True))
        batch_op.create_foreign_key(
            "fk_settings_logo_file_id",
            "stored_files",
            ["logo_file_id"],
            ["id"],
        )

    with op.batch_alter_table("garment_photos", schema=None) as batch_op:
        batch_op.add_column(sa.Column("file_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("thumbnail_file_id", sa.Integer(), nullable=True))

    # Data migration from UPLOAD_FOLDER (no-op when empty / missing).
    conn = op.get_bind()
    meta = sa.MetaData()
    meta.reflect(bind=conn, only=["stored_files", "garment_photos", "settings"])
    stored_files = meta.tables["stored_files"]
    garment_photos = meta.tables["garment_photos"]
    settings_t = meta.tables["settings"]

    upload_folder = os.environ.get("UPLOAD_FOLDER", "/data/uploads")

    for row in conn.execute(sa.select(garment_photos)).mappings():
        full_bytes = _read_file_bytes(upload_folder, row["filename"]) or b""
        thumb_bytes = _read_file_bytes(upload_folder, row["thumbnail_filename"]) or b""
        file_id = _insert_stored_file(
            conn,
            stored_files,
            full_bytes,
            _content_type_for(row["filename"]),
            os.path.basename(row["filename"] or "photo.jpg"),
        )
        thumb_id = _insert_stored_file(
            conn,
            stored_files,
            thumb_bytes,
            _content_type_for(row["thumbnail_filename"]),
            os.path.basename(row["thumbnail_filename"] or "thumb.jpg"),
        )
        conn.execute(
            garment_photos.update()
            .where(garment_photos.c.id == row["id"])
            .values(file_id=file_id, thumbnail_file_id=thumb_id)
        )

    # Placeholder rows for any photos whose files were already gone — keep
    # NOT NULL constraints happy.
    for row in conn.execute(
        sa.select(garment_photos).where(
            sa.or_(garment_photos.c.file_id.is_(None), garment_photos.c.thumbnail_file_id.is_(None))
        )
    ).mappings():
        file_id = row["file_id"] or _insert_stored_file(
            conn, stored_files, b"", "application/octet-stream", "missing.jpg"
        )
        thumb_id = row["thumbnail_file_id"] or _insert_stored_file(
            conn, stored_files, b"", "application/octet-stream", "missing_thumb.jpg"
        )
        conn.execute(
            garment_photos.update()
            .where(garment_photos.c.id == row["id"])
            .values(file_id=file_id, thumbnail_file_id=thumb_id)
        )

    if "logo_filename" in settings_t.c:
        for row in conn.execute(sa.select(settings_t)).mappings():
            rel = row.get("logo_filename")
            if not rel:
                continue
            data = _read_file_bytes(upload_folder, rel)
            if data is None:
                continue
            logo_id = _insert_stored_file(
                conn,
                stored_files,
                data,
                _content_type_for(rel),
                os.path.basename(rel),
            )
            conn.execute(
                settings_t.update().where(settings_t.c.id == row["id"]).values(logo_file_id=logo_id)
            )

    with op.batch_alter_table("garment_photos", schema=None) as batch_op:
        batch_op.alter_column("file_id", existing_type=sa.Integer(), nullable=False)
        batch_op.alter_column("thumbnail_file_id", existing_type=sa.Integer(), nullable=False)
        batch_op.create_foreign_key(
            "fk_garment_photos_file_id",
            "stored_files",
            ["file_id"],
            ["id"],
        )
        batch_op.create_foreign_key(
            "fk_garment_photos_thumbnail_file_id",
            "stored_files",
            ["thumbnail_file_id"],
            ["id"],
        )
        batch_op.drop_column("filename")
        batch_op.drop_column("thumbnail_filename")

    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.drop_column("logo_filename")


def downgrade():
    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.add_column(sa.Column("logo_filename", sa.String(length=255), nullable=True))

    with op.batch_alter_table("garment_photos", schema=None) as batch_op:
        batch_op.add_column(sa.Column("filename", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("thumbnail_filename", sa.String(length=255), nullable=True))

    conn = op.get_bind()
    meta = sa.MetaData()
    meta.reflect(bind=conn, only=["stored_files", "garment_photos", "settings"])
    stored_files = meta.tables["stored_files"]
    garment_photos = meta.tables["garment_photos"]
    settings_t = meta.tables["settings"]

    for row in conn.execute(sa.select(garment_photos)).mappings():
        full = conn.execute(
            sa.select(stored_files.c.original_name).where(stored_files.c.id == row["file_id"])
        ).scalar()
        thumb = conn.execute(
            sa.select(stored_files.c.original_name).where(
                stored_files.c.id == row["thumbnail_file_id"]
            )
        ).scalar()
        conn.execute(
            garment_photos.update()
            .where(garment_photos.c.id == row["id"])
            .values(
                filename=full or f"file-{row['file_id']}.jpg",
                thumbnail_filename=thumb or f"thumb-{row['thumbnail_file_id']}.jpg",
            )
        )

    for row in conn.execute(sa.select(settings_t)).mappings():
        if not row["logo_file_id"]:
            continue
        name = conn.execute(
            sa.select(stored_files.c.original_name).where(stored_files.c.id == row["logo_file_id"])
        ).scalar()
        conn.execute(
            settings_t.update()
            .where(settings_t.c.id == row["id"])
            .values(logo_filename=f"branding/{name}" if name else None)
        )

    with op.batch_alter_table("garment_photos", schema=None) as batch_op:
        batch_op.alter_column("filename", existing_type=sa.String(length=255), nullable=False)
        batch_op.alter_column(
            "thumbnail_filename", existing_type=sa.String(length=255), nullable=False
        )
        batch_op.drop_constraint("fk_garment_photos_file_id", type_="foreignkey")
        batch_op.drop_constraint("fk_garment_photos_thumbnail_file_id", type_="foreignkey")
        batch_op.drop_column("file_id")
        batch_op.drop_column("thumbnail_file_id")

    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.drop_constraint("fk_settings_logo_file_id", type_="foreignkey")
        batch_op.drop_column("logo_file_id")
        batch_op.drop_column("company_email")
        batch_op.drop_column("last_daily_jobs_date")

    op.drop_table("stored_files")
