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

from app.constants import GARMENT_TYPES, PAYMENT_METHODS


def _optional_int(value):
    if value in (None, "", "None"):
        return None
    return int(value)


class OrderForm(FlaskForm):
    client_id = SelectField(_l("Client"), coerce=_optional_int, validators=[Optional()])
    new_client_name = StringField(_l("New client name"), validators=[Optional(), Length(max=128)])
    new_client_phone = StringField(_l("Phone"), validators=[Optional(), Length(max=32)])
    new_client_email = StringField(_l("Email"), validators=[Optional(), Length(max=255)])
    new_client_language = SelectField(
        _l("Client language"),
        choices=[("nl", "Nederlands"), ("fr", "Français"), ("en", "English")],
        default="nl",
        validators=[Optional()],
    )
    new_client_consent = BooleanField(_l("Consent to notifications"), default=True)
    promised_date = DateField(_l("Promised date"), validators=[Optional()])
    scheduled_date = DateField(_l("Scheduled date"), validators=[Optional()])
    express = BooleanField(_l("Express / priority"))
    approval_required = BooleanField(_l("Needs client approval before work"))
    deposit_amount = DecimalField(
        _l("Deposit received"), places=2, validators=[Optional(), NumberRange(min=0)]
    )
    deposit_method = SelectField(
        _l("Deposit method"),
        choices=[(v, _l(label)) for v, label in PAYMENT_METHODS],
        default="cash",
        validators=[Optional()],
    )
    internal_notes = TextAreaField(_l("Internal notes"), validators=[Optional()])

    def validate(self, extra_validators=None):
        ok = super().validate(extra_validators=extra_validators)
        if not ok:
            return False
        if not self.client_id.data and not (self.new_client_name.data or "").strip():
            self.client_id.errors.append(
                _l("Select an existing client or enter a new client name.")
            )
            return False
        return True


class OrderEditForm(FlaskForm):
    """Deliberately narrower than OrderForm — no client_id. Reassigning an
    order to a different client after intake is a different feature."""

    promised_date = DateField(_l("Promised date"), validators=[Optional()])
    scheduled_date = DateField(_l("Scheduled date"), validators=[Optional()])
    assigned_staff_id = SelectField(_l("Assigned staff"), coerce=_optional_int, validators=[Optional()])
    discount_rate = DecimalField(
        _l("Order discount (%)"), places=2, validators=[Optional(), NumberRange(min=0, max=100)]
    )
    discount_fixed = DecimalField(
        _l("Order discount (fixed, ex-VAT)"), places=2, validators=[Optional(), NumberRange(min=0)]
    )
    express = BooleanField(_l("Express / priority"))
    approval_required = BooleanField(_l("Needs client approval before work"))
    internal_notes = TextAreaField(_l("Internal notes"), validators=[Optional()])


class GarmentForm(FlaskForm):
    garment_type = SelectField(
        _l("Type"),
        choices=[(value, _l(label)) for value, label in GARMENT_TYPES],
        validators=[DataRequired()],
    )
    color = StringField(_l("Color"), validators=[Optional(), Length(max=64)])
    brand = StringField(_l("Brand"), validators=[Optional(), Length(max=64)])
    description = TextAreaField(_l("Description"), validators=[Optional()])
    measurements_notes = TextAreaField(
        _l("Measurements / notes"), validators=[Optional()], render_kw={"placeholder": _l("e.g. inseam 78 cm")}
    )
    measurement_bust = DecimalField(_l("Bust (cm)"), places=1, validators=[Optional()])
    measurement_waist = DecimalField(_l("Waist (cm)"), places=1, validators=[Optional()])
    measurement_hips = DecimalField(_l("Hips (cm)"), places=1, validators=[Optional()])
    measurement_length = DecimalField(_l("Length (cm)"), places=1, validators=[Optional()])
    measurement_inseam = DecimalField(_l("Inseam (cm)"), places=1, validators=[Optional()])
    measurement_sleeve = DecimalField(_l("Sleeve (cm)"), places=1, validators=[Optional()])
    photo = FileField(
        _l("Photo"),
        validators=[Optional(), FileAllowed(["jpg", "jpeg", "png", "webp"], _l("Images only."))],
    )


class OrderLineForm(FlaskForm):
    catalog_item_id = SelectField(_l("Alteration"), coerce=_optional_int, validators=[Optional()])
    inventory_item_id = SelectField(_l("Material"), coerce=_optional_int, validators=[Optional()])
    description = StringField(_l("Description"), validators=[DataRequired(), Length(max=255)])
    quantity = IntegerField(_l("Qty"), validators=[InputRequired(), NumberRange(min=1)], default=1)
    unit_price = DecimalField(
        _l("Unit price"), places=2, validators=[InputRequired(), NumberRange(min=0)]
    )
    vat_rate = DecimalField(
        _l("VAT rate (%)"), places=2, validators=[InputRequired(), NumberRange(min=0, max=100)], default=21
    )
    line_discount_rate = DecimalField(
        _l("Line discount (%)"), places=2, validators=[Optional(), NumberRange(min=0, max=100)]
    )
    custom_estimated_minutes = IntegerField(
        _l("Est. minutes (custom)"), validators=[Optional(), NumberRange(min=0, max=1440)]
    )
    notes = StringField(_l("Notes"), validators=[Optional(), Length(max=255)])

    def validate_inventory_item_id(self, field):
        if field.data is not None and self.catalog_item_id.data is not None:
            raise ValidationError(_l("Choose either an alteration or a material, not both."))


class StaffPortalMessageForm(FlaskForm):
    body = TextAreaField(
        _l("Reply"),
        validators=[DataRequired(), Length(max=4000)],
        render_kw={"rows": 3},
    )
    notify_client = BooleanField(_l("Also notify the client by email"), default=False)
