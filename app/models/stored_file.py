import hashlib
import logging

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.extensions import db
from app.models.mixins import TimestampMixin
from app.services import object_storage

log = logging.getLogger(__name__)

_DELETE_KEYS = "sds_object_keys_to_delete"
_NEW_KEYS = "sds_object_keys_uploaded"


class StoredFile(TimestampMixin, db.Model):
    """Garment photo / logo bytes, kept either in object storage (R2, when
    configured) or inline in ``data`` (self-hosted default and legacy rows)."""

    __tablename__ = "stored_files"

    id = db.Column(db.Integer, primary_key=True)
    content_type = db.Column(db.String(128), nullable=False, default="application/octet-stream")
    size_bytes = db.Column(db.Integer, nullable=False, default=0)
    sha256 = db.Column(db.String(64), nullable=False, default="")
    original_name = db.Column(db.String(255), nullable=True)
    data = db.Column(db.LargeBinary, nullable=True)
    storage_key = db.Column(db.String(255), nullable=True)

    @classmethod
    def from_bytes(cls, data, content_type, original_name=None):
        payload = bytes(data) if not isinstance(data, bytes) else data
        content_type = content_type or "application/octet-stream"
        row = cls(
            content_type=content_type,
            size_bytes=len(payload),
            sha256=hashlib.sha256(payload).hexdigest(),
            original_name=original_name,
        )
        if object_storage.is_enabled():
            key = object_storage.new_key()
            object_storage.put(key, payload, content_type)
            db.session.info.setdefault(_NEW_KEYS, []).append(key)
            row.storage_key = key
        else:
            row.data = payload
        return row

    def read_bytes(self):
        if self.storage_key:
            return object_storage.get(self.storage_key)
        return bytes(self.data or b"")

    def __repr__(self):
        return f"<StoredFile {self.id} {self.content_type} {self.size_bytes}b>"


# Object deletes wait for the DB commit: deleting first and then rolling back
# would leave rows pointing at missing objects. Uploads whose transaction rolls
# back are cleaned up so they don't leak storage.
@event.listens_for(Session, "after_flush")
def _collect_deleted_objects(session, flush_context):
    for obj in session.deleted:
        if isinstance(obj, StoredFile) and obj.storage_key:
            session.info.setdefault(_DELETE_KEYS, []).append(obj.storage_key)


@event.listens_for(Session, "after_commit")
def _delete_objects_after_commit(session):
    session.info.pop(_NEW_KEYS, None)
    keys = session.info.pop(_DELETE_KEYS, None)
    if keys:
        _safe_delete(keys)


@event.listens_for(Session, "after_rollback")
def _discard_uploads_after_rollback(session):
    session.info.pop(_DELETE_KEYS, None)
    keys = session.info.pop(_NEW_KEYS, None)
    if keys:
        _safe_delete(keys)


def _safe_delete(keys):
    if not object_storage.is_enabled():
        return
    try:
        object_storage.delete_keys(keys)
    except Exception:
        # An orphaned object only costs storage; never fail the request.
        log.exception("Object storage delete failed for %d key(s)", len(keys))
