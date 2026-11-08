from flask_babel import lazy_gettext as _l
from flask_wtf import FlaskForm
from wtforms import BooleanField, SelectField, StringField, TextAreaField
from wtforms.validators import DataRequired, Email, Length, Optional

from app.constants import LANGUAGE_CHOICES


class ClientForm(FlaskForm):
    name = StringField(_l("Name"), validators=[DataRequired(), Length(max=128)])
    phone = StringField(_l("Phone"), validators=[Optional(), Length(max=32)])
    email = StringField(_l("Email"), validators=[Optional(), Email(), Length(max=255)])
    address = TextAreaField(_l("Address"), validators=[Optional()])
    preferred_language = SelectField(_l("Preferred language"), choices=LANGUAGE_CHOICES, default="nl")
    notes = TextAreaField(
        _l("Notes"), validators=[Optional()], render_kw={"placeholder": _l("e.g. always hems 2 cm shorter")}
    )
    consent_notifications = BooleanField(
        _l("OK to send status notifications"),
        default=True,
        description=_l("Applies to email, SMS, and any other configured channels."),
    )
    is_business = BooleanField(_l("Business client (B2B)"), default=False)
    vat_number = StringField(_l("VAT number"), validators=[Optional(), Length(max=32)])
    peppol_id = StringField(_l("Peppol participant ID"), validators=[Optional(), Length(max=64)])
