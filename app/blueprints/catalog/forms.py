from flask_babel import lazy_gettext as _l
from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DecimalField,
    IntegerField,
    SelectField,
    StringField,
    TextAreaField,
)
from wtforms.validators import DataRequired, InputRequired, Length, NumberRange, Optional

from app.constants import CATALOG_CATEGORIES


class ServiceCatalogItemForm(FlaskForm):
    name = StringField(_l("Name"), validators=[DataRequired(), Length(max=128)])
    category = SelectField(
        _l("Category"),
        choices=[(value, _l(label)) for value, label in CATALOG_CATEGORIES],
        validators=[DataRequired()],
    )
    description = TextAreaField(_l("Description"), validators=[Optional()])
    default_price = DecimalField(
        _l("Default price (EUR)"), places=2, validators=[InputRequired(), NumberRange(min=0)]
    )
    default_vat_rate = DecimalField(
        _l("VAT rate (%)"), places=2, validators=[InputRequired(), NumberRange(min=0, max=100)], default=21
    )
    estimated_minutes = IntegerField(
        _l("Estimated minutes"), validators=[InputRequired(), NumberRange(min=1)], default=15
    )
    active = BooleanField(_l("Active"), default=True)
