from app.extensions import db
from app.models.mixins import TimestampMixin


class OnlinePayment(TimestampMixin, db.Model):
    """Provider-backed payment attempt (currently Mollie). Idempotent on
    provider_payment_id so webhooks can be replayed safely."""

    __tablename__ = "online_payments"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(
        db.Integer,
        db.ForeignKey("orders.id", name="fk_online_payments_order_id_orders"),
        nullable=False,
        index=True,
    )
    provider = db.Column(db.String(32), nullable=False, default="mollie")
    provider_payment_id = db.Column(db.String(64), nullable=False, unique=True)
    amount = db.Column(db.Numeric(8, 2), nullable=False)
    status = db.Column(db.String(32), nullable=False, default="open")
    paid_at = db.Column(db.DateTime, nullable=True)
    checkout_url = db.Column(db.String(512), nullable=True)

    order = db.relationship(
        "Order",
        backref=db.backref("online_payments", order_by="OnlinePayment.created_at.desc()"),
    )

    def __repr__(self):
        return f"<OnlinePayment {self.provider}:{self.provider_payment_id} {self.status}>"
