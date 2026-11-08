from collections import defaultdict
from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.mixins import TimestampMixin

CURRENCY_SYMBOLS = {
    "EUR": "€",
    "USD": "$",
    "GBP": "£",
    "CHF": "CHF ",
}


class Invoice(TimestampMixin, db.Model):
    __tablename__ = "invoices"

    id = db.Column(db.Integer, primary_key=True)
    invoice_number = db.Column(db.String(20), unique=True, nullable=False, index=True)
    year = db.Column(db.Integer, nullable=False, index=True)
    sequence_number = db.Column(db.Integer, nullable=False)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id"), nullable=False, index=True)
    issue_date = db.Column(db.Date, nullable=False, default=date.today)
    due_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="draft")
    notes = db.Column(db.Text, nullable=True)
    invoice_type = db.Column(db.String(20), nullable=False, default="invoice")
    credited_invoice_id = db.Column(
        db.Integer, db.ForeignKey("invoices.id", name="fk_invoices_credited_invoice_id"), nullable=True
    )
    amount_paid = db.Column(db.Numeric(8, 2), nullable=False, default=Decimal("0.00"))

    client = db.relationship("Client", backref=db.backref("invoices", order_by="Invoice.issue_date.desc()"))
    lines = db.relationship(
        "InvoiceLine", backref="invoice", cascade="all, delete-orphan", order_by="InvoiceLine.id"
    )
    credited_invoice = db.relationship(
        "Invoice", remote_side=[id], backref=db.backref("credit_notes", lazy="dynamic")
    )

    @classmethod
    def generate_number(cls, year, number_format=None):
        """Sequential per year via InvoiceSequence row (SELECT FOR UPDATE when
        the dialect supports it). Returns (invoice_number, sequence_number).
        Unique invoice_number + create-route retry remain a safety net."""
        from app.models.invoice_sequence import InvoiceSequence

        number_format = number_format or "{year}-{seq:04d}"
        seq = InvoiceSequence.next_sequence(year)
        try:
            formatted = number_format.format(year=year, seq=seq)
        except (KeyError, ValueError, IndexError):
            formatted = f"{year}-{seq:04d}"
        return formatted, seq

    @property
    def subtotal(self):
        return sum((line.line_total for line in self.lines), Decimal("0.00"))

    @property
    def vat_total(self):
        return sum((line.vat_amount for line in self.lines), Decimal("0.00"))

    @property
    def total(self):
        return self.subtotal + self.vat_total

    @property
    def balance_due(self):
        return max(self.total - (self.amount_paid or Decimal("0.00")), Decimal("0.00"))

    @property
    def is_paid(self):
        return self.total > 0 and (self.amount_paid or Decimal("0.00")) >= self.total

    @property
    def is_credit_note(self):
        return self.invoice_type == "credit_note"

    @property
    def vat_breakdown(self):
        """{vat_rate: {"subtotal": Decimal, "vat_amount": Decimal}}, sorted by rate."""
        breakdown = defaultdict(lambda: {"subtotal": Decimal("0.00"), "vat_amount": Decimal("0.00")})
        for line in self.lines:
            entry = breakdown[line.vat_rate]
            entry["subtotal"] += line.line_total
            entry["vat_amount"] += line.vat_amount
        return dict(sorted(breakdown.items()))

    @property
    def is_editable(self):
        return self.status == "draft"

    def record_payment(self, amount, user=None):
        from app.constants import PAYMENT_METHOD_OTHER
        from app.services.payments import set_absolute_amount_paid

        self.amount_paid = (self.amount_paid or Decimal("0.00")) + Decimal(str(amount))
        if self.is_paid:
            self.status = "paid"
            for order in self.orders:
                if order.amount_paid < order.total:
                    set_absolute_amount_paid(
                        order, order.total, user=user, method=PAYMENT_METHOD_OTHER
                    )

    def __repr__(self):
        return f"<Invoice {self.invoice_number}>"


class InvoiceLine(TimestampMixin, db.Model):
    """Snapshot of an OrderLine at invoicing time."""

    __tablename__ = "invoice_lines"

    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("invoices.id"), nullable=False, index=True)
    description = db.Column(db.String(255), nullable=False)
    quantity = db.Column(db.Numeric(10, 2), nullable=False, default=1)
    unit_price = db.Column(db.Numeric(8, 2), nullable=False)
    vat_rate = db.Column(db.Numeric(5, 2), nullable=False, default=21)

    @property
    def line_total(self):
        return (self.unit_price * self.quantity).quantize(Decimal("0.01"))

    @property
    def vat_amount(self):
        return (self.line_total * self.vat_rate / Decimal("100")).quantize(Decimal("0.01"))

    @property
    def line_total_with_vat(self):
        return self.line_total + self.vat_amount

    def __repr__(self):
        return f"<InvoiceLine {self.description!r}>"
