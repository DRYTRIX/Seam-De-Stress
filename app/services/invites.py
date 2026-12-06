"""Staff invite emails (admin invites a colleague by email)."""

from flask import current_app, url_for
from flask_babel import gettext as _

from app.services.notifications import NotificationError, get_email_channel


def send_invite_email(invite, raw_token, shop_name):
    """Email the accept link. Returns (sent, accept_url) — the URL lets the
    admin share it by hand when email isn't configured or fails."""
    app_name = current_app.config["APP_NAME"]
    accept_url = url_for("auth.accept_invite", token=raw_token, _external=True)
    inviter = invite.invited_by.full_name if invite.invited_by else shop_name
    if shop_name and shop_name != app_name:
        subject = _("You're invited to %(shop)s on %(app)s", shop=shop_name, app=app_name)
        intro = _("%(inviter)s invited you to join %(shop)s on %(app)s.", inviter=inviter, shop=shop_name, app=app_name)
    else:
        subject = _("You're invited to %(app)s", app=app_name)
        intro = _("%(inviter)s invited you to join the team on %(app)s.", inviter=inviter, app=app_name)
    body = _(
        "Hello,\n\n%(intro)s\n\n"
        "Choose your username and password here (the link is valid for 7 days):\n"
        "%(url)s\n\n"
        "If you weren't expecting this, you can ignore this email.",
        intro=intro,
        url=accept_url,
    )
    try:
        get_email_channel().send(to=invite.email, subject=subject, body=body)
        return True, accept_url
    except NotificationError as exc:
        current_app.logger.warning("Invite email to %s failed: %s", invite.email, exc)
        return False, accept_url
