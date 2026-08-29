from decimal import Decimal

from app.extensions import db
from app.models.mixins import TimestampMixin

DEFAULT_DAILY_CAPACITY_MINUTES = 240
DEFAULT_LOW_STOCK_THRESHOLD = Decimal("5.00")
DEFAULT_INVOICE_NUMBER_FORMAT = "{year}-{seq:04d}"


class Settings(TimestampMixin, db.Model):
    """Single-row shop configuration. Grows with later milestones
    (notification-template editing) — invoicing/branding basics now cover
    what the client portal and invoice PDFs need."""

    __tablename__ = "settings"

    id = db.Column(db.Integer, primary_key=True)
    daily_capacity_minutes = db.Column(db.Integer, nullable=False, default=DEFAULT_DAILY_CAPACITY_MINUTES)

    # Per-weekday capacity overrides, in minutes. NULL means "no override,
    # use daily_capacity_minutes"; 0 means closed that weekday.
    capacity_monday = db.Column(db.Integer, nullable=True)
    capacity_tuesday = db.Column(db.Integer, nullable=True)
    capacity_wednesday = db.Column(db.Integer, nullable=True)
    capacity_thursday = db.Column(db.Integer, nullable=True)
    capacity_friday = db.Column(db.Integer, nullable=True)
    capacity_saturday = db.Column(db.Integer, nullable=True)
    capacity_sunday = db.Column(db.Integer, nullable=True)

    company_name = db.Column(db.String(128), nullable=True)
    company_address = db.Column(db.Text, nullable=True)
    company_phone = db.Column(db.String(32), nullable=True)
    opening_hours = db.Column(db.Text, nullable=True)
    portal_show_prices = db.Column(db.Boolean, nullable=False, default=True)

    company_vat_number = db.Column(db.String(32), nullable=True)
    company_iban = db.Column(db.String(48), nullable=True)
    logo_filename = db.Column(db.String(255), nullable=True)

    default_low_stock_threshold = db.Column(
        db.Numeric(10, 2), nullable=False, default=DEFAULT_LOW_STOCK_THRESHOLD
    )

    invoice_number_format = db.Column(
        db.String(64), nullable=False, default=DEFAULT_INVOICE_NUMBER_FORMAT
    )

    # Blank means "use the shipped default from app/notification_templates.py".
    # Flat per-language/per-channel columns rather than a generic template
    # table, since "order_ready" is the only notification template key that
    # exists — see app/services/notifications.py:_template_override.
    notify_email_subject_nl = db.Column(db.String(255), nullable=True)
    notify_email_subject_fr = db.Column(db.String(255), nullable=True)
    notify_email_subject_en = db.Column(db.String(255), nullable=True)
    notify_email_body_nl = db.Column(db.Text, nullable=True)
    notify_email_body_fr = db.Column(db.Text, nullable=True)
    notify_email_body_en = db.Column(db.Text, nullable=True)
    notify_sms_body_nl = db.Column(db.Text, nullable=True)
    notify_sms_body_fr = db.Column(db.Text, nullable=True)
    notify_sms_body_en = db.Column(db.Text, nullable=True)

    @classmethod
    def get_solo(cls):
        settings = db.session.get(cls, 1)
        if settings is None:
            settings = cls(
                id=1,
                daily_capacity_minutes=DEFAULT_DAILY_CAPACITY_MINUTES,
                default_low_stock_threshold=DEFAULT_LOW_STOCK_THRESHOLD,
                invoice_number_format=DEFAULT_INVOICE_NUMBER_FORMAT,
            )
            db.session.add(settings)
            db.session.commit()
        return settings

    def capacity_for_weekday(self, weekday_index):
        """weekday_index: 0=Monday .. 6=Sunday, matching date.weekday(). Falls
        back to daily_capacity_minutes when that weekday has no override."""
        attrs = [
            "capacity_monday",
            "capacity_tuesday",
            "capacity_wednesday",
            "capacity_thursday",
            "capacity_friday",
            "capacity_saturday",
            "capacity_sunday",
        ]
        value = getattr(self, attrs[weekday_index])
        return value if value is not None else self.daily_capacity_minutes

    def __repr__(self):
        return f"<Settings daily_capacity_minutes={self.daily_capacity_minutes}>"
