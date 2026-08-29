from flask_babel import lazy_gettext as _l
from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField
from wtforms import BooleanField, DateField, DecimalField, IntegerField, StringField, TextAreaField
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
    opening_hours = TextAreaField(
        _l("Opening hours"), validators=[Optional()], render_kw={"placeholder": "Mon-Fri 9:00-18:00, Sat 9:00-13:00"}
    )
    portal_show_prices = BooleanField(_l("Show prices on the client tracking page"))

    company_vat_number = StringField(_l("VAT number"), validators=[Optional(), Length(max=32)], render_kw={"placeholder": "BE 0123.456.789"})
    company_iban = StringField(_l("IBAN"), validators=[Optional(), Length(max=48)], render_kw={"placeholder": "BE00 0000 0000 0000"})
    logo = FileField(_l("Logo"), validators=[Optional(), FileAllowed(["jpg", "jpeg", "png", "webp"], "Images only.")])

    invoice_number_format = StringField(
        _l("Invoice number format"),
        validators=[InputRequired(), Length(max=64)],
        render_kw={"placeholder": "{year}-{seq:04d}"},
    )

    def validate_invoice_number_format(self, field):
        if "{seq" not in field.data:
            raise ValidationError(_l("The format must include {seq} so every invoice number is unique."))
        try:
            field.data.format(year=2026, seq=1)
        except (KeyError, ValueError, IndexError) as exc:
            raise ValidationError(_l("Not a valid format: %(error)s", error=str(exc))) from exc

    notify_email_subject_nl = StringField(_l("Email subject (Dutch)"), validators=[Optional(), Length(max=255)])
    notify_email_subject_fr = StringField(_l("Email subject (French)"), validators=[Optional(), Length(max=255)])
    notify_email_subject_en = StringField(_l("Email subject (English)"), validators=[Optional(), Length(max=255)])
    notify_email_body_nl = TextAreaField(_l("Email body (Dutch)"), validators=[Optional()])
    notify_email_body_fr = TextAreaField(_l("Email body (French)"), validators=[Optional()])
    notify_email_body_en = TextAreaField(_l("Email body (English)"), validators=[Optional()])
    notify_sms_body_nl = TextAreaField(_l("SMS text (Dutch)"), validators=[Optional()])
    notify_sms_body_fr = TextAreaField(_l("SMS text (French)"), validators=[Optional()])
    notify_sms_body_en = TextAreaField(_l("SMS text (English)"), validators=[Optional()])


class ClosedDateForm(FlaskForm):
    date = DateField(_l("Date"), validators=[DataRequired()])
    reason = StringField(_l("Reason"), validators=[Optional(), Length(max=255)])
    capacity_minutes = IntegerField(
        _l("Capacity (leave blank for fully closed)"), validators=[Optional(), NumberRange(min=0, max=1440)]
    )
