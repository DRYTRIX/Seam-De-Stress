from flask_babel import lazy_gettext as _l
from flask_wtf import FlaskForm
from wtforms import BooleanField, PasswordField, SelectField, StringField
from wtforms.validators import DataRequired, Email, EqualTo, Length, Optional, Regexp

from app.constants import LANGUAGE_CHOICES


class LoginForm(FlaskForm):
    username = StringField(
        _l("Username or email"), validators=[DataRequired(), Length(max=255)]
    )
    password = PasswordField(_l("Password"), validators=[DataRequired()])
    remember_me = BooleanField(_l("Remember me"))


class AccountForm(FlaskForm):
    full_name = StringField(_l("Full name"), validators=[DataRequired(), Length(max=128)])
    preferred_language = SelectField(_l("Language"), choices=LANGUAGE_CHOICES)
    new_password = PasswordField(_l("New password"), validators=[Optional(), Length(min=8)])


class ForgotPasswordForm(FlaskForm):
    email = StringField(_l("Email"), validators=[DataRequired(), Email(), Length(max=255)])


class ResetPasswordForm(FlaskForm):
    password = PasswordField(_l("New password"), validators=[DataRequired(), Length(min=8)])
    confirm_password = PasswordField(
        _l("Confirm password"), validators=[DataRequired(), EqualTo("password", message=_l("Passwords must match."))]
    )


class AcceptInviteForm(FlaskForm):
    full_name = StringField(_l("Your name"), validators=[DataRequired(), Length(max=128)])
    username = StringField(
        _l("Username"),
        validators=[
            DataRequired(),
            Length(min=2, max=64),
            Regexp(r"^[A-Za-z0-9._-]+$", message=_l("Use letters, numbers, dots, dashes or underscores.")),
        ],
    )
    password = PasswordField(_l("Password"), validators=[DataRequired(), Length(min=8, max=128)])
    confirm_password = PasswordField(
        _l("Confirm password"), validators=[DataRequired(), EqualTo("password", message=_l("Passwords must match."))]
    )


class TotpForm(FlaskForm):
    token = StringField(_l("Authentication code"), validators=[DataRequired(), Length(min=6, max=8)])
    trust_device = BooleanField(_l("Trust this device for 30 days"))


class EmailOtpForm(FlaskForm):
    token = StringField(_l("Email code"), validators=[DataRequired(), Length(min=6, max=8)])
    trust_device = BooleanField(_l("Trust this device for 30 days"))
