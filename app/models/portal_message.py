from app.extensions import db
from app.models.mixins import TimestampMixin

PORTAL_MSG_CLIENT_TO_SHOP = "client_to_shop"
PORTAL_MSG_SHOP_TO_CLIENT = "shop_to_client"


class PortalMessage(TimestampMixin, db.Model):
    __tablename__ = "portal_messages"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(
        db.Integer,
        db.ForeignKey("orders.id", name="fk_portal_messages_order_id_orders"),
        nullable=False,
        index=True,
    )
    direction = db.Column(db.String(20), nullable=False)
    body = db.Column(db.Text, nullable=False)
    read_at = db.Column(db.DateTime(timezone=True), nullable=True)

    order = db.relationship(
        "Order",
        backref=db.backref(
            "portal_messages",
            cascade="all, delete-orphan",
            order_by="PortalMessage.created_at",
        ),
    )

    @property
    def is_from_client(self):
        return self.direction == PORTAL_MSG_CLIENT_TO_SHOP

    def __repr__(self):
        return f"<PortalMessage order={self.order_id} {self.direction}>"
