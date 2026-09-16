from app.extensions import db
from app.models.mixins import TimestampMixin


class Shop(TimestampMixin, db.Model):
    """Multi-location support. Single-shop deployments keep one default row."""

    __tablename__ = "shops"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), nullable=False)
    slug = db.Column(db.String(64), unique=True, nullable=False, index=True)
    address = db.Column(db.Text, nullable=True)
    settings_id = db.Column(
        db.Integer, db.ForeignKey("settings.id", name="fk_shops_settings_id"), unique=True, nullable=True
    )

    settings = db.relationship("Settings")

    def __repr__(self):
        return f"<Shop {self.slug}>"
