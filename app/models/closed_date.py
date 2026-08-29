from app.extensions import db
from app.models.mixins import TimestampMixin


class ClosedDate(TimestampMixin, db.Model):
    """A one-off exception date (holiday, single day off) that overrides the
    weekly capacity pattern for that specific date. capacity_minutes of None
    or 0 means fully closed; any other value is a reduced-capacity day."""

    __tablename__ = "closed_dates"

    id = db.Column(db.Integer, primary_key=True)
    date = db.Column(db.Date, nullable=False, unique=True, index=True)
    reason = db.Column(db.String(255), nullable=True)
    capacity_minutes = db.Column(db.Integer, nullable=True)

    def __repr__(self):
        return f"<ClosedDate {self.date}>"
