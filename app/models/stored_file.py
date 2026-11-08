import hashlib

from app.extensions import db
from app.models.mixins import TimestampMixin


class StoredFile(TimestampMixin, db.Model):
    """Binary blob stored in the database (garment photos, logo, etc.)."""

    __tablename__ = "stored_files"

    id = db.Column(db.Integer, primary_key=True)
    content_type = db.Column(db.String(128), nullable=False, default="application/octet-stream")
    size_bytes = db.Column(db.Integer, nullable=False, default=0)
    sha256 = db.Column(db.String(64), nullable=False, default="")
    original_name = db.Column(db.String(255), nullable=True)
    data = db.Column(db.LargeBinary, nullable=False)

    @classmethod
    def from_bytes(cls, data, content_type, original_name=None):
        payload = bytes(data) if not isinstance(data, bytes) else data
        return cls(
            data=payload,
            content_type=content_type or "application/octet-stream",
            size_bytes=len(payload),
            sha256=hashlib.sha256(payload).hexdigest(),
            original_name=original_name,
        )

    def __repr__(self):
        return f"<StoredFile {self.id} {self.content_type} {self.size_bytes}b>"
