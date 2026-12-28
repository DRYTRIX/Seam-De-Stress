import smtplib
from email.message import EmailMessage
from email.utils import make_msgid

import requests
from flask import current_app, url_for

from app.extensions import db
from app.models.order import NotificationLog
from app.models.settings import Settings
from app.notification_templates import NOTIFICATION_TEMPLATES, PORTAL_LINE
from app.utils.security_text import assert_safe_format_template, strip_header_newlines

NOTIFICATION_PLACEHOLDERS = frozenset(
    {
        "client_name",
        "order_code",
        "shop_name",
        "portal_line",
        "promised_date",
        "review_url",
        "portal_url",
        "amount",
        "reference",
    }
)

TWILIO_MESSAGES_URL = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"

# Channels that send a short body (SMS / WhatsApp) rather than subject+body email.
TEXT_CHANNELS = frozenset({"sms", "whatsapp"})


class NotificationError(Exception):
    """Raised when a channel can't deliver — always caught and logged, never
    left to bubble up and break the caller's request."""


class NotificationChannel:
    key = None

    def send(self, *, to, subject, body):
        """Return a provider message id string, or None when the channel has none."""
        raise NotImplementedError


def _email_from_and_reply_to(sender=None):
    """From address plus optional Reply-To.

    ``sender`` is a ``(name, reply_to)`` pair for platform mail, which is sent
    from webhooks and cron where no shop Settings table is reachable.
    """
    if sender is not None:
        name, reply_to = sender
    else:
        settings = Settings.get_solo()
        name = (settings.company_name or "").strip() or current_app.config.get("APP_NAME", "Seam(De)Stress")
        reply_to = settings.company_email
    name = strip_header_newlines(name)
    backend = current_app.config.get("EMAIL_BACKEND", "smtp")
    if backend == "resend":
        raw_from = current_app.config.get("RESEND_FROM_ADDRESS") or "no-reply@localhost"
    else:
        raw_from = (
            current_app.config.get("SMTP_FROM_ADDRESS")
            or current_app.config.get("SMTP_USERNAME")
            or "no-reply@localhost"
        )
    raw_from = strip_header_newlines(raw_from)
    # "Shop Name <addr@domain>" so clients see the atelier, not the platform.
    if "<" not in raw_from and name:
        from_addr = f"{name} <{raw_from}>"
    else:
        from_addr = raw_from
    reply_to = strip_header_newlines((reply_to or "").strip()) or None
    return from_addr, reply_to


class SmtpEmailChannel(NotificationChannel):
    key = "email"

    def send(self, *, to, subject, body, sender=None):
        host = current_app.config.get("SMTP_HOST")
        if not host:
            raise NotificationError("SMTP is not configured (SMTP_HOST is empty).")
        if not to:
            raise NotificationError("Recipient has no email address on file.")

        from_addr, reply_to = _email_from_and_reply_to(sender)
        message_id = make_msgid()
        message = EmailMessage()
        message["Subject"] = strip_header_newlines(subject)
        message["From"] = from_addr
        message["To"] = strip_header_newlines(to)
        message["Message-ID"] = message_id
        if reply_to:
            message["Reply-To"] = reply_to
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
        return message_id


class ResendEmailChannel(NotificationChannel):
    key = "email"
    API_URL = "https://api.resend.com/emails"

    def send(self, *, to, subject, body, sender=None):
        api_key = current_app.config.get("RESEND_API_KEY")
        if not api_key:
            raise NotificationError("Resend is not configured (RESEND_API_KEY is empty).")
        if not to:
            raise NotificationError("Recipient has no email address on file.")

        from_addr, reply_to = _email_from_and_reply_to(sender)
        payload = {
            "from": from_addr,
            "to": [strip_header_newlines(to)],
            "subject": strip_header_newlines(subject),
            "text": body,
        }
        if reply_to:
            payload["reply_to"] = reply_to

        try:
            response = requests.post(
                self.API_URL,
                json=payload,
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=10,
            )
        except requests.RequestException as exc:
            raise NotificationError(f"Could not reach Resend: {exc}") from exc

        if not response.ok:
            raise NotificationError(f"Resend rejected the message (HTTP {response.status_code}).")
        try:
            return response.json().get("id")
        except ValueError:
            return None


# Kept as an alias so older imports / monkeypatches still resolve.
EmailChannel = SmtpEmailChannel


def get_email_channel():
    if current_app.config.get("EMAIL_BACKEND") == "resend":
        return ResendEmailChannel()
    return SmtpEmailChannel()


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
        try:
            return response.json().get("sid")
        except ValueError:
            return None


class WhatsAppChannel(NotificationChannel):
    key = "whatsapp"

    def send(self, *, to, subject, body):
        sid = current_app.config.get("TWILIO_ACCOUNT_SID")
        token = current_app.config.get("TWILIO_AUTH_TOKEN")
        from_number = current_app.config.get("TWILIO_WHATSAPP_FROM")
        if not sid or not token or not from_number:
            raise NotificationError("WhatsApp is not configured (TWILIO_WHATSAPP_FROM is empty).")
        if not to:
            raise NotificationError("Recipient has no phone number on file.")

        to_addr = to if str(to).startswith("whatsapp:") else f"whatsapp:{to}"
        from_addr = (
            from_number if str(from_number).startswith("whatsapp:") else f"whatsapp:{from_number}"
        )

        try:
            response = requests.post(
                TWILIO_MESSAGES_URL.format(sid=sid),
                data={"To": to_addr, "From": from_addr, "Body": body},
                auth=(sid, token),
                timeout=10,
            )
        except requests.RequestException as exc:
            raise NotificationError(f"Could not reach Twilio: {exc}") from exc

        if not response.ok:
            raise NotificationError(f"Twilio rejected the message (HTTP {response.status_code}).")
        try:
            return response.json().get("sid")
        except ValueError:
            return None


