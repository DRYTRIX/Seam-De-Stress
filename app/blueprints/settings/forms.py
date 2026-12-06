from flask_babel import lazy_gettext as _l
from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField
from wtforms import (
    BooleanField,
    DateField,
    DecimalField,
    IntegerField,
    SelectField,
    StringField,
    TextAreaField,
)
from wtforms.validators import (
    DataRequired,
    InputRequired,
    Length,
    NumberRange,
    Optional,
    ValidationError,
)


class SettingsForm(FlaskForm):
    daily_capacity_minutes = IntegerField(
        _l("Daily work-minute capacity (default)"),
        validators=[InputRequired(), NumberRange(min=1, max=1440)],
        render_kw={"placeholder": _l("e.g. 240 for a solo seamstress")},
    )
    capacity_monday = IntegerField(_l("Monday"), validators=[Optional(), NumberRange(min=0, max=1440)])
    capacity_tuesday = IntegerField(_l("Tuesday"), validators=[Optional(), NumberRange(min=0, max=1440)])
    capacity_wednesday = IntegerField(_l("Wednesday"), validators=[Optional(), NumberRange(min=0, max=1440)])
    capacity_thursday = IntegerField(_l("Thursday"), validators=[Optional(), NumberRange(min=0, max=1440)])
    capacity_friday = IntegerField(_l("Friday"), validators=[Optional(), NumberRange(min=0, max=1440)])
    capacity_saturday = IntegerField(_l("Saturday"), validators=[Optional(), NumberRange(min=0, max=1440)])
    capacity_sunday = IntegerField(_l("Sunday"), validators=[Optional(), NumberRange(min=0, max=1440)])
    default_low_stock_threshold = DecimalField(
        _l("Default low-stock threshold"),
        places=2,
        validators=[InputRequired(), NumberRange(min=0)],
        render_kw={"placeholder": "e.g. 5"},
    )

    company_name = StringField(_l("Shop name"), validators=[Optional(), Length(max=128)])
    company_address = TextAreaField(_l("Address"), validators=[Optional()])
    company_phone = StringField(_l("Phone"), validators=[Optional(), Length(max=32)])
    company_email = StringField(
        _l("Shop email (Reply-To for outbound mail)"),
        validators=[Optional(), Length(max=255)],
    )
    opening_hours = TextAreaField(
        _l("Opening hours"), validators=[Optional()], render_kw={"placeholder": "Mon-Fri 9:00-18:00, Sat 9:00-13:00"}
    )
    portal_show_prices = BooleanField(_l("Show prices on the client tracking page"))
    payment_link_template = TextAreaField(
        _l("Payment link template"),
        validators=[Optional()],
        render_kw={"placeholder": "https://pay.example.com/?amount={amount}&ref={reference}", "rows": 2},
    )

    company_vat_number = StringField(_l("VAT number"), validators=[Optional(), Length(max=32)], render_kw={"placeholder": "BE 0123.456.789"})
    company_iban = StringField(_l("IBAN"), validators=[Optional(), Length(max=48)], render_kw={"placeholder": "BE00 0000 0000 0000"})
    logo = FileField(
        _l("Logo"),
        validators=[Optional(), FileAllowed(["jpg", "jpeg", "png", "webp"], _l("Images only."))],
    )

    invoice_number_format = StringField(
        _l("Invoice number format"),
        validators=[InputRequired(), Length(max=64)],
        render_kw={"placeholder": "{year}-{seq:04d}"},
    )
    default_currency = SelectField(
        _l("Currency"),
        choices=[
            ("EUR", _l("EUR (€)")),
            ("USD", _l("USD ($)")),
            ("GBP", _l("GBP (£)")),
            ("CHF", _l("CHF")),
        ],
        default="EUR",
        validators=[DataRequired()],
    )

    data_retention_days = IntegerField(
        _l("Data retention (days)"),
        validators=[Optional(), NumberRange(min=30, max=3650)],
        render_kw={"placeholder": _l("Leave blank to keep indefinitely")},
    )

    auto_notify_on_ready = BooleanField(_l("Automatically notify client when order is marked ready"))
    auto_notify_channel = SelectField(
        _l("Auto-notify channel"),
        choices=[("email", _l("Email"))],
        default="email",
        validators=[DataRequired()],
    )

    pickup_reminder_days = IntegerField(
        _l("Pickup reminder after (days)"),
        validators=[Optional(), NumberRange(min=0, max=365)],
        render_kw={"placeholder": "7"},
    )
    review_request_enabled = BooleanField(_l("Send review request after pickup"))
    review_url = StringField(
        _l("Review URL"),
        validators=[Optional(), Length(max=512)],
        render_kw={"placeholder": "https://g.page/r/..."},
    )
    review_request_delay_days = IntegerField(
        _l("Review request delay (days after pickup)"),
        validators=[Optional(), NumberRange(min=0, max=365)],
        render_kw={"placeholder": "2"},
    )
    google_login_enabled = BooleanField(_l("Allow Google sign-in"))
    telemetry_enabled = BooleanField(
        _l("Share anonymous usage statistics"),
        description=_l(
            "Optional. Sends only version, platform, and coarse shop-size "
            "buckets to the DryTrix install census. No client or order data."
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from app.utils.capabilities import sms_configured, whatsapp_configured

        choices = [("email", _l("Email"))]
        if sms_configured():
            choices.append(("sms", _l("SMS")))
        if whatsapp_configured():
            choices.append(("whatsapp", _l("WhatsApp")))
        self.auto_notify_channel.choices = choices

    def validate_invoice_number_format(self, field):
        if "{seq" not in field.data:
            raise ValidationError(_l("The format must include {seq} so every invoice number is unique."))
        try:
            field.data.format(year=2026, seq=1)
        except (KeyError, ValueError, IndexError) as exc:
            raise ValidationError(_l("Not a valid format: %(error)s", error=str(exc))) from exc

    def validate(self, extra_validators=None):
        ok = super().validate(extra_validators=extra_validators)
        from app.services.notifications import NOTIFICATION_PLACEHOLDERS
        from app.utils.security_text import assert_safe_format_template

        for name, field in self._fields.items():
            if not name.startswith("notify_") or not field.data:
                continue
            try:
                assert_safe_format_template(field.data, set(NOTIFICATION_PLACEHOLDERS))
            except ValueError as exc:
                field.errors.append(
                    str(_l("Unsafe or unknown placeholder: %(error)s", error=str(exc)))
                )
                ok = False
        return ok

    notify_email_subject_nl = StringField(_l("Email subject (Dutch)"), validators=[Optional(), Length(max=255)])
    notify_email_subject_fr = StringField(_l("Email subject (French)"), validators=[Optional(), Length(max=255)])
    notify_email_subject_en = StringField(_l("Email subject (English)"), validators=[Optional(), Length(max=255)])
    notify_email_body_nl = TextAreaField(_l("Email body (Dutch)"), validators=[Optional()])
    notify_email_body_fr = TextAreaField(_l("Email body (French)"), validators=[Optional()])
    notify_email_body_en = TextAreaField(_l("Email body (English)"), validators=[Optional()])
    notify_sms_body_nl = TextAreaField(_l("SMS text (Dutch)"), validators=[Optional()])
    notify_sms_body_fr = TextAreaField(_l("SMS text (French)"), validators=[Optional()])
    notify_sms_body_en = TextAreaField(_l("SMS text (English)"), validators=[Optional()])

    notify_intake_confirmation_email_subject_nl = StringField(
        _l("Intake confirmation — email subject (Dutch)"), validators=[Optional(), Length(max=255)]
    )
    notify_intake_confirmation_email_subject_fr = StringField(
        _l("Intake confirmation — email subject (French)"), validators=[Optional(), Length(max=255)]
    )
    notify_intake_confirmation_email_subject_en = StringField(
        _l("Intake confirmation — email subject (English)"), validators=[Optional(), Length(max=255)]
    )
    notify_intake_confirmation_email_body_nl = TextAreaField(
        _l("Intake confirmation — email body (Dutch)"), validators=[Optional()]
    )
    notify_intake_confirmation_email_body_fr = TextAreaField(
        _l("Intake confirmation — email body (French)"), validators=[Optional()]
    )
    notify_intake_confirmation_email_body_en = TextAreaField(
        _l("Intake confirmation — email body (English)"), validators=[Optional()]
    )
    notify_intake_confirmation_sms_body_nl = TextAreaField(
        _l("Intake confirmation — SMS text (Dutch)"), validators=[Optional()]
    )
    notify_intake_confirmation_sms_body_fr = TextAreaField(
        _l("Intake confirmation — SMS text (French)"), validators=[Optional()]
    )
    notify_intake_confirmation_sms_body_en = TextAreaField(
        _l("Intake confirmation — SMS text (English)"), validators=[Optional()]
    )

    notify_promised_date_reminder_email_subject_nl = StringField(
        _l("Promised-date reminder — email subject (Dutch)"), validators=[Optional(), Length(max=255)]
    )
    notify_promised_date_reminder_email_subject_fr = StringField(
        _l("Promised-date reminder — email subject (French)"), validators=[Optional(), Length(max=255)]
    )
    notify_promised_date_reminder_email_subject_en = StringField(
        _l("Promised-date reminder — email subject (English)"), validators=[Optional(), Length(max=255)]
    )
    notify_promised_date_reminder_email_body_nl = TextAreaField(
        _l("Promised-date reminder — email body (Dutch)"), validators=[Optional()]
    )
    notify_promised_date_reminder_email_body_fr = TextAreaField(
        _l("Promised-date reminder — email body (French)"), validators=[Optional()]
    )
    notify_promised_date_reminder_email_body_en = TextAreaField(
        _l("Promised-date reminder — email body (English)"), validators=[Optional()]
    )
    notify_promised_date_reminder_sms_body_nl = TextAreaField(
        _l("Promised-date reminder — SMS text (Dutch)"), validators=[Optional()]
    )
    notify_promised_date_reminder_sms_body_fr = TextAreaField(
        _l("Promised-date reminder — SMS text (French)"), validators=[Optional()]
    )
    notify_promised_date_reminder_sms_body_en = TextAreaField(
        _l("Promised-date reminder — SMS text (English)"), validators=[Optional()]
    )

    notify_overdue_chase_email_subject_nl = StringField(
        _l("Overdue chase — email subject (Dutch)"), validators=[Optional(), Length(max=255)]
    )
    notify_overdue_chase_email_subject_fr = StringField(
        _l("Overdue chase — email subject (French)"), validators=[Optional(), Length(max=255)]
    )
    notify_overdue_chase_email_subject_en = StringField(
        _l("Overdue chase — email subject (English)"), validators=[Optional(), Length(max=255)]
    )
    notify_overdue_chase_email_body_nl = TextAreaField(
        _l("Overdue chase — email body (Dutch)"), validators=[Optional()]
    )
    notify_overdue_chase_email_body_fr = TextAreaField(
        _l("Overdue chase — email body (French)"), validators=[Optional()]
    )
    notify_overdue_chase_email_body_en = TextAreaField(
        _l("Overdue chase — email body (English)"), validators=[Optional()]
    )
    notify_overdue_chase_sms_body_nl = TextAreaField(
        _l("Overdue chase — SMS text (Dutch)"), validators=[Optional()]
    )
    notify_overdue_chase_sms_body_fr = TextAreaField(
        _l("Overdue chase — SMS text (French)"), validators=[Optional()]
    )
    notify_overdue_chase_sms_body_en = TextAreaField(
        _l("Overdue chase — SMS text (English)"), validators=[Optional()]
    )

    notify_pickup_reminder_email_subject_nl = StringField(
        _l("Pickup reminder — email subject (Dutch)"), validators=[Optional(), Length(max=255)]
    )
    notify_pickup_reminder_email_subject_fr = StringField(
        _l("Pickup reminder — email subject (French)"), validators=[Optional(), Length(max=255)]
    )
    notify_pickup_reminder_email_subject_en = StringField(
        _l("Pickup reminder — email subject (English)"), validators=[Optional(), Length(max=255)]
    )
    notify_pickup_reminder_email_body_nl = TextAreaField(
        _l("Pickup reminder — email body (Dutch)"), validators=[Optional()]
    )
    notify_pickup_reminder_email_body_fr = TextAreaField(
        _l("Pickup reminder — email body (French)"), validators=[Optional()]
    )
    notify_pickup_reminder_email_body_en = TextAreaField(
        _l("Pickup reminder — email body (English)"), validators=[Optional()]
    )
    notify_pickup_reminder_sms_body_nl = TextAreaField(
        _l("Pickup reminder — SMS text (Dutch)"), validators=[Optional()]
    )
    notify_pickup_reminder_sms_body_fr = TextAreaField(
        _l("Pickup reminder — SMS text (French)"), validators=[Optional()]
    )
    notify_pickup_reminder_sms_body_en = TextAreaField(
        _l("Pickup reminder — SMS text (English)"), validators=[Optional()]
    )

    notify_review_request_email_subject_nl = StringField(
        _l("Review request — email subject (Dutch)"), validators=[Optional(), Length(max=255)]
    )
    notify_review_request_email_subject_fr = StringField(
        _l("Review request — email subject (French)"), validators=[Optional(), Length(max=255)]
    )
    notify_review_request_email_subject_en = StringField(
        _l("Review request — email subject (English)"), validators=[Optional(), Length(max=255)]
    )
    notify_review_request_email_body_nl = TextAreaField(
        _l("Review request — email body (Dutch)"), validators=[Optional()]
    )
    notify_review_request_email_body_fr = TextAreaField(
        _l("Review request — email body (French)"), validators=[Optional()]
    )
    notify_review_request_email_body_en = TextAreaField(
        _l("Review request — email body (English)"), validators=[Optional()]
    )
    notify_review_request_sms_body_nl = TextAreaField(
        _l("Review request — SMS text (Dutch)"), validators=[Optional()]
    )
    notify_review_request_sms_body_fr = TextAreaField(
        _l("Review request — SMS text (French)"), validators=[Optional()]
    )
    notify_review_request_sms_body_en = TextAreaField(
        _l("Review request — SMS text (English)"), validators=[Optional()]
    )


class ClosedDateForm(FlaskForm):
    date = DateField(_l("Date"), validators=[DataRequired()])
    reason = StringField(_l("Reason"), validators=[Optional(), Length(max=255)])
    capacity_minutes = IntegerField(
        _l("Capacity (leave blank for fully closed)"), validators=[Optional(), NumberRange(min=0, max=1440)]
    )
