from flask_babel import lazy_gettext as _l
from flask_wtf import FlaskForm
from wtforms import DateField, DecimalField, SelectField, StringField, TextAreaField
from wtforms.validators import DataRequired, InputRequired, Length, NumberRange, Optional


class InvoiceCreateForm(FlaskForm):
    due_date = DateField(_l("Due date"), validators=[Optional()])
    notes = TextAreaField(_l("Notes"), validators=[Optional()])


class InvoiceLineForm(FlaskForm):
    description = StringField(_l("Description"), validators=[DataRequired(), Length(max=255)])
    quantity = DecimalField(
        _l("Qty"), places=2, validators=[InputRequired(), NumberRange(min=0.01)], default=1
    )
    unit_price = DecimalField(
        _l("Unit price (EUR)"), places=2, validators=[InputRequired(), NumberRange(min=0)]
    )
    vat_rate = SelectField(
        _l("VAT rate (%)"),
        choices=[
            ("21", _l("21% (standard)")),
            ("12", _l("12% (reduced)")),
            ("6", _l("6% (reduced)")),
            ("0", _l("0% (exempt)")),
        ],
        validators=[DataRequired()],
    )
