"""Plan limits (users / storage). No-ops when not running in SaaS mode."""

from flask import current_app, flash
from flask_babel import gettext as _


class LimitExceeded(Exception):
    """Raised when a SaaS plan quota would be exceeded."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


def _is_saas():
    return current_app.config.get("DEPLOYMENT_MODE") == "saas"


def assert_user_slot_available(extra=1, count_pending_invites=False):
    """Raise LimitExceeded if adding ``extra`` active users would exceed the plan.

    ``count_pending_invites`` reserves a seat for each open invite, so an
    admin can't send more invites than the plan can ever accept.
    """
    if not _is_saas():
        return
    from flask import g

    from app.models.user import User
    from app.saas.plans import PLAN_USER_LIMITS

    tenant = getattr(g, "tenant", None)
    if tenant is None:
        return
    limit = PLAN_USER_LIMITS.get(tenant.plan)
    if limit is None:
        return
    active = User.query.filter_by(is_active_flag=True).count()
    if count_pending_invites:
        from app.models.user import UserInvite

        active += UserInvite.query.filter(UserInvite.accepted_at.is_(None)).count()
    if active + extra > limit:
        raise LimitExceeded(
            _("Your plan allows %(limit)s active users. Deactivate a user or upgrade.", limit=limit)
        )


def assert_storage_available(extra_bytes=0):
    """Raise LimitExceeded if adding ``extra_bytes`` would exceed the plan quota."""
    if not _is_saas():
        return
    from flask import g

    from app.saas.plans import PLAN_STORAGE_BYTES

    tenant = getattr(g, "tenant", None)
    if tenant is None:
        return
    quota = PLAN_STORAGE_BYTES.get(tenant.plan)
    if quota is None:
        return
    used = tenant.storage_bytes or 0
    if used + extra_bytes > quota:
        raise LimitExceeded(
            _("Storage quota for your plan is full. Delete photos or upgrade.")
        )


def flash_limit_error(exc):
    flash(exc.message, "warning")


def adjust_tenant_storage(delta_bytes):
    """Update the platform tenant's storage_bytes counter (SaaS only)."""
    if not _is_saas() or not delta_bytes:
        return
    from flask import g

    tenant = getattr(g, "tenant", None)
    if tenant is None:
        return
    tenant.storage_bytes = max(0, (tenant.storage_bytes or 0) + int(delta_bytes))
    # Platform row — commit with the caller's transaction when possible.
    from app.extensions import db

    db.session.add(tenant)
