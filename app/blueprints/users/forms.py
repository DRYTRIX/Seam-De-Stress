from flask_babel import lazy_gettext as _l
from flask_wtf import FlaskForm
from wtforms import BooleanField, PasswordField, SelectField, StringField
from wtforms.validators import DataRequired, Email, EqualTo, Length, Optional

from app.constants import LANGUAGE_CHOICES

ROLE_CHOICES = [
    ("admin", _l("Admin")),
    ("staff", _l("Staff")),
]


class UserCreateForm(FlaskForm):
    username = StringField(_l("Username"), validators=[DataRequired(), Length(max=64)])
    full_name = StringField(_l("Full name"), validators=[DataRequired(), Length(max=128)])
    email = StringField(_l("Email"), validators=[Optional(), Email(), Length(max=255)])
    role = SelectField(_l("Role"), choices=ROLE_CHOICES)
    preferred_language = SelectField(_l("Language"), choices=LANGUAGE_CHOICES)
    password = PasswordField(_l("Password"), validators=[DataRequired(), Length(min=8)])
    confirm_password = PasswordField(
        _l("Confirm password"), validators=[DataRequired(), EqualTo("password", message=_l("Passwords must match."))]
    )


class UserEditForm(FlaskForm):
    full_name = StringField(_l("Full name"), validators=[DataRequired(), Length(max=128)])
    email = StringField(_l("Email"), validators=[Optional(), Email(), Length(max=255)])
    role = SelectField(_l("Role"), choices=ROLE_CHOICES)
    preferred_language = SelectField(_l("Language"), choices=LANGUAGE_CHOICES)
    is_active_flag = BooleanField(_l("Active"))


class SetPasswordForm(FlaskForm):
    password = PasswordField(_l("New password"), validators=[DataRequired(), Length(min=8)])
    confirm_password = PasswordField(
        _l("Confirm password"), validators=[DataRequired(), EqualTo("password", message=_l("Passwords must match."))]
    )


class InviteForm(FlaskForm):
    email = StringField(_l("Email"), validators=[DataRequired(), Email(), Length(max=255)])