_SMS = SmsChannel()
_WHATSAPP = WhatsAppChannel()


class _ChannelRegistry(dict):
    """Resolves the email channel lazily so EMAIL_BACKEND can change per app."""

    def __contains__(self, key):
        if key == "email":
            return True
        return super().__contains__(key)

    def __getitem__(self, key):
        if key == "email":
            return get_email_channel()
        return super().__getitem__(key)

    def get(self, key, default=None):
        if key == "email":
            return get_email_channel()
        return super().get(key, default)


CHANNELS = _ChannelRegistry({"sms": _SMS, "whatsapp": _WHATSAPP})


def _settings_attr_prefix(template_key):
    """order_ready keeps the original notify_* column names; other keys nest
    the template name: notify_<key>_email_subject_<lang>."""
    if template_key == "order_ready":
        return "notify"
    return f"notify_{template_key}"


def _template_override(template_key, channel, language):
    """A Settings-configured override for this template/channel/language, or
    None if blank."""
    if language not in ("nl", "fr", "en") or template_key not in NOTIFICATION_TEMPLATES:
        return None
    settings = Settings.get_solo()
    prefix = _settings_attr_prefix(template_key)
    if channel in TEXT_CHANNELS:
        body = getattr(settings, f"{prefix}_sms_body_{language}", None)
        return {"subject": "", "body": body} if body else None

    subject = getattr(settings, f"{prefix}_email_subject_{language}", None)
    body = getattr(settings, f"{prefix}_email_body_{language}", None)
    return {"subject": subject, "body": body} if subject and body else None


def _default_template(template_key, language, channel):
    by_language = (
        NOTIFICATION_TEMPLATES[template_key].get(language)
        or NOTIFICATION_TEMPLATES[template_key]["en"]
    )
    if channel in TEXT_CHANNELS:
        return {"subject": "", "body": by_language.get("sms_body", by_language["body"])}
    return by_language


def render_notification(template_key, language, channel="email", **placeholders):
    override = _template_override(template_key, channel, language)
    if override is not None:
        template = override
    else:
        template = _default_template(template_key, language, channel)

    try:
        assert_safe_format_template(template["subject"], set(placeholders) | NOTIFICATION_PLACEHOLDERS)
        assert_safe_format_template(template["body"], set(placeholders) | NOTIFICATION_PLACEHOLDERS)
        subject = template["subject"].format(**placeholders)
        body = template["body"].format(**placeholders)
    except (KeyError, ValueError):
        current_app.logger.warning(
            "Custom %s/%s notification template has an unknown or unsafe placeholder — falling back to the default.",
            template_key,
            channel,
        )
        default = _default_template(template_key, language, channel)
        subject = default["subject"].format(**placeholders)
        body = default["body"].format(**placeholders)
    return strip_header_newlines(subject), body


def _recipient_for_channel(client, channel):
    if channel == "email":
        return client.email
    return client.phone


def notify_order(order, template_key, channel="email", resent_from_id=None, **extra_placeholders):
    """Send a templated notification for an order over the given channel,
    logging the attempt regardless of outcome. Returns the NotificationLog row."""
    client = order.client
    language = client.preferred_language or "nl"
    recipient = _recipient_for_channel(client, channel)

    portal_line = ""
    if order.portal_active:
        portal_url = url_for("portal.view", token=order.portal_token, _external=True)
        portal_line = PORTAL_LINE.get(language, PORTAL_LINE["en"]).format(portal_url=portal_url)

    placeholders = {
        "client_name": strip_header_newlines(client.name),
        "order_code": order.code,
        "shop_name": strip_header_newlines(current_app.config["APP_NAME"]),
        "portal_line": portal_line,
        **{k: strip_header_newlines(v) if isinstance(v, str) else v for k, v in extra_placeholders.items()},
    }
    if "promised_date" not in placeholders and order.promised_date:
        placeholders["promised_date"] = order.promised_date.strftime("%d/%m/%Y")

    subject, body = render_notification(template_key, language, channel=channel, **placeholders)

    log = NotificationLog(
        order_id=order.id,
        channel=channel,
        template_key=template_key,
        recipient=recipient,
        language=language,
        status="sent",
        resent_from_id=resent_from_id,
    )
    try:
        provider_id = CHANNELS[channel].send(to=recipient, subject=subject, body=body)
        if provider_id is not None and isinstance(provider_id, str):
            log.provider_message_id = provider_id[:128]
    except Exception as exc:
        log.status = "failed"
        log.error_message = str(exc)

    db.session.add(log)
    db.session.commit()
    return log


def notify_order_ready(order, channel="email"):
    """Notify the client that their order is ready over the given channel
    ("email", "sms", or "whatsapp"), logging the attempt on the order regardless of
    outcome. Returns the NotificationLog row."""
    return notify_order(order, "order_ready", channel=channel)


def resend_notification(log):
    """Re-send the same template/channel as an existing log row, linking via
    resent_from_id. Returns the new NotificationLog."""
    order = log.order
    return notify_order(
        order,
        log.template_key,
        channel=log.channel,
        resent_from_id=log.id,
    )
