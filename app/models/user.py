import hashlib
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from flask_login import UserMixin

from app.constants import ROLE_ADMIN, STAFF_ROLES
from app.extensions import db
from app.models.mixins import TimestampMixin, utcnow

_hasher = PasswordHasher()
RESET_TOKEN_VALID_FOR = timedelta(hours=1)


def _hash_token(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


class User(UserMixin, TimestampMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    email = db.Column(db.String(255), unique=True, nullable=True)
    full_name = db.Column(db.String(128), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="staff")
    preferred_language = db.Column(db.String(5), nullable=False, default="nl")
    is_active_flag = db.Column("is_active", db.Boolean, nullable=False, default=True)
    last_login_at = db.Column(db.DateTime(timezone=True), nullable=True)

    # Per-staff planning capacity; NULL falls back to Settings.daily_capacity_minutes.
    daily_capacity_minutes = db.Column(db.Integer, nullable=True)

    # Short-lived, one-time secret for the forgot-password flow — same
    # random-token shape as Order.portal_token, but with an expiry since this
    # one is meant to be used within the hour, not indefinitely.
    reset_token = db.Column(db.String(64), unique=True, nullable=True, index=True)
    reset_token_expires_at = db.Column(db.DateTime(timezone=True), nullable=True)
    totp_secret = db.Column(db.String(64), nullable=True)
    totp_enabled = db.Column(db.Boolean, nullable=False, default=False)

    # Email OTP 2FA (standalone or fallback when TOTP is enabled).
    email_otp_enabled = db.Column(db.Boolean, nullable=False, default=False)
    email_otp_hash = db.Column(db.String(128), nullable=True)
    email_otp_expires_at = db.Column(db.DateTime(timezone=True), nullable=True)
    email_otp_attempts = db.Column(db.Integer, nullable=False, default=0)
    email_otp_sent_at = db.Column(db.DateTime(timezone=True), nullable=True)

    # Bumped to revoke every trusted-device cookie for this user (2FA disable /
    # password change). Cookie carries the version that was current at issue.
    trusted_device_version = db.Column(db.Integer, nullable=False, default=0)

    # Google OpenID "sub" — unique per Google account when linked.
    google_sub = db.Column(db.String(255), unique=True, nullable=True)

    shop_id = db.Column(db.Integer, db.ForeignKey("shops.id", name="fk_users_shop_id"), nullable=True)

    def set_password(self, raw_password):
        self.password_hash = _hasher.hash(raw_password)
        self.reset_token = None
        self.reset_token_expires_at = None

    def check_password(self, raw_password):
        try:
            valid = _hasher.verify(self.password_hash, raw_password)
        except VerifyMismatchError:
            return False
        if valid and _hasher.check_needs_rehash(self.password_hash):
            # Rehash only — do not clear an outstanding password-reset token.
            self.password_hash = _hasher.hash(raw_password)
        return valid

    @staticmethod
    def hash_reset_token(raw):
        return _hash_token(raw)

    def issue_reset_token(self):
        raw = secrets.token_urlsafe(32)
        self.reset_token = self.hash_reset_token(raw)
        self.reset_token_expires_at = utcnow() + RESET_TOKEN_VALID_FOR
        return raw

    @classmethod
    def find_by_reset_token(cls, raw):
        if not raw:
            return None
        return cls.query.filter_by(reset_token=cls.hash_reset_token(raw)).first()

    def bump_trusted_device_version(self):
        self.trusted_device_version = (self.trusted_device_version or 0) + 1

    @property
    def is_admin(self):
        return self.role == ROLE_ADMIN

    @property
    def is_staff_role(self):
        return self.role in STAFF_ROLES

    @property
    def is_active(self):
        return self.is_active_flag

    @property
    def two_factor_enabled(self):
        return bool(self.totp_enabled or self.email_otp_enabled)

    def __repr__(self):
        return f"<User {self.username} ({self.role})>"


INVITE_VALID_FOR = timedelta(days=7)


class UserInvite(TimestampMixin, db.Model):
    """Pending staff invite (admin-created). Accepted either through the
    emailed link (choose username + password) or, where enabled, by signing
    in with Google using the invited email."""

    __tablename__ = "user_invites"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    invited_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", name="fk_user_invites_invited_by_id_users"),
        nullable=True,
    )
    accepted_at = db.Column(db.DateTime(timezone=True), nullable=True)
    accepted_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", name="fk_user_invites_accepted_user_id_users"),
        nullable=True,
    )

    invited_by = db.relationship("User", foreign_keys=[invited_by_id])
    accepted_user = db.relationship("User", foreign_keys=[accepted_user_id])
    # Only the hash is stored; the raw token exists in the email link alone.
    token_hash = db.Column(db.String(64), nullable=True, unique=True, index=True)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=True)

    @property
    def is_pending(self):
        return self.accepted_at is None

    @property
    def is_expired(self):
        if self.expires_at is None:
            return True
        expires = self.expires_at
        # SQLite drops tzinfo on round-trip; compare naive UTC on both sides.
        if expires.tzinfo is not None:
            expires = expires.replace(tzinfo=None)
        return expires < utcnow().replace(tzinfo=None)

    def issue_token(self):
        raw = secrets.token_urlsafe(32)
        self.token_hash = _hash_token(raw)
        self.expires_at = utcnow() + INVITE_VALID_FOR
        return raw

    @classmethod
    def find_valid(cls, raw):
        if not raw:
            return None
        invite = cls.query.filter_by(token_hash=_hash_token(raw)).first()
        if invite is None or not invite.is_pending or invite.is_expired:
            return None
        return invite

    def mark_accepted(self, user):
        self.accepted_at = utcnow()
        self.accepted_user_id = user.id
        self.token_hash = None

    def __repr__(self):
        return f"<UserInvite {self.email}>"
