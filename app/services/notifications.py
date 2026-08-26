import smtplib
from email.message import EmailMessage

import requests
from flask import current_app, url_for

from app.extensions import db
from app.models.order import NotificationLog
from app.models.settings import Settings
from app.notification_templates import NOTIFICATION_TEMPLATES, PORTAL_LINE

TWILIO_MESSAGES_URL = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"


class NotificationError(Exception):
    """Raised when a channel can't deliver — always caught and logged, never
    left to bubble up and break the caller's request."""


class NotificationChannel:
    key = None

    def send(self, *, to, subject, body):
        raise NotImplementedError


class EmailChannel(NotificationChannel):
    key = "email"

    def send(self, *, to, subject, body):
        host = current_app.config.get("SMTP_HOST")
        if not host:
            raise NotificationError("SMTP is not configured (SMTP_HOST is empty).")
        if not to:
            raise NotificationError("Recipient has no email address on file.")

        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = current_app.config.get("SMTP_FROM_ADDRESS") or current_app.config.get("SMTP_USERNAME") or "no-reply@localhost"
        message["To"] = to
        message.set_content(body)

        port = current_app.config.get("SMTP_PORT", 587)
        username = current_app.config.get("SMTP_USERNAME")
        password = current_app.config.get("SMTP_PASSWORD")
        use_tls = current_app.config.get("SMTP_USE_TLS", True)

        with smtplib.SMTP(host, port, timeout=10) as server:
            if use_tls:
                server.starttls()
            if username and password:
                server.login(username, password)
            server.send_message(message)


class SmsChannel(NotificationChannel):
    key = "sms"

    def send(self, *, to, subject, body):
        sid = current_app.config.get("TWILIO_ACCOUNT_SID")
        token = current_app.config.get("TWILIO_AUTH_TOKEN")
        from_number = current_app.config.get("TWILIO_FROM_NUMBER")
        if not sid or not token or not from_number:
            raise NotificationError("SMS is not configured (Twilio credentials are empty).")
        if not to:
            raise NotificationError("Recipient has no phone number on file.")

        try:
            response = requests.post(
                TWILIO_MESSAGES_URL.format(sid=sid),
                data={"To": to, "From": from_number, "Body": body},
                auth=(sid, token),
                timeout=10,
            )
        except requests.RequestException as exc:
            raise NotificationError(f"Could not reach Twilio: {exc}") from exc

        if not response.ok:
            raise NotificationError(f"Twilio rejected the message (HTTP {response.status_code}).")


# Registry so a future channel is a new class + one line here.
CHANNELS = {"email": EmailChannel(), "sms": SmsChannel()}


def _template_override(template_key, channel, language):
    """A Settings-configured override for this template/channel/language, or
    None if blank — there's exactly one template key in the app today
    ("order_ready"), so a flat set of Settings columns is simpler than a
    generalized per-template-key table until a second key exists."""
    if template_key != "order_ready" or language not in ("nl", "fr", "en"):
        return None
    settings = Settings.get_solo()
    if channel == "sms":
        body = getattr(settings, f"notify_sms_body_{language}", None)
        return {"subject": "", "body": body} if body else None

    subject = getattr(settings, f"notify_email_subject_{language}", None)
    body = getattr(settings, f"notify_email_body_{language}", None)
    return {"subject": subject, "body": body} if subject and body else None


def render_notification(template_key, language, channel="email", **placeholders):
    override = _template_override(template_key, channel, language)
    if override is not None:
        template = override
    else:
        templates = NOTIFICATION_TEMPLATES[template_key]
        by_language = templates.get(language) or templates["en"]
        if channel == "sms":
            template = {"subject": "", "body": by_language.get("sms_body", by_language["body"])}
        else:
            template = by_language

    try:
        subject = template["subject"].format(**placeholders)
        body = template["body"].format(**placeholders)
    except KeyError:
        current_app.logger.warning(
            "Custom %s/%s notification template has an unknown placeholder — falling back to the default.",
            template_key,
            channel,
        )
        by_language = NOTIFICATION_TEMPLATES[template_key].get(language) or NOTIFICATION_TEMPLATES[template_key]["en"]
        default = (
            {"subject": "", "body": by_language.get("sms_body", by_language["body"])}
            if channel == "sms"
            else by_language
        )
        subject = default["subject"].format(**placeholders)
        body = default["body"].format(**placeholders)
    return subject, body


def notify_order_ready(order, channel="email"):
    """Notify the client that their order is ready over the given channel
    ("email" or "sms"), logging the attempt on the order regardless of
    outcome. Returns the NotificationLog row."""
    client = order.client
    language = client.preferred_language or "nl"
    recipient = client.email if channel == "email" else client.phone

    portal_line = ""
    if order.portal_active:
        portal_url = url_for("portal.view", token=order.portal_token, _external=True)
        portal_line = PORTAL_LINE.get(language, PORTAL_LINE["en"]).format(portal_url=portal_url)

    subject, body = render_notification(
        "order_ready",
        language,
        channel=channel,
        client_name=client.name,
        order_code=order.code,
        shop_name=current_app.config["APP_NAME"],
        portal_line=portal_line,
    )

    log = NotificationLog(
        order_id=order.id,
        channel=channel,
        template_key="order_ready",
        recipient=recipient,
        language=language,
        status="sent",
    )
    try:
        CHANNELS[channel].send(to=recipient, subject=subject, body=body)
    except Exception as exc:
        log.status = "failed"
        log.error_message = str(exc)

    db.session.add(log)
    db.session.commit()
    return log
