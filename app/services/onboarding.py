"""First-run helpers: starter catalog seed and setup checklist."""

from decimal import Decimal

from flask_babel import gettext as _

from app.extensions import db
from app.models.catalog import ServiceCatalogItem
from app.models.client import Client
from app.models.order import Order
from app.models.settings import Settings
from app.seed_data import CATALOG_SEED


def seed_starter_catalog():
    """Idempotently load the Belgian alterations starter price list.

    Returns the number of items inserted (0 if the catalog already had rows).
    """
    if ServiceCatalogItem.query.first():
        return 0

    for name, category, description, price, vat_rate, minutes in CATALOG_SEED:
        db.session.add(
            ServiceCatalogItem(
                name=name,
                category=category,
                description=description,
                default_price=Decimal(price),
                default_vat_rate=Decimal(vat_rate),
                estimated_minutes=minutes,
                active=True,
            )
        )
    db.session.flush()
    return len(CATALOG_SEED)


def setup_steps(settings=None):
    """Return the first-run checklist as a list of dicts.

    Each step: ``{key, label, done, url}``. ``url`` is a Flask endpoint name
    (or None) so templates can ``url_for`` it.
    """
    settings = settings or Settings.get_solo()

    has_address_phone = bool(
        (settings.company_address or "").strip() and (settings.company_phone or "").strip()
    )
    has_vat_iban = bool(
        (settings.company_vat_number or "").strip() and (settings.company_iban or "").strip()
    )
    has_logo = bool(settings.logo_file_id)
    has_hours = bool((settings.opening_hours or "").strip())
    has_catalog = (
        ServiceCatalogItem.query.filter_by(active=True).limit(1).first() is not None
    )
    has_client = Client.query.filter(Client.anonymized_at.is_(None)).limit(1).first() is not None
    has_order = Order.query.filter(Order.deleted_at.is_(None)).limit(1).first() is not None

    return [
        {
            "key": "company_contact",
            "label": _("Add shop address and phone"),
            "done": has_address_phone,
            "url": "settings.edit",
        },
        {
            "key": "vat_iban",
            "label": _("Add VAT number and IBAN"),
            "done": has_vat_iban,
            "url": "settings.edit",
        },
        {
            "key": "logo",
            "label": _("Upload your logo"),
            "done": has_logo,
            "url": "settings.edit",
        },
        {
            "key": "hours",
            "label": _("Set opening hours"),
            "done": has_hours,
            "url": "settings.edit",
        },
        {
            "key": "catalog",
            "label": _("Add at least one service to your price list"),
            "done": has_catalog,
            "url": "catalog.list_items",
        },
        {
            "key": "client",
            "label": _("Create your first client"),
            "done": has_client,
            "url": "clients.create",
        },
        {
            "key": "order",
            "label": _("Create your first order"),
            "done": has_order,
            "url": "orders.create",
        },
    ]


def setup_incomplete(settings=None):
    """True when the admin should still see the checklist card."""
    settings = settings or Settings.get_solo()
    if settings.onboarding_dismissed:
        return False
    return any(not step["done"] for step in setup_steps(settings))
