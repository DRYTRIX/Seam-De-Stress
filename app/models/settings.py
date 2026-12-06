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
    company_email = db.Column(db.String(255), nullable=True)
    logo_file_id = db.Column(
        db.Integer,
        db.ForeignKey("stored_files.id", name="fk_settings_logo_file_id"),
        nullable=True,
    )
    # Days the worker last completed its daily jobs (YYYY-MM-DD). Replaces the
    # filesystem marker so SaaS workers without a shared disk stay idempotent.
    last_daily_jobs_date = db.Column(db.String(10), nullable=True)

    logo_file = db.relationship("StoredFile", foreign_keys=[logo_file_id])

    default_low_stock_threshold = db.Column(
        db.Numeric(10, 2), nullable=False, default=DEFAULT_LOW_STOCK_THRESHOLD
    )

    invoice_number_format = db.Column(
        db.String(64), nullable=False, default=DEFAULT_INVOICE_NUMBER_FORMAT
    )
    default_currency = db.Column(db.String(8), nullable=False, default="EUR")

    # Blank means "use the shipped default from app/notification_templates.py".
    # order_ready keeps the original column names; other template keys use
    # notify_<key>_email_subject_<lang> / _email_body_ / _sms_body_.
    notify_email_subject_nl = db.Column(db.String(255), nullable=True)
    notify_email_subject_fr = db.Column(db.String(255), nullable=True)
    notify_email_subject_en = db.Column(db.String(255), nullable=True)
    notify_email_body_nl = db.Column(db.Text, nullable=True)
    notify_email_body_fr = db.Column(db.Text, nullable=True)
    notify_email_body_en = db.Column(db.Text, nullable=True)
    notify_sms_body_nl = db.Column(db.Text, nullable=True)
    notify_sms_body_fr = db.Column(db.Text, nullable=True)
    notify_sms_body_en = db.Column(db.Text, nullable=True)

    notify_intake_confirmation_email_subject_nl = db.Column(db.String(255), nullable=True)
    notify_intake_confirmation_email_subject_fr = db.Column(db.String(255), nullable=True)
    notify_intake_confirmation_email_subject_en = db.Column(db.String(255), nullable=True)
    notify_intake_confirmation_email_body_nl = db.Column(db.Text, nullable=True)
    notify_intake_confirmation_email_body_fr = db.Column(db.Text, nullable=True)
    notify_intake_confirmation_email_body_en = db.Column(db.Text, nullable=True)
    notify_intake_confirmation_sms_body_nl = db.Column(db.Text, nullable=True)
    notify_intake_confirmation_sms_body_fr = db.Column(db.Text, nullable=True)
    notify_intake_confirmation_sms_body_en = db.Column(db.Text, nullable=True)

    notify_promised_date_reminder_email_subject_nl = db.Column(db.String(255), nullable=True)
    notify_promised_date_reminder_email_subject_fr = db.Column(db.String(255), nullable=True)
    notify_promised_date_reminder_email_subject_en = db.Column(db.String(255), nullable=True)
    notify_promised_date_reminder_email_body_nl = db.Column(db.Text, nullable=True)
    notify_promised_date_reminder_email_body_fr = db.Column(db.Text, nullable=True)
    notify_promised_date_reminder_email_body_en = db.Column(db.Text, nullable=True)
    notify_promised_date_reminder_sms_body_nl = db.Column(db.Text, nullable=True)
    notify_promised_date_reminder_sms_body_fr = db.Column(db.Text, nullable=True)
    notify_promised_date_reminder_sms_body_en = db.Column(db.Text, nullable=True)

    notify_overdue_chase_email_subject_nl = db.Column(db.String(255), nullable=True)
    notify_overdue_chase_email_subject_fr = db.Column(db.String(255), nullable=True)
    notify_overdue_chase_email_subject_en = db.Column(db.String(255), nullable=True)
    notify_overdue_chase_email_body_nl = db.Column(db.Text, nullable=True)
    notify_overdue_chase_email_body_fr = db.Column(db.Text, nullable=True)
    notify_overdue_chase_email_body_en = db.Column(db.Text, nullable=True)
    notify_overdue_chase_sms_body_nl = db.Column(db.Text, nullable=True)
    notify_overdue_chase_sms_body_fr = db.Column(db.Text, nullable=True)
    notify_overdue_chase_sms_body_en = db.Column(db.Text, nullable=True)

    auto_notify_on_ready = db.Column(db.Boolean, nullable=False, default=False)
    auto_notify_channel = db.Column(db.String(20), nullable=False, default="email")

    payment_link_template = db.Column(db.Text, nullable=True)

    # Days to keep operational logs/messages after client anonymize / purge.
    # NULL means retain indefinitely until an admin runs a purge.
    data_retention_days = db.Column(db.Integer, nullable=True)

    # First-run checklist on the dashboard; True hides it permanently.
    onboarding_dismissed = db.Column(db.Boolean, nullable=False, default=False)

    # Days after status=ready before sending a "still waiting for pickup" nudge.
    # 0 disables the reminder.
    pickup_reminder_days = db.Column(db.Integer, nullable=False, default=7)

    # Post-pickup Google review request (off by default).
    review_request_enabled = db.Column(db.Boolean, nullable=False, default=False)
    review_url = db.Column(db.String(512), nullable=True)
    review_request_delay_days = db.Column(db.Integer, nullable=False, default=2)

    # SaaS Google sign-in per shop (only meaningful when GOOGLE_CLIENT_* are set).
    google_login_enabled = db.Column(db.Boolean, nullable=False, default=False)

    # Anonymous install census (self-hosted only). Off by default; admin opt-in
    # via Settings. install_id is generated once on first successful/opt-in send.
    telemetry_enabled = db.Column(db.Boolean, nullable=False, default=False)
    census_install_id = db.Column(db.String(64), nullable=True)
    census_first_seen_sent_at = db.Column(db.DateTime(timezone=True), nullable=True)
    census_last_reported_version = db.Column(db.String(64), nullable=True)

    notify_pickup_reminder_email_subject_nl = db.Column(db.String(255), nullable=True)
    notify_pickup_reminder_email_subject_fr = db.Column(db.String(255), nullable=True)
    notify_pickup_reminder_email_subject_en = db.Column(db.String(255), nullable=True)
    notify_pickup_reminder_email_body_nl = db.Column(db.Text, nullable=True)
    notify_pickup_reminder_email_body_fr = db.Column(db.Text, nullable=True)
    notify_pickup_reminder_email_body_en = db.Column(db.Text, nullable=True)
    notify_pickup_reminder_sms_body_nl = db.Column(db.Text, nullable=True)
    notify_pickup_reminder_sms_body_fr = db.Column(db.Text, nullable=True)
    notify_pickup_reminder_sms_body_en = db.Column(db.Text, nullable=True)

    notify_review_request_email_subject_nl = db.Column(db.String(255), nullable=True)
    notify_review_request_email_subject_fr = db.Column(db.String(255), nullable=True)
    notify_review_request_email_subject_en = db.Column(db.String(255), nullable=True)
    notify_review_request_email_body_nl = db.Column(db.Text, nullable=True)
    notify_review_request_email_body_fr = db.Column(db.Text, nullable=True)
    notify_review_request_email_body_en = db.Column(db.Text, nullable=True)
    notify_review_request_sms_body_nl = db.Column(db.Text, nullable=True)
    notify_review_request_sms_body_fr = db.Column(db.Text, nullable=True)
    notify_review_request_sms_body_en = db.Column(db.Text, nullable=True)

    @classmethod
    def get_solo(cls):
        settings = db.session.get(cls, 1)
        if settings is None:
            settings = cls(
                id=1,
                daily_capacity_minutes=DEFAULT_DAILY_CAPACITY_MINUTES,
                default_low_stock_threshold=DEFAULT_LOW_STOCK_THRESHOLD,
                invoice_number_format=DEFAULT_INVOICE_NUMBER_FORMAT,
                auto_notify_on_ready=False,
                auto_notify_channel="email",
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

    @property
    def currency_symbol(self):
        from app.models.invoice import CURRENCY_SYMBOLS

        return CURRENCY_SYMBOLS.get(self.default_currency or "EUR", f"{self.default_currency} ")

    def __repr__(self):
        return f"<Settings daily_capacity_minutes={self.daily_capacity_minutes}>"
