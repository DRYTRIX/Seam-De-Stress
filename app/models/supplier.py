from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.mixins import TimestampMixin


class Supplier(TimestampMixin, db.Model):
    __tablename__ = "suppliers"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), nullable=False)
    contact = db.Column(db.String(128), nullable=True)
    email = db.Column(db.String(255), nullable=True)
    phone = db.Column(db.String(32), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    purchase_orders = db.relationship(
        "PurchaseOrder",
        back_populates="supplier",
        cascade="all, delete-orphan",
        order_by="PurchaseOrder.order_date.desc()",
    )

    def __repr__(self):
        return f"<Supplier {self.name}>"


class PurchaseOrder(TimestampMixin, db.Model):
    __tablename__ = "purchase_orders"

    id = db.Column(db.Integer, primary_key=True)
    supplier_id = db.Column(
        db.Integer,
        db.ForeignKey("suppliers.id", name="fk_purchase_orders_supplier_id_suppliers"),
        nullable=False,
        index=True,
    )
    order_date = db.Column(db.Date, nullable=False, default=date.today)
    expected_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="draft", index=True)
    notes = db.Column(db.Text, nullable=True)

    supplier = db.relationship("Supplier", back_populates="purchase_orders")
    lines = db.relationship(
        "PurchaseOrderLine",
        back_populates="purchase_order",
        cascade="all, delete-orphan",
        order_by="PurchaseOrderLine.id",
    )

    @property
    def code(self):
        return f"PO-{self.id:05d}"

    def __repr__(self):
        return f"<PurchaseOrder {self.code}>"


class PurchaseOrderLine(TimestampMixin, db.Model):
    __tablename__ = "purchase_order_lines"

    id = db.Column(db.Integer, primary_key=True)
    purchase_order_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "purchase_orders.id",
            name="fk_purchase_order_lines_purchase_order_id_purchase_orders",
        ),
        nullable=False,
        index=True,
    )
    inventory_item_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "inventory_items.id",
            name="fk_purchase_order_lines_inventory_item_id_inventory_items",
        ),
        nullable=False,
        index=True,
    )
    quantity = db.Column(db.Numeric(10, 2), nullable=False)
    unit_cost = db.Column(db.Numeric(8, 2), nullable=False, default=Decimal("0.00"))
    vat_rate = db.Column(db.Numeric(5, 2), nullable=False, default=Decimal("21.00"))
    received_quantity = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))

    purchase_order = db.relationship("PurchaseOrder", back_populates="lines")
    inventory_item = db.relationship("InventoryItem")

    @property
    def outstanding_quantity(self):
        return Decimal(str(self.quantity)) - Decimal(str(self.received_quantity))

    def __repr__(self):
        return f"<PurchaseOrderLine po={self.purchase_order_id} item={self.inventory_item_id}>"


class StockReservation(TimestampMixin, db.Model):
    __tablename__ = "stock_reservations"

    id = db.Column(db.Integer, primary_key=True)
    inventory_item_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "inventory_items.id",
            name="fk_stock_reservations_inventory_item_id_inventory_items",
        ),
        nullable=False,
        index=True,
    )
    order_id = db.Column(
        db.Integer,
        db.ForeignKey("orders.id", name="fk_stock_reservations_order_id_orders"),
        nullable=False,
        index=True,
    )
    order_line_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "order_lines.id",
            name="fk_stock_reservations_order_line_id_order_lines",
            ondelete="SET NULL",
        ),
        nullable=True,
        index=True,
    )
    quantity = db.Column(db.Numeric(10, 2), nullable=False)
    released_at = db.Column(db.DateTime(timezone=True), nullable=True)

    inventory_item = db.relationship(
        "InventoryItem",
        backref=db.backref("reservations", lazy="dynamic"),
    )
    order = db.relationship("Order")
    order_line = db.relationship("OrderLine", passive_deletes=True)

    @property
    def is_active(self):
        return self.released_at is None

    def __repr__(self):
        return f"<StockReservation item={self.inventory_item_id} qty={self.quantity}>"
