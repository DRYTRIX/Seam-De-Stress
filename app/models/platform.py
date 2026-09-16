import hashlib
import json
import secrets

from app.extensions import db
from app.models.mixins import TimestampMixin


class ApiKey(TimestampMixin, db.Model):
    __tablename__ = "api_keys"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_api_keys_user_id"), nullable=False)
    key_prefix = db.Column(db.String(12), nullable=False, index=True)
    key_hash = db.Column(db.String(128), nullable=False)
    description = db.Column(db.String(255), nullable=True)
    last_used_at = db.Column(db.DateTime(timezone=True), nullable=True)
    scopes = db.Column(db.Text, nullable=False, default="[]")
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    user = db.relationship("User")

    @staticmethod
    def hash_key(raw_key):
        return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()

    @classmethod
    def generate(cls, user_id, description="", scopes=None):
        raw = f"sds_{secrets.token_urlsafe(32)}"
        key = cls(
            user_id=user_id,
            key_prefix=raw[:12],
            key_hash=cls.hash_key(raw),
            description=description or None,
            scopes=json.dumps(scopes or ["read"]),
        )
        return key, raw

    def scopes_list(self):
        try:
            return json.loads(self.scopes or "[]")
        except json.JSONDecodeError:
            return []

    def __repr__(self):
        return f"<ApiKey {self.key_prefix}…>"


class Webhook(TimestampMixin, db.Model):
    __tablename__ = "webhooks"

    id = db.Column(db.Integer, primary_key=True)
    url = db.Column(db.String(512), nullable=False)
    secret = db.Column(db.String(128), nullable=False, default=lambda: secrets.token_urlsafe(24))
    events = db.Column(db.Text, nullable=False, default='["order.status_changed"]')
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    last_delivered_at = db.Column(db.DateTime(timezone=True), nullable=True)
    last_status_code = db.Column(db.Integer, nullable=True)

    def events_list(self):
        try:
            return json.loads(self.events or "[]")
        except json.JSONDecodeError:
            return []

    def __repr__(self):
        return f"<Webhook {self.url}>"
