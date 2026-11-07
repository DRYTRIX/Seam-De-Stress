from app.extensions import db


class InvoiceSequence(db.Model):
    """Per-year counter for invoice numbers. One row per year; next_sequence
    locks the row when the DB supports SELECT FOR UPDATE."""

    __tablename__ = "invoice_sequences"

    year = db.Column(db.Integer, primary_key=True)
    last_sequence = db.Column(db.Integer, nullable=False, default=0)

    @classmethod
    def next_sequence(cls, year):
        from app.models.invoice import Invoice

        year = int(year)
        row = (
            db.session.query(cls)
            .filter_by(year=year)
            .with_for_update()
            .one_or_none()
        )
        latest = (
            Invoice.query.filter_by(year=year)
            .order_by(Invoice.sequence_number.desc())
            .first()
        )
        floor = latest.sequence_number if latest else 0
        if row is None:
            row = cls(year=year, last_sequence=floor)
            db.session.add(row)
            db.session.flush()
            row = (
                db.session.query(cls)
                .filter_by(year=year)
                .with_for_update()
                .one()
            )
        # Keep counter ahead of any invoices written before this table existed,
        # and recover after a rolled-back allocate on SQLite (no real row locks).
        row.last_sequence = max(row.last_sequence, floor) + 1
        db.session.flush()
        return row.last_sequence
