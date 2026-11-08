"""Thin Mollie Payments wrapper. MOLLIE_API_KEY empty = not configured."""

from decimal import Decimal

from flask import current_app, url_for


class MollieError(Exception):
    pass


def is_configured():
    return bool(current_app.config.get("MOLLIE_API_KEY"))


def _client():
    api_key = current_app.config.get("MOLLIE_API_KEY")
    if not api_key:
        raise MollieError("Mollie is not configured (MOLLIE_API_KEY is empty).")
    from mollie.api.client import Client

    client = Client()
    client.set_api_key(api_key)
    return client


def create_payment(order, amount: Decimal):
    """Create a Mollie payment for the order balance. Returns the Mollie payment object."""
    mollie = _client()
    settings_name = current_app.config.get("APP_NAME", "Seam(De)Stress")
    payment = mollie.payments.create(
        {
            "amount": {"currency": "EUR", "value": f"{Decimal(amount):.2f}"},
            "description": f"{settings_name} {order.code}",
            "redirectUrl": url_for("portal.view", token=order.portal_token, _external=True)
            + "?payment=processing",
            "webhookUrl": url_for("payments.mollie_webhook", _external=True),
            "metadata": {"order_id": order.id, "order_code": order.code},
        }
    )
    return payment


def fetch_payment(provider_payment_id: str):
    mollie = _client()
    return mollie.payments.get(provider_payment_id)
