from datetime import date
from decimal import Decimal

from flask_babel import lazy_gettext as _l
from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DateField,
    DecimalField,
    FieldList,
    FormField,
    SelectField,
    StringField,
    TextAreaField,
)
from wtforms.validators import DataRequired, Email, InputRequired, Length, NumberRange, Optional

from app.constants import PO_STATUSES


class SupplierForm(FlaskForm):
    name = StringField(_l("Name"), validators=[DataRequired(), Length(max=128)])
    contact = StringField(_l("Contact person"), validators=[Optional(), Length(max=128)])
    email = StringField(_l("Email"), validators=[Optional(), Email(), Length(max=255)])
    phone = StringField(_l("Phone"), validators=[Optional(), Length(max=32)])
    notes = TextAreaField(_l("Notes"), validators=[Optional()])
    is_active = BooleanField(_l("Active"), default=True)


class PurchaseOrderLineForm(FlaskForm):
    class Meta:
        csrf = False

    inventory_item_id = SelectField(
        _l("Material"), coerce=lambda v: int(v) if v not in (None, "") else None, validators=[DataRequired()]
    )
    quantity = DecimalField(_l("Quantity"), places=2, validators=[InputRequired(), NumberRange(min=0.01)])
    unit_cost = DecimalField(
        _l("Unit cost (EUR)"), places=2, validators=[InputRequired(), NumberRange(min=0)], default=Decimal("0.00")
    )
    vat_rate = DecimalField(
        _l("VAT rate (%)"), places=2, validators=[InputRequired(), NumberRange(min=0, max=100)], default=21
    )


class PurchaseOrderForm(FlaskForm):
    order_date = DateField(_l("Order date"), validators=[DataRequired()], default=date.today)
    expected_date = DateField(_l("Expected date"), validators=[Optional()])
    status = SelectField(
        _l("Status"),
        choices=[(value, _l(label)) for value, label in PO_STATUSES],
        validators=[DataRequired()],
        default="draft",
    )
    notes = TextAreaField(_l("Notes"), validators=[Optional()])
    lines = FieldList(FormField(PurchaseOrderLineForm), min_entries=1)
