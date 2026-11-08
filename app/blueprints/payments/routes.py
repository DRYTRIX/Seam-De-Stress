from datetime import datetime, timezone
from decimal import Decimal

from flask import Blueprint, current_app, request

from app.extensions import csrf, db, limiter
from app.models.payment import OnlinePayment
from app.services import mollie

bp = Blueprint("payments", __name__, url_prefix="/payments")


@bp.route("/mollie/webhook", methods=["POST"])
@csrf.exempt
@limiter.limit("120 per minute")
def mollie_webhook():
    """Mollie posts only the payment id. Re-fetch from the API — never trust body amounts."""
    payment_id = (request.form.get("id") or request.values.get("id") or "").strip()
    if not payment_id:
        return ("", 200)

    if not mollie.is_configured():
        current_app.logger.warning("Mollie webhook received but MOLLIE_API_KEY is empty.")
        return ("", 200)

    try:
        remote = mollie.fetch_payment(payment_id)
    except Exception:
        current_app.logger.exception("Failed to fetch Mollie payment %s", payment_id)
        return ("", 200)

    status = getattr(remote, "status", None) or remote.get("status")
    amount_obj = getattr(remote, "amount", None) or remote.get("amount") or {}
    if isinstance(amount_obj, dict):
        amount_value = amount_obj.get("value", "0.00")
    else:
        amount_value = getattr(amount_obj, "value", "0.00")

    row = OnlinePayment.query.filter_by(provider_payment_id=payment_id).first()
    if row is None:
        current_app.logger.info("Mollie webhook for unknown payment %s — ignoring.", payment_id)
        return ("", 200)

    currency = None
    if isinstance(amount_obj, dict):
        currency = amount_obj.get("currency")
    else:
        currency = getattr(amount_obj, "currency", None)
    expected_currency = current_app.config.get("DEFAULT_CURRENCY", "EUR")
    paid_amount = Decimal(str(amount_value))
    if currency and currency.upper() != str(expected_currency).upper():
        current_app.logger.warning(
            "Mollie payment %s currency mismatch (%s != %s) — ignoring paid.",
            payment_id,
            currency,
            expected_currency,
        )
        row.status = status
        db.session.commit()
        return ("", 200)
    if row.amount is not None and paid_amount < Decimal(str(row.amount)):
        current_app.logger.warning(
            "Mollie payment %s underpaid (%s < %s) — ignoring paid.",
            payment_id,
            paid_amount,
            row.amount,
        )
        row.status = status
        db.session.commit()
        return ("", 200)

    row.status = status
    if status == "paid" and row.paid_at is None:
        row.paid_at = datetime.now(timezone.utc)
        row.amount = paid_amount
        order = row.order
        from app.constants import PAYMENT_METHOD_ONLINE

        order.record_payment(row.amount, method=PAYMENT_METHOD_ONLINE)
        db.session.commit()
        try:
            from app.services.webhooks import dispatch_webhook

            dispatch_webhook(
                "order.payment_received",
                {
                    "order_id": order.id,
                    "code": order.code,
                    "amount": str(row.amount),
                    "provider_payment_id": payment_id,
                },
            )
        except Exception:
            current_app.logger.exception("Webhook dispatch failed after Mollie payment")
    else:
        db.session.commit()

    return ("", 200)
