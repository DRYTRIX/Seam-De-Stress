from flask_babel import lazy_gettext as _l
from flask_wtf import FlaskForm
from wtforms import BooleanField, DecimalField, SelectField, StringField, TextAreaField
from wtforms.validators import DataRequired, InputRequired, Length, NumberRange, Optional

from app.constants import INVENTORY_CATEGORIES, INVENTORY_UNIT_CHOICES, STOCK_ADJUST_REASONS


class InventoryItemForm(FlaskForm):
    name = StringField(_l("Name"), validators=[DataRequired(), Length(max=128)])
    sku = StringField(_l("SKU"), validators=[Optional(), Length(max=64)])
    category = SelectField(_l("Category"), choices=INVENTORY_CATEGORIES, validators=[DataRequired()])
    description = TextAreaField(_l("Description"), validators=[Optional()])
    unit = SelectField(_l("Unit"), choices=INVENTORY_UNIT_CHOICES, validators=[DataRequired()])
    default_price = DecimalField(
        _l("Default price (EUR)"), places=2, validators=[InputRequired(), NumberRange(min=0)]
    )
    default_vat_rate = DecimalField(
        _l("VAT rate (%)"), places=2, validators=[InputRequired(), NumberRange(min=0, max=100)], default=21
    )
    low_stock_threshold = DecimalField(
        _l("Low stock threshold"),
        places=2,
        validators=[Optional(), NumberRange(min=0)],
        render_kw={"placeholder": _l("Leave blank to use the shop default")},
    )
    active = BooleanField(_l("Active"), default=True)
    # quantity_on_hand is deliberately not a form field: it always starts at
    # 0 on create, and is only ever changed via Receive/Adjust so every
    # change is audit-logged in StockMovement.


class StockReceiveForm(FlaskForm):
    quantity = DecimalField(
        _l("Quantity received"), places=2, validators=[InputRequired(), NumberRange(min=0.01)]
    )
    note = StringField(_l("Note"), validators=[Optional(), Length(max=255)])


class StockAdjustForm(FlaskForm):
    quantity_delta = DecimalField(_l("Adjustment (+/-)"), places=2, validators=[InputRequired()])
    reason = SelectField(_l("Reason"), choices=STOCK_ADJUST_REASONS, validators=[DataRequired()])
    note = StringField(_l("Note"), validators=[Optional(), Length(max=255)])
