"""Single write path for counter / portal / invoice order payments."""

from datetime import datetime, timezone
from decimal import Decimal

from app.constants import PAYMENT_METHOD_OTHER
from app.extensions import db
from app.models.order import OrderPayment


def recompute_amount_paid(order):
    total = sum((p.amount for p in order.payments), Decimal("0.00"))
    order.amount_paid = total.quantize(Decimal("0.01"))
    order.sync_payment_status()
    return order.amount_paid


def record_order_payment(
    order,
    amount,
    method=PAYMENT_METHOD_OTHER,
    user=None,
    *,
    is_deposit=False,
    note=None,
    paid_at=None,
):
    """Append an OrderPayment and refresh the cached Order.amount_paid."""
    amount = Decimal(str(amount)).quantize(Decimal("0.01"))
    if amount <= 0:
        raise ValueError("Payment amount must be positive")
    payment = OrderPayment(
        order=order,
        amount=amount,
        method=method or PAYMENT_METHOD_OTHER,
        paid_at=paid_at or datetime.now(timezone.utc),
        recorded_by_id=getattr(user, "id", None),
        note=note,
        is_deposit=bool(is_deposit),
    )
    db.session.add(payment)
    db.session.flush()
    recompute_amount_paid(order)
    if is_deposit:
        order.deposit = (order.deposit or Decimal("0.00")) + amount
    return payment


def remove_order_payment(payment):
    order = payment.order
    was_deposit = payment.is_deposit
    amount = payment.amount
    db.session.delete(payment)
    db.session.flush()
    recompute_amount_paid(order)
    if was_deposit:
        order.deposit = max(
            (order.deposit or Decimal("0.00")) - amount, Decimal("0.00")
        )
    return order


def set_absolute_amount_paid(order, amount, user=None, method=PAYMENT_METHOD_OTHER):
    """Replace ledger rows so amount_paid equals ``amount`` (legacy UI path)."""
    amount = Decimal(str(amount)).quantize(Decimal("0.01"))
    for payment in list(order.payments):
        db.session.delete(payment)
    db.session.flush()
    order.deposit = Decimal("0.00")
    if amount > 0:
        record_order_payment(order, amount, method=method, user=user)
    else:
        order.amount_paid = Decimal("0.00")
        order.sync_payment_status()
