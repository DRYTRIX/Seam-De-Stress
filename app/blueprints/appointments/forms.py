from flask_babel import lazy_gettext as _l
from flask_wtf import FlaskForm
from wtforms import DateField, IntegerField, SelectField, TextAreaField, TimeField
from wtforms.validators import DataRequired, InputRequired, Length, NumberRange, Optional

from app.constants import APPOINTMENT_TYPES


def _optional_int(value):
    if value in (None, "", "None"):
        return None
    return int(value)


class AppointmentForm(FlaskForm):
    client_id = SelectField(_l("Client"), coerce=int, validators=[DataRequired()])
    order_id = SelectField(_l("Order"), coerce=_optional_int, validators=[Optional()])
    staff_user_id = SelectField(_l("Staff"), coerce=_optional_int, validators=[Optional()])
    date = DateField(_l("Date"), validators=[DataRequired()])
    start_time = TimeField(_l("Start time"), validators=[DataRequired()], format="%H:%M")
    duration_minutes = IntegerField(
        _l("Duration (minutes)"),
        validators=[InputRequired(), NumberRange(min=5, max=480)],
        default=30,
    )
    appointment_type = SelectField(
        _l("Type"),
        choices=[(value, _l(label)) for value, label in APPOINTMENT_TYPES],
        validators=[DataRequired()],
    )
    notes = TextAreaField(_l("Notes"), validators=[Optional(), Length(max=2000)])
