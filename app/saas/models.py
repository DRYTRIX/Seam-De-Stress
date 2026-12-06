"""Platform (control-plane) models. Live in the ``platform`` Postgres schema."""

from datetime import datetime, timezone

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.extensions import db
from app.models.mixins import TimestampMixin

_hasher = PasswordHasher()

TENANT_STATUSES = (
    "pending",  # signup started, Checkout not completed
    "provisioning",  # Checkout done, schema being created
    "trialing",
    "active",
    "past_due",
    "locked",
    "canceled",
    "suspended",  # operator-forced
    "closed",  # schema + files purged; row kept so the slug stays reserved
)


class Tenant(TimestampMixin, db.Model):
    __tablename__ = "tenants"
    __table_args__ = {"schema": "platform"}

    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(64), unique=True, nullable=False, index=True)
    schema_name = db.Column(db.String(80), unique=True, nullable=False)
    name = db.Column(db.String(128), nullable=False)
    owner_email = db.Column(db.String(255), nullable=False, index=True)
    # Hashed owner password collected at signup; cleared after provisioning.
    owner_password_hash = db.Column(db.String(255), nullable=True)
    owner_language = db.Column(db.String(8), nullable=False, default="nl")

    plan = db.Column(db.String(20), nullable=False, default="solo")
    billing_interval = db.Column(db.String(10), nullable=False, default="month")
    status = db.Column(db.String(20), nullable=False, default="pending", index=True)

    trial_ends_at = db.Column(db.DateTime(timezone=True), nullable=True)
    grace_until = db.Column(db.DateTime(timezone=True), nullable=True)

    stripe_customer_id = db.Column(db.String(64), nullable=True, index=True)
    stripe_subscription_id = db.Column(db.String(64), nullable=True, index=True)
    stripe_checkout_session_id = db.Column(db.String(128), nullable=True, index=True)

    storage_bytes = db.Column(db.BigInteger, nullable=False, default=0)
    last_activity_at = db.Column(db.DateTime(timezone=True), nullable=True)

    # Signup preference: seed the Belgian starter catalog during provision.
    seed_starter_catalog = db.Column(db.Boolean, nullable=False, default=True)

    # Lifecycle email de-dupe markers (platform-owned, not per-tenant Settings).
    trial_reminder_sent_at = db.Column(db.DateTime(timezone=True), nullable=True)
    payment_failed_email_sent_at = db.Column(db.DateTime(timezone=True), nullable=True)
    locked_email_sent_at = db.Column(db.DateTime(timezone=True), nullable=True)

    # Set when the subscription ends (canceled); cleared on reactivation.
    # The daily job purges the store's schema and files once it passes.
    data_delete_after = db.Column(db.DateTime(timezone=True), nullable=True, index=True)
    data_deletion_reminder_sent_at = db.Column(db.DateTime(timezone=True), nullable=True)
    closed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    def set_owner_password(self, raw):
        self.owner_password_hash = _hasher.hash(raw)

    def check_owner_password(self, raw):
        if not self.owner_password_hash:
            return False
        try:
            return _hasher.verify(self.owner_password_hash, raw)
        except VerifyMismatchError:
            return False

    @property
    def is_accessible(self):
        """Whether staff/portal may use the store (vs billing wall)."""
        if self.status in ("trialing", "active"):
            return True
        if self.status == "past_due":
            if self.grace_until and self.grace_until > datetime.now(timezone.utc):
                return True
            return False
        return False

    @property
    def is_locked(self):
        return not self.is_accessible

    def __repr__(self):
        return f"<Tenant {self.slug} {self.status}>"


class PlatformOperator(TimestampMixin, db.Model):
    __tablename__ = "operators"
    __table_args__ = {"schema": "platform"}

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    full_name = db.Column(db.String(128), nullable=False, default="")
    password_hash = db.Column(db.String(255), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    totp_secret = db.Column(db.String(64), nullable=True)
    totp_enabled = db.Column(db.Boolean, nullable=False, default=False)

    def set_password(self, raw):
        self.password_hash = _hasher.hash(raw)

    def check_password(self, raw):
        try:
            return _hasher.verify(self.password_hash, raw)
        except VerifyMismatchError:
            return False

    def __repr__(self):
        return f"<PlatformOperator {self.email}>"


class StripeEvent(TimestampMixin, db.Model):
    """Idempotency log for Stripe webhook event ids."""

    __tablename__ = "stripe_events"
    __table_args__ = {"schema": "platform"}

    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.String(128), unique=True, nullable=False, index=True)
    event_type = db.Column(db.String(128), nullable=False)
    processed_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<StripeEvent {self.event_id}>"


class OperatorAuditLog(TimestampMixin, db.Model):
    __tablename__ = "operator_audit_logs"
    __table_args__ = {"schema": "platform"}

    id = db.Column(db.Integer, primary_key=True)
    operator_id = db.Column(db.Integer, nullable=True)
    tenant_id = db.Column(db.Integer, nullable=True, index=True)
    action = db.Column(db.String(64), nullable=False)
    detail = db.Column(db.Text, nullable=True)

    def __repr__(self):
        return f"<OperatorAuditLog {self.action}>"
